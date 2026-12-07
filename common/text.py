"""Text helpers: whitespace normalisation and deadline detection."""
from __future__ import annotations

import datetime as dt
import re

try:
    from dateutil import parser as dateparser
except ImportError:  # optional
    dateparser = None

MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DATE_RE = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?[\s\-/.,]*{MONTHS}[\s\-/.,]*\d{{4}}\b|"
    rf"\b{MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b|"
    r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4}\b|\b\d{4}-\d{2}-\d{2}\b",
    re.I,
)
DEADLINE_CUE_RE = re.compile(
    r"deadline|last\s+date|apply\s+(?:by|before|within)|on\s+or\s+before|closing\s+date|"
    r"submission|no\s+later\s+than|due\s+date|শেষ\s*তারিখ",
    re.I,
)

BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def to_ascii_digits(s: str) -> str:
    """Replace Bangla digits (০-৯) with ASCII ones."""
    return (s or "").translate(BANGLA_DIGITS)


def find_deadline(text: str) -> tuple[str, dt.date | None]:
    """Find the most likely application deadline in a block of text."""
    best = None
    for cue in DEADLINE_CUE_RE.finditer(text):
        window = text[cue.start(): cue.start() + 160]
        m = DATE_RE.search(window)
        if m:
            best = m.group(0)
            break
    if not best:
        dates = DATE_RE.findall(text)
        if len(dates) == 1:
            best = dates[0]
    if not best:
        return "", None
    parsed = None
    if dateparser:
        try:
            parsed = dateparser.parse(best, dayfirst=True, fuzzy=True).date()
        except (ValueError, OverflowError):
            parsed = None
    return best, parsed
