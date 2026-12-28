"""Keyless public feeds shared across workspaces. No candidate data leaves the DB."""

import html
import logging
import os
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import requests
from lxml import html as document
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from config.tinyfish_client import is_individual_listing, normalize_url
from lib.boards import Board, board_rows, configured_boards, fetch_rows
from lib.db import SessionLocal, utc_now
from lib.dedup import merge_listings
from lib.job_access import payment_flag, requires_payment
from lib.models import FeedState
from lib.wellfound import fetch_wellfound

log = logging.getLogger(__name__)

FEEDS: dict[str, str | Board] = {
    "Arbeitnow": "https://www.arbeitnow.com/api/job-board-api",
    "GitLab": Board(
        "Greenhouse",
        "GitLab",
        "gitlab",
        "https://boards-api.greenhouse.io/v1/boards/gitlab/jobs?content=true",
    ),
    "Simplify": (
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/"
        "dev/.github/scripts/listings.json"
    ),
    "Simplify Internships": (
        "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
        "dev/.github/scripts/listings.json"
    ),
    "Wellfound": os.getenv("RAMLAL_WELLFOUND_ROLE", "software-engineer").strip(),
    "Remotive": "https://remotive.com/api/remote-jobs?limit=100",
    "Jobicy": "https://jobicy.com/api/v2/remote-jobs?count=100",
    **configured_boards(),
}


# All callers share this bound. Timed-out workers can never write delayed results.
_WORKERS = ThreadPoolExecutor(max_workers=6, thread_name_prefix="feed")
_BATCH_SECONDS = 24
_COOLDOWN = timedelta(minutes=1)


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\0", "").encode("utf-8", "ignore").decode().strip()


def _description(value) -> str:
    body = html.unescape(_text(value))
    if not body:
        return ""
    root = document.fragment_fromstring(body, create_parent=True)
    for node in root.xpath(".//script|.//style"):
        node.drop_tree()
    for node in root.xpath(".//p|.//li|.//div|.//br|.//h2|.//h3"):
        node.tail = "\n" + (node.tail or "")
    lines = root.text_content().splitlines()
    return "\n".join(" ".join(line.split()) for line in lines if line.strip())


def _date(value) -> datetime | None:
    try:
        if isinstance(value, (int, float)) and value > 0:
            parsed = datetime.fromtimestamp(value, UTC)
        else:
            parsed = datetime.fromisoformat(_text(value))
        if parsed.tzinfo:
            return parsed.astimezone(UTC).replace(tzinfo=None)
        return parsed
    except (ValueError, OSError, OverflowError):
        return None


def _join(values) -> str:
    if not isinstance(values, list):
        return ""
    return ", ".join(filter(None, map(_text, values)))


def _listing(source: str, row: dict) -> dict | None:
    title = _text(row.get("title"))
    company = _text(row.get("company_name"))
    url = normalize_url(_text(row.get("url")))
    location = _text(row.get("location"))
    remote = row.get("remote") is True
    salary = _text(row.get("salary"))
    description = _description(row.get("description"))
    posted = row.get("created_at")

    if source == "Remotive":
        location = _text(row.get("candidate_required_location"))
        remote = True
        posted = row.get("publication_date")
        description = _text(row.get("job_type")).replace("_", "-") + "\n" + description
    elif source == "Jobicy":
        title = html.unescape(_text(row.get("jobTitle")))
        company = html.unescape(_text(row.get("companyName")))
        location = _text(row.get("jobGeo"))
        remote = True
        posted = row.get("pubDate")
        description = "\n".join(
            filter(
                None,
                [
                    _join(row.get("jobType")),
                    _text(row.get("jobLevel")),
                    _description(row.get("jobDescription") or row.get("jobExcerpt")),
                ],
            )
        )
        low, high = row.get("annualSalaryMin"), row.get("annualSalaryMax")
        currency = _text(row.get("salaryCurrency"))
        if low and high and currency:
            salary = f"{currency} {low} – {high} / year"
    elif source in {"Simplify", "Simplify Internships"}:
        location = _join(row.get("locations"))
        remote = bool(re.search(r"\bremote\b", location, re.IGNORECASE))
        posted = row.get("date_posted")
        details = [
            ("Job type", "Internship" if source == "Simplify Internships" else ""),
            ("Category", _text(row.get("category"))),
            ("Degrees", _join(row.get("degrees"))),
            ("Sponsorship", _text(row.get("sponsorship"))),
        ]
        description = "\n".join(
            f"{label}: {value}" for label, value in details if value
        )

    employment = _text(row.get("employment_type")).replace("_", "-")
    if employment:
        description = f"Job type: {employment}\n{description}"
    if not title or not company or not url or len(url.encode()) > 2000:
        return None
    return {
        "url": url,
        "title": title,
        "company": company,
        "location": location,
        "salary": salary,
        "remote": remote,
        "source": source,
        "posted_at": _date(posted),
        "snippet": description,
        "auto_apply_ready": source in {"GitLab", "Lever", "Greenhouse"}
        and is_individual_listing(url)
        and len(description) >= 300,
    }


