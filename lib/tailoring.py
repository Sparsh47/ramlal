"""Tailor the selected résumé locally. Listing terms rank evidence, never supply it."""

import re

from lib.matching import _LABELS, _skills, _terms

# Only move a tool or result to the front when we can preserve the original verb.
_VERBS = {
    "built": "build",
    "created": "create",
    "designed": "design",
    "developed": "develop",
    "implemented": "implement",
    "delivered": "deliver",
    "launched": "launch",
    "shipped": "ship",
    "deployed": "deploy",
    "improved": "improve",
    "reduced": "reduce",
    "increased": "increase",
    "cut": "cut",
    "saved": "save",
    "automated": "automate",
    "analyzed": "analyze",
    "managed": "manage",
    "led": "lead",
    "maintained": "maintain",
    "supported": "support",
    "migrated": "migrate",
    "tested": "test",
    "optimized": "optimize",
    "wrote": "write",
    "documented": "document",
    "coordinated": "coordinate",
    "organized": "organize",
    "conducted": "conduct",
    "produced": "produce",
    "trained": "train",
    "taught": "teach",
    "mentored": "mentor",
    "integrated": "integrate",
    "refactored": "refactor",
    "scaled": "scale",
    "processed": "process",
    "tracked": "track",
    "monitored": "monitor",
    "resolved": "resolve",
    "researched": "research",
    "assisted": "assist",
    "worked": "work",
    "collaborated": "collaborate",
    "helped": "help",
    "owned": "own",
    "contributed": "contribute",
    "partnered": "partner",
    "used": "use",
}
_ACTION = re.compile(r"^(?:I )?(" + "|".join(_VERBS) + r") (.+)$", re.IGNORECASE)
_CONTACT = re.compile(r"@|https?://|www\.|\+?\d[\d ()-]{8,}\d")
_NEGATED = re.compile(r"\b(?:no|not|never|without|instead of|except)\b", re.IGNORECASE)


def _sentences(text: str):
    # PDF extraction often breaks a bullet across several lines.
    text = re.sub(r"(?<![.!?])\n\s*(?=[a-z])", " ", text)
    seen = set()
    for part in re.split(r"[\n•●▪]|(?<=[.!?])\s+(?=[A-Z])", text):
        sentence = " ".join(part.split()).lstrip("-*–— ")
        if (
            not 10 <= len(sentence) <= 380
            or _CONTACT.search(sentence)
            or _NEGATED.search(sentence)
        ):
            continue
        key = sentence.casefold().rstrip(".")
        if key not in seen:
            seen.add(key)
            yield sentence


def _rewrite(verb: str, rest: str, shared: set[str]) -> str:
    # Preserve the complete outcome, including qualifiers and metrics.
    tools = re.fullmatch(r"(.+) (?:using|with|in) ([\w .+#/,&-]{1,70})", rest)
    if (
        tools
        and shared & _skills(tools[2])
        and all(
            token.strip().casefold() in _LABELS
            for token in re.split(r",\s*(?:and )?| and | & ", tools[2])
        )
    ):
        return f"Used {tools[2]} to {_VERBS[verb]} {tools[1]}."
    if verb == "used":
        tool, _, purpose = rest.partition(" to ")
        if purpose and tool.casefold() in _LABELS:
            # "Used X to improve Y" states a goal, not a verified improvement.
            return f"To {purpose}, used {tool}."
    audience = re.fullmatch(r"(.+) for ([^,;]{3,60})", rest)
    if audience and _terms(audience[2]):
        return f"For {audience[2]}, {verb} {audience[1]}."
    if verb == "worked" and rest.lower().startswith("on "):
        return f"Contributed to {rest[3:]}."
    synonym = {
        "built": "Developed",
        "created": "Built",
        "developed": "Created",
        "reduced": "Cut",
        "cut": "Reduced",
        "managed": "Oversaw",
        "collaborated": "Worked",
    }.get(verb)
    if synonym and (verb != "collaborated" or rest.startswith("with ")):
        return f"{synonym} {rest}."
    # A skill heading can highlight a relevant bullet without inventing an outcome.
    heading = " · ".join(sorted(shared)[:2])
    sentence = f"{verb.capitalize()} {rest}."
    return f"{heading} — {sentence}" if heading else sentence


def tailor(listing, resume) -> dict:
    description = f"{listing.title} {listing.snippet or ''}"
    wanted, keywords = _skills(description), _terms(description)
    evidence = []
    skills_line = None
    for original in _sentences(resume.text):
        if re.match(
            r"^(?:technical skills|skills|technologies|tools)\s*:",
            original,
            re.IGNORECASE,
        ):
            tokens = re.split(r"[,;|]| and ", original.partition(":")[2].rstrip("."))
            relevant = [
                token.strip()
                for token in tokens
                if _LABELS.get(token.strip().casefold()) in wanted
            ]
            if relevant:
                skills_line = (original, ", ".join(relevant[:4]))
            continue
        action = _ACTION.match(original.rstrip("."))
        if not action:
            continue
        shared = _skills(original) & wanted
        terms = _terms(original) & keywords
        verb, rest = action[1].lower(), action[2]
        rank = (len(shared), len(terms), bool(re.search(r"\d", rest)))
        rewrite = _rewrite(verb, rest, shared)
        evidence.append((rank, original, rewrite, f"I {verb} {rest}."))

    evidence.sort(key=lambda item: item[0], reverse=True)
    rewrites = [
        {"original": original, "rewrite": rewrite}
        for _, original, rewrite, _ in evidence
        if original.rstrip(".").casefold() != rewrite.rstrip(".").casefold()
    ][:3]
    if skills_line and len(rewrites) < 3:
        rewrites.append(
            {
                "original": skills_line[0],
                "rewrite": f"Relevant skills — {skills_line[1]}",
            }
        )

    role = f"the {listing.title} role" if listing.title else "the open role"
    if listing.company:
        role += f" at {listing.company}"
    lines = [f"I’m interested in {role}."]
    example = next((line for _, _, _, line in evidence if len(line) <= 210), None)
    if example:
        lines.append(example)
    elif skills_line:
        lines.append(f"My skills include {skills_line[1]}.")
    lines.append("What would you like the person joining your team to tackle first?")
    return {
        "resume_label": resume.label,
        "rewrites": rewrites,
        "outreach": "Hi there,\n\n" + " ".join(lines),
    }
