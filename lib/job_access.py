"""Keep fee-gated applications out of discovery, including syndicated links."""

import re
from urllib.parse import urlsplit

# An optional premium account on a free application site is not a fee to apply.
_EXCLUDED_HOSTS = (
    "remoteok.com",
    "remoteok.io",
    "flexjobs.com",
    "remote.co",
    "theladders.com",
    "virtualvocations.com",
)
_EXCLUDED_SOURCES = {
    "remoteok",
    "flexjobs",
    "remote.co",
    "theladders",
    "virtualvocations",
}

# Avoid matching compensation, paid leave, or an employer warning against scams.
_FEE_NOTICE = re.compile(
    r"\b(?:"
    r"(?:(?:paid |premium )?(?:subscription|membership)|(?:premium|paid) account|payment|application fee)"
    r" (?:is )?required to (?:apply|view (?:this )?job|submit (?:an |your )?application)"
    r"|(?:subscribe|upgrade to premium|pay (?:an? )?(?:application )?fee|pay(?: [$€£₹][1-9][0-9.,]*)?) to apply"
    r"|(?:you|applicants|candidates) must pay (?:an? )?(?:application )?fee"
    r"|(?:payment|paid subscription|premium membership|application fee) (?:is )?required[.!]?$"
    r"|(?:applying|access to this (?:job|listing)) requires (?:a )?paid (?:subscription|membership|account)"
    r"|(?:application fee|fee to apply):? [$€£₹][1-9]"
    r")"
)


def requires_payment(source: str, url: str, description: str) -> bool:
    if source.casefold().replace(" ", "") in _EXCLUDED_SOURCES:
        return True
    try:
        host = (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return True
    if any(host == domain or host.endswith("." + domain) for domain in _EXCLUDED_HOSTS):
        return True
    text = description.lower()
    if not any(term in text for term in ("apply", "requir", "fee")):
        return False
    text = " ".join(text.split())
    negations = (
        "no ",
        "without ",
        "never ",
        "not ",
        "not a ",
        "no need to ",
        "do not need to ",
    )
    return any(
        not text.endswith(negations, 0, match.start())
        for match in _FEE_NOTICE.finditer(text)
    )


def payment_flag(row: dict) -> bool:
    """Only use explicit applicant-access flags. A paid internship is welcome."""
    return any(
        row.get(key) is True
        for key in (
            "requiresPayment",
            "requires_payment",
            "requiresPaidSubscription",
            "requires_paid_subscription",
            "paywalled",
            "isPaywalled",
        )
    )