def _original_rows(source: str, url: str) -> list:
    response = requests.get(
        url,
        headers={"User-Agent": "Ramlal/1.0 job catalog"},
        timeout=(2, 4),
    )
    response.raise_for_status()
    rows = response.json()
    if isinstance(rows, dict):
        rows = rows.get("jobs" if source in {"Remotive", "Jobicy"} else "data")
    if not isinstance(rows, list):
        raise TypeError("Unexpected job feed format")
    if source in {"Simplify", "Simplify Internships"}:
        # This public archive includes years of closed roles. Keep only recent openings.
        rows = sorted(
            (
                row
                for row in rows
                if isinstance(row, dict)
                and row.get("active") is True
                and row.get("is_visible") is True
            ),
            key=lambda row: _date(row.get("date_posted")) or datetime.min,
            reverse=True,
        )
        # Reuse the archive response to cover more employers when direct boards
        # are offline. Keep attribution so direct jobs can enrich the same URL.
        ashby = [
            row
            for row in rows[500:]
            if _text(row.get("url")).startswith("https://jobs.ashbyhq.com/")
        ]
        rows = rows[:500] + ashby[:40]
    return rows


def _fetch(source: str, feed: str | Board) -> list[dict]:
    if isinstance(feed, Board):
        raw = fetch_rows(feed)
        if not raw:
            return []
        rows = list(board_rows(feed, raw, utc_now()))
        if not rows and not feed.company:
            # Indexed results may have no qualifying direct job links.
            return []
        if source != "GitLab":
            source = feed.provider
            # Some boards return their entire history in arbitrary order.
            rows.sort(
                key=lambda r: _date(r.get("created_at")) or datetime.min, reverse=True
            )
    elif source == "Wellfound":
        rows = fetch_wellfound(feed)
        if not rows:
            return []
    else:
        rows = _original_rows(source, feed)
    jobs = []
    excluded = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            job = _listing(source, row)
        except (ValueError, TypeError, OverflowError, document.etree.LxmlError):
            continue
        if job:
            if payment_flag(row) or requires_payment(
                source, job["url"], job["snippet"]
            ):
                excluded = True
                continue
            jobs.append(job)
            if isinstance(feed, Board) and source != "GitLab" and len(jobs) >= 120:
                break
    if not jobs and not excluded:
        raise ValueError("No valid job listings")
    return jobs


def _store(db, jobs: list[dict]) -> None:
    merge_listings(db, jobs)


def _retry_time(header: str | None) -> datetime | None:
    if not header:
        return None
    try:
        if header.strip().isdigit():
            return utc_now() + timedelta(seconds=int(header))
        return parsedate_to_datetime(header).astimezone(UTC).replace(tzinfo=None)
    except (ValueError, TypeError, OverflowError):
        return None


def _fetch_with_retries(
    source: str, deadline: float
) -> tuple[list[dict], datetime | None]:
    # Reserve time for subsequent boards when one service repeatedly times out.
    retry_deadline = min(deadline, time.monotonic() + 8)
    for attempt in range(3):
        if time.monotonic() >= deadline:
            break
        try:
            return _fetch(source, FEEDS[source]), None
        except requests.HTTPError as error:
            response = error.response
            if response is None or response.status_code not in (
                408,
                429,
                500,
                502,
                503,
                504,
            ):
                raise
            retry_at = _retry_time(response.headers.get("Retry-After"))
            if retry_at and retry_at > utc_now():
                # Save the provider's cooldown across workers instead of sleeping on it.
                return [], retry_at
        except (requests.exceptions.ProxyError, requests.exceptions.SSLError):
            raise
        except (requests.ConnectionError, requests.Timeout):
            pass
        pause = 0.3 * (2**attempt)
        # A request can use up to two seconds to connect and four to read.
        if (
            source == "Remotive"
            or attempt == 2
            or time.monotonic() + pause + 6 > retry_deadline
        ):
            break
        time.sleep(pause)
    return [], utc_now() + _COOLDOWN


