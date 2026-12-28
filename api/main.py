from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote

import fitz
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from api.auth import allowed_origins, current_user, get_db, router, user_data
from api.events import router as events_router
from api.settings import router as settings_router
from api.tailoring import router as tailoring_router
from lib.db import utc_now
from lib.matching import SCORE_CUTOFF
from lib.migrate import migrate
from lib.models import Delivery, Listing, Match, Resume, SyncRun, User
from lib.sync import enqueue, lifespan, lock_account, run_task

migrate()
app = FastAPI(title="Ramlal", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "PUT", "POST", "DELETE", "PATCH"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(events_router)
app.include_router(tailoring_router)
app.include_router(settings_router)
Account = Annotated[User, Depends(current_user)]
Database = Annotated[Session, Depends(get_db)]
Term = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]*$"
    ),
]


class Preferences(BaseModel):
    roles: list[Term] = Field(default_factory=list, max_length=30)
    locations: list[Term] = Field(default_factory=list, max_length=30)
    remote: Literal["any", "remote", "hybrid", "onsite"] = "any"
    dealbreakers: list[Term] = Field(default_factory=list, max_length=30)


Stage = Literal[
    "New",
    "Saved",
    "Applied",
    "Interview",
    "Interviewing",
    "Rejected",
    "Offer",
    "Dismissed",
]


class StatusUpdate(BaseModel):
    status: Stage


class JobPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Stage | None = None
    notes: Annotated[str, Field(max_length=20000, pattern=r"^[^\x00]*$")] = ""
    follow_up: date | None = None
    applied_at: date | None = None
    feedback: Literal[
        "", "Wrong stack", "Too senior", "Low pay", "Not interested in company"
    ] = ""


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "ok"}


def account_change(db, user, tasks):
    user.revision += 1
    run_id = None
    if user.onboarded:
        run_id, created = enqueue(db, user)
        if created:
            tasks.add_task(run_task, run_id)
    db.flush()
    profile = user_data(user, db)
    db.commit()
    return {"user": profile, "job_id": run_id}


@app.put("/api/preferences")
def preferences(
    values: Preferences, tasks: BackgroundTasks, user: Account, db: Database
):
    user = lock_account(db, user.id)
    if not db.scalar(select(Resume.id).filter_by(user_id=user.id).limit(1)):
        raise HTTPException(422, "Add a résumé first.")
    user.preferences = values.model_dump()
    user.onboarded = True
    return account_change(db, user, tasks)["user"]


@app.post("/api/resume", status_code=202)
def upload_resume(
    tasks: BackgroundTasks,
    user: Account,
    db: Database,
    label: str = Form("Resume", max_length=100),
    text: str = Form("", max_length=150000),
    file: Annotated[UploadFile | None, File()] = None,
):
    account_id = user.id
    # Release the authentication transaction before parsing a PDF in the worker thread.
    db.rollback()
    if file and text.strip():
        raise HTTPException(422, "Choose either a PDF or pasted text.")
    if file:
        data = file.file.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "PDF exceeds 10 MB.")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(415, "Choose a PDF file.")
        try:
            with fitz.open(stream=data, filetype="pdf") as pdf:
                if pdf.needs_pass or pdf.page_count > 50:
                    raise ValueError()
                text = "\n".join(page.get_text() for page in pdf)
        except (RuntimeError, ValueError, fitz.FileDataError):
            raise HTTPException(
                422, "Use an unlocked PDF up to 50 pages or paste your text."
            ) from None
        content_type, filename = "application/pdf", file.filename or "resume.pdf"
    else:
        data, content_type, filename = text.encode(), "text/plain", "resume.txt"
    text = text.replace("\x00", "").strip()
    if not text or len(text) > 150000:
        raise HTTPException(
            422, "Provide readable résumé text up to 150,000 characters."
        )
    user = lock_account(db, account_id)
    if (
        db.scalar(select(func.count()).select_from(Resume).filter_by(user_id=user.id))
        or 0
    ) >= 20:
        raise HTTPException(422, "You can keep up to 20 résumé versions.")
    db.add(
        Resume(
            user_id=user.id,
            label=label.replace("\x00", "").strip() or "Resume",
            text=text,
            data=data,
            content_type=content_type,
            filename=filename.replace("\x00", ""),
        )
    )
    return account_change(db, user, tasks)


