"""Local job scoring. Only the user's own text contributes résumé evidence."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

# Known skills give precise, readable chips. Title and description overlap also
# contribute for occupations and specialist terms outside this vocabulary.
_SKILLS = """
Python|JavaScript|TypeScript|Java|Kotlin|Swift|C++|C#|.NET|Rust|Go|Ruby|PHP|Scala|Dart
React Native|React|Next.js|Node.js|Vue|Angular|Svelte|Django|Flask|FastAPI|Spring|Rails
HTML|CSS|Tailwind|GraphQL|REST|SQL|PostgreSQL|MySQL|MongoDB|Redis|Kafka|Elasticsearch
Docker|Kubernetes|AWS|Azure|GCP|Terraform|Git|CI/CD|Linux|Android|iOS|Flutter|Selenium
Data science|Machine learning|Deep learning|NLP|LLMs|PyTorch|TensorFlow|Pandas|Spark
Excel|Tableau|Power BI|Statistics|Data analysis|Financial modeling|Forecasting|Accounting
Figma|Framer|Sketch|Illustrator|Photoshop|InDesign|UX|UI|User research|Prototyping|Design systems
Accessibility|Usability testing|A/B testing|Wireframing|Product design|Interaction design
Salesforce|HubSpot|CRM|Sales|Lead generation|Negotiation|Marketing|SEO|Copywriting|Editing
Customer support|Customer success|Content strategy|Social media|Branding|Public relations
Project management|Product management|Agile|Scrum|Jira|Leadership|Mentoring|Recruiting
Payroll|Budgeting|Compliance|Auditing|Risk management|Supply chain|Logistics|Procurement
Patient care|Nursing|CPR|Clinical research|Teaching|Training|Curriculum development
AutoCAD|SolidWorks|CAD|Manufacturing|Quality assurance|English|Spanish|German|French
"""
_ALIASES = {
    "js": "JavaScript",
    "reactjs": "React",
    "react.js": "React",
    "vue.js": "Vue",
    "nextjs": "Next.js",
    "nodejs": "Node.js",
    "golang": "Go",
    "k8s": "Kubernetes",
    "postgres": "PostgreSQL",
    "ml": "Machine learning",
    "llm": "LLMs",
    "amazon web services": "AWS",
    "google cloud": "GCP",
    "restful": "REST",
}
_LABELS = {
    skill.casefold(): skill
    for line in _SKILLS.strip().splitlines()
    for skill in line.split("|")
}
_LABELS.update(_ALIASES)
_SKILL_PATTERN = re.compile(
    r"(?<!\w)(?ai:"
    + "|".join(map(re.escape, sorted(_LABELS, key=len, reverse=True)))
    + r")(?!\w)",
)
_STOP_WORDS = {
    "the", "are", "this", "for", "that", "who", "you", "your", "our", "have",
    "with", "and", "from", "into", "will", "can", "has", "not", "their", "all",
    "team", "work", "years", "experience", "working", "join", "role", "new",
    "job", "skills", "ability", "other", "based", "looking", "strong", "about",
    "hiring", "required", "company", "including", "position", "using", "across",
    "such", "senior", "junior", "lead", "principal", "staff", "remote", "hybrid",
    "onsite", "full", "time", "part", "contract", "intern",
}


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


def _skills(text: str) -> set[str]:
    # Require uppercase on words that are also common English verbs.
    return {
        _LABELS[match.casefold()]
        for match in _SKILL_PATTERN.findall(text)
        if match.casefold() not in {"go", "rest"} or match in {"Go", "GO", "REST"}
    }


def _terms(text: str) -> set[str]:
    text = re.sub(r"\b(front|back|full)[ -](end|stack)\b", r"\1\2", text.casefold())
    # Use the same title vocabulary for both sides of the comparison. Don't
    # treat a business developer as an engineer.
    text = re.sub(
        r"\b(software|frontend|backend|fullstack|web|mobile|android|ios) (?:developer|engineer)\b",
        r"\1 engineer developer", text,
    )
    return set(re.findall(r"\b(?:\w{3,}|ux|ui|ai|ml)\b", text)) - _STOP_WORDS


def _coverage(required: set, available: set) -> float:
    return len(required & available) / len(required) if required else 0.0


@dataclass
class ResumeEvidence:
    id: int
    terms: set[str]
    skills: set[str]
    years: int | None = None


def _experience(text):
    """Use explicitly stated years only. Don't infer tenure from graduation dates."""
    found = re.search(
        r"\b(\d{1,2})(?:\s*[-–]\s*\d{1,2})?\+?\s+(?:years?|yrs?)['’]?"
        r"(?:\s+of)?(?:\s+[\w-]+){0,3}\s+experience\b", text, re.IGNORECASE
    )
    return int(found[1]) if found else None


