"""Operator-only import of the single original candidate's data."""

import fitz
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from config.tinyfish_client import normalize_url
from lib.db import Job, ResumeDocument, SessionLocal, utc_now
from lib.models import Listing, Match, Resume, SyncRun, User


def _copy_resume(session, user_id: int) -> int | None:
    original = session.get(ResumeDocument, 1)
    if original is None:
        return None
    with fitz.open(stream=original.data, filetype="pdf") as document:
        content = "\n".join(page.get_text() for page in document).strip()
    resume = Resume(
        user_id=user_id,
        data=original.data,
        text=content.replace("\x00", ""),
        filename=original.filename,
        content_type=original.content_type,
        label="Original",
    )
    session.add(resume)
    session.flush()
    return resume.id


def _copy_jobs(session, user_id: int, resume_id: int | None) -> int:
    by_url: dict[str, Job] = {}
    # Prefer a reviewed application over a new duplicate with a tracking URL.
    query = select(Job).order_by(
        Job.applied.desc(), (Job.status != "New").desc(), Job.id
    )
    for job in session.scalars(query):
        url = normalize_url(job.url)
        if url:
            by_url.setdefault(url, job)
    if not by_url:
        return 0

    # Only public listing content goes into the shared catalog.
    listings = [
        {
            "url": url,
            "title": job.title or "",
            "company": job.company or "",
            "snippet": job.snippet or "",
            "source": "Legacy",
            "date_found": job.date_found or utc_now(),
            "last_seen_at": job.date_found or utc_now(),
            "auto_apply_ready": bool(job.auto_apply_ready),
        }
        for url, job in sorted(by_url.items())
    ]
    session.execute(
        insert(Listing).on_conflict_do_nothing(index_elements=["url"]), listings
    )
    ids = session.execute(
        select(Listing.id, Listing.url).where(Listing.url.in_(by_url.keys()))
    )
    matches = []
    for listing_id, url in ids:
        job = by_url[url]
        legacy_status = str(job.status or "New")
        status = {"Agent Applied": "Applied", "Interview": "Interviewing"}.get(
            legacy_status, legacy_status
        )
        if job.applied and status in {"New", "Saved"}:
            status = "Applied"
        matches.append(
            {
                "user_id": user_id,
                "job_id": listing_id,
                "resume_id": resume_id,
                "score": job.score if job.score and 0 <= job.score <= 10 else 0,
                "reasons": job.reasons or "",
                "status": status,
                "applied_at": job.applied_at,
                "retry_count": job.retry_count or 0,
                "last_attempted_at": job.last_attempted_at,
                "agent_failure_reason": job.agent_failure_reason or "",
            }
        )
    statement = insert(Match).on_conflict_do_nothing().returning(Match.job_id)
    return len(session.connection().execute(statement, matches).all())


def import_legacy(email: str) -> None:
    with SessionLocal.begin() as session:
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('ramlal:legacy'))"))
        user = session.scalar(
            select(User).where(User.email == email.strip().lower()).with_for_update()
        )
        if user is None:
            raise ValueError("Create the original owner's account before importing")
        previous = session.scalar(
            select(SyncRun).where(SyncRun.kind == "legacy-import")
        )
        if previous:
            if previous.user_id != user.id:
                raise ValueError("Legacy data already belongs to another account")
            print("Legacy data already imported")
            return
        resume_id = _copy_resume(session, user.id)
        count = _copy_jobs(session, user.id, resume_id)
        if not resume_id and not count:
            print("No legacy data found")
            return
        session.add(
            SyncRun(
                user_id=user.id,
                kind="legacy-import",
                status="completed",
                message=f"Imported {count} previous matches",
                total=count,
                completed=count,
            )
        )
    print(f"Imported {count} private matches and {int(resume_id is not None)} résumé")
