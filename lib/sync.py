"""Durable run records and account-scoped catalog scoring."""

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from lib.catalog import refresh_catalog
from lib.db import SessionLocal, engine, utc_now
from lib.matching import prepare_feedback, prepare_resumes, recommendation
from lib.models import Listing, Match, Resume, SyncRun, User

logger = logging.getLogger(__name__)

# Bound concurrent DB/fetch work so HTTP requests can still acquire connections.
_slots = threading.BoundedSemaphore(3)
STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 3
POLL_SECONDS = 3


def lock_account(db, user_id):
    return db.get(User, user_id, with_for_update=True, populate_existing=True)


def enqueue(db, user, kind="sync", *, job_ids=None):
    """Caller holds the account row lock until the profile and run commit together."""
    active = db.scalar(
        select(SyncRun)
        .filter_by(user_id=user.id, kind=kind)
        .where(SyncRun.status.in_(["queued", "running"]))
        .order_by(SyncRun.created_at.desc())
        .limit(1)
    )
    if active:
        if kind == "agent" or active.results.get("revision") == user.revision:
            return active.id, False
        active.status = "superseded"
    run = SyncRun(
        user_id=user.id,
        kind=kind,
        message="Queued",
        results={
            "revision": user.revision,
            **({"job_ids": job_ids} if kind == "agent" else {}),
        },
    )
    db.add(run)
    db.flush()
    return run.id, True


def score_account(user_id, revision, progress, fetch=True):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.revision != revision:
            return 0, None
        preferences = user.preferences
        resumes = prepare_resumes(
            db.scalars(
                select(Resume).filter_by(user_id=user_id).order_by(Resume.id)
            ).all()
        )
        if not resumes:
            return 0, None
    # No connection is held while refreshing the public, account-independent feeds.
    sources = refresh_catalog(progress) if fetch else None
    with SessionLocal() as db:
        jobs = [
            job
            for job in db.scalars(select(Listing).order_by(Listing.id))
            if not job.fee_gated
        ]
        feedback = prepare_feedback(
            db.execute(
                select(Match.feedback, Listing, Match.analysis)
                .join(Listing, Match.job_id == Listing.id)
                .where(
                    Match.user_id == user_id,
                    Match.status == "Dismissed",
                    Match.feedback != "",
                )
            )
        )

    progress(0, len(jobs), f"Checking {len(jobs)} jobs against your résumé")
    rows = []
    for index, listing in enumerate(jobs, 1):
        match = recommendation(listing, resumes, preferences, revision, feedback)
        if match:
            rows.append(dict(user_id=user_id, job_id=listing.id, **match))
        if index % 25 == 0 or index == len(jobs):
            progress(
                index,
                len(jobs),
                f"Checked {index} of {len(jobs)} · {len(rows)} matches",
            )

    with SessionLocal.begin() as db:
        account = lock_account(db, user_id)
        if not account or account.revision != revision:
            return 0, sources
        # Retain all private state, even if a previously suitable job has changed.
        db.execute(
            update(Match)
            .where(
                Match.user_id == user_id,
                Match.analysis.has_key("screened_revision"),
                Match.job_id.not_in([row["job_id"] for row in rows]),
            )
            .values(analysis=Match.analysis.delete_path(["screened_revision"]))
        )
        for offset in range(0, len(rows), 500):
            stmt = insert(Match).values(rows[offset : offset + 500])
            db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["user_id", "job_id"],
                    set_={
                        k: stmt.excluded[k]
                        for k in ("resume_id", "score", "reasons", "analysis")
                    },
                )
            )
    return len(rows), sources


def _claim(run_id):
    with SessionLocal.begin() as db:
        run = db.get(SyncRun, run_id, with_for_update=True)
        if not run:
            return None
        if run.status == "running" and run.updated_at <= utc_now() - STALE_AFTER:
            if run.kind == "agent":
                # A submission may have succeeded just before the worker died.
                run.status = "failed"
                run.message = (
                    "Submission interrupted. Check application status before retrying."
                )
                return None
        elif run.status != "queued":
            return None
        attempts = run.results.get("attempts", 0)
        if attempts >= MAX_ATTEMPTS:
            run.status = "failed"
            run.message = "Sync interrupted. Please retry."
            return None
        run.results = {**run.results, "attempts": attempts + 1}
        run.status = "running"
        run.message = (
            "Preparing applications"
            if run.kind == "agent"
            else "Checking résumé experience"
        )
        run.updated_at = utc_now()
        return (
            run.user_id,
            run.kind,
            run.results["revision"],
            attempts + 1,
            run.results.get("job_ids"),
        )


