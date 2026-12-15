"""Authenticated progress snapshots for sync and application runs."""

import asyncio
import json
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from api.auth import COOKIE_NAME, token_hash
from lib.db import SessionLocal, utc_now
from lib.models import Login, SyncRun

router = APIRouter(prefix="/api")


def _snapshot(digest: str, account: int | None) -> list[dict] | None:
    # Revalidate on every poll in the same query as the scoped run lookup.
    # The outer join distinguishes an idle account from a revoked session.
    query = (
        select(Login.user_id, SyncRun)
        .outerjoin(SyncRun, Login.user_id == SyncRun.user_id)
        .where(Login.token_hash == digest, Login.expires_at > utc_now())
        .distinct(SyncRun.kind)
        .order_by(SyncRun.kind, SyncRun.created_at.desc(), SyncRun.id.desc())
    )
    if account is not None:
        query = query.where(Login.user_id == account)
    with SessionLocal() as db:
        rows = db.execute(query).all()
        if not rows:
            return None
        updates = [
            {
                "id": run.id,
                "kind": run.kind,
                "status": run.status,
                "message": run.message,
                "completed": run.completed,
                "total": run.total,
                "updated_at": run.updated_at.isoformat(timespec="microseconds") + "Z",
                "results": run.results,
            }
            for _, run in rows
            if run is not None
        ]
    return sorted(updates, key=lambda item: item["updated_at"])


async def _stream(
    request: Request, digest: str, account: int | None, updates: list[dict]
) -> AsyncIterator[str]:
    # Resend the latest snapshot after a disconnect, even if a run finished
    # while the browser was offline.
    yield "retry: 2500\n\n"
    previous: dict[str, dict] = {}
    last_sent = time.monotonic()
    while not await request.is_disconnected():
        for update in updates:
            if update != previous.get(update["kind"]):
                previous[update["kind"]] = update
                yield f"id: {update['id']}:{update['updated_at']}\ndata: {json.dumps(update)}\n\n"
                last_sent = time.monotonic()
        if time.monotonic() - last_sent >= 15:
            yield ": keepalive\n\n"
            last_sent = time.monotonic()

        await asyncio.sleep(1)
        try:
            snapshot = await run_in_threadpool(_snapshot, digest, account)
        except SQLAlchemyError:
            # A clean stream end triggers the browser's EventSource retry.
            return
        if snapshot is None:
            yield "event: session-ended\ndata: {}\n\n"
            return
        updates = snapshot


@router.get("/events")
async def events(request: Request, account: int | None = None):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, "Please sign in")
    digest = token_hash(token)
    initial = await run_in_threadpool(_snapshot, digest, account)
    if initial is None:
        raise HTTPException(401, "Please sign in")
    return StreamingResponse(
        _stream(request, digest, account, initial),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "private, no-store, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/events/latest")
def latest(request: Request, account: int):
    """Snapshot fallback when a reverse proxy does not support streaming."""
    updates = _snapshot(token_hash(request.cookies.get(COOKIE_NAME, "")), account)
    if updates is None:
        raise HTTPException(401, "Please sign in")
    return updates
