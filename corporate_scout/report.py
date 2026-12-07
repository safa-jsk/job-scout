"""output/corporate/report.html: same look and controls as the lecturer report (common/report.py).

Columns (spec §6): NEW · company · category · posting (link + snippet) · location · experience asked ·
tentative salary · deadline · ⚠ flags · fit · first seen. Eligible postings come first, close calls
(⚠) after. Filters: hide expired (on), only new, hide ⚠ close calls, hide internships, only remote,
category. The site-coverage table lists every company and why it gave nothing.
"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

from common.report import Filter, Select, render_report
from salary.display import salary_cell, salary_sort_value

EXTRA_CSS = """
.tag{display:inline-block;background:#eef1f6;color:var(--mut);border-radius:4px;padding:0 6px;font-size:11px;margin:2px 3px 0 0}
.fit{font-weight:600;color:#1b7a3a}.cat{font-size:12px;color:var(--mut)}.ok-el{color:#1b7a3a;font-size:12px;font-weight:600}
.note-box{background:#fff;border:1px solid var(--bd);border-radius:10px;padding:10px 14px;margin:0 0 14px;color:var(--mut);font-size:12px}

.src{font-size:12px;color:var(--mut)}td .salnote{white-space:normal;min-width:170px;max-width:230px}select{padding:6px 8px;border:1px solid var(--bd);border-radius:8px}
"""

WARN_TEXT = {">2 yrs": "asks for more than 2 years (close call)", "3 yrs asked": "asks for 3 years (close call)",
             "Master's required": "Master's required", "PhD required": "PhD required",
             "senior title": "senior title (close call)",
             "talent pool": "talent pool / CV bank, not a specific opening"}


def status_of(j: dict, today: str) -> str:
    if not j.get("deadline"):
        return "unknown"
    return "expired" if j["deadline"] < today else "open"


def _flags_cell(j: dict) -> str:
    e = html.escape
    flags = [f for f in (j.get("flags") or "").split("; ") if f and f != "deadline passed"]
    out = "".join(f'<span class="warn">⚠ {e(WARN_TEXT.get(f, f))}</span>' for f in flags)
    return out or '<span class="ok-el">eligible</span>'


def _tags(j: dict) -> str:
    e = html.escape
    tags = [t for t in (j.get("tags") or "").split("; ") if t]
    return "".join(f'<span class="tag">{e(t)}</span>' for t in tags)


def write_report(path: Path, jobs: list[dict], statuses: list, started: dt.datetime, kept_by_company: dict,
                 salary_note: str = ""):
    e = html.escape
    today = started.date().isoformat()
    rows = []
    for j in jobs:
        st = status_of(j, today)
        classes = [c for c, on in (("expired", st == "expired"), ("warnrow", j["label"] == "warn"),
                                    ("intern", j["job_type"] == "internship"),
                                    ("remote", j.get("location_tag") == "remote")) if on]
        badge = '<span class="new">NEW</span>' if j["is_new"] else ""
        loc = j.get("location") or ""
        loc_tag = j.get("location_tag") or ""
        loc_html = e(loc or "—") + (f'<br><span class="tag">{e(loc_tag)}</span>' if loc_tag not in ("", "dhaka") else "")
        snippet = (j.get("snippet") or "")[:260]
        fit = int(j.get("fit") or 0)
        fit_html = (f'<span class="fit" title="{e(j.get("fit_terms", ""))}">{fit}</span>' if fit else "")
        st_cls = {"open": "ok", "expired": "bad", "unknown": "unk"}[st]
        rows.append(
            f'<tr class="{" ".join(classes)}" data-cat="{e(j.get("category", ""))}">'
            f"<td>{badge}</td>"
            f'<td>{e(j["company"])}<div class="cat">{e(j.get("category", ""))}</div></td>'
            f'<td><a href="{e(j["url"])}" target="_blank" rel="noopener">{e(j["title"])}</a>'
            f'<div class="snip">{e(snippet)}</div>{_tags(j)}</td>'
            f"<td>{loc_html}</td>"
            f'<td data-v="{e(str(j.get("exp_sort", "")))}">{e(j.get("experience") or "—")}</td>'
            f'<td data-v="{salary_sort_value(j.get("salary_min_bdt"))}">'
            f'{salary_cell(j.get("salary_listed", ""), j.get("salary_min_bdt"), j.get("salary_max_bdt"), j.get("salary_source", "none"), j.get("salary_note", ""))}</td>'
            f'<td data-v="{e(j.get("deadline") or "9999")}">{e(j.get("deadline") or j.get("deadline_text") or "—")}'
            f'<br><span class="st {st_cls}">{e(st)}</span></td>'
            f"<td>{_flags_cell(j)}</td>"
            f'<td data-v="{fit:03d}">{fit_html}</td>'
            f'<td><span class="src">{e(j.get("source", ""))}</span></td>'
            f"<td>{e(j.get('first_seen', ''))}</td></tr>")

    srows = []
    for s in statuses:
        cls = "bad" if not s.reachable else ("ok" if s.scanned_ok else "unk")
        word = ("link only" if s.ats == "bdjobs" else
                "read" if s.scanned_ok else ("reachable" if s.reachable else "unreachable"))
        if s.ats == "bdjobs":
            cls = "unk"
        pages = "<br>".join(f'<a href="{e(p)}" target="_blank">{e(p)}</a>' for p in s.careers_pages[:3])
        srows.append(f"<tr><td>{e(s.company)}</td><td>{e(s.category)}</td><td>{e(s.ats)}</td>"
                     f'<td><span class="st {cls}">{word}</span></td><td>{s.pages_scanned}</td><td>{s.postings}</td>'
                     f"<td>{kept_by_company.get(s.company, 0)}</td><td class='small'>{pages}</td>"
                     f"<td class='small'>{e(s.note)}</td></tr>")

    eligible = [j for j in jobs if j["label"] == "keep" and status_of(j, today) != "expired"]
    cats = sorted({j.get("category", "") for j in jobs if j.get("category")})
    notes = ('<div class="note-box">Salary: <b>bold</b> = stated in the posting; <i>est. …</i> = a rough '
             "estimate from public salary surveys (hover for the source), never an offer. "
             f"{e(salary_note)}</div>")
    render_report(
        path,
        page_title=f"Corporate Scout — {started:%d %b %Y}",
        heading="Entry-level CSE jobs in Dhaka — company careers pages & ATS boards",
        subtitle=(f"Run {started:%d %B %Y, %H:%M} · {len(statuses)} companies checked · "
                  "eligible postings first, ⚠ close calls after"),
        kpis=[(len(eligible), "eligible & open"), (sum(j["is_new"] for j in jobs), "new since last run"),
              (sum(j["label"] == "warn" for j in jobs), "⚠ close calls"),
              (sum(j["job_type"] == "internship" for j in jobs), "internships"),
              (sum(not s.reachable and s.ats != "bdjobs" for s in statuses), "sites unreachable")],
        search_placeholder="Filter by company, title, skill, location…",
        filters=[Filter("hideExp", "Hide expired", ".expired", "hide", checked=True),
                 Filter("onlyNew", "Only new", ".new", "only"),
                 Filter("noWarn", "Hide ⚠ close calls", ".warnrow", "hide"),
                 Filter("noIntern", "Hide internships", ".intern", "hide"),
                 Filter("onlyRemote", "Only remote", ".remote", "only")],
        selects=[Select("cat", "Category", "cat", cats)] if cats else (),
        columns=["", "Company", "Posting", "Location", "Experience asked", "Tentative salary", "Deadline",
                 "Flags", "Fit", "Source", "First seen"],
        rows=rows,
        empty_message="No matching postings this run.",
        coverage_summary=f"Site coverage ({len(statuses)} companies)",
        coverage_columns=["Company", "Category", "ATS", "Site", "Pages", "Postings", "Kept", "Careers page used", "Note"],
        coverage_rows=srows,
        extra_css=EXTRA_CSS,
        notes_html=notes,
    )
