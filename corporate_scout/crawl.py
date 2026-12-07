"""Crawl one company: ATS adapter, HTML careers pages, or a bdjobs link (never fetched)."""
from __future__ import annotations

import datetime as dt
import logging
import re

from common.text import norm_space

from .ats.adapters import ADAPTERS
from .ats.detect import RENDER_ONLY
from .html_crawler import CompanyStatus, HtmlCrawler
from .posting import Posting

log = logging.getLogger("scout.crawl")


def _alias(p: Posting) -> str:
    return f"{p.company}|{re.sub(r'[^a-z0-9]+', ' ', p.title.lower()).strip()}|{norm_space(p.location).lower()}"


def dedupe(postings: list[Posting]) -> list[Posting]:
    """One posting per URL and per (title, location); the ATS record wins over the HTML one."""
    rank = lambda p: 0 if p.source in ADAPTERS else 1   # noqa: E731
    out: dict[str, Posting] = {}
    by_alias: dict[str, str] = {}
    for p in sorted(postings, key=rank):
        k = p.url or _alias(p)
        a = _alias(p)
        if k in out or a in by_alias:
            continue
        out[k] = p
        by_alias[a] = k
    return list(out.values())


MAX_DEADLINE_DAYS = 550    # 'validThrough: 2126-12-07' is a placeholder, not a deadline


def tidy(postings: list[Posting], today: dt.date | None = None) -> list[Posting]:
    """Clear deadlines that are years away (placeholders); keep the text that was read."""
    limit = (today or dt.date.today()) + dt.timedelta(days=MAX_DEADLINE_DAYS)
    for p in postings:
        if p.deadline and p.deadline > limit.isoformat():
            p.extra["deadline_ignored"] = p.deadline
            p.deadline = ""
    return postings


def run_company(f, row: dict) -> tuple[list[Posting], CompanyStatus]:
    ats, ats_id = (row.get("ats") or "unknown").strip(), (row.get("ats_id") or "").strip()
    st = CompanyStatus(row["name"], row.get("category", ""), ats, row.get("homepage", ""))
    try:
        if ats == "bdjobs":
            st.note = f"bdjobs link only (robots.txt disallows bots): {row.get('careers_url') or ats_id}"
            return [], st

        if ats in ADAPTERS and ats_id:
            posts, note = ADAPTERS[ats](f, row, ats_id)
            st.note = note
            st.reachable = st.scanned_ok = "did not answer" not in note and "did not load" not in note
            st.careers_pages = [row.get("careers_url", "")] if row.get("careers_url") else []
            if st.scanned_ok:
                posts = tidy(dedupe(posts))
                st.postings = len(posts)
                return posts, st
            st.note += "; falling back to the careers page"

        crawler = HtmlCrawler(f, row)
        posts, starts = crawler.run()
        st.careers_pages = starts
        st.pages_scanned = crawler.pages_scanned
        st.reachable = crawler.pages_scanned > 0 or crawler.home_ok
        st.scanned_ok = bool(starts) and crawler.pages_scanned > 0 and not crawler.blocked
        notes = list(crawler.notes)
        if not starts:
            why = f.failures.get(row.get("homepage", ""), "")
            notes.append(f"homepage unreachable ({why})" if why else "no careers page found")
        elif not crawler.pages_scanned:
            notes.append(f"careers page unreachable ({f.failures.get(starts[0], 'not HTML')})")
        # A supported board found on the careers page: read it instead (one hop).
        board = next((h for h in crawler.ats_hits if h.ats in ADAPTERS), None)
        if board and ats not in ADAPTERS:
            bposts, bnote = ADAPTERS[board.ats](f, row, board.ats_id)
            notes.append(f"detected {board.ats}:{board.ats_id}: {bnote}")
            posts += bposts
        render_only = [h.ats for h in crawler.ats_hits if h.ats in RENDER_ONLY]
        if render_only:
            notes.append(f"ATS {render_only[0]}: render-only / not supported" +
                         ("" if f.render else " (run with --render)"))
        posts = tidy(dedupe(posts))
        if posts:     # a 'No jobs found' panel (e.g. an empty default filter) beside real postings
            notes = [n for n in notes if not n.startswith("careers page says")]
        st.postings = len(posts)
        st.note = "; ".join(x for x in [st.note] + notes if x)
        return posts, st
    except Exception as e:  # noqa: BLE001 - one bad site must not stop the run
        log.exception("crawler crashed for %s", row["name"])
        st.note = f"error: {e!r}"[:200]
        return [], st
