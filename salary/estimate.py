"""Tentative salary for a posting (spec §5): the posting itself → betonkemon (disabled, see
BETONKEMON_NOTES.md) → salary_reference.csv → none.

An estimate always carries `source = "reference table: <site>"` and a note saying what the figure
is, so the report can show it in italics with the source on hover; it never looks like a listed
salary. Rows Jabir adds by hand (e.g. "betonkemon.com (manual, 2026-12-10)") are used the same way.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from .parse import parse_salary

HERE = Path(__file__).resolve().parent
REFERENCE_CSV = HERE / "salary_reference.csv"

# Title -> canonical role, first match wins (most specific first).
ROLE_RULES: list[tuple[str, str]] = [
    (r"machine\s+learning|\bml\b|\bai\b|artificial\s+intelligence|computer\s+vision|\bnlp\b|data\s+scien|"
     r"deep\s+learning|\bllm\b", "machine learning engineer"),
    (r"devops|\bsre\b|site\s+reliability|platform\s+engineer|cloud\s+engineer", "devops engineer"),
    (r"database|\bdba\b", "database administrator"),
    (r"data\s+(?:analyst|engineer)|business\s+analyst|\bbi\b|analytics", "data analyst"),
    (r"network|\bnoc\b|telecom|\bran\b|core\s+network", "network engineer"),
    (r"system(?:s)?\s+(?:administrator|admin|engineer)|sysadmin|it\s+support|technical\s+support|"
     r"support\s+engineer|help\s*desk|oncall|on-call", "system administrator"),
    (r"software|developer|programmer|engineer|\bsqa\b|\bqa\b|quality\s+assurance|test|front[\s-]?end|"
     r"back[\s-]?end|full[\s-]?stack|mobile|android|ios|flutter|web", "software engineer"),
]
FALLBACK_ROLE = "it (any role)"


def canonical_role(title: str) -> str:
    for rx, role in ROLE_RULES:
        if re.search(rx, title, re.I):
            return role
    return FALLBACK_ROLE


@dataclass
class RefRow:
    role: str
    band: str
    category: str
    min_bdt: int
    max_bdt: int
    basis: str
    source: str
    url: str
    date: str


def load_reference(path: Path = REFERENCE_CSV) -> list[RefRow]:
    rows = []
    if not path.exists():
        return rows
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            try:
                rows.append(RefRow(r["role"].strip().lower(), r["band"].strip(), (r.get("category") or "any").strip().lower(),
                                   int(r["min_bdt"]), int(r["max_bdt"]), r.get("basis", ""), r["source"].strip(),
                                   r.get("url", ""), r.get("date", "")))
            except (KeyError, ValueError):
                continue
    return rows


@dataclass
class SalaryInfo:
    listed: str = ""
    min_bdt: int | None = None
    max_bdt: int | None = None
    source: str = "none"       # posting / reference table: <site> / none
    note: str = ""


def reference_estimate(title: str, category: str, rows: list[RefRow]) -> RefRow | None:
    """Best row for the role: entry-level (0-2) before all-levels, the company's category before
    'any'; manual betonkemon rows win ties. Falls back to the IT-wide row."""
    for role in (canonical_role(title), FALLBACK_ROLE):
        cands = [r for r in rows if r.role == role and r.category in ("any", (category or "").lower())]
        if cands:
            cands.sort(key=lambda r: (r.band not in ("0-2", "entry"), r.category == "any",
                                      "betonkemon" not in r.source.lower()))
            return cands[0]
    return None


def salary_for(title: str, text: str, category: str, rows: list[RefRow], structured: str = "") -> SalaryInfo:
    sal = parse_salary(structured) if structured else None
    if not sal or not sal.found:
        sal = parse_salary(text)
    info = SalaryInfo()
    if sal.found:
        info.listed, info.note = sal.listed, sal.note
        info.min_bdt, info.max_bdt = sal.min_bdt, sal.max_bdt
        info.source = "posting"
        if sal.min_bdt is not None:
            return info
    ref = reference_estimate(title, category, rows)
    if ref is None:
        return info
    band = "entry level (0-2 yrs)" if ref.band in ("0-2", "entry") else "all experience levels"
    est_note = f"{ref.role}, {band}: {ref.basis} ({ref.source}, {ref.date})"
    if info.source == "posting":            # 'Negotiable' in the posting: keep that, add the estimate
        info.note = (f"Negotiable in posting; estimate: ৳{ref.min_bdt:,}–{ref.max_bdt:,}/mo "
                     f"({ref.role}, {band}; {ref.source})")
        return info
    return SalaryInfo(listed="", min_bdt=ref.min_bdt, max_bdt=ref.max_bdt,
                      source=f"reference table: {ref.source}", note=est_note)