def _claim_feeds(started: datetime, lease_until: datetime, force: bool):
    """Claim each due source once, without holding a connection during I/O."""
    owned, waiting, cached = [], set(), {}
    cutoff = started if force else started - timedelta(hours=1)
    last_success = {}
    with SessionLocal.begin() as db:
        db.execute(
            insert(FeedState).on_conflict_do_nothing(),
            [{"source": source} for source in sorted(FEEDS)],
        )
        states = db.scalars(
            select(FeedState)
            .where(FeedState.source.in_(FEEDS))
            .order_by(FeedState.source)
            .with_for_update()
        )
        for state in states:
            if state.lease_until and state.lease_until > started:
                waiting.add(state.source)
            elif state.refreshed_at and (
                state.refreshed_at >= cutoff
                or (
                    state.source == "Remotive"
                    and state.refreshed_at >= started - timedelta(hours=6)
                )
            ):
                cached[state.source] = True
            elif state.retry_after and state.retry_after > started:
                cached[state.source] = False
            else:
                state.lease_until = lease_until
                owned.append(state.source)
                last_success[state.source] = state.refreshed_at or datetime.min
    # Give missed boards priority on the next run, even on repeated forced syncs.
    order = {name: i for i, name in enumerate(FEEDS)}
    owned.sort(key=lambda name: (last_success[name], order[name]))
    return owned, waiting, cached


def _publish(
    source: str, lease_until: datetime, jobs: list[dict], retry_at: datetime | None
):
    """Commit one source atomically. An expired worker cannot overwrite a newer refresh."""
    with SessionLocal.begin() as db:
        return publish_feed(db, source, lease_until, jobs, retry_at)


def publish_feed(db, source, lease_until, jobs, retry_at):
    state = db.get(FeedState, source, with_for_update=True)
    if state is None or state.lease_until != lease_until:
        return False
    if jobs:
        unique = {job["url"]: job for job in jobs}
        _store(db, [unique[url] for url in sorted(unique)])
    if retry_at is None:
        # A valid empty board should not be fetched again for every account.
        state.refreshed_at = utc_now()
    if source == "Remotive" and retry_at is not None:
        retry_at = max(retry_at, utc_now() + timedelta(hours=6))
    state.retry_after = retry_at
    state.lease_until = None
    return retry_at is None


def refresh_catalog(
    progress, force: bool = False, *, publish=_publish, stats=None
) -> int:
    """Report on the caller thread. Every source can fail independently."""
    started = utc_now()
    deadline = time.monotonic() + _BATCH_SECONDS
    lease_until = started + timedelta(seconds=_BATCH_SECONDS + 10)
    owned, waiting, cached = _claim_feeds(started, lease_until, force)
    pending = {
        _WORKERS.submit(_fetch_with_retries, source, deadline): source
        for source in owned
    }
    completed = successful = 0
    if stats is not None:
        stats.update(
            total=len(FEEDS), refreshed=0, cached=sum(cached.values()), returned=0
        )

    def report(source, ok, detail):
        nonlocal completed, successful
        completed += 1
        successful += int(ok)
        if stats is not None and ok and source not in cached:
            stats["refreshed"] += 1
        feed = FEEDS[source]
        label = (
            feed.provider if isinstance(feed, Board) and not feed.company else source
        )
        progress(completed, len(FEEDS), f"{label} · {detail}")

    for source, ok in cached.items():
        report(source, ok, "recent listings" if ok else "on cooldown")

    while pending or waiting:
        remaining = deadline - time.monotonic()
        # Database writes for a large feed can span the deadline. Drain
        # responses already in hand before marking outstanding requests late.
        if remaining <= 0 and not any(f.done() for f in pending):
            break
        if pending:
            done, _ = wait(
                pending,
                timeout=min(remaining, 0.3) if waiting else remaining,
                return_when=FIRST_COMPLETED,
            )
            for future in done:
                source = pending.pop(future)
                try:
                    jobs, retry_at = future.result()
                except Exception as exc:
                    log.warning("%s feed unavailable (%s)", source, type(exc).__name__)
                    log.debug("Job feed failed", exc_info=True)
                    jobs, retry_at = [], utc_now() + _COOLDOWN
                ok = publish(source, lease_until, jobs, retry_at)
                if stats is not None and ok:
                    stats["returned"] += len(jobs)
                report(source, ok, f"{len(jobs)} jobs" if ok else "unavailable")
        else:
            time.sleep(min(remaining, 0.3))
        if waiting:
            # Another worker owns these feeds. Read only committed updates.
            with SessionLocal() as db:
                finished = db.execute(
                    select(FeedState.source, FeedState.refreshed_at).where(
                        FeedState.source.in_(waiting), FeedState.lease_until.is_(None)
                    )
                ).all()
            for source, refreshed in finished:
                waiting.remove(source)
                ok = refreshed is not None and refreshed >= started
                report(source, ok, "shared refresh" if ok else "unavailable")

    for future, source in pending.items():
        future.cancel()
        publish(source, lease_until, [], utc_now() + _COOLDOWN)
        report(source, False, "timed out")
    for source in waiting:
        report(source, False, "still refreshing")
    if stats is not None:
        stats["unavailable"] = len(FEEDS) - successful
    return successful
