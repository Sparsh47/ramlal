import os
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    text,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise OSError(
        "DATABASE_URL is not set. Add it to your .env file.\n"
        "Get it from: Supabase → project → Settings → Database → Connection string → URI\n"
        "It should look like: postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres"
    )

# Supabase requires SSL — add sslmode=require if not already in the URL
database_url = make_url(DATABASE_URL)
if "supabase" in (database_url.host or "") and "sslmode" not in database_url.query:
    database_url = database_url.update_query_dict({"sslmode": "require"})

engine = create_engine(database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    """The legacy database stores timestamps as naive UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    score: Mapped[float | None] = mapped_column(Float)
    auto_apply_ready: Mapped[bool | None] = mapped_column(Boolean, default=False)
    scored_on: Mapped[str | None] = mapped_column(String)
    title: Mapped[str | None] = mapped_column(String)
    company: Mapped[str | None] = mapped_column(String)
    reasons: Mapped[str | None] = mapped_column(Text)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String, unique=True, index=True)
    date_found: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now)
    applied: Mapped[bool | None] = mapped_column(Boolean, default=False)
    status: Mapped[str | None] = mapped_column(String, default="New")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    agent_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int | None] = mapped_column(Integer, default=0)
    last_attempted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ResumeDocument(Base):
    __tablename__ = "resume_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String, nullable=False, default="resume.pdf")
    content_type: Mapped[str] = mapped_column(
        String, nullable=False, default="application/pdf"
    )
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now
    )


def run_migrations():
    """Alembic-free migrations: adds new columns to existing tables if they don't exist."""
    with engine.begin() as conn:
        # Serialize schema initialization across API workers and the daily CLI.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('ramlal:schema'))"))
        Base.metadata.create_all(
            bind=conn,
            tables=[
                Base.metadata.tables[model.__tablename__]
                for model in (Job, ResumeDocument)
            ],
        )
        conn.execute(
            text(
                "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'New'"
            )
        )
        conn.execute(
            text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS applied_at TIMESTAMP")
        )
        conn.execute(
            text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS agent_failure_reason TEXT")
        )
        conn.execute(
            text(
                "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS last_attempted_at TIMESTAMP"
            )
        )
        conn.execute(text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS snippet TEXT"))


run_migrations()


def save_resume_document(data: bytes, filename: str = "resume.pdf") -> None:
    values = {
        "filename": filename,
        "content_type": "application/pdf",
        "data": data,
        "updated_at": utc_now(),
    }
    statement = insert(ResumeDocument).values(id=1, **values)
    with engine.begin() as conn:
        conn.execute(
            statement.on_conflict_do_update(index_elements=["id"], set_=values)
        )


def get_resume_document() -> ResumeDocument | None:
    session = SessionLocal()
    try:
        resume = session.get(ResumeDocument, 1)
        if resume is None:
            return None
        session.expunge(resume)
        return resume
    finally:
        session.close()


def materialize_resume(path: str) -> bool:
    """Write the durable database resume to a local path for PDF consumers."""
    resume = get_resume_document()
    if resume is None:
        return False
    # Readers must always see one complete PDF while cron and API run together.
    with NamedTemporaryFile(
        dir=os.path.dirname(os.path.abspath(path)), delete=False
    ) as file:
        try:
            file.write(resume.data)
            file.close()
            os.replace(file.name, path)
        except Exception:
            os.unlink(file.name)
            raise
    return True


def get_existing_urls_db() -> set[str]:
    """Returns a set of URLs already present in the database."""
    session = SessionLocal()
    try:
        urls = session.query(Job.url).all()
        return {u[0] for u in urls if u[0]}
    finally:
        session.close()


def save_to_db(jobs: list[dict]) -> int:
    """Insert new listings atomically, including when two fetchers overlap."""
    rows = {}
    for job in jobs:
        url = str(job.get("url") or "").strip()
        if not url or "\x00" in url:
            continue
        try:
            parsed = urlsplit(url)
            score = float(job.get("score") or 0)
        except (ValueError, TypeError):
            continue
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            continue
        if url in rows or not 0 <= score <= 10:
            continue
        rows[url] = {
            "url": url,
            "score": score,
            "auto_apply_ready": job.get("auto_apply_ready") is True,
            "scored_on": str(job.get("scored_on") or "unknown").replace("\x00", ""),
            "date_found": job["date_found"]
            if isinstance(job.get("date_found"), datetime)
            else utc_now(),
            **{
                field: str(job.get(field) or "").replace("\x00", "")
                for field in ("title", "company", "reasons", "snippet")
            },
        }
    added = 0
    if rows:
        # Consistent ordering avoids deadlocks between overlapping batches.
        statement = (
            insert(Job).on_conflict_do_nothing(index_elements=["url"]).returning(Job.id)
        )
        with engine.begin() as conn:
            result = conn.execute(statement, [rows[url] for url in sorted(rows)])
            added = len(result.all())
    print(
        f"Appended {added} new jobs to Postgres (skipped {len(jobs) - added} duplicates or invalid rows)"
    )
    return added


def get_eligible_jobs() -> list[dict]:
    """
    Return jobs that are ready for the agent to attempt applying.
    Criteria: status = 'Saved' AND retry_count < 3

    Jobs must be manually moved to 'Saved' on the Kanban dashboard before
    apply.py will pick them up. This is the manual review gate in the hybrid
    flow: New → (you review) → Saved → (agent applies) → Agent Applied/Failed.

    Ordered by score descending so the best matches are attempted first.
    Returns plain dicts (not SQLAlchemy objects) so they are safe to use
    outside of a session context.
    """
    session = SessionLocal()
    try:
        jobs = (
            session.query(Job)
            .filter(Job.status == "Saved", Job.retry_count < 3)
            .order_by(Job.score.desc().nulls_last(), Job.id)
            .all()
        )
        # Convert each ORM object to a plain dict before closing the session
        return [
            {
                "id": job.id,
                "url": job.url,
                "title": job.title,
                "company": job.company,
                "score": job.score,
                "reasons": job.reasons,
                "snippet": job.snippet,
                "scored_on": job.scored_on,
                "auto_apply_ready": job.auto_apply_ready,
                "retry_count": job.retry_count,
                "status": job.status,
                "date_found": job.date_found,
                "applied_at": job.applied_at,
                "last_attempted_at": job.last_attempted_at,
                "agent_failure_reason": job.agent_failure_reason,
            }
            for job in jobs
        ]
    finally:
        session.close()


def mark_agent_applied(job_id: int) -> None:
    """
    Mark a job as successfully applied to by the agent.
    - Sets status to 'Agent Applied'
    - Stamps applied_at only on the first application (preserves original if already set)
    - Always updates last_attempted_at to now
    """
    session = SessionLocal()
    try:
        job = session.get(Job, job_id, with_for_update=True)
        if not job:
            raise ValueError(f"Job {job_id} not found")

        job.status = "Agent Applied"
        job.applied = True
        job.agent_failure_reason = None
        job.last_attempted_at = utc_now()
        # Only stamp applied_at the very first time — never overwrite an existing timestamp
        if job.applied_at is None:
            job.applied_at = utc_now()

        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def mark_agent_failed(job_id: int, reason: str) -> None:
    """
    Mark a job as failed by the agent.
    - Sets status to 'Agent Failed'
    - Stores the failure reason string
    - Increments retry_count by 1 (reads current value, never hardcodes)
    - Stamps last_attempted_at to now
    """
    session = SessionLocal()
    try:
        job = session.get(Job, job_id, with_for_update=True)
        if not job:
            raise ValueError(f"Job {job_id} not found")

        if job.status == "Agent Applied":
            return  # A late failure must not overwrite a successful application.
        job.status = "Agent Failed"
        job.agent_failure_reason = reason
        job.retry_count = (job.retry_count or 0) + 1
        job.last_attempted_at = utc_now()

        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
