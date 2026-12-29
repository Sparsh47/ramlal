"""Local estimates in months. Never add durations across different résumés."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime

_MONTH = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
_YEAR = r"(?:19[5-9]\d|20\d\d)"
_DATE = rf"(?:(?:{_MONTH})\.?[ ,/’'-]+{_YEAR}|(?:0?[1-9]|1[0-2])[/.-]{_YEAR}|{_YEAR}(?:[/.-](?:0[1-9]|1[0-2])\b)?)"
_PERIOD = re.compile(
    rf"\b({_DATE})\s*(?:[-–—−]|to|through)\s*({_DATE}|present|current(?:ly)?|now|ongoing|today)\b",
    re.IGNORECASE,
)
_WORK = re.compile(
    r"^(?:(?:work|professional|employment|relevant|industry|career|internship|job|prior)\s+)*(?:experience[s]?|employment|work history|career history|employment history|internships?)$",
    re.IGNORECASE,
)
_OTHER = re.compile(
    r"^(?:education(?:al background)?|academic(?:s| qualifications)?|(?:personal |academic |selected )?projects?|courses?|certifications?|skills|technical skills|awards|achievements|summary|volunteering|publications|interests|training|references|languages)\b",
    re.IGNORECASE,
)
_ROLE = re.compile(
    r"\b(?:engineer|developer|manager|designer|analyst|intern|consultant|scientist|specialist|associate|architect|director|coordinator|officer|freelance|lead|founder|writer|executive|accountant|administrator|researcher|technician|nurse|teacher|employment)\b",
    re.IGNORECASE,
)
_DURATION = r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*)?(years?|yrs?|months?|mos?|yoe)\b"
_YEARS = re.compile(_DURATION, re.IGNORECASE)
_EXPLICIT = re.compile(
    _DURATION
    + r"(?:['’]|\s+(?:and\s+)?(\d{1,2})\s+months?)?(?:\s+of)?(?:\s+[\w-]+){0,4}\s+(?:experience|exp)\b",
    re.IGNORECASE,
)
_MONTH_NAMES = [
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
]


def _index(value: str, current: int, end: bool) -> int:
    year = re.search(_YEAR, value)
    if not year:
        return current
    rest = (value[: year.start()] + value[year.end() :]).strip(" ,.-/’'")
    if not rest:
        return int(year[0]) * 12
    month = int(rest) if rest.isdigit() else _MONTH_NAMES.index(rest[:3].lower()) + 1
    return int(year[0]) * 12 + month - 1 + int(end)


def _months(match):
    factor = 1 if match[3].lower().startswith("mo") else 12
    return round(float(match[1]) * factor)


def resume_months(text: str, today: date | None = None) -> int | None:
    today = today or datetime.now(UTC).date()
    current = today.year * 12 + today.month - 1
    covered: set[int] = set()
    section = ""
    previous = ""
    work_lines = []
    # PDF text extractors sometimes wrap a single employment interval over two lines.
    text = unicodedata.normalize("NFKC", text).replace("\u200b", "")
    text = _PERIOD.sub(lambda m: f"{m[1]} – {m[2]}", text)
    for line in text.splitlines():
        line = line.strip(" •#\t|")
        if not line:
            continue
        heading = re.split(r"[:|]", line, maxsplit=1)[0].strip()
        if _WORK.fullmatch(heading):
            section = "work"
        elif _OTHER.match(heading) and len(heading) < 45:
            section = "summary" if heading.lower().startswith("summary") else "other"
        if section != "other":
            work_lines.append(line)
        context = previous + " " + line
        previous = line
        if section != "work" and (section == "other" or not _ROLE.search(context)):
            continue
        if re.search(
            r"\b(?:university|bachelor|master's|b\.?tech|degree|high school)\b",
            line,
            re.IGNORECASE,
        ):
            continue
        for span in _PERIOD.finditer(line):
            start = _index(span[1], current, False)
            stop = min(_index(span[2], current, True), current)
            if 0 < stop - start <= 60 * 12:
                covered.update(range(start, stop))
    # Explicit totals can cover earlier work omitted from a short résumé.
    body = " ".join(work_lines)
    totals = [
        _months(m) + int(m[4] or 0)
        for m in _EXPLICIT.finditer(body)
        if not m[2] and _months(m) <= 720
    ]
    for match in re.finditer(
        r"(?:total |professional |work )?experience\s*[:–-]\s*" + _DURATION,
        body,
        re.IGNORECASE,
    ):
        if not match[2] and _months(match) <= 720:
            totals.append(_months(match))
    totals.extend(
        _months(m)
        for m in _YEARS.finditer(body)
        if m[3].lower() == "yoe" and not m[2] and _months(m) <= 720
    )
    if covered:
        totals.append(len(covered))
    if totals:
        return max(totals)
    if re.search(
        r"\b(?:fresher|no (?:prior |work )?experience|new grad(?:uate)?)\b",
        text,
        re.IGNORECASE,
    ):
        return 0
    return None


@dataclass(frozen=True)
class Requirement:
    minimum: int | None = None
    maximum: int | None = None
    inferred: bool = False

    def accepts(self, months: int | None) -> bool:
        if months is None:
            return not self.minimum
        return months >= (self.minimum or 0) and (
            self.maximum is None or months <= self.maximum
        )


_SECTIONS = re.compile(
    r"^\s*(?:[-•*#]\s*)?(?:(preferred (?:skills|experience|qualifications?|requirements?)|"
    r"nice[- ]to[- ]haves?|optional(?: skills)?|bonus(?: points)?)|"
    r"(?:minimum|required|basic|essential|must[- ]have)(?: skills| qualifications?| experience| requirements?)?|"
    r"requirements?|qualifications?|responsibilities|what (?:you(?:'ll| will) need|we(?:'re| are) looking for))"
    r"\s*(?::|$)",
    re.IGNORECASE,
)
_COMPANY_AGE = re.compile(
    r"\b(?:we (?:have|bring|offer)|(?:our |the )?(?:team|company|business|firm|founders?) "
    r"(?:has|have|brings?|with|offers?)|(?:company|team) with)\s+(?:(?:over|nearly|more than|about|combined)\s+)?$"
)


def _required_lines(snippet):
    """Skip optional bullet lists until the next recognized section."""
    optional = False
    for line in snippet.splitlines():
        heading = _SECTIONS.match(line)
        if heading:
            optional = bool(heading[1])
        if not optional or re.search(
            r"\b(?:is required|must have|mandatory)\b", line, re.IGNORECASE
        ):
            yield line


def requirement(title: str, snippet: str) -> Requirement:
    """Prefer explicit requirements over title estimates. Ignore optional criteria."""
    snippet = unicodedata.normalize("NFKC", snippet or "")
    if not re.search(
        r"\d|no (?:prior |previous |work )?experience", snippet, re.IGNORECASE
    ):
        snippet = ""
    elif "\n" in snippet:
        snippet = "\n".join(_required_lines(snippet))
    for text in (title, snippet):
        if re.search(
            r"\bno (?:prior |previous |work )?experience (?:is )?(?:required|needed|necessary)\b",
            text,
            re.IGNORECASE,
        ):
            return Requirement(0)
        for m in _YEARS.finditer(text):
            before = text[max(0, m.start() - 75) : m.start()].lower()
            after = text[m.end() : m.end() + 90].lower()
            if _COMPANY_AGE.search(before):
                continue
            context = (
                re.split(r"[.;\n,]", before)[-1] + re.split(r"[.;\n,]", after)[0][:45]
            )
            if re.match(
                r"\s+(?:old|of age|ago|of education|of study|of schooling|contract|fixed[- ]term|(?:of )?(?:(?:paid|parental|maternity|paternity) )*(?:leave|vacation|pto))\b",
                after,
            ):
                continue
            if re.search(
                r"\b(?:preferred|optional|nice[- ]to[- ]have|bonus|a plus|ideal(?:ly)?)\b",
                context,
            ):
                continue
            maximum = re.search(
                r"\b(?:up to|maximum(?: of)?|no more than)\s*[:–-]?\s*$", before
            )
            if text != title and not (
                maximum
                or _EXPLICIT.match(text, m.start())
                or m[3].lower() == "yoe"
                or re.search(
                    r"(?:experience|minimum(?: of)?|at least|requires?|required|must have|up to|maximum(?: of)?)\s*[:–-]?\s*$",
                    before,
                )
                or re.match(
                    r"\s+(?:required|mandatory|minimum|working|building|developing|designing|as an?|in (?:software|product|engineering|a similar))\b",
                    after,
                )
            ):
                continue
            if maximum:
                return Requirement(0, _months(m))
            if m[2] and "+" not in m[0]:
                high = int(m[2]) * (1 if m[3].lower().startswith("mo") else 12)
                if high >= _months(m):
                    return Requirement(_months(m), high)
            explicit = _EXPLICIT.match(text, m.start())
            extra = int(explicit[4] or 0) if explicit else 0
            return Requirement(_months(m) + extra)
    # "Member of Technical Staff" is a job family, not a staff-level rank.
    title = re.sub(
        r"\bmember of (?:the )?technical staff\b",
        "engineer",
        title,
        flags=re.IGNORECASE,
    )
    if re.search(r"\b(?:staff|principal|director|head of|vp)\b", title, re.IGNORECASE):
        return Requirement(84, inferred=True)
    if re.search(
        r"\b(?:senior|sr|lead(?! generation)|(?:engineer|developer|swe|sde)[ -]?(?:iii|iv|3|4))\b",
        title,
        re.IGNORECASE,
    ):
        return Requirement(48, inferred=True)
    if re.search(
        r"\b(?:mid[- ]level|intermediate|(?:engineer|developer|swe|sde)[ -]?(?:ii|2))\b",
        title,
        re.IGNORECASE,
    ):
        return Requirement(24, inferred=True)
    if re.search(
        r"\b(?:intern(?:ship)?|new grad(?:uate)?|fresher)\b|^graduate\s+",
        title,
        re.IGNORECASE,
    ):
        return Requirement(0, 24, True)
    if re.search(r"\b(?:entry[- ]level|junior|jr)\b", title, re.IGNORECASE):
        return Requirement(0, inferred=True)
    return Requirement()
