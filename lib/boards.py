"""Employer boards and optional public search. No account data enters these requests."""

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import quote, urlsplit

import requests

from config.tinyfish_client import is_individual_listing, normalize_url
from lib.job_access import payment_flag

log = logging.getLogger(__name__)

# Values are display names. Keys are public board identifiers, never arbitrary URLs.
DEFAULT_BOARDS = {
    "Ashby": {
        "linear": "Linear",
        "ramp": "Ramp",
        "handshake": "Handshake",
        "notion": "Notion",
        "snowflake": "Snowflake",
        "cerebras": "Cerebras",
        "nooks": "Nooks",
        "ema": "Ema",
        "applied": "Applied Intuition",
        "shield": "Shield AI",
        "openai": "OpenAI",
        "posthog": "PostHog",
        "supabase": "Supabase",
        "deel": "Deel",
        "perplexity": "Perplexity",
        "replit": "Replit",
        "cursor": "Cursor",
        "elevenlabs": "ElevenLabs",
    },
    "Greenhouse": {
        "cloudflare": "Cloudflare",
        "figma": "Figma",
        "stripe": "Stripe",
        "databricks": "Databricks",
        "coinbase": "Coinbase",
        "mongodb": "MongoDB",
        "rubrik": "Rubrik",
        "phonepe": "PhonePe",
        "razorpaysoftwareprivatelimited": "Razorpay",
        "postman": "Postman",
        "airbnb": "Airbnb",
        "datadog": "Datadog",
        "pinterest": "Pinterest",
        "dropbox": "Dropbox",
        "okta": "Okta",
        "twilio": "Twilio",
    },
    "Lever": {"spotify": "Spotify", "zoox": "Zoox"},
    "SmartRecruiters": {"Visa": "Visa", "BoschGroup": "Bosch"},
    "Workday": {
        "nvidia.wd5/NVIDIAExternalCareerSite": "NVIDIA",
        "adobe.wd5/external_experienced": "Adobe",
    },
}
_ENDPOINTS = {
    "Ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
    "Greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "Lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "SmartRecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=40",
}
_SEARCH = {"LinkedIn": "www.linkedin.com/jobs/view", "Wellfound": "wellfound.com/jobs"}
_POSTS = {
    "LinkedIn posts": ("linkedin.com/posts", r"(?:www\.)?linkedin\.com/posts/[\w-]+"),
    "X": ("x.com", r"(?:www\.)?x\.com/[a-zA-Z0-9_]+/status/\d+"),
}
_FIELDS = {
    "X": "results",
    "LinkedIn posts": "results",
    "Ashby": "jobs",
    "Greenhouse": "jobs",
    "SmartRecruiters": "content",
    "Workday": "jobPostings",
    "LinkedIn": "results",
    "Wellfound": "results",
}


@dataclass(frozen=True)
class Board:
    provider: str
    company: str
    token: str
    url: str


def _endpoint(provider: str, token: str) -> str | None:
    if provider == "Workday":
        match = re.fullmatch(r"([a-z0-9-]+)\.(wd\d+)/([\w-]+)", token, re.ASCII)
        if match:
            tenant, cluster, site = match.groups()
            return f"https://{tenant}.{cluster}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
    elif re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", token, re.ASCII):
        return _ENDPOINTS[provider].format(token)
    return None


def configured_boards() -> dict[str, Board]:
    boards = {}
    try:
        overrides = json.loads(os.getenv("RAMLAL_BOARDS", "{}"))
        if not isinstance(overrides, dict):
            raise TypeError
    except (TypeError, ValueError):
        log.warning("Invalid RAMLAL_BOARDS JSON, using defaults")
        overrides = {}
    for provider, defaults in DEFAULT_BOARDS.items():
        companies = overrides.get(provider, defaults)
        if not isinstance(companies, dict):
            log.warning("Invalid %s board map, using defaults", provider)
            companies = defaults
        for token, name in companies.items():
            if provider == "Greenhouse" and token == "gitlab":
                continue  # Already included under its original feed name.
            endpoint = _endpoint(provider, token)
            if not endpoint or not isinstance(name, str) or not name.strip():
                log.warning("Skipping an invalid %s board", provider)
                continue
            boards[f"{provider}/{token}"] = Board(
                provider, name.strip(), token, endpoint
            )

    # Only an operator-configured, JSON-enabled SearXNG instance receives searches.
    base = os.getenv("RAMLAL_SEARXNG_URL", "").strip().rstrip("/")
    if base:
        try:
            parts = urlsplit(base)
            if (
                parts.scheme not in {"https", "http"}
                or not parts.hostname
                or parts.username
            ):
                raise ValueError
        except ValueError:
            log.warning("Invalid RAMLAL_SEARXNG_URL, skipping search")
            return boards
        query = os.getenv("RAMLAL_SEARCH_QUERY", "").strip() or "software engineer"
        key = sha256(query.encode()).hexdigest()[:12]
        for site, path in _SEARCH.items():
            boards[f"{site}/{key}"] = Board(
                site, "", f"{query} site:{path}", f"{base}/search"
            )
        for site, (path, _) in _POSTS.items():
            boards[f"{site}/{key}"] = Board(
                site, "", f'{query} "hiring" "apply" site:{path}', f"{base}/search"
            )
    return boards


