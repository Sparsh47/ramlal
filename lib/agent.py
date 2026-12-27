"""Explicitly requested submissions for a trusted account using a fresh browser."""

import os
import subprocess
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import undefer

from apply import (
    HERMES_MODEL,
    fill_and_submit,
    get_apply_url,
    inspect_fields,
    is_supported,
)
from lib.cover_letter import generate_cover_letter
from lib.db import SessionLocal, utc_now
from lib.matching import SCORE_CUTOFF
from lib.models import Listing, Match, Resume, User


def _image(user_id: int) -> str:
    if not user_id or os.getenv("RAMLAL_AGENT_USER_ID") != str(user_id):
        raise RuntimeError("Automated submission is disabled for this account.")
    image = os.getenv("RAMLAL_HERMES_IMAGE", "").strip()
    if not image or image.startswith("-") or not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("Automated submission requires RAMLAL_HERMES_IMAGE and GROQ_API_KEY.")
    return image


def _eligible(user_id: int):
    return (
        select(Match, Listing, Resume, User.name, User.email)
        .select_from(Match)
        .join(Listing, Match.job_id == Listing.id)
        .join(User, Match.user_id == User.id)
        .join(Resume, (Match.resume_id == Resume.id) & (Match.user_id == Resume.user_id))
        .where(
            Match.user_id == user_id,
            Match.status == "Saved",
            Match.score > SCORE_CUTOFF,
            Match.analysis["screened_revision"].as_integer() == User.revision,
            Match.applied_at.is_(None),
            Match.retry_count < 3,
            Match.agent_failure_reason == "",
            Listing.active,
            Listing.auto_apply_ready.is_(True),
            Resume.content_type == "application/pdf",
        )
        .order_by(Match.score.desc(), Match.job_id)
    )


def eligible_job_ids(db, user_id: int) -> list[int]:
    """Capture only the supported, reviewed jobs present at confirmation."""
    _image(user_id)
    query = _eligible(user_id).with_only_columns(Match.job_id, Listing)
    return [
        job_id for job_id, listing in db.execute(query)
        if is_supported(listing.url) and not listing.fee_gated
    ]


def eligible_count(db, user_id: int) -> int:
    return len(eligible_job_ids(db, user_id))


def _hermes(prompt: str, *, timeout: int, image: str, pdf: Path | None = None) -> str:
    # No host home, cookie jar or Docker socket is shared with the browser.
    name = "ramlal-" + uuid4().hex
    command = [
        "docker", "run", "--rm", "--init", "--pull=never", "--name", name,
        "--env", "GROQ_API_KEY", "--entrypoint", "hermes",
    ]
    if pdf:
        command.extend(["--mount", f"type=bind,src={pdf},dst=/resume.pdf,readonly"])
    command.extend([image, "-z", prompt, "-m", HERMES_MODEL])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True)
    except subprocess.TimeoutExpired:
        # Killing docker's client alone can leave a browser submitting in the background.
        subprocess.run(["docker", "kill", name], check=False, timeout=15, capture_output=True)
        raise
    return result.stdout.strip()


def _submit(job: dict, candidate: dict, pdf: bytes, image: str, still_saved) -> str:
    url = get_apply_url(job["url"])
    fields = inspect_fields(url, runner=partial(_hermes, image=image))
    letter = generate_cover_letter(job, candidate)
    # The applicant may have moved the job or changed resumes during inspection.
    if not still_saved():
        return "SKIPPED"
    with TemporaryDirectory(prefix="ramlal-apply-") as directory:
        path = Path(directory, "resume.pdf")
        path.write_bytes(pdf)
        return fill_and_submit(
            url, fields, letter, candidate=candidate, resume_path="/resume.pdf",
            runner=partial(_hermes, image=image, pdf=path),
        )


def _attempt(user_id: int, job_id: int, image: str) -> str:
    # Claim before external I/O. A crash after submission must require manual
    # review, never a blind retry. Avoid holding a DB connection in the browser.
    with SessionLocal.begin() as db:
        query = _eligible(user_id).options(undefer(Resume.data)).where(Match.job_id == job_id).with_for_update(
            of=Match, skip_locked=True
        )
        row = db.execute(query).one_or_none()
        if not row or not is_supported(row.Listing.url) or row.Listing.fee_gated:
            return "skipped"
        match, listing, resume, name, email = row
        candidate = {"name": name, "email": email, "resume_text": resume.text}
        pdf = resume.data
        resume_id = resume.id
        job = {"url": listing.url, "title": listing.title, "company": listing.company, "snippet": listing.snippet}
        attempted = utc_now()
        match.last_attempted_at = attempted
        match.retry_count += 1
        match.agent_failure_reason = "Submission unconfirmed. Check the employer site before retrying."

    def still_saved():
        with SessionLocal() as db:
            current = db.get(Match, (user_id, job_id))
            return (
                current is not None
                and current.status == "Saved"
                and current.applied_at is None
                and current.resume_id == resume_id
                and current.last_attempted_at == attempted
                and bool(current.agent_failure_reason)
            )

    try:
        result = _submit(job, candidate, pdf, image, still_saved)
    except Exception:  # noqa: BLE001 - isolate each external submission and redact exception details.
        # Process errors can include arguments containing the applicant's data.
        result = "FAILED"

    with SessionLocal.begin() as db:
        match = db.get(Match, (user_id, job_id), with_for_update=True)
        if match and match.last_attempted_at == attempted:
            if result == "SUCCESS":
                match.applied_at = match.applied_at or utc_now()
                if match.status == "Saved":
                    match.status = "Applied"
                match.agent_failure_reason = ""
            elif result == "CAPTCHA_BLOCKED":
                match.agent_failure_reason = "Complete the CAPTCHA on the employer site."
            elif result == "SKIPPED":
                match.agent_failure_reason = ""
                match.retry_count -= 1
                return "skipped"
    return "applied" if result == "SUCCESS" else "failed"


def run_agent(user_id: int, progress, job_ids: list[int] | None) -> dict:
    image = _image(user_id)
    # A queued run without a snapshot predates this contract. Never expand it
    # to jobs the user saved later. _attempt rechecks each original ID.
    if not job_ids:
        raise RuntimeError("No confirmed applications. Review saved jobs and try again.")
    total = len(job_ids)
    counts = {"applied": 0, "failed": 0, "skipped": 0, "total": total}
    try:
        subprocess.run(
            ["docker", "image", "inspect", image],
            timeout=15, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Start Docker and install the configured Hermes image.") from exc
    progress(0, total, f"Preparing {total} saved applications")
    for index, job_id in enumerate(job_ids, 1):
        counts[_attempt(user_id, job_id, image)] += 1
        progress(index, total, f"Processed {index} of {total} saved applications")
    return counts
