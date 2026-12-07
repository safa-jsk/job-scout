"""How a salary appears in a report. A listed salary is plain and bold; an estimate is italic,
prefixed "est." and names its source on hover, so it can never pass for an advertised salary."""
from __future__ import annotations

import html

LISTED_SOURCES = {"posting"}


def _full(v: int) -> str:
    return f"{v:,}"


def _short(v: int) -> str:
    return f"{v / 1000:.0f}k" if v >= 1000 else str(v)


def _range(lo, hi, fmt) -> str:
    if lo is None:
        return ""
    return fmt(lo) if hi is None or hi == lo else f"{fmt(lo)}–{fmt(hi)}"


def _int(v):
    return None if v in (None, "") else int(v)


def salary_cell(listed: str, min_bdt, max_bdt, source: str, note: str) -> str:
    """<td> content for the salary column. data-v (monthly min) is set by the caller for sorting."""
    e = html.escape
    lo, hi = _int(min_bdt), _int(max_bdt)
    note_html = f'<span class="salnote">{e(note)}</span>' if note else ""
    if source in LISTED_SOURCES:
        if lo is not None:
            return f'<span class="sal" title="{e("In the posting: " + listed)}">৳{_range(lo, hi, _full)}/mo</span>{note_html}'
        return f'<span class="sal-neg" title="{e("In the posting: " + listed)}">Negotiable</span>{note_html}'
    if source and source != "none" and lo is not None:
        tip = f"Estimate, not from the posting. Source: {source}" + (f". {note}" if note else "")
        return f'<span class="sal-est" title="{e(tip)}">est. ৳{_range(lo, hi, _short)}/mo</span>'
    return f'<span class="sal-none" title="Not stated in the posting">—</span>{note_html}'


def salary_sort_value(min_bdt) -> str:
    lo = _int(min_bdt)
    return f"{lo:09d}" if lo is not None else "000000000"