def fetch_rows(board: Board) -> list:
    headers = {"User-Agent": "Ramlal/1.0 job catalog"}
    provider = board.provider
    if provider == "Workday":
        # CXS exposes listings in pages of at most 20. Only request the newest page.
        origin = "https://" + urlsplit(board.url).netloc
        headers["Origin"] = origin
        headers["Referer"] = origin + "/" + board.token.split("/")[1]
        response = requests.post(
            board.url,
            headers=headers,
            timeout=(2, 4),
            allow_redirects=False,
            json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""},
        )
    else:
        params = (
            {"q": board.token, "format": "json"}
            if provider in _SEARCH or provider in _POSTS
            else None
        )
        response = requests.get(
            board.url,
            headers=headers,
            params=params,
            timeout=(2, 4),
            allow_redirects=False,
        )
    response.raise_for_status()
    if response.is_redirect:
        raise ValueError("Unexpected board redirect")
    data = response.json()
    rows = (
        data.get(_FIELDS[provider])
        if isinstance(data, dict) and provider in _FIELDS
        else data
    )
    if not isinstance(rows, list):
        raise TypeError("Unexpected board response")
    return rows


def _str(value):
    return value.strip() if isinstance(value, str) else ""


def _obj(value):
    return value if isinstance(value, dict) else {}


def _post_result(provider, row):
    """Only accept specific public hiring posts with an actionable application link."""
    parts = urlsplit(_str(row.get("url")))
    if parts.scheme != "https" or not re.fullmatch(
        _POSTS[provider][1], parts.netloc.lower() + parts.path.rstrip("/")
    ):
        return None
    body = " ".join((_str(row.get("title")) + " " + _str(row.get("content"))).split())
    if not re.search(
        r"\b(?:hiring|open position|looking for (?:an? |our next ))",
        body,
        re.IGNORECASE,
    ):
        return None
    if re.search(
        r"\b(?:seeking (?:a )?job|open to work|not hiring)\b", body, re.IGNORECASE
    ):
        return None
    # Do not follow arbitrary redirects or turn a social profile into an application.
    for link in re.findall(r"https://[^\s<>]+", body):
        link = normalize_url(link.rstrip(".,)!]"))
        if not link:
            continue
        host = urlsplit(link).hostname
        if is_individual_listing(link) or (
            host == "jobs.ashbyhq.com"
            and re.fullmatch(
                r"/[\w.-]+/[a-f0-9-]{36}(?:/application)?/?",
                urlsplit(link).path,
                re.IGNORECASE,
            )
        ):
            break
    else:
        return None
    role = re.search(
        r"(?:hiring|looking for|open position)[:!\s-]+(?:an? )?([^|.!?:,#]{3,90})",
        body,
        re.IGNORECASE,
    )
    if not role:
        return None
    title, _, company = role[1].partition(" at ")
    if len(title.strip().split()) > 10 or not re.search(r"[a-z]", title, re.IGNORECASE):
        return None
    return {
        "title": title.strip(),
        "company_name": company.strip() or "Company undisclosed",
        "url": link,
        "description": body,
        "created_at": row.get("publishedDate"),
        "remote": bool(re.search(r"\bremote\b", body, re.IGNORECASE)),
    }


def _pay(row):
    salary = _obj(row.get("salaryRange"))
    low, high = salary.get("min"), salary.get("max")
    currency = _str(salary.get("currency"))
    if (
        isinstance(low, (float, int))
        and isinstance(high, (float, int))
        and 0 < low <= high
        and currency
    ):
        return f"{currency} {low:,} – {high:,} {_str(salary.get('interval'))}".strip()
    return _str(row.get("salaryDescriptionPlain"))


def search_result(provider: str, row: dict) -> dict | None:
    raw = _str(row.get("url"))
    url = normalize_url(raw)
    host = _SEARCH[provider].partition("/")[0]
    if urlsplit(url).hostname != host or not is_individual_listing(url):
        return None
    title = re.sub(
        r"\s*[|–-]\s*(LinkedIn|Wellfound.*|AngelList.*)$",
        "",
        _str(row.get("title")),
        flags=re.IGNORECASE,
    )
    company, location = "", ""
    hiring = re.split(
        r"\s+is hiring\s+|\s+hiring\s+", title, maxsplit=1, flags=re.IGNORECASE
    )
    if provider == "LinkedIn" and len(hiring) == 2:
        company, title = hiring
        if " in " in title:
            title, _, location = title.rpartition(" in ")
    elif " at " in title:
        title, company = title.rsplit(" at ", 1)
        company, _, location = company.partition(" • ")
    company = company.strip() or _str(row.get("company"))
    metadata = f"{title} {location}"
    remote = bool(re.search(r"\bremote\b", metadata, re.IGNORECASE)) and not re.search(
        r"\b(?:not |non[- ]|no )remote\b", metadata, re.IGNORECASE
    )
    return {
        "title": title,
        "company_name": company or "Company undisclosed",
        "url": url,
        "location": location,
        "remote": remote,
        "description": row.get("content"),
        "created_at": row.get("publishedDate"),
    }