def _execute(run_id, fetch):
    claim = _claim(run_id)
    if not claim:
        return
    user_id, kind, revision, attempt, job_ids = claim

    def report(completed, total, message, **fields):
        with SessionLocal.begin() as db:
            db.execute(
                update(SyncRun)
                .where(SyncRun.id == run_id, SyncRun.status == "running")
                .values(
                    completed=completed,
                    total=total,
                    message=message,
                    updated_at=utc_now(),
                    **fields,
                )
            )

    try:
        if kind == "agent":
            from lib.agent import run_agent

            result = run_agent(user_id, report, job_ids)
            message = f"Agent finished · {result['applied']} applied, {result['failed']} failed, {result['skipped']} skipped"
            count = result["total"]
        else:
            count, sources = score_account(user_id, revision, report, fetch)
            result = {"updated_count": count, "sources": sources, "screened": True}
            message = f"Found {count} matching jobs"
            if sources == 0:
                message += " · No fresh sources available"
        report(count, count, message, status="completed", results=result)
    except Exception:
        logger.exception("Run %s failed", run_id)
        if kind == "sync" and attempt < MAX_ATTEMPTS:
            report(
                0, 0, f"Retrying sync ({attempt + 1}/{MAX_ATTEMPTS})", status="queued"
            )
        else:
            report(0, 0, "Run failed. Please review before retrying.", status="failed")


def run_task(run_id, fetch=True):
    """Both HTTP background callbacks and recovering workers may offer the same run."""
    if not _slots.acquire(blocking=False):
        return
    try:
        # This transaction only owns an advisory lock. Run state and progress
        # commit separately so other workers and SSE clients can observe them.
        with engine.begin() as conn:
            owner = conn.scalar(select(SyncRun.user_id).where(SyncRun.id == run_id))
            if owner is None:
                return
            locked = conn.scalar(
                text(
                    "SELECT pg_try_advisory_xact_lock(hashtext('ramlal:worker'), :owner)"
                ),
                {"owner": owner},
            )
            if locked:
                _execute(run_id, fetch)
    except SQLAlchemyError:
        # A disconnected worker leaves a durable queued or stale running row.
        logger.exception("Database unavailable while processing run %s", run_id)
    finally:
        _slots.release()


def _schedule_daily(hours):
    """One scheduler transaction per database, with a per-account due time."""
    with SessionLocal.begin() as db:
        if not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext('ramlal:daily'))")
        ):
            return
        cutoff = utc_now() - timedelta(hours=hours)
        fresh = (
            select(SyncRun.id)
            .where(
                SyncRun.user_id == User.id,
                SyncRun.kind == "sync",
                or_(
                    SyncRun.created_at >= cutoff,
                    SyncRun.status.in_(["running", "queued"]),
                ),
            )
            .exists()
        )
        due = (
            select(User.id, User.revision)
            .where(
                User.onboarded,
                User.created_at < cutoff,
                ~fresh,
            )
            .with_for_update(skip_locked=True)
        )
        for account_id, revision in db.execute(due):
            db.add(
                SyncRun(
                    user_id=account_id,
                    kind="sync",
                    message="Daily sync queued",
                    results={"revision": revision},
                )
            )


def _pending_runs():
    with SessionLocal() as db:
        return db.scalars(
            select(SyncRun.id)
            .where(
                or_(
                    and_(
                        SyncRun.status == "queued",
                        SyncRun.updated_at <= utc_now() - timedelta(seconds=1),
                    ),
                    and_(
                        SyncRun.status == "running",
                        SyncRun.updated_at <= utc_now() - STALE_AFTER,
                    ),
                )
            )
            .order_by(SyncRun.created_at)
            .limit(12)
        ).all()


async def _worker(stop):
    try:
        hours = int(os.getenv("RAMLAL_SYNC_INTERVAL_HOURS", "24"))
        if not 0 <= hours <= 8760:
            raise ValueError
    except ValueError:
        logger.warning("Invalid RAMLAL_SYNC_INTERVAL_HOURS. Using 24 hours.")
        hours = 24
    next_check = utc_now() + timedelta(minutes=1)
    while not stop.is_set():
        try:
            if hours > 0 and utc_now() >= next_check:
                await asyncio.to_thread(_schedule_daily, hours)
                next_check = utc_now() + timedelta(minutes=1)
            for run_id in await asyncio.to_thread(_pending_runs):
                if stop.is_set():
                    return
                await asyncio.to_thread(run_task, run_id)
        except Exception:
            logger.exception("Queue poll failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


def _upgrade_inboxes():
    """Queue one screened sync when upgrading an existing workspace."""
    with SessionLocal.begin() as db:
        done = (
            select(SyncRun.id)
            .where(
                SyncRun.user_id == User.id,
                SyncRun.kind == "sync",
                SyncRun.results["screened"].as_boolean().is_(True),
            )
            .exists()
        )
        for user in db.scalars(
            select(User).where(User.onboarded, ~done).with_for_update(skip_locked=True)
        ):
            enqueue(db, user)


@asynccontextmanager
async def lifespan(app):
    """Restart durable queue processing whenever FastAPI starts."""
    await asyncio.to_thread(_upgrade_inboxes)
    stop = asyncio.Event()
    worker = asyncio.create_task(_worker(stop))
    try:
        yield
    finally:
        stop.set()
        await worker


def sync_all():
    from lib.migrate import migrate

    migrate()
    refresh_catalog(lambda done, total, message: print(message), force=True)
    with SessionLocal() as db:
        ids = db.scalars(select(User.id).where(User.onboarded)).all()
    for account_id in ids:
        with SessionLocal.begin() as db:
            run_id, created = enqueue(db, lock_account(db, account_id))
        if created:
            run_task(run_id, fetch=False)