def prepare_resumes(resumes) -> list[ResumeEvidence]:
    """Build once per scoring batch, never cache personal data between accounts."""
    prepared = []
    for resume in resumes:
        text = _normalize(resume.text)
        if text:
            prepared.append(ResumeEvidence(resume.id, _terms(text), _skills(text), _experience(text)))
    return prepared


def _contains(text: str, phrase: str) -> bool:
    phrase = _normalize(phrase).casefold()
    return bool(
        phrase
        and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text.casefold())
    )


def _work_mode(listing):
    metadata = f"{listing.title} {listing.location}"
    if _contains(metadata, "hybrid"):
        return "hybrid"
    if listing.remote or _contains(metadata, "remote"):
        return "remote"
    if listing.location or re.search(r"\bon[- ]?site\b", metadata, re.IGNORECASE):
        return "onsite"
    return None


def _preference_score(listing, preferences, title_terms, description):
    roles = preferences.get("roles") or []
    locations = preferences.get("locations") or []
    mode = preferences.get("remote", "any")
    found_mode = _work_mode(listing)

    points = 0.0
    reasons = []
    if roles:
        role_fit = max(_coverage(_terms(role), title_terms) for role in roles)
        points += 2 * role_fit - 1
        if role_fit >= 0.75:
            reasons.append("Matches your target role")
        elif role_fit == 0:
            reasons.append("Outside your target roles")
    if found_mode and mode != "any":
        points += 0.5 if mode == found_mode else -1.5
        if mode != found_mode:
            reasons.append(f"Work arrangement differs from your {mode} preference")
    if locations and listing.location:
        local = any(_contains(listing.location, place) for place in locations)
        if local:
            points += 0.5
        elif not listing.remote:
            points -= 1
            reasons.append("Outside your target locations")

    details = f"{description} {listing.company} {listing.location} {listing.salary} {found_mode or ''}"
    blocked = [
        term for term in preferences.get("dealbreakers", []) if _contains(details, term)
    ]
    return points, reasons, blocked


def _salary_ceiling(salary):
    """Compare only ranges in matching currencies and pay periods."""
    text = _normalize(salary).lower()
    currency = re.search(r"(?:ca|au|us|a)?\$|€|£|₹|\b(?:eur|usd|gbp|cad|aud|inr)\b", text)
    if not currency:
        return None
    amounts = re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(k?)", text)
    if not amounts:
        return None
    ceiling = max(float(n.replace(",", "")) * (1000 if k else 1) for n, k in amounts)
    period = re.search(r"\b(hour|hr|week|month|day|daily)", text)
    return (currency[0], period[0] if period else "annual"), ceiling


_SENIOR = re.compile(r"\b(?:senior|sr|principal|staff|lead|director|head|vp)\b", re.IGNORECASE)


@dataclass
class Feedback:
    companies: Counter = field(default_factory=Counter)
    stack: Counter = field(default_factory=Counter)
    senior: int = 0
    low_pay: dict = field(default_factory=dict)


def prepare_feedback(rows) -> Feedback:
    """Aggregate a single account's dismissals once for the entire batch."""
    signals = Feedback()
    for reason, listing, analysis in rows:
        if reason == "Not interested in company" and listing.company:
            signals.companies[_normalize(listing.company).casefold()] += 1
        elif reason == "Wrong stack":
            # Prefer the gaps over common skills shared by different stacks.
            gaps = analysis.get("missing_skills") or _skills(f"{listing.title} {listing.snippet}")
            signals.stack.update(gaps)
        elif reason == "Too senior" and _SENIOR.search(listing.title):
            signals.senior += 1
        elif reason == "Low pay":
            pay = _salary_ceiling(listing.salary)
            if pay:
                unit, amount = pay
                signals.low_pay[unit] = max(signals.low_pay.get(unit, 0), amount)
    return signals


