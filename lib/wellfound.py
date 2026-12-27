"""Read public Wellfound role listings without a session or per-listing requests."""

import json
import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from lxml import html

from config.tinyfish_client import is_individual_listing, normalize_url
from lib.job_access import payment_flag

_ORIGIN = "https://wellfound.com"
_AGENT = "Ramlal/1.0 job catalog"


def _get(url: str):
    response = requests.get(
        url, headers={"User-Agent": _AGENT}, timeout=(2, 4), allow_redirects=False
    )
    if response.status_code != 200:
        response.raise_for_status()
        raise ValueError("Wellfound page unavailable")
    return response


def _url(value):
    if not isinstance(value, str):
        return ""
    try:
        url = normalize_url(urljoin(_ORIGIN, value))
        if urlsplit(url).hostname == "wellfound.com" and is_individual_listing(url):
            return url
    except ValueError:
        pass
    return ""


def _postings(value):
    if isinstance(value, list):
        for item in value:
            yield from _postings(item)
    elif isinstance(value, dict):
        if value.get("@type") == "JobPosting":
            yield value
        for key in ("@graph", "itemListElement", "item", "mainEntity"):
            if key in value:
                yield from _postings(value[key])


def _text(node):
    return " ".join(" ".join(node.itertext()).split())


def _card(anchor, url):
    # Stop before a container with multiple employers or unrelated jobs.
    title = _text(anchor)
    if not title or title.lower() in {"apply", "apply now", "view job", "save"}:
        return None
    company, description = "", title
    for parent in anchor.iterancestors():
        if parent.tag in {"main", "body", "html"}:
            break
        links = parent.xpath('.//a[starts-with(@href, "/company/")]')
        companies = {_text(link) for link in links if _text(link)}
        if len(companies) > 1:
            break
        if len(parent.xpath('.//a[starts-with(@href, "/jobs/")]')) == 1:
            description = _text(parent)[:1500]
        if companies:
            company = companies.pop()
            break
    if not company and " at " in title:
        title, company = title.rsplit(" at ", 1)
    return {
        "title": title,
        "url": url,
        "company_name": company or "Company undisclosed",
        "description": description,
        "remote": bool(re.search(r"\bremote\b", description, re.IGNORECASE)),
    }


def _salary(salary):
    if not isinstance(salary, dict):
        return ""
    value = salary.get("value")
    if not isinstance(value, dict):
        return ""
    low = value.get("minValue", value.get("value"))
    high = value.get("maxValue", low)
    currency = salary.get("currency")
    if not (
        isinstance(low, (int, float))
        and isinstance(high, (int, float))
        and currency
        and 0 < low <= high
    ):
        return ""
    amount = f"{low:,}" if low == high else f"{low:,} – {high:,}"
    return f"{currency} {amount} {value.get('unitText', '')}".strip()


def parse_role_page(body: str) -> list[dict]:
    document = html.fromstring(body)
    jobs: dict[str, dict] = {}
    excluded = set()
    today = datetime.now(UTC).date().isoformat()
    for script in document.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            data = json.loads(script)
        except ValueError:
            continue
        for row in _postings(data):
            url = _url(row.get("url"))
            if not url:
                continue
            if payment_flag(row) or str(row.get("validThrough") or today)[:10] < today:
                excluded.add(url)
                continue
            org = row.get("hiringOrganization")
            company = org.get("name") if isinstance(org, dict) else org
            location = row.get("jobLocation")
            if isinstance(location, list):
                location = next(iter(location), None)
            address = location.get("address") if isinstance(location, dict) else None
            if isinstance(address, dict):
                address = ", ".join(
                    part
                    for key in ("addressLocality", "addressRegion", "addressCountry")
                    if isinstance(part := address.get(key), str) and part
                )
            if row.get("title"):
                jobs[url] = {
                    "url": url,
                    "title": row["title"],
                    "company_name": company or "Company undisclosed",
                    "location": address,
                    "remote": row.get("jobLocationType") == "TELECOMMUTE",
                    "description": row.get("description"),
                    "created_at": row.get("datePosted"),
                    "employment_type": row.get("employmentType"),
                    "salary": _salary(row.get("baseSalary")),
                }
    for anchor in document.xpath('//a[contains(@href, "/jobs/")]'):
        url = _url(anchor.get("href"))
        if url and url not in jobs and url not in excluded:
            card = _card(anchor, url)
            if card:
                jobs[url] = card
    if not jobs and not excluded:
        raise ValueError("No public Wellfound listings on the role page")
    return [job for url, job in jobs.items() if url not in excluded][:40]


def fetch_wellfound(role: str) -> list[dict]:
    if not re.fullmatch(r"[a-z0-9-]+", role):
        raise ValueError("Invalid Wellfound role")
    url = f"{_ORIGIN}/role/{role}"
    rules = RobotFileParser()
    rules.parse(_get(f"{_ORIGIN}/robots.txt").text.splitlines())
    if not rules.can_fetch(_AGENT, url):
        raise PermissionError("Wellfound role page disallows automated access")
    return parse_role_page(_get(url).text)
