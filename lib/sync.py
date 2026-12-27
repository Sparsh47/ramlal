"""Durable run records and account-scoped catalog scoring."""

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from sqlalchemy import and_, delete, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from lib.catalog import refresh_catalog
from lib.db import SessionLocal, engine, utc_now
from lib.matching import SCORE_CUTOFF, prepare_feedback, prepare_resumes, recommendation
from lib.models import Listing, Match, Resume, SyncRun, User

logger = logging.getLogger(__name__)

# Bound concurrent DB/fetch work so HTTP requests can still acquire connections.
_slots = threading.BoundedSemaphore(3)
STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 3
POLL_SECONDS = 3


def lock_account(db, user_id):
    return db.get(User, user_id, with_for_update=True, populate_existing=True)


def enqueue(db, user, kind="sync", *, job_ids=None, manual=False):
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
            "manual": manual,
            **({"job_ids": job_ids} if kind == "agent" else {}),
        },
    )
    db.add(run)
    db.flush()
    return run.id, True


def _resumes(db, user_id):
    return prepare_resumes(
        db.execute(
            select(Resume.id, Resume.text)
            .filter_by(user_id=user_id)
            .order_by(Resume.id)
        )
    )


def _catalog(db):
    return [
        job
        for job in db.scalars(
            select(Listing).where(Listing.active).order_by(Listing.id)
        )
        if not job.fee_gated
    ]


def _feedback(db, user_id):
    return prepare_feedback(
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


def _recommendations(user_id, revision, preferences, resumes, feedback, jobs, progress):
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

    return rows


def _untracked():
    # Even a job still labelled New can have private notes or a reminder.
    return and_(
        Match.status == "New",
        Match.notes == "",
        Match.follow_up.is_(None),
        Match.applied_at.is_(None),
        Match.feedback == "",
        Match.retry_count == 0,
        Match.agent_failure_reason == "",
        Match.last_attempted_at.is_(None),
    )


def _replace_matches(db, user_id, rows):
    stale = and_(
        Match.user_id == user_id,
        Match.job_id.not_in([row["job_id"] for row in rows]),
    )
    db.execute(delete(Match).where(stale, _untracked()))
    db.execute(
        update(Match)
        .where(stale, Match.analysis.has_key("screened_revision"))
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


def score_account(user_id, revision, progress, fetch=True, manual=False):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.revision != revision:
            return 0, None, 0
        preferences = user.preferences
        resumes = _resumes(db, user_id)
        if not resumes:
            return 0, None, 0
    # No connection is held while refreshing the public, account-independent feeds.
    sources = refresh_catalog(progress, force=manual) if fetch else None
    with SessionLocal() as db:
        jobs = _catalog(db)
        feedback = _feedback(db, user_id)

    rows = _recommendations(
        user_id, revision, preferences, resumes, feedback, jobs, progress
    )
    with SessionLocal.begin() as db:
        account = lock_account(db, user_id)
        if not account or account.revision != revision:
            return 0, sources, len(jobs)
        _replace_matches(db, user_id, rows)
    return len(rows), sources, len(jobs)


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
            run.results.get("manual", False),
        )


def _execute(run_id, fetch):
    claim = _claim(run_id)
    if not claim:
        return
    user_id, kind, revision, attempt, job_ids, manual = claim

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
            count, sources, checked = score_account(
                user_id, revision, report, fetch, manual
            )
            result = {
                "updated_count": count,
                "checked": checked,
                "sources": sources,
                "screened": True,
                "score_cutoff": SCORE_CUTOFF,
            }
            message = (
                f"Checked {checked} listings · {count} matches above {SCORE_CUTOFF:g}"
            )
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
                SyncRun.status == "completed",
                SyncRun.results["score_cutoff"].as_float() == SCORE_CUTOFF,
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


def _rebuild_in_transaction(db, batches):
    """Swap generated results for all accounts without losing private tracking."""
    from lib.catalog import publish_feed

    db.execute(text("SET LOCAL lock_timeout = '5s'"))
    users = db.scalars(select(User).order_by(User.id).with_for_update()).all()
    profiles = []
    for user in users:
        if not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext('ramlal:worker'), :owner)"),
            {"owner": user.id},
        ):
            raise RuntimeError(
                "A job sync or application is running. Retry after it finishes."
            )
        if user.onboarded:
            resumes = _resumes(db, user.id)
            if not resumes:
                raise RuntimeError(
                    "An onboarded account lacks a readable résumé. No jobs replaced."
                )
            profiles.append((user, resumes))
    if not profiles:
        raise RuntimeError("No onboarded accounts with résumés. No jobs replaced.")

    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('ramlal:catalog-write'))"))
    db.execute(delete(Match).where(_untracked()))
    db.execute(
        delete(Listing).where(
            ~select(Match.job_id).where(Match.job_id == Listing.id).exists()
        )
    )
    # History remains addressable, but an old URL must be observed again before
    # it can be recommended to this or any other workspace.
    db.execute(update(Listing).values(active=False))
    sources = 0
    for source, (lease, jobs, retry_at) in sorted(batches.items()):
        ok = publish_feed(db, source, lease, jobs, retry_at)
        if retry_at is None and not ok:
            raise RuntimeError(
                "A concurrent refresh replaced a feed lease. Retry the rebuild."
            )
        sources += int(ok)
    db.flush()
    catalog = _catalog(db)
    if not catalog:
        raise RuntimeError("No fresh listings available. No jobs replaced.")
    total = 0
    for user, resumes in profiles:
        rows = _recommendations(
            user.id,
            user.revision,
            user.preferences,
            resumes,
            _feedback(db, user.id),
            catalog,
            lambda *_: None,
        )
        _replace_matches(db, user.id, rows)
        total += len(rows)
        db.add(
            SyncRun(
                user_id=user.id,
                kind="sync",
                status="completed",
                completed=len(rows),
                total=len(rows),
                message=f"Found {len(rows)} matches above {SCORE_CUTOFF:g}",
                results={
                    "screened": True,
                    "score_cutoff": SCORE_CUTOFF,
                    "updated_count": len(rows),
                    "sources": sources,
                },
            )
        )
    return len(catalog), len(profiles), total


def rebuild_jobs():
    """Fetch first. Only replace generated data when usable listings arrive."""
    from lib.migrate import migrate

    migrate()
    batches = {}

    def stage(source, lease, jobs, retry_at):
        batches[source] = (lease, jobs, retry_at)
        return retry_at is None

    refresh_catalog(
        lambda done, total, message: print(message, flush=True),
        force=True,
        publish=stage,
    )
    if not any(jobs for _, jobs, _ in batches.values()):
        # Record provider cooldowns even when nothing can be rebuilt.
        from lib.catalog import publish_feed

        with SessionLocal.begin() as db:
            for source, (lease, jobs, retry_at) in sorted(batches.items()):
                publish_feed(db, source, lease, jobs, retry_at)
        raise RuntimeError("No fresh listings returned. Existing jobs kept.")
    with SessionLocal.begin() as db:
        checked, accounts, total = _rebuild_in_transaction(db, batches)
    print(
        f"Rebuild committed. Checked {checked} listings for {accounts} accounts. {total} matches above {SCORE_CUTOFF:g}."
    )
