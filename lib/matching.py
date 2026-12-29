"""Local job scoring. Only the user's own text contributes résumé evidence."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache

from lib.experience import requirement, resume_months

# Compare the final, displayed score, including feedback and rounding.
SCORE_CUTOFF = 7.0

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
    "react js": "React",
    "react.js": "React",
    "vue.js": "Vue",
    "nextjs": "Next.js",
    "nodejs": "Node.js",
    "node js": "Node.js",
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
    "onsite", "full", "time", "part", "contract", "intern", "internship", "internships",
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
    text = re.sub(r"\bengineering\b", "engineer", text)
    text = re.sub(r"\b(react|vue)[. ]?js\b", r"\1", text)
    text = re.sub(r"\bnode[. ]?js\b", "nodejs", text)
    text = re.sub(r"\b(?:mern|mean) stack\b|\bmern\b", "fullstack", text)
    text = re.sub(r"\bmachine learning\b", "ml", text)
    text = re.sub(r"\b(?:user interface|ui) (developer|engineer)\b", r"frontend \1", text)
    text = re.sub(r"\b(?:web|software) programmer\b", "software developer", text)
    text = re.sub(r"\b(?:swe|sde)(?=\d?\b)", "software engineer ", text)
    text = re.sub(r"\bsoftware development engineer\b", "software engineer", text)
    # Use the same title vocabulary for both sides of the comparison. Don't
    # treat a business developer as an engineer.
    text = re.sub(
        r"\b(software|frontend|backend|fullstack|web|mobile|android|ios|react|nodejs|python|java|ml|ai|javascript|typescript) (?:developer|engineer)\b",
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
    months: int | None = None


def prepare_resumes(resumes) -> list[ResumeEvidence]:
    """Build once per scoring batch, never cache personal data between accounts."""
    prepared = []
    for resume in resumes:
        text = _normalize(resume.text)
        if text:
            skills = _skills(text)
            terms = _terms(text) | _specialties(skills)
            prepared.append(ResumeEvidence(resume.id, terms, skills, resume_months(resume.text)))
    return prepared


def _contains(text: str, phrase: str) -> bool:
    phrase = _normalize(phrase).casefold()
    return bool(
        phrase
        and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text.casefold())
    )


_PLACE_ALIASES = (
    ("bangalore", "bengaluru"),
    ("gurgaon", "gurugram"),
    ("bombay", "mumbai"),
    ("nyc", "new york city", "new york, ny"),
    ("san francisco", "sf"),
    ("united states", "us", "usa", "u.s.", "u.s.a."),
    ("united kingdom", "uk"),
)


@lru_cache(maxsize=1024)
def _place_names(location):
    # Public job locations only. Match a city alias in either direction.
    result = location
    for names in _PLACE_ALIASES:
        if any(_contains(location, name) for name in names):
            result += " · " + " · ".join(names)
    if re.search(
        r"\b(?:bengaluru|bangalore|gurgaon|gurugram|mumbai|delhi|noida|pune|chennai|kolkata|ahmedabad)\b",
        location,
        re.IGNORECASE,
    ):
        result += " · India"
    # A city and a US state code are common in the Simplify archives.
    if re.search(
        r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DC|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b",
        location,
    ):
        result += " · United States · US · USA"
    return result


def _local(location, places):
    return any(_contains(_place_names(location), place) for place in places)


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
        local = _local(listing.location, locations)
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
    required = requirement(listing.title, listing.snippet)
    minimum = required.minimum
    if not required.inferred and minimum and resume.months is not None and minimum > resume.months:
        flags.append(f"This role suggests {minimum/12:g} years of experience. Your résumé shows about {resume.months/12:.1f}.")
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
            posted = posted.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - posted).days
        if age >= 30:
            flags.append(f"Listed for at least {age} days. Check that the role is still open.")
    if getattr(listing, "reposts", 0) >= 2:
        flags.append("This listing has been reposted multiple times.")
    return flags


_GENERIC = {
    "engineer",
    "developer",
    "designer",
    "specialist",
    "manager",
    "analyst",
    "scientist",
    "architect",
    "associate",
    "consultant",
    "graduate",
    "level",
    "entry",
    "internship",
    "contract",
    "fulltime",
}
_TECH = {
    "python",
    "react",
    "nodejs",
    "typescript",
    "javascript",
    "java",
    "backend",
    "frontend",
    "software",
    "web",
    "mobile",
    "ios",
    "android",
    "fullstack",
    "platform",
    "cloud",
    "infrastructure",
    "devops",
    "sre",
    "systems",
    "sde",
    "swe",
}


_SPECIALTIES = {"frontend", "backend", "fullstack", "android", "ios", "mobile"}
_FRONTEND = {"React", "Next.js", "Vue", "Angular", "Svelte"}
_BACKEND = {"Node.js", "Django", "FastAPI", "Flask", "Rails", "Spring"}
_CODING = (
    _FRONTEND
    | _BACKEND
    | {
        "Python",
        "JavaScript",
        "TypeScript",
        "Go",
        "Rust",
        "Java",
        "C++",
        "C#",
        "Ruby",
        "PHP",
        "Kotlin",
        "Swift",
    }
)
_OTHER_JOB = {
    "manager",
    "director",
    "sales",
    "presales",
    "recruiter",
    "recruiting",
    "account",
    "marketing",
    "support",
}
_ENGINEERING = {"developer", "engineer"}


def _specialties(skills):
    areas = set()
    if skills & _FRONTEND:
        areas.add("frontend")
    if skills & _BACKEND:
        areas.add("backend")
    if len(areas) == 2:
        areas.add("fullstack")
    if skills & {"React Native", "Flutter", "Android", "iOS"}:
        areas.add("mobile")
    return areas


@lru_cache(maxsize=8)
def _posting_skills(title, snippet):
    # Only public postings. The same listing is screened, then ranked, once per account.
    return frozenset(_skills(_normalize(f"{title} {snippet or ''}")))


def _listing_terms(listing):
    """A stack can clarify an ambiguous engineering title, never change occupations."""
    title = _terms(listing.title)
    # Domain names following a technical role aren't the occupation. Keep
    # "Software Sales Engineer" distinct from "Software Engineer, Sales Platform".
    if title & _OTHER_JOB and re.search(
        r"\b(?:software|front[ -]?end|back[ -]?end|full[ -]?stack|web|mobile) (?:engineer|developer)\b",
        listing.title,
        re.IGNORECASE,
    ):
        title.difference_update(
            {"sales", "presales", "account", "marketing", "support"}
        )
    technical_staff = re.search(
        r"\bmember of (?:the )?technical staff\b", listing.title, re.IGNORECASE
    )
    if not (title & _ENGINEERING or technical_staff) or title & _OTHER_JOB:
        return title
    if title & {
        "electrical",
        "mechanical",
        "civil",
        "hardware",
        "manufacturing",
        "industrial",
    }:
        return title
    ambiguous = technical_staff or bool(
        title & {"product", "founding", "growth", "application", "applications"}
    )
    if not ambiguous and not title & _TECH:
        return title
    skills = _posting_skills(listing.title, listing.snippet)
    if ambiguous and skills & _CODING:
        title.update({"software", "engineer", "developer"})
    if title & _TECH:
        if not title & _SPECIALTIES or "fullstack" in title:
            title.update(_specialties(skills))
            if "web" in title and "ui" in title:
                title.add("frontend")
        # Specific stack preferences like "React developer" can be supported
        # by the requirements of a frontend position without a brand in its title.
        if "frontend" in title:
            title.update(skill.casefold() for skill in skills & _FRONTEND)
        if "backend" in title:
            title.update(
                skill.casefold().replace(".", "") for skill in skills & _BACKEND
            )
    return title


def _target_role(wanted, offered):
    if wanted & (_TECH | _ENGINEERING) and not wanted & _OTHER_JOB:
        if offered & _OTHER_JOB:
            return False
        # A specific request such as "backend software engineer" shouldn't
        # match every software title just because both use the word engineer.
        focus = wanted & _SPECIALTIES
        if focus and not focus & offered:
            return False
    return _related(wanted, offered)


def _related(wanted, offered):
    if not wanted:
        return False
    focus = wanted - _GENERIC
    if not focus:
        return bool(wanted & offered)
    if wanted & _GENERIC and offered & _GENERIC and not wanted & offered & _GENERIC:
        return False
    if (
        "software" in wanted
        and offered & _TECH
        and offered & {"developer", "engineer", "sde", "swe"}
    ):
        return True
    return bool(focus & offered) and _coverage(wanted, offered) >= 0.45


def eligible_resumes(listing, resumes, preferences, excluded=None):
    """Check role, hard exclusions and tenure before ranking any new listing."""
    def reject(reason, level=None):
        if excluded is not None:
            excluded[reason] += 1
        return [], level

    title = _listing_terms(listing)
    roles = preferences.get("roles") or []
    internship = r"\b(?:intern(?:ship)?s?|co-op)\b"
    is_internship = getattr(listing, "source", "") == "Simplify Internships" or bool(
        re.search(internship, listing.title, re.IGNORECASE)
        or re.search(r"job type: intern", listing.snippet or "", re.IGNORECASE)
    )
    role_terms = [
        _terms(role)
        for role in roles
        if bool(re.search(internship, role, re.IGNORECASE)) == is_internship
    ]
    related = [
        terms
        for terms in role_terms
        if _target_role(terms, title) or (is_internship and not terms)
    ]
    if roles and not related:
        return reject("role")
    mode = preferences.get("remote", "any")
    actual = _work_mode(listing)
    if mode != "any" and mode != actual:
        return reject("work_mode")
    places = preferences.get("locations") or []
    if (
        places
        and listing.location
        and actual != "remote"
        and not _local(listing.location, places)
    ):
        return reject("location")
    description = f"{listing.title} {listing.snippet}"
    details = f"{description} {listing.company} {listing.location} {listing.salary} {actual or ''}"
    if any(_contains(details, term) for term in preferences.get("dealbreakers", [])):
        return reject("dealbreaker")
    # A general listing in a new-grad archive is not evidence that the
    # employer imposed a two-year maximum. Keep explicit grad/intern signals.
    hint = " Internship" if is_internship else ""
    level = requirement(listing.title + hint, listing.snippet)
    qualified = [r for r in resumes if level.accepts(r.months)]
    if not qualified:
        return reject("experience", level)
    skills = _posting_skills(listing.title, listing.snippet) - {
        "English",
        "Leadership",
        "Training",
        "Mentoring",
        "Git",
        "Agile",
        "Scrum",
    }
    fits = []
    for resume in qualified:
        shared = skills & resume.skills
        role = _related(title, resume.terms) or any(
            _related(terms, resume.terms) for terms in related
        )
        if role or len(shared) >= 2 or (shared and title & resume.terms):
            fits.append(resume)
    return (fits, level) if fits else reject("evidence", level)


def recommendation(
    listing, resumes, preferences, revision, feedback=(), *, excluded=None
):
    eligible, level = eligible_resumes(listing, resumes, preferences, excluded)
    if not eligible:
        return None
    match = best_match(listing, eligible, preferences, feedback)
    if match["score"] <= SCORE_CUTOFF:
        if excluded is not None:
            excluded["score"] += 1
        return None
    resume = next(r for r in eligible if r.id == match["resume_id"])
    match["analysis"].update(
        screened_revision=revision,
        resume_months=resume.months,
        required_months=level.minimum,
        maximum_months=level.maximum,
        inferred=level.inferred,
    )
    return match


def best_match(listing, resumes, preferences, feedback=()) -> dict:
    """Select by unrounded evidence first, then apply shared preference weights."""
    title = _normalize(listing.title)
    description = _normalize(f"{title} {listing.snippet or ''}")
    title_terms = _terms(title)
    # An archive's degree/sponsorship labels are not résumé keywords. They
    # still participate in dealbreakers and red flags above and below.
    evidence = description
    if getattr(listing, "source", "") in {"Simplify", "Simplify Internships"}:
        content = re.sub(
            r"^(?:Category|Degrees|Sponsorship|Job type):.*$",
            "",
            listing.snippet or "",
            flags=re.MULTILINE,
        )
        evidence = _normalize(f"{title} {content}")
    keywords = _terms(evidence)
    skills = (
        _skills(evidence)
        if evidence != description
        else _posting_skills(listing.title, listing.snippet)
    )
    if resumes and not isinstance(resumes[0], ResumeEvidence):
        resumes = prepare_resumes(resumes)
    if not resumes:
        return {
            "resume_id": None,
            "score": 0.0,
            "reasons": "Add a résumé to see your match.",
            "analysis": {
                "matched_skills": [],
                "missing_skills": [],
                "why": [],
                "red_flags": [],
            },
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

    def rank(item):
        # The archive audience breaks ties without inventing an employer limit.
        early_career = (
            getattr(listing, "source", "") == "Simplify"
            and item.months is not None
            and item.months <= 24
        )
        return evidence_score(item), early_career, item.id

    resume = max(resumes, key=rank)
    matched = sorted(skills & resume.skills)
    missing = sorted(skills - resume.skills)
    points, reasons, blocked = _preference_score(
        listing, preferences or {}, _listing_terms(listing), description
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
