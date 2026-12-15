from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from api.auth import Database, current_user
from lib.models import Listing, Match, Resume, User
from lib.tailoring import tailor

router = APIRouter(prefix="/api")


@router.post("/jobs/{job_id}/tailor")
def tailor_job(
    job_id: int,
    response: Response,
    user: Annotated[User, Depends(current_user)],
    db: Database,
):
    row = db.execute(
        select(Listing, Resume)
        .select_from(Match)
        .join(Listing, Match.job_id == Listing.id)
        .outerjoin(Resume, (Resume.id == Match.resume_id) & (Resume.user_id == user.id))
        .where(Match.user_id == user.id, Match.job_id == job_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Job not found.")
    listing, resume = row
    if not resume or not resume.text.strip():
        raise HTTPException(409, "Add a résumé and refresh your matches first.")
    response.headers["Cache-Control"] = "private, no-store"
    return tailor(listing, resume)