def _feedback_penalty(listing, skills, signals, reasons):
    penalty = 0.0
    company_count = signals.companies[_normalize(listing.company).casefold()]
    if company_count:
        penalty += min(3, 1.5 * company_count)
        reasons.append("You marked this company as a poor fit")
    overlap = sorted(skills & signals.stack.keys())
    if overlap:
        penalty += min(2, 0.5 * sum(signals.stack[skill] for skill in overlap))
        reasons.append("You marked a similar stack as a poor fit (" + ", ".join(overlap[:3]) + ")")
    if signals.senior and _SENIOR.search(listing.title):
        penalty += min(2, signals.senior)
        reasons.append("You marked a similar level as too senior")
    pay = _salary_ceiling(listing.salary)
    if pay and pay[1] <= signals.low_pay.get(pay[0], -1):
        penalty += 1.5
        reasons.append("Pay is at or below a range you marked too low")
    return min(4, penalty)


def _red_flags(listing, description, blocked, resume):
    flags = []
    if blocked:
        flags.append("Dealbreaker found: " + ", ".join(blocked))
    years = _experience(description)
    if years and resume.years is not None and years > resume.years:
        flags.append(f"The listing mentions {years} years of experience. Your résumé mentions {resume.years}.")
    if re.search(
        r"\bcitizens?(?:hip)?\b|work authori[sz]ation|visa sponsorship|sponsorship:\s*(?:no|us\w*only)",
        description, re.IGNORECASE,
    ):
        flags.append("Check the listing’s citizenship, work authorization or sponsorship terms.")
    if re.search(
        r"time ?zones?|\b(?:UTC|GMT)\b|\b(?-i:EST|EDT|PST|PDT|CET|IST|ET|PT)\b|"
        r"(?:eastern|pacific|central|mountain) (?:time|hours)",
        f"{description} {listing.location}",
        re.IGNORECASE,
    ):
        flags.append("Check working hours and time zone overlap.")
    posted = getattr(listing, "posted_at", None) or getattr(listing, "date_found", None)
    if posted:
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - posted).days
        if age >= 30:
            flags.append(f"Listed for at least {age} days. Check that the role is still open.")
    if getattr(listing, "reposts", 0) >= 2:
        flags.append("This listing has been reposted multiple times.")
    return flags


def best_match(listing, resumes, preferences, feedback=()) -> dict:
    """Select by unrounded evidence first, then apply shared preference weights."""
    title = _normalize(listing.title)
    description = _normalize(f"{title} {listing.snippet or ''}")
    title_terms = _terms(title)
    keywords = _terms(description)
    skills = _skills(description)
    if resumes and not isinstance(resumes[0], ResumeEvidence):
        resumes = prepare_resumes(resumes)
    if not resumes:
        return {
            "resume_id": None,
            "score": 0.0,
            "reasons": "Add a résumé to see your match.",
            "analysis": {"matched_skills": [], "missing_skills": [], "why": [], "red_flags": []},
        }

    def evidence_score(resume):
        role = _coverage(title_terms, resume.terms)
        # A short résumé can cover a listing's vocabulary without repeating
        # every word in a long company description.
        overlap = min(
            1.0, len(keywords & resume.terms) / max(1, min(16, len(keywords)))
        )
        if skills:
            return 6 * _coverage(skills, resume.skills) + 2 * role + 2 * overlap
        # No stated skills makes a title-only résumé match low confidence.
        return min(8, 5 * role + 5 * overlap)

    resume = max(resumes, key=lambda item: (evidence_score(item), item.id))
    matched = sorted(skills & resume.skills)
    missing = sorted(skills - resume.skills)
    points, reasons, blocked = _preference_score(
        listing, preferences or {}, title_terms, description
    )
    if matched:
        reasons.insert(0, "Your résumé mentions " + ", ".join(matched[:4]))
    elif title_terms & resume.terms:
        reasons.insert(0, "Your résumé shares keywords with this role")
    else:
        reasons.insert(0, "Limited overlap with the listed requirements")
    score = min(2 if blocked else 10, evidence_score(resume) + points)
    if feedback:
        score -= _feedback_penalty(listing, skills, feedback, reasons)
    flags = _red_flags(listing, description, blocked, resume)
    return {
        "resume_id": resume.id,
        "score": round(max(0.0, score), 1),
        "reasons": ". ".join(reasons) + ".",
        "analysis": {
            "matched_skills": matched, "missing_skills": missing,
            "why": reasons, "red_flags": flags,
        },
    }
