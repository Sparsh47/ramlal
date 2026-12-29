"""Resolve listing identity without moving private matches between job IDs."""

import hashlib
import re
import unicodedata
from collections import defaultdict
from datetime import timedelta
from urllib.parse import unquote_plus, urlsplit

from sqlalchemy import bindparam, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from config.tinyfish_client import normalize_url
from lib.db import Base, utc_now
from lib.models import Listing, ListingAlias

_REPOST_INTERVAL = timedelta(days=7)
_TRACKING = {"gclid", "fbclid", "gh_src", "lever-source", "lever-origin"}


def _canonical(url):
    url = normalize_url(url)
    parts = urlsplit(url)
    # Ashby feeds and aggregators alternate between the job and application links.
    if parts.hostname == "jobs.ashbyhq.com" and re.fullmatch(
        r"/[\w.-]+/[\w-]+(?:/application)?/?", parts.path
    ):
        path = parts.path.rstrip("/").removesuffix("/application")
        return f"https://jobs.ashbyhq.com{path}"
    # Keep unknown query parameters and fragments. Many boards use them as IDs.
    params = []
    for item in parts.query.split("&"):
        name = unquote_plus(item.partition("=")[0]).casefold()
        if name not in _TRACKING and not name.startswith("utm_"):
            params.append(item)
    return parts._replace(netloc=parts.netloc.lower(), query="&".join(params)).geturl()


def _normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _fingerprint(job):
    body = _normalize(job.get("snippet"))
    # Short summaries and feed metadata (notably Simplify's category and
    # degree labels) cannot distinguish multiple requisitions at one company.
    if len(body) < 80 or body.startswith("category:") or len(set(body.split())) < 10:
        return None
    terms = [_normalize(job.get(key)) for key in ("company", "title", "location")]
    if not terms[0] or not terms[1]:
        return None
    identity = "\0".join([*terms, str(bool(job.get("remote"))), body])
    return hashlib.sha256(identity.encode()).hexdigest()


def backfill_aliases(conn):
    """V2 data keeps its original ID, public URL, discovery time and all user state."""
    table = Base.metadata.tables[Listing.__tablename__]
    aliases = []
    fingerprints = []
    for row in conn.execute(select(table).order_by(table.c.id)).mappings():
        url = _canonical(row["url"])
        if url:
            aliases.append(
                {
                    "url": url,
                    "job_id": row["id"],
                    "source": row["source"],
                    "posted_at": row["posted_at"],
                }
            )
        fingerprints.append({"pk": row["id"], "digest": _fingerprint(row)})
    if aliases:
        conn.execute(insert(ListingAlias).on_conflict_do_nothing(), aliases)
    if fingerprints:
        conn.execute(
            table.update()
            .where(table.c.id == bindparam("pk"))
            .values(fingerprint=bindparam("digest")),
            fingerprints,
        )


def _advanced(previous, posted):
    return bool(previous and posted and posted - previous >= _REPOST_INTERVAL)


def _same_opening(listing, job, aliases, batch_urls, now):
    """Do not collapse multiple openings from the same board based on boilerplate."""
    if listing.fingerprint != job["fingerprint"]:
        return False
    prior = [alias for alias in aliases if alias.source == job["source"]]
    if prior or listing.source == job["source"]:
        # A source may rotate a URL on a genuine relisting. Concurrent
        # requisitions or active URLs must remain independent.
        return (
            listing.last_seen_at <= now - _REPOST_INTERVAL
            and not any(alias.url in batch_urls for alias in prior)
            and _advanced(listing.posted_at, job.get("posted_at"))
        )
    host = urlsplit(job["url"]).hostname
    return all(urlsplit(alias.url).hostname != host for alias in aliases)