def _workday_date(raw, now: datetime) -> str | None:
    label = _str(raw).lower()
    if label == "posted today":
        return now.date().isoformat()
    if label == "posted yesterday":
        return (now.date() - timedelta(days=1)).isoformat()
    days = re.fullmatch(r"posted (\d{1,4})\+? days? ago", label)
    if days:
        return (now.date() - timedelta(days=int(days[1]))).isoformat()
    return None


def _adapt(board: Board, row: dict, now: datetime) -> dict | None:
    """Map provider fields to the same input format as the original job feeds."""
    provider = board.provider
    if provider in _POSTS:
        return _post_result(provider, row)
    if provider in _SEARCH:
        return search_result(provider, row)
    job: dict = {"title": row.get("title"), "company_name": board.company}
    if provider == "Ashby":
        if row.get("isListed") is False:
            return None
        locations = [_str(row.get("location"))]
        if isinstance(row.get("secondaryLocations"), list):
            locations.extend(
                _str(_obj(item).get("location")) for item in row["secondaryLocations"]
            )
        address = _obj(_obj(row.get("address")).get("postalAddress"))
        country = _str(address.get("addressCountry"))
        if country and country.casefold() not in locations[0].casefold():
            locations[0] = ", ".join(filter(None, (locations[0], country)))
        job.update(
            url=row.get("jobUrl") or row.get("applyUrl"),
            location=" · ".join(dict.fromkeys(filter(None, locations))),
            remote=row.get("isRemote") is True or row.get("workplaceType") == "Remote",
            description=row.get("descriptionHtml") or row.get("descriptionPlain"),
            created_at=row.get("publishedAt"),
            employment_type=row.get("employmentType"),
            salary=_obj(row.get("compensation")).get("compensationTierSummary"),
        )
    elif provider == "Greenhouse":
        job.update(
            url=row.get("absolute_url"),
            location=_obj(row.get("location")).get("name"),
            description=row.get("content"),
            created_at=row.get("first_published"),
            remote=board.token == "gitlab",
        )
    elif provider == "Lever":
        sections = [_str(row.get("description")) or _str(row.get("descriptionPlain"))]
        if isinstance(row.get("lists"), list):
            for section in row["lists"]:
                sections.extend(
                    [_str(_obj(section).get(k)) for k in ("text", "content")]
                )
        sections.append(_str(row.get("additional")) or _str(row.get("additionalPlain")))
        created = row.get("createdAt")
        job.update(
            title=row.get("text"),
            url=row.get("hostedUrl") or row.get("applyUrl"),
            location=_obj(row.get("categories")).get("location"),
            remote=row.get("workplaceType") == "remote",
            description="<br>".join(sections),
            created_at=created / 1000 if isinstance(created, (int, float)) else created,
            employment_type=_obj(row.get("categories")).get("commitment"),
            salary=_pay(row),
        )
    elif provider == "SmartRecruiters":
        location = _obj(row.get("location"))
        posting = _str(row.get("postingUrl"))
        identifier = str(row.get("id", ""))
        if not posting and re.fullmatch(r"\d+", identifier):
            posting = f"https://jobs.smartrecruiters.com/{board.token}/{identifier}"
        job.update(
            title=row.get("name"),
            url=posting,
            created_at=row.get("releasedDate"),
            location=location.get("fullLocation")
            or ", ".join(
                filter(
                    None, (_str(location.get(k)) for k in ("city", "region", "country"))
                )
            ),
            remote=location.get("remote") is True or location.get("type") == "REMOTE",
            description=", ".join(
                filter(
                    None,
                    (
                        _str(_obj(row.get(k)).get("label"))
                        for k in (
                            "department",
                            "function",
                            "typeOfEmployment",
                            "experienceLevel",
                        )
                    ),
                )
            ),
        )
    elif provider == "Workday":
        path = _str(row.get("externalPath"))
        if not path.startswith("/job/") or ".." in path.split("/"):
            return None
        host, site = board.token.split("/")
        job.update(
            url=f"https://{host}.myworkdayjobs.com/{site}{quote(path, safe='/%-_.~')}",
            location=row.get("locationsText"),
            created_at=_workday_date(row.get("postedOn"), now),
        )
    if re.search(r"\bremote\b", _str(job.get("location")), re.IGNORECASE):
        job["remote"] = True
    return job


def board_rows(board: Board, rows: list, now: datetime):
    for row in rows:
        if isinstance(row, dict):
            try:
                job = _adapt(board, row, now)
            except (ValueError, TypeError, OverflowError):
                continue
            if job:
                job["requires_payment"] = payment_flag(row)
                yield job
