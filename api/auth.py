"""Password accounts and revocable, opaque browser sessions."""

import hashlib
import os
import re
import secrets
import time
from collections import deque
from datetime import timedelta
from threading import BoundedSemaphore, Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr, field_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lib.db import SessionLocal, utc_now
from lib.experience import resume_months
from lib.models import Login, Resume, User

router = APIRouter(prefix="/api")
allowed_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "FRONTEND_URLS",
        "https://ramlal-blush.vercel.app,http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
COOKIE_NAME = "ramlal_session"
SESSION_LIFETIME = timedelta(days=30)


def get_db():
    with SessionLocal() as db:
        yield db


Database = Annotated[Session, Depends(get_db)]


def _check_origin(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin:
        if origin == str(request.base_url).rstrip("/") or origin in allowed_origins:
            return
    elif request.headers.get("sec-fetch-site") in {None, "same-origin"}:
        # Programmatic clients can omit Origin. Browsers send it on writes.
        return
    raise HTTPException(403, "Untrusted request origin")


class Credentials(BaseModel):
    email: str
    password: SecretStr

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        email = value.strip().lower()
        if len(email) > 254 or not re.fullmatch(
            r"[^@\s\x00]+@[^@\s\x00.]+(?:\.[^@\s\x00.]+)+", email
        ):
            raise ValueError("Enter a valid email address")
        return email


class Registration(Credentials):
    name: str = ""


# Bound memory consumed by simultaneous password hashes, including failed logins.
_hash_slots = BoundedSemaphore(4)


def _password_hash(password: SecretStr, salt: str) -> str:
    with _hash_slots:
        digest = hashlib.scrypt(
            password.get_secret_value().encode(),
            salt=bytes.fromhex(salt),
            n=2**15,
            r=8,
            p=3,
            maxmem=64 * 1024**2,
            dklen=32,
        )
    return f"scrypt-v1${salt}${digest.hex()}"


_attempts: dict[str, deque[float]] = {}
_attempt_lock = Lock()


def _check_attempt(request: Request, credentials: Credentials) -> None:
    _check_origin(request)
    if not 8 <= len(credentials.password.get_secret_value()) <= 256:
        raise HTTPException(422, "Use a password of 8 to 256 characters")
    peer = request.client.host if request.client else "unknown"
    with _attempt_lock:
        now = time.monotonic()
        # Single-worker sliding window. Discard idle addresses and accounts.
        for key in list(_attempts):
            if _attempts[key][-1] <= now - 60:
                del _attempts[key]
        for key, limit in [(peer, 60), (f"{peer}:{credentials.email}", 10)]:
            history = _attempts.setdefault(key, deque())
            while history and history[0] <= now - 60:
                history.popleft()
            if len(history) >= limit:
                raise HTTPException(
                    429, "Try again in a minute", headers={"Retry-After": "60"}
                )
            history.append(now)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request, response: Response, db: Database) -> User:
    _check_origin(request)
    token = request.cookies.get(COOKIE_NAME)
    if token:
        user = db.scalar(
            select(User)
            .join(Login)
            .where(Login.token_hash == token_hash(token), Login.expires_at > utc_now())
        )
        if user is not None:
            expected = request.headers.get("x-workspace-id")
            if expected and expected != str(user.id):
                raise HTTPException(401, "The signed-in account changed.")
            response.headers["Cache-Control"] = "private, no-store"
            return user
    raise HTTPException(401, "Please sign in")


def user_data(user: User, db: Session) -> dict:
    resumes = db.execute(
        select(Resume.id, Resume.label, Resume.filename, Resume.created_at, Resume.text)
        .where(Resume.user_id == user.id)
        .order_by(Resume.id)
    ).mappings()
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "onboarded": user.onboarded,
        "agent_enabled": (
            os.getenv("RAMLAL_AGENT_USER_ID") == str(user.id)
            and bool(os.getenv("RAMLAL_HERMES_IMAGE") and os.getenv("GROQ_API_KEY"))
        ),
        "settings": user.settings,
        "preferences": user.preferences,
        "resumes": [
            {
                "id": row["id"],
                "label": row["label"],
                "filename": row["filename"],
                "created_at": row["created_at"],
                "experience_months": resume_months(row["text"]),
            }
            for row in resumes
        ],
    }


def _issue_session(
    user: User, request: Request, response: Response, db: Session
) -> dict:
    now = utc_now()
    token = secrets.token_urlsafe(32)
    old_token = request.cookies.get(COOKIE_NAME, "")
    db.execute(
        delete(Login).where(
            (Login.expires_at <= now) | (Login.token_hash == token_hash(old_token))
        )
    )
    db.add(
        Login(
            token_hash=token_hash(token),
            user_id=user.id,
            expires_at=now + SESSION_LIFETIME,
        )
    )
    result = user_data(user, db)
    db.commit()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        path="/api",
        secure=request.url.scheme == "https" or os.getenv("COOKIE_SECURE") == "1",
    )
    return result


@router.post("/auth/register", status_code=201)
def register(data: Registration, request: Request, response: Response, db: Database):
    _check_attempt(request, data)
    name = data.name.strip() or data.email.split("@")[0]
    if len(name) > 100 or "\x00" in name:
        raise HTTPException(422, "Enter a name up to 100 characters")
    password_hash = _password_hash(data.password, secrets.token_hex(16))
    user = db.scalar(
        insert(User)
        .values(email=data.email, name=name, password_hash=password_hash)
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )
    if user is None:
        raise HTTPException(409, "This email is already registered")
    return _issue_session(user, request, response, db)


@router.post("/auth/login")
def login(data: Credentials, request: Request, response: Response, db: Database):
    _check_attempt(request, data)
    user = db.scalar(select(User).where(User.email == data.email))
    # Perform the same memory-hard operation even for an unknown account.
    stored = user.password_hash if user else ""
    salt = stored.split("$")[1] if stored else secrets.token_hex(16)
    if (
        not secrets.compare_digest(_password_hash(data.password, salt), stored)
        or user is None
    ):
        raise HTTPException(401, "Incorrect email or password")
    return _issue_session(user, request, response, db)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Database):
    _check_origin(request)
    token = request.cookies.get(COOKIE_NAME, "")
    expected = request.headers.get("x-workspace-id")
    if expected and expected != str(
        db.scalar(select(Login.user_id).filter_by(token_hash=token_hash(token)))
    ):
        raise HTTPException(401, "The signed-in account changed.")
    db.execute(delete(Login).where(Login.token_hash == token_hash(token)))
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/api")


@router.get("/me")
def me(user: Annotated[User, Depends(current_user)], db: Database):
    return user_data(user, db)
