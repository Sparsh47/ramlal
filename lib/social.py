"""Reuse public LinkedIn and Wellfound results without issuing any searches."""

import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from lxml import etree
from sqlalchemy import select

from config.tinyfish_client import normalize_url
from lib.boards import search_result
from lib.catalog import _listing
from lib.db import Job, utc_now
from lib.dedup import merge_listings
from lib.job_access import payment_flag, requires_payment
from lib.models import Listing, ListingAlias

_SITES = {"www.linkedin.com": "LinkedIn", "wellfound.com": "Wellfound"}
_CLOSED = re.compile(
    r"\b(?:no longer accepting applications|this (?:job|position) (?:has (?:expired|been filled)|is closed)|applications (?:are )?closed)\b",
    re.IGNORECASE,
)


def public_listings(results):
    """Allow only listing fields. Never import a legacy score, résumé or user state."""
    jobs = {}
    for hit in results:
        try:
            url = normalize_url(hit.get("url"))
            source = _SITES.get(urlsplit(url).hostname)
            if not source or payment_flag(hit):
                continue
            row = search_result(
                source,
                {
                    "url": url,
                    "title": hit.get("title"),
                    "company": hit.get("company"),
                    "content": hit.get("snippet"),
                },
            )
            job = _listing(source, row) if row else None
        except (TypeError, ValueError, etree.LxmlError):
            continue
        if not job:
            continue
        body = job["title"] + "\n" + job["snippet"]
        if requires_payment(source, url, body) or _CLOSED.search(body):
            continue
        if isinstance(hit.get("date_found"), datetime):
            job["date_found"] = hit["date_found"]
        jobs.setdefault(url, job)
    return list(jobs.values())


def backfill_social(db):
    """Pick up recent public links saved before the bridge was installed."""
    query = (
        select(Job.url, Job.title, Job.company, Job.snippet, Job.date_found)
        .where(
            Job.date_found >= utc_now() - timedelta(days=30),
            Job.url.op("~*")(
                r"^https?://([a-z]+\.)?(linkedin\.com/jobs/view/|wellfound\.com/jobs/)"
            ),
            ~select(Listing.id).where(Listing.url == Job.url).exists(),
            ~select(ListingAlias.job_id).where(ListingAlias.url == Job.url).exists(),
        )
        .order_by(Job.date_found.desc(), Job.id.desc())
        .limit(1000)
    )
    jobs = public_listings(db.execute(query).mappings())
    if jobs:
        merge_listings(db, jobs, historical=True)