def merge_listings(db, jobs, *, historical=False):
    """Serialize short catalog writes only. Fetching happens outside this lock."""
    batch = {}
    for job in jobs:
        url = _canonical(job["url"])
        if url:
            batch[url] = {**job, "url": url, "fingerprint": _fingerprint(job)}
    if not batch:
        return

    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('ramlal:catalog-write'))"))
    fingerprints = {row["fingerprint"] for row in batch.values() if row["fingerprint"]}
    # Pre-existing Simplify rows may have been stored with the application suffix.
    lookup = set(batch)
    lookup.update(
        url + "/application"
        for url in batch
        if url.startswith("https://jobs.ashbyhq.com/")
    )
    aliases = select(ListingAlias.job_id).where(ListingAlias.url.in_(lookup))
    existing = db.scalars(
        select(Listing).where(
            or_(
                Listing.id.in_(aliases),
                Listing.url.in_(lookup),
                Listing.fingerprint.in_(fingerprints),
            )
        )
    ).all()
    by_id = {listing.id: listing for listing in existing}
    by_url = {_canonical(listing.url): listing for listing in existing}
    by_digest = defaultdict(list)
    for listing in existing:
        if listing.fingerprint:
            by_digest[listing.fingerprint].append(listing)
    by_listing = defaultdict(list)
    seen = {}
    for alias in db.scalars(
        select(ListingAlias).where(ListingAlias.job_id.in_(by_id.keys()))
    ):
        owner = by_id[alias.job_id]
        by_url[alias.url] = owner
        by_listing[owner].append(alias)
        seen[alias.url] = alias

    now = utc_now()
    additions = []
    for url, job in batch.items():
        listing = by_url.get(url)
        digest = job["fingerprint"]
        if not listing and digest:
            candidates = [
                item
                for item in by_digest[digest]
                if _same_opening(item, job, by_listing[item], batch, now)
            ]
            if len(candidates) == 1:
                listing = candidates[0]
        posted = job.get("posted_at")
        source = job["source"]
        if not listing:
            listing = Listing(
                **job, last_seen_at=job["date_found"] if historical else now, reposts=0
            )
            db.add(listing)
            if digest:
                by_digest[digest].append(listing)
        elif historical:
            # A stored snippet is not a new observation. Never refresh the age,
            # reactivate, or overwrite a richer direct posting with an archive.
            pass
        else:
            alias = seen.get(url)
            same_source = listing.source == source
            previous = alias.posted_at if alias else listing.posted_at
            repost = (
                same_source
                # Workday's rolling "30+ days" estimate advances every day.
                and source != "Workday"
                and _advanced(previous, posted)
                and _advanced(listing.posted_at, posted)
            )
            if repost:
                listing.reposts += 1
                listing.posted_at = posted
            if not listing.posted_at:
                listing.posted_at = posted
            # Keep the original direct link unless its source reposted or an
            # authorized application URL supersedes a third-party aggregator.
            same_url = _canonical(listing.url) == url
            employer_detail = listing.source in {
                "Simplify",
                "Simplify Internships",
                "LinkedIn posts",
                "X",
            } and source in {
                "Ashby",
                "Greenhouse",
                "Lever",
                "SmartRecruiters",
                "Workday",
                "GitLab",
            }
            primary = same_url and (
                same_source or listing.source == "Legacy" or employer_detail
            )
            # A search snippet may omit requirements present in the full job.
            shorter_summary = (
                same_source
                and source in {"LinkedIn", "Wellfound"}
                and len(job.get("snippet") or "") < len(listing.snippet or "")
            )
            if (
                (primary and not shorter_summary)
                or repost
                or (job.get("auto_apply_ready") and not listing.auto_apply_ready)
            ):
                for key in ("title", "company", "location", "salary", "snippet"):
                    if job.get(key):
                        setattr(listing, key, job[key])
                # A pre-migration URL may include tracker parameters. Another
                # older row can own the bare URL and have its own user history.
                if not same_url:
                    listing.url = url
                listing.source = source
                listing.remote = job.get("remote", False)
                listing.auto_apply_ready = job.get("auto_apply_ready", False)
                if digest and listing.fingerprint != digest:
                    listing.fingerprint = digest
                    by_digest[digest].append(listing)
            listing.active = True
            listing.last_seen_at = now

        if url not in seen:
            alias = ListingAlias(url=url, source=source, posted_at=posted)
            additions.append((alias, listing))
            by_listing[listing].append(alias)
        elif seen[url].source == source and posted:
            alias = seen[url]
            if alias.posted_at is None or alias.posted_at < posted:
                alias.posted_at = posted

    db.flush()
    for alias, listing in additions:
        alias.job_id = listing.id
        db.add(alias)
    db.flush()