@app.get("/api/resume")
@app.get("/api/resume/{resume_id}")
def download_resume(user: Account, db: Database, resume_id: int | None = None):
    query = select(Resume).filter_by(user_id=user.id)
    if resume_id is not None:
        query = query.filter_by(id=resume_id)
    resume = db.scalar(query.order_by(Resume.id.desc()).limit(1))
    if not resume:
        raise HTTPException(404, "Résumé not found.")
    return Response(
        content=resume.data,
        media_type=resume.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(resume.filename)}",
            "Cache-Control": "private, no-store",
        },
    )


@app.delete("/api/resume/{resume_id}")
def delete_resume(resume_id: int, tasks: BackgroundTasks, user: Account, db: Database):
    user = lock_account(db, user.id)
    resume = db.scalar(select(Resume).filter_by(id=resume_id, user_id=user.id))
    if not resume:
        raise HTTPException(404, "Résumé not found.")
    db.delete(resume)
    db.flush()
    if not db.scalar(select(Resume.id).filter_by(user_id=user.id).limit(1)):
        user.onboarded = False
    return account_change(db, user, tasks)["user"]


def jobs_for(user_id):
    return (
        select(Match, Listing, Resume.label, Delivery.first_at)
        .join(Listing, Listing.id == Match.job_id)
        .outerjoin(
            Delivery, (Delivery.user_id == user_id) & (Delivery.url == Listing.url)
        )
        .outerjoin(Resume, (Resume.id == Match.resume_id) & (Resume.user_id == user_id))
        .where(Match.user_id == user_id)
    )


APPLIED = {"Applied", "Interviewing", "Offer", "Rejected"}


def job_data(user, match, job, label, first_at):
    return {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "url": job.url,
        "snippet": job.snippet,
        "location": job.location,
        "remote": job.remote,
        "salary": job.salary,
        "source": job.source,
        "delivered_at": first_at.isoformat() + "Z" if first_at else None,
        "date_found": job.date_found.isoformat() + "Z",
        "posted_at": job.posted_at.isoformat() + "Z" if job.posted_at else None,
        "auto_apply_ready": job.auto_apply_ready,
        "score": match.score,
        "reasons": match.reasons,
        "analysis": match.analysis,
        "recommended": (
            user.onboarded
            and job.active
            and match.score > SCORE_CUTOFF
            and not job.fee_gated
            and match.analysis.get("screened_revision") == user.revision
        ),
        "resume_id": match.resume_id,
        "resume_label": label,
        "status": match.status,
        "applied": match.status in APPLIED,
        "applied_at": match.applied_at,
        "retry_count": match.retry_count,
        "agent_failure_reason": match.agent_failure_reason,
        "last_attempted_at": match.last_attempted_at,
        "notes": match.notes,
        "reposts": job.reposts,
        "stale": (job.posted_at or job.date_found) <= utc_now() - timedelta(days=30),
        "follow_up": match.follow_up,
        "feedback": match.feedback,
    }


@app.get("/api/jobs")
def get_jobs(
    user: Account,
    db: Database,
    date_from: date | None = None,
    date_to: date | None = None,
    month: str | None = None,
    status: str | None = None,
):
    query = jobs_for(user.id)
    if date_from:
        query = query.where(Listing.date_found >= date_from)
    if date_to and date_to < date.max:
        query = query.where(Listing.date_found < date_to + timedelta(days=1))
    if month:
        try:
            parsed = datetime.strptime(month, "%Y-%m")
        except ValueError:
            raise HTTPException(422, "Expected YYYY-MM") from None
        query = query.where(
            extract("year", Listing.date_found) == parsed.year,
            extract("month", Listing.date_found) == parsed.month,
        )
    if status:
        query = query.where(Match.status == status)
    # Avoid loading descriptions for previously recommended jobs after a
    # résumé or preference change. History stays available in Saved and Pipeline.
    query = query.where(
        (Match.status != "New")
        | (
            (Match.score > SCORE_CUTOFF)
            & (Match.analysis["screened_revision"].as_integer() == user.revision)
        )
    )
    return [
        item
        for row in db.execute(query.order_by(Match.score.desc(), Listing.id.desc()))
        if (item := job_data(user, *row))["status"] != "New" or item["recommended"]
    ]


