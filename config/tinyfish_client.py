import html
import os
import re
import time
from functools import lru_cache
from urllib.parse import urlsplit

import html2text
import requests
import trafilatura
from dotenv import load_dotenv

from lib.job_access import payment_flag

load_dotenv()

TINYFISH_API_KEY = os.getenv("TINYFISH_API_KEY")
JOB_SITES = [
    "site:linkedin.com/jobs/view",
    "site:jobs.lever.co",
    "site:boards.greenhouse.io",
    "site:wellfound.com/jobs",
]

_LISTING_PATHS = {
    "www.linkedin.com": r"/jobs/view/(?:[^/]+-)?(\d+)",
    "wellfound.com": r"/jobs/\d+(?:-[^/]+)?",
    "boards.greenhouse.io": r"/[\w.-]+/jobs/\d+",
    "jobs.lever.co": r"/[\w.-]+/[0-9a-fA-F-]{36}",
}


def normalize_url(url: str) -> str:
    """Canonical listing key across tracking URLs, board aliases and apply links."""
    if not isinstance(url, str):
        return ""
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
        return ""
    if host == "linkedin.com" or re.fullmatch(r"[a-z]{2}\.linkedin\.com", host):
        host = "www.linkedin.com"
    if host == "www.wellfound.com":
        host = "wellfound.com"
    if host == "job-boards.greenhouse.io":
        host = "boards.greenhouse.io"
    if host not in _LISTING_PATHS:
        return url.strip()
    path = re.sub(r"/(?:application|apply|referral|share)$", "", parts.path.rstrip("/"))
    if host == "www.linkedin.com":
        listing = re.fullmatch(_LISTING_PATHS[host], path)
        if listing:
            path = f"/jobs/view/{listing[1]}"
    return f"https://{host}{path}"


def is_individual_listing(url: str) -> bool:
    parts = urlsplit(normalize_url(url))
    path_pattern = _LISTING_PATHS.get(parts.hostname or "")
    return bool(path_pattern and re.fullmatch(path_pattern, parts.path))


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def search_jobs(query: str, num_results: int = 5) -> list[dict]:
    if not TINYFISH_API_KEY:
        raise RuntimeError("Set TINYFISH_API_KEY to use TinyFish search")
    results = {}
    completed = 0
    error = "No search sources"
    for site in JOB_SITES:
        try:
            response = requests.get(
                "https://api.search.tinyfish.ai",
                headers={"X-API-Key": TINYFISH_API_KEY},
                params={"query": f"{query} {site}", "num_results": num_results},
                timeout=15,
                allow_redirects=False,
            )
            if response.status_code in {401, 403, 429}:
                error = f"TinyFish returned HTTP {response.status_code}"
                break
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise TypeError("Malformed TinyFish response")
            completed += 1
        except (requests.RequestException, TypeError, ValueError) as exc:
            error = f"TinyFish search failed ({type(exc).__name__})"
            continue
        for item in data["results"]:
            if not isinstance(item, dict) or payment_flag(item):
                continue
            url = normalize_url(item.get("url") or "")
            if url in results or not is_individual_listing(url):
                continue
            results[url] = {
                "title": _text(item.get("title")),
                "url": url,
                "snippet": _text(item.get("snippet")),
            }
    if not completed:
        raise RuntimeError(error)
    return list(results.values())


@lru_cache(maxsize=64)
def _lever_postings(company: str, cache_window: int) -> dict:
    """Reuse board results within a 15-minute window, bounded across daily runs."""
    response = requests.get(
        f"https://api.lever.co/v0/postings/{company}",
        params={"mode": "json"},
        timeout=12,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list):
        raise TypeError("Malformed Lever postings")
    return {
        job["id"]: job for job in data if isinstance(job, dict) and _text(job.get("id"))
    }


def _fetch_lever(url: str) -> str:
    _, company, job_id = urlsplit(url).path.split("/")
    job = _lever_postings(company, int(time.monotonic() // 900)).get(job_id)
    if not job:
        return ""
    parts = [
        _text(job.get("text")),
        _text(job.get("descriptionPlain"))
        or html2text.html2text(_text(job.get("description"))),
    ]
    if isinstance(job.get("lists"), list):
        for section in job["lists"]:
            if isinstance(section, dict):
                parts.append(_text(section.get("text")))
                parts.append(html2text.html2text(_text(section.get("content"))))
    parts.append(
        _text(job.get("additionalPlain"))
        or html2text.html2text(_text(job.get("additional")))
    )
    return "\n\n".join(part for part in parts if part.strip())


def _fetch_greenhouse(url: str) -> str:
    _, company, _, job_id = urlsplit(url).path.split("/")
    response = requests.get(
        f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs/{job_id}",
        timeout=12,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        return ""
    location = data.get("location")
    parts = [
        _text(data.get("title")),
        _text(location.get("name")) if isinstance(location, dict) else "",
        html2text.html2text(html.unescape(_text(data.get("content")))),
    ]
    return "\n\n".join(part for part in parts if part.strip())


def _fetch_direct(url: str) -> str:
    response = requests.get(url, timeout=(3, 6), allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        return ""
    return (
        trafilatura.extract(response.text, include_comments=False, include_tables=False)
        or ""
    )


def fetch_job_details(url: str) -> dict:
    """Use structured data first and local rendering only on JS-heavy boards."""
    from config.rendered import render_listing

    url = normalize_url(url)
    fallback = {"content": "", "fetch_success": False}
    if not is_individual_listing(url):
        return fallback
    host = urlsplit(url).hostname or ""
    fetcher = {
        "jobs.lever.co": _fetch_lever,
        "boards.greenhouse.io": _fetch_greenhouse,
        "www.linkedin.com": _fetch_direct,
        "wellfound.com": render_listing,
    }.get(host)
    if not fetcher:
        return fallback
    try:
        text = fetcher(url).strip()
        if len(text) < 300:
            if host == "wellfound.com":
                text = _fetch_direct(url).strip()
            elif host == "www.linkedin.com":
                text = render_listing(url).strip()
    except (
        requests.RequestException,
        TypeError,
        ValueError,
        RuntimeError,
        LookupError,
        OSError,
    ):
        return fallback
    if len(text) < 300:
        return fallback
    return {"content": text, "fetch_success": True}
