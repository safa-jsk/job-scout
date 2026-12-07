"""CSE / CS / SWE / IT vocabulary. The lecturer scout uses it to match departments; the
corporate scout uses it to check that an education section accepts a CSE degree."""
from __future__ import annotations

import re

# Long phrases are case-insensitive; acronyms are case-sensitive so that the English
# word "it" does not match "IT".
DEPT_PHRASES_RE = re.compile(
    r"computer\s+science|computer\s+engineering|computing|software\s+(?:engineering|development)|"
    r"information\s+(?:technology|systems?|science)|information\s+and\s+communication|"
    r"data\s+science|artificial\s+intelligence|machine\s+learning|cyber\s*security|"
    r"computer\s+and\s+communication|কম্পিউটার|তথ্য\s*প্রযুক্তি",
    re.I,
)
DEPT_ACRONYM_RE = re.compile(
    r"(?<![A-Za-z])(?:CSE|CS|C\.S\.E|CS&E|CSIT|CSTE|CIS|CCE|SWE|SE|IT|ICT|IIT|AIDS|AI|DS|CEN)(?![A-Za-z])"
)
# Acronyms that are trusted only near a department context word.
WEAK_ACRONYMS = {"SE", "AI", "DS", "CS", "IT", "CEN", "AIDS", "IIT"}
DEPT_CONTEXT_RE = re.compile(r"department|dept|faculty|school|program|discipline|বিভাগ", re.I)


def has_department(text: str, extra_context: re.Pattern | None = None) -> str | None:
    """Return the CSE-family department keyword found in text, or None.

    A weak acronym (IT, AI, CS…) counts only when a context word (department, faculty…)
    or a match of `extra_context` is within 60 characters of it."""
    m = DEPT_PHRASES_RE.search(text)
    if m:
        return m.group(0)
    for m in DEPT_ACRONYM_RE.finditer(text):
        tok = m.group(0)
        if tok not in WEAK_ACRONYMS:
            return tok
        window = text[max(0, m.start() - 60): m.end() + 60]
        if DEPT_CONTEXT_RE.search(window) or (extra_context is not None and extra_context.search(window)):
            return tok
    return None