def get_match(db, user, job_id):
    row = db.execute(
        jobs_for(user.id).where(Match.job_id == job_id).with_for_update(of=Match)
    ).first()
    if not row:
        raise HTTPException(404, "Job not found.")
    return row


def set_stage(match, status):
    if status != "Dismissed":
        match.feedback = ""
    match.status = "Interviewing" if status == "Interview" else status
    if match.status in APPLIED and not match.applied_at:
        match.applied_at = utc_now()
    if match.status in {"New", "Saved"}:
        match.applied_at = None
        match.agent_failure_reason = ""


@app.put("/api/jobs/{job_id}/apply")
def toggle_apply(job_id: int, user: Account, db: Database):
    match = get_match(db, user, job_id)[0]
    applied = match.status not in APPLIED
    set_stage(match, "Applied" if applied else "New")
    db.commit()
    return {"status": "success", "applied": applied}


@app.patch("/api/jobs/{job_id}")
def edit_job(
    job_id: int, values: JobPatch, tasks: BackgroundTasks, user: Account, db: Database
):
    user = lock_account(db, user.id)
    row = get_match(db, user, job_id)
    match = row[0]
    previous_feedback = match.feedback
    fields = values.model_fields_set
    if values.status:
        set_stage(match, values.status)
    if "notes" in fields:
        match.notes = values.notes
    if "applied_at" in fields:
        match.applied_at = (
            datetime.combine(values.applied_at, datetime.min.time())
            if values.applied_at
            else None
        )
    if "follow_up" in fields:
        match.follow_up = values.follow_up
    if "feedback" in fields:
        if match.status != "Dismissed":
            raise HTTPException(409, "This job is no longer dismissed.")
        match.feedback = values.feedback

    if user.onboarded and previous_feedback != match.feedback:
        user.revision += 1
        run_id, created = enqueue(db, user)
        if created:
            tasks.add_task(run_task, run_id)
    result = job_data(user, *row)
    db.commit()
    return result


@app.put("/api/jobs/{job_id}/status")
def update_status(
    job_id: int,
    values: StatusUpdate,
    tasks: BackgroundTasks,
    user: Account,
    db: Database,
):
    return edit_job(job_id, JobPatch(status=values.status), tasks, user, db)


@app.delete("/api/jobs/{job_id}")
def dismiss(job_id: int, tasks: BackgroundTasks, user: Account, db: Database):
    return edit_job(job_id, JobPatch(status="Dismissed"), tasks, user, db)


@app.post("/api/sync", status_code=202)
def sync(
    tasks: BackgroundTasks,
    user: Account,
    db: Database,
    trigger: Literal["manual", "open"] = "manual",
):
    user = lock_account(db, user.id)
    if not user.onboarded:
        raise HTTPException(422, "Finish setting up your profile first.")
    run_id, created = enqueue(db, user, manual=trigger == "manual", trigger=trigger)
    db.commit()
    if created:
        tasks.add_task(run_task, run_id)
    return {"job_id": run_id}


@app.post("/api/agent-apply", status_code=202)
def start_agent(tasks: BackgroundTasks, user: Account, db: Database):
    from lib.agent import eligible_job_ids

    user = lock_account(db, user.id)
    try:
        job_ids = eligible_job_ids(db, user.id)
        count = len(job_ids)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    if not count:
        raise HTTPException(409, "No saved jobs are eligible for agent apply.")
    run_id, created = enqueue(db, user, "agent", job_ids=job_ids)
    if not created:
        raise HTTPException(409, "Agent apply already running.")
    db.commit()
    tasks.add_task(run_task, run_id)
    return {"run_id": run_id, "eligible_count": count}


@app.get("/api/resume/status/{run_id}")
@app.get("/api/agent-apply/status/{run_id}")
def run_status(run_id: str, user: Account, db: Database):
    run = db.scalar(select(SyncRun).filter_by(user_id=user.id, id=run_id))
    if not run:
        raise HTTPException(404, "Run not found.")
    return {
        "status": run.status,
        "message": run.message,
        "completed": run.completed,
        "total": run.total,
        **run.results,
    }
