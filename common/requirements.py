"""Minimum-requirement extraction: Master's / PhD, CGPA, years of experience, publications."""
from __future__ import annotations

import re

from .text import norm_space

MASTERS_RE = re.compile(
    r"\bmaster'?s?\b(?!\s*card)|\bM\.\s?Sc\b|\bMSc\b|\bM\.\s?S\.|\bMS\b(?!\s*(?:office|word|excel|powerpoint|access|project|teams))|"
    r"\bM\.?\s?Eng?g?\b\.?|\bMEng\b|\bM\.?\s?Phil\b|\bpost[\s-]?graduat\w*|\bM\.?\s?Tech\b",
    re.I,
)
PHD_RE = re.compile(r"\bPh\.?\s?D\b|\bdoctora(?:l|te)\b", re.I)
BACHELOR_RE = re.compile(r"\bbachelor'?s?\b|\bB\.\s?Sc\b|\bBSc\b|\bB\.\s?S\.|\bB\.?\s?Tech\b|\bBS\b|\bundergraduate degree", re.I)
PREFERRED_RE = re.compile(r"prefer|desirab|advantage|will\s+be\s+given\s+priority|priority\s+will|a\s+plus|added\s+value|"
                          r"encouraged|optional|প্রাধান্য|অগ্রাধিকার", re.I)
CGPA_RE = re.compile(r"(?:CGPA|GPA|grade\s+point)[^0-9]{0,40}?([2-4]\.\d{1,2})(?:\s*(?:/|out\s+of)\s*([45](?:\.0+)?))?", re.I)
FIRST_CLASS_RE = re.compile(r"first\s+class|1st\s+class", re.I)
EXPERIENCE_RE = re.compile(r"(\d{1,2})\s*\+?\s*(?:\(\w+\)\s*)?years?'?\s+(?:of\s+)?(?:\w+\s+){0,3}?experience", re.I)
PUBLICATION_RE = re.compile(r"publication|published\s+papers?|journal\s+articles?", re.I)


def degree_status(text: str, rx: re.Pattern) -> str:
    """'required' / 'preferred' / 'alternative' (bachelor also accepted) / '' for a degree pattern."""
    statuses = []
    for m in rx.finditer(text):
        win = text[max(0, m.start() - 110): m.end() + 110]
        near = text[max(0, m.start() - 25): m.end() + 25]
        if PREFERRED_RE.search(win):
            statuses.append("preferred")
        elif BACHELOR_RE.search(near) and re.search(r"/|\bor\b", near, re.I):
            statuses.append("alternative")
        else:
            statuses.append("required")
    for s in ("required", "preferred", "alternative"):
        if s in statuses:
            return s
    return ""


def analyze_requirements(text: str) -> dict:
    text = norm_space(text)
    req = {"masters": degree_status(text, MASTERS_RE), "phd": degree_status(text, PHD_RE),
           "cgpa": "", "experience": "", "publications": bool(PUBLICATION_RE.search(text))}
    cg = [m for m in CGPA_RE.finditer(text)]
    if cg:
        vals = sorted({f"{m.group(1)}/{m.group(2) or '4.00'}" for m in cg})
        req["cgpa"] = ", ".join(vals[:3])
    elif FIRST_CLASS_RE.search(text):
        req["cgpa"] = "first class"
    ex = [int(m.group(1)) for m in EXPERIENCE_RE.finditer(text) if int(m.group(1)) < 30]
    if ex:
        req["experience"] = f"{min(ex)}+ yrs"
    return req


def requirements_summary(req: dict) -> str:
    parts = []
    if req.get("phd"):
        parts.append(f"PhD {req['phd']}")
    if req.get("masters"):
        parts.append({"required": "Master's required", "preferred": "Master's preferred",
                      "alternative": "Bachelor's or Master's"}[req["masters"]])
    if req.get("cgpa"):
        parts.append(f"CGPA {req['cgpa']}")
    if req.get("experience"):
        parts.append(f"experience {req['experience']}")
    if req.get("publications"):
        parts.append("publications mentioned")
    return "; ".join(parts)
