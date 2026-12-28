"""PostgreSQL catalog, accounts and private workspace records."""

from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base, utc_now
from lib.job_access import requires_payment


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    name: Mapped[str] = mapped_column(default="")
    preferences: Mapped[dict] = mapped_column(JSONB, default=dict)
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    onboarded: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    revision: Mapped[int] = mapped_column(default=0)


class Login(Base):
    __tablename__ = "logins"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(index=True)


class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (UniqueConstraint("user_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(default="")
    filename: Mapped[str] = mapped_column(default="")
    content_type: Mapped[str] = mapped_column(default="")
    data: Mapped[bytes] = mapped_column(default=b"", deferred=True)
    text: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class Listing(Base):
    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(unique=True)
    title: Mapped[str] = mapped_column(default="")
    company: Mapped[str] = mapped_column(default="")
    snippet: Mapped[str] = mapped_column(default="")
    location: Mapped[str] = mapped_column(default="")
    salary: Mapped[str] = mapped_column(default="")
    remote: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(default="")
    posted_at: Mapped[datetime | None]
    date_found: Mapped[datetime] = mapped_column(default=utc_now)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    last_seen_at: Mapped[datetime] = mapped_column(default=utc_now)
    auto_apply_ready: Mapped[bool] = mapped_column(default=False)
    reposts: Mapped[int] = mapped_column(default=0)
    fingerprint: Mapped[str | None] = mapped_column(index=True)

    @property
    def fee_gated(self) -> bool:
        return requires_payment(self.source, self.url, self.snippet)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        # A private résumé can only be attached to its owner's score.
        ForeignKeyConstraint(
            ["user_id", "resume_id"],
            ["resumes.user_id", "resumes.id"],
            ondelete="SET NULL (resume_id)",
        ),
        CheckConstraint("score BETWEEN 0 AND 10", name="match_score_range"),
        Index("ix_matches_user_score", "user_id", "score"),
        Index("ix_matches_user_status", "user_id", "status"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    resume_id: Mapped[int | None]
    score: Mapped[float] = mapped_column(default=0.0)
    reasons: Mapped[str] = mapped_column(default="")
    analysis: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(default="New")
    applied_at: Mapped[datetime | None]
    notes: Mapped[str] = mapped_column(default="")
    follow_up: Mapped[date | None]
    feedback: Mapped[str] = mapped_column(default="")
    retry_count: Mapped[int] = mapped_column(default=0)
    agent_failure_reason: Mapped[str] = mapped_column(default="")
    last_attempted_at: Mapped[datetime | None]


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __table_args__ = (Index("ix_sync_runs_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uuid4().hex)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="queued")
    message: Mapped[str] = mapped_column(default="")
    total: Mapped[int] = mapped_column(default=0)
    completed: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    results: Mapped[dict] = mapped_column(JSONB, default=dict)


class FeedState(Base):
    """One short-lived ingestion lease and cooldown per public feed."""

    __tablename__ = "feed_state"

    source: Mapped[str] = mapped_column(primary_key=True)
    lease_until: Mapped[datetime | None]
    refreshed_at: Mapped[datetime | None]
    retry_after: Mapped[datetime | None]


class ListingAlias(Base):
    """An observed board URL and its latest source-specific publication date."""

    __tablename__ = "listing_aliases"

    url: Mapped[str] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str]
    posted_at: Mapped[datetime | None]


class Delivery(Base):
    """First recommendation, independent of rescreening and catalog rebuilds."""

    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_deliveries_user_first", "user_id", "first_at"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str] = mapped_column(primary_key=True)
    # An ordinary rescan can rotate links. A rebuild can replace listing IDs.
    # Keep both identifiers even if the original listing is removed.
    job_id: Mapped[int]
    first_at: Mapped[datetime | None]
