#!/usr/bin/env python3
"""
Lecturer Scout - crawls the career/job pages of Bangladeshi private universities
and reports openings for Lecturer / Contractual Lecturer (and similar) positions
in CSE, CS, Computer Engineering, Software Engineering, IT and related departments.

Usage (from the repo root):
    python -m lecturer_scout                  # crawl every university in lecturer_scout/universities.csv
    python -m lecturer_scout --only "BRAC,NSU" # crawl a subset (substring match on name)
    python -m lecturer_scout --open           # open the HTML report when finished
    python -m lecturer_scout --render         # use a headless browser for JS-heavy sites (needs playwright)
    python -m lecturer_scout --ocr            # read image-only circulars (needs tesseract + pytesseract)

Outputs (in output/lecturer/):
    report.html        - readable report; postings first seen today are marked NEW
    jobs.csv           - every matching posting found this run
    new_jobs.csv       - only the postings not seen in any earlier run
    site_status.csv    - which career pages were found / unreachable per university
    seen.json          - memory of postings already reported (used for NEW detection)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
import logging
import re
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

# Shared code. Names are re-exported here, so `from lecturer_scout.scout import X` keeps working.
from common import cse as _cse
from common.cse import DEPT_ACRONYM_RE, DEPT_CONTEXT_RE, DEPT_PHRASES_RE, WEAK_ACRONYMS  # noqa: F401
from common.fetch import (IMG_EXT, MAX_PDF_BYTES, PDF_EXT, SKIP_EXT, TIMEOUT, Fetcher,  # noqa: F401
                          clean_url, same_site)
from common.output import write_csv as _write_csv, write_history, write_rows
from common.report import Filter, render_report
from common.requirements import (BACHELOR_RE, CGPA_RE, EXPERIENCE_RE, FIRST_CLASS_RE,  # noqa: F401
                                 MASTERS_RE, PHD_RE, PREFERRED_RE, PUBLICATION_RE,
                                 analyze_requirements, degree_status, requirements_summary)
from common.seen import load_seen, mark_new, save_seen
from common.text import DATE_RE, DEADLINE_CUE_RE, MONTHS, find_deadline, norm_space  # noqa: F401
from salary.display import salary_cell, salary_sort_value
from salary.parse import parse_salary

HERE = Path(__file__).resolve().parent   # lecturer_scout/ package folder
ROOT = HERE.parent                        # repo root (output/)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 LecturerScout/1.0")
PRODUCT_TOKEN = "LecturerScout"   # matched against robots.txt User-agent lines
MAX_PAGES_PER_SITE = 30
REQUEST_GAP = 0.6  # seconds between requests to the same site

log = logging.getLogger("scout")

# --------------------------------------------------------------------------- #
# Matching rules - edit these to widen or narrow what counts as a match.
# --------------------------------------------------------------------------- #
# Only plain "Lecturer" and "Contractual Lecturer" count (the positions the user
# qualifies for). Senior / Adjunct / Part-time / Visiting / Guest lecturer posts are
# skipped by EXCLUDED_RANK_BEFORE_RE / EXCLUDED_RANK_AFTER_RE - use find_position().
POSITION_RE = re.compile(
    r"\b(?:(?:contractual|contract|full[\s-]?time)\s+)?lecturers?(?:ship)?\b|প্রভাষক",
    re.I,
)
EXCLUDED_RANK_BEFORE_RE = re.compile(
    r"(?:\bsenior|\bsr\.?|\badjunct|\bpart[\s-]?time|\bvisiting|\bguest|\bhonorary|"
    r"জ্যেষ্ঠ|সিনিয়র|খণ্ডকালীন|খন্ডকালীন)\s*$",
    re.I,
)
EXCLUDED_RANK_AFTER_RE = re.compile(
    r"^\s*[(\[–—-]\s*(?:part[\s-]?time|adjunct|visiting|guest|honorary)", re.I
)


def iter_positions(text: str):
    """Yield POSITION_RE matches that are not Senior/Adjunct/Part-time/Visiting/Guest posts."""
    for m in POSITION_RE.finditer(text):
        if EXCLUDED_RANK_BEFORE_RE.search(text[max(0, m.start() - 25): m.start()]):
            continue
        if EXCLUDED_RANK_AFTER_RE.search(text[m.end(): m.end() + 25]):
            continue
        yield m


def find_position(text: str):
    return next(iter_positions(text), None)


# A page must read like a job advert before its "Lecturer" mentions count. This keeps
# out faculty directories, committee lists and news pages.
HIRING_RE = re.compile(
    r"invites?\s+applications?|apply\s+(?:now|online|by|to|before|within|with|for)|"
    r"application\s+(?:deadline|form|should|must|process)|last\s+date|deadline|"
    r"vacanc(?:y|ies)|job\s+(?:circular|opening|vacanc|post|description)|"
    r"recruitment\s+(?:circular|notice)|faculty\s+(?:search|recruitment|position)|"
    r"position\s+of|post\s+name|নিয়োগ\s*বিজ্ঞপ্তি|আবেদন",
    re.I,
)
# Staff directories, profiles and committee pages - never job adverts.
DIRECTORY_URL_RE = re.compile(
    r"faculty[-_ ]?members?|faculty[-_]?list|teachers?[-_]?list|search[-_]faculty|"
    r"faculty[-_]view|facult(?:y|ies)[-_]and[-_]staffs?|/staffs?\b|/people\b|committee|"
    r"/profile|/author/|/governance/",
    re.I,
)
# "Mr. Tonmoy Sen Lecturer ..." - a row in a staff list.
PERSON_ROW_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Engr)\.?\s+[A-Z][a-z]")
# General faculty circulars that often include lecturer posts (checked more deeply).
FACULTY_CIRCULAR_RE = re.compile(
    r"faculty\s+(?:position|recruitment|vacanc|requirement|member|hiring)|teaching\s+position|"
    r"academic\s+(?:position|recruitment|vacanc)|শিক্ষক\s*নিয়োগ",
    re.I,
)
# Department keywords (DEPT_PHRASES_RE, DEPT_ACRONYM_RE, WEAK_ACRONYMS) live in common/cse.py.

CAREER_LINK_RE = re.compile(
    r"career|job|recruit|vacanc|circular|employment|opportunit|join\s*us|work\s*with\s*us|"
    r"position|hiring|faculty\s*requirement|নিয়োগ|চাকরি",
    re.I,
)
FOLLOW_LINK_RE = re.compile(
    r"lecturer|faculty|teacher|teaching|academic|recruit|vacanc|circular|position|"
    r"job|career|apply|advertisement|notice|details|read\s*more|view|প্রভাষক|নিয়োগ|শিক্ষক",
    re.I,
)
COMMON_CAREER_PATHS = [
    "career", "careers", "jobs", "job", "recruitment", "career-opportunities",
    "job-opportunities", "vacancy", "vacancies", "job-circular", "career/jobs",
    "about/careers", "notice/career", "careers/faculty",
]


def has_department(text: str) -> str | None:
    """Return the department keyword found in text, or None. A weak acronym (IT, AI…)
    also counts next to a Lecturer mention."""
    return _cse.has_department(text, POSITION_RE)


# --------------------------------------------------------------------------- #
# Data classes
# --------------------------------------------------------------------------- #
@dataclass
class Job:
    university: str
    title: str
    department_hint: str
    url: str
    source_page: str
    deadline_text: str = ""
    deadline: str = ""
    status: str = ""          # open / expired / unknown
    snippet: str = ""
    requirements: str = ""    # human summary, e.g. "Master's required; CGPA 3.50/4.00"
    warning: str = ""         # e.g. "Requires a Master's degree"
    masters: str = ""         # required / preferred / alternative / ""
    salary_listed: str = ""   # the circular's own words, e.g. "Pay scale: Tk 35,000-45,000"
    salary_min_bdt: int | None = None   # monthly BDT
    salary_max_bdt: int | None = None
    salary_source: str = "none"         # posting / none (estimates arrive with Phase 5)
    salary_note: str = ""
    first_seen: str = ""
    is_new: bool = False
    key: str = ""

    def make_key(self) -> str:
        # DO NOT CHANGE: seen.json is keyed on this; a change shows every posting as NEW again.
        # One posting per detail link; fall back to the title when it lives on the listing page itself.
        ident = self.url if self.url != self.source_page else norm_space(self.title).lower()[:120]
        base = f"{self.university}|{ident}"
        return hashlib.sha1(base.encode()).hexdigest()[:16]


@dataclass
class SiteStatus:
    university: str
    homepage: str
    reachable: bool = False
    career_pages: list[str] = field(default_factory=list)
    pages_scanned: int = 0
    matches: int = 0
    note: str = ""


# --------------------------------------------------------------------------- #
# Crawling one university (Fetcher, same_site, clean_url are in common/fetch.py)
# --------------------------------------------------------------------------- #
def text_units(soup: BeautifulSoup):
    """Yield (text, link_url_or_None, element) units that could each describe one posting."""
    for tag in soup(["script", "style", "noscript", "nav", "footer"]):
        tag.decompose()
    seen = set()
    selectors = ["tr", "li", "article", "h1", "h2", "h3", "h4", "h5", "p",
                 "div.card", "div.job", "div.post", "div.item", "div.notice", "a"]
    for el in soup.select(",".join(selectors)):
        t = norm_space(el.get_text(" "))
        if not t or len(t) > 1500 or t in seen:
            continue
        seen.add(t)
        a = el if el.name == "a" else el.find("a", href=True)
        yield t, (a.get("href") if a else None), el


class UniversityCrawler:
    def __init__(self, fetcher: Fetcher, name: str, home: str, extra: list[str], have_masters: bool = False):
        self.have_masters = have_masters
        self.f = fetcher
        self.name = name
        self.home = home.rstrip("/")
        self.extra = extra
        # career_urls may live on another host (Google Sites, a recruitment portal
        # on its own domain/IP). Links under those are in scope too.
        self.scopes: set[str] = set()
        for u in extra:
            self._allow(u)
        self.status = SiteStatus(name, home)
        self.jobs: dict[str, Job] = {}
        self.visited: set[str] = set()

    SHARED_HOSTS = {"sites.google.com"}

    def _allow(self, url: str):
        p = urlparse(url)
        host = p.netloc.lower().removeprefix("www.")
        if host in self.SHARED_HOSTS:  # scope to this university's own site on the host
            seg = [s for s in p.path.split("/") if s][:2]
            self.scopes.add(host + "/" + "/".join(seg))
        elif host:
            self.scopes.add(host)

    def in_scope(self, url: str) -> bool:
        if same_site(url, self.home):
            return True
        p = urlparse(url)
        hp = p.netloc.lower().removeprefix("www.") + p.path
        return any(hp == s or hp.startswith(s + "/") or (("/" not in s) and same_site(url, "https://" + s))
                   for s in self.scopes)

    # ---- discovery ------------------------------------------------------- #
    def discover_career_pages(self) -> list[str]:
        cands: list[str] = list(self.extra)
        res = self.f.get_html(self.home)
        if res:
            self.status.reachable = True
            final, page = res
            soup = BeautifulSoup(page, "html.parser")
            for a in soup.find_all("a", href=True):
                label = norm_space(a.get_text(" ")) + " " + a["href"]
                if CAREER_LINK_RE.search(label):
                    u = clean_url(final, a["href"])
                    if u and same_site(u, self.home) and not SKIP_EXT.search(u):
                        cands.append(u)
        if res and not any(CAREER_LINK_RE.search(c) for c in cands):
            # Homepage menus are often JS-built; fall back to common paths.
            for p in COMMON_CAREER_PATHS:
                u = f"{self.home}/{p}"
                time.sleep(REQUEST_GAP / 2)
                r = self.f.get_html(u)
                if r:
                    self.status.reachable = True
                    cands.append(r[0])
                    if len(cands) >= 3:
                        break
        out, seen = [], set()
        for c in cands:
            if c not in seen:
                seen.add(c)
                out.append(c)
        return out[:8]

    # ---- scanning -------------------------------------------------------- #
    def add_job(self, title: str, dept: str, url: str, source: str, context: str):
        title = norm_space(title)[:220]
        dl_text, dl = find_deadline(context)
        job = Job(self.name, title, dept, url, source, dl_text,
                  dl.isoformat() if dl else "",
                  ("expired" if dl and dl < dt.date.today() else "open" if dl else "unknown"),
                  norm_space(context)[:400])
        job.key = job.make_key()
        job._context = context  # full text, used for requirement extraction
        if job.key not in self.jobs:
            self.jobs[job.key] = job
        elif len(title) < len(self.jobs[job.key].title):
            self.jobs[job.key].title = title  # keep the shorter, cleaner title

    def enrich_requirements(self, have_masters: bool):
        """Read the posting's own page/PDF (if not already the scanned text) and
        extract degree, CGPA and experience requirements."""
        cache: dict[str, str] = {}
        for job in self.jobs.values():
            text = getattr(job, "_context", "")
            req = analyze_requirements(text)
            sal = parse_salary(text)
            if not (req["masters"] or req["phd"]) and job.url != job.source_page:
                if job.url not in cache:
                    time.sleep(REQUEST_GAP)
                    if PDF_EXT.search(job.url):
                        cache[job.url] = self.f.get_pdf_text(job.url)
                    elif IMG_EXT.search(job.url):
                        cache[job.url] = self.f.get_image_text(job.url)
                    else:
                        res = self.f.get_html(job.url)
                        cache[job.url] = BeautifulSoup(res[1], "html.parser").get_text(" ") if res else ""
                full = cache[job.url]
                if full:
                    req = analyze_requirements(full)
                    if not sal.found:
                        sal = parse_salary(full)
                    if not job.deadline:
                        dl_text, dl = find_deadline(norm_space(full))
                        if dl_text:
                            job.deadline_text = dl_text
                            job.deadline = dl.isoformat() if dl else ""
                            job.status = "expired" if dl and dl < dt.date.today() else "open" if dl else "unknown"
            job.masters = req["masters"]
            job.salary_listed, job.salary_note = sal.listed, sal.note
            job.salary_min_bdt, job.salary_max_bdt = sal.min_bdt, sal.max_bdt
            job.salary_source = "posting" if sal.found else "none"
            job.requirements = requirements_summary(req) or "not stated on page — check circular"
            warns = []
            if not have_masters and req["masters"] == "required":
                warns.append("Requires a Master's degree (you don't have one)")
            if req["phd"] == "required":
                warns.append("Requires a PhD")
            job.warning = "; ".join(warns)

    def scan_document_text(self, text: str, url: str, source: str, title_hint: str = "",
                           trusted: bool = False):
        """Scan a full detail page / PDF / OCR text for matching postings.
        trusted=True for career pages themselves, which need no hiring wording."""
        text = norm_space(text)
        if DIRECTORY_URL_RE.search(url) or not find_position(text):
            return False
        if not trusted and not HIRING_RE.search(text):
            return False
        found = False
        for m in iter_positions(text):
            window = text[max(0, m.start() - 300): m.end() + 300]
            dept = has_department(window)
            if dept:
                title = title_hint or window[max(0, m.start() - max(0, m.start() - 300) - 80):][:160]
                self.add_job(title or "Lecturer", dept, url, source, text[:12000])
                found = True
                break
        return found

    def scan_page(self, url: str, depth: int, queue: list[tuple[str, int]]):
        if url in self.visited or len(self.visited) >= MAX_PAGES_PER_SITE:
            return
        self.visited.add(url)
        time.sleep(REQUEST_GAP)

        if PDF_EXT.search(url):
            txt = self.f.get_pdf_text(url)
            self.status.pages_scanned += 1
            if txt:
                self.scan_document_text(txt, url, url, title_hint=self._title_from_text(txt))
            return
        if IMG_EXT.search(url):
            txt = self.f.get_image_text(url)
            self.status.pages_scanned += 1
            if txt:
                self.scan_document_text(txt, url, url, title_hint=self._title_from_text(txt))
            return

        res = self.f.get_html(url)
        if not res:
            return
        final, page = res
        self.status.pages_scanned += 1
        if depth == 0:
            self._allow(final)  # a career URL may redirect to another host
        if DIRECTORY_URL_RE.search(final):
            return  # staff directory / profile / committee page
        soup = BeautifulSoup(page, "html.parser")
        page_title = norm_space(soup.title.get_text()) if soup.title else ""
        imgs = [clean_url(final, i.get("src", "")) for i in soup.find_all("img")]

        units = list(text_units(soup))  # also strips nav/footer from soup
        page_text = norm_space(soup.get_text(" "))
        hiring_page = bool(HIRING_RE.search(page_title + " " + page_text)) or depth == 0

        unit_hit = False
        follow: list[str] = []
        for text, href, el in units:
            link = clean_url(final, href) if href else None
            pos = find_position(text)
            if pos and PERSON_ROW_RE.search(text) and not HIRING_RE.search(text):
                pos = None  # a person's name + "Lecturer": staff list row
            dept = has_department(text) if pos and hiring_page else None
            if pos and dept:
                unit_hit = True
                self.add_job(text[:220], dept, link or final, final, text)
                continue
            # Lecturer mentioned but dept is on the detail page, or a general
            # faculty circular -> follow the link and check there.
            if link and (pos or FACULTY_CIRCULAR_RE.search(text) or FOLLOW_LINK_RE.search(text + " " + (href or ""))):
                if self.in_scope(link) or PDF_EXT.search(link):
                    if not SKIP_EXT.search(link):
                        follow.append(link)

        # The page itself may be one posting (detail page).
        if not unit_hit:
            self.scan_document_text(page_text, final, final, title_hint=page_title,
                                    trusted=depth == 0)

        if self.f.ocr:
            for im in imgs:
                if im and (CAREER_LINK_RE.search(im) or FOLLOW_LINK_RE.search(im)):
                    follow.append(im)

        if depth < 2:
            for link in follow:
                if link not in self.visited:
                    queue.append((link, depth + 1))

    @staticmethod
    def _title_from_text(text: str) -> str:
        for line in text.splitlines():
            line = norm_space(line)
            if find_position(line) and len(line) < 200:
                return line
        return ""

    def run(self) -> tuple[list[Job], SiteStatus]:
        try:
            pages = self.discover_career_pages()
            self.status.career_pages = pages
            if not self.status.reachable and not pages:
                self.status.note = "homepage unreachable - check URL in universities.csv"
                return [], self.status
            if not pages:
                self.status.note = "no career page found - add one in the career_urls column"
            queue = [(p, 0) for p in pages]
            while queue and len(self.visited) < MAX_PAGES_PER_SITE:
                url, depth = queue.pop(0)
                self.scan_page(url, depth, queue)
            if self.status.pages_scanned and not self.status.reachable:
                # Homepage blocked (e.g. Cloudflare) but the career pages worked.
                self.status.reachable = True
                self.status.note = "homepage blocked; career_urls scanned"
            self.enrich_requirements(self.have_masters)
        except Exception as e:  # noqa: BLE001 - one bad site must not stop the run
            self.status.note = f"error: {e!r}"[:200]
            log.exception("crawler crashed for %s", self.name)
        self.status.matches = len(self.jobs)
        return list(self.jobs.values()), self.status


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #
def load_universities(path: Path, only: list[str]) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("homepage", "").strip()]
    if only:
        rows = [r for r in rows if any(o.lower() in r["name"].lower() for o in only)]
    return rows


CSV_COLS = ["is_new", "university", "title", "department_hint", "warning", "requirements", "masters",
            "salary_listed", "salary_min_bdt", "salary_max_bdt", "salary_source", "salary_note",
            "status", "deadline", "deadline_text", "first_seen", "url", "source_page", "snippet"]


def write_csv(path: Path, jobs: list[Job]):
    _write_csv(path, jobs, CSV_COLS)


def req_cell(j: Job) -> str:
    e = html.escape
    w = f'<span class="warn">⚠ {e(j.warning)}</span>' if j.warning else ""
    cls = {"preferred": "pref", "alternative": "okreq"}.get(j.masters, "")
    return f'{w}<span class="req {cls}">{e(j.requirements)}</span>'


def write_html(path: Path, jobs: list[Job], statuses: list[SiteStatus], started: dt.datetime):
    e = html.escape
    new_n = sum(j.is_new for j in jobs)
    open_n = sum(j.status != "expired" for j in jobs)
    rows = []
    for j in jobs:
        badge = '<span class="new">NEW</span>' if j.is_new else ""
        st = {"open": "ok", "expired": "bad", "unknown": "unk"}[j.status]
        rows.append(
            f'<tr class="{ "expired" if j.status == "expired" else "" }">'
            f"<td>{badge}</td><td>{e(j.university)}</td>"
            f'<td><a href="{e(j.url)}" target="_blank" rel="noopener">{e(j.title)}</a>'
            f'<div class="snip">{e(j.snippet[:260])}</div></td>'
            f"<td>{e(j.department_hint)}</td>"
            f'<td>{req_cell(j)}</td>'
            f'<td data-v="{salary_sort_value(j.salary_min_bdt)}">'
            f'{salary_cell(j.salary_listed, j.salary_min_bdt, j.salary_max_bdt, j.salary_source, j.salary_note)}</td>'
            f'<td data-v="{e(j.deadline or "9999")}">{e(j.deadline or j.deadline_text or "—")}</td>'
            f'<td><span class="st {st}">{e(j.status)}</span></td>'
            f"<td>{e(j.first_seen)}</td></tr>"
        )
    srows = []
    for s in statuses:
        cls = "bad" if not s.reachable else ("unk" if not s.career_pages else "ok")
        pages = "<br>".join(f'<a href="{e(p)}" target="_blank">{e(p)}</a>' for p in s.career_pages[:4])
        srows.append(f'<tr><td>{e(s.university)}</td><td><span class="st {cls}">'
                     f'{"reachable" if s.reachable else "unreachable"}</span></td>'
                     f"<td>{s.pages_scanned}</td><td>{s.matches}</td><td class='small'>{pages}</td>"
                     f"<td class='small'>{e(s.note)}</td></tr>")
    render_report(
        path,
        page_title=f"Lecturer Scout — {started:%d %b %Y}",
        heading="Lecturer openings — CSE / CS / SWE / IT at private universities",
        subtitle=f"Run {started:%d %B %Y, %H:%M} · {len(statuses)} universities checked",
        kpis=[(len(jobs), "matching postings"), (new_n, "new since last run"), (open_n, "not expired"),
              (sum(bool(j.warning) for j in jobs), "need a Master's / PhD"),
              (sum(not s.reachable for s in statuses), "sites unreachable")],
        search_placeholder="Filter by university, title, department…",
        filters=[Filter("hideExp", "Hide expired", ".expired", "hide", checked=True),
                 Filter("onlyNew", "Only new", ".new", "only"),
                 Filter("noWarn", "Hide postings that need a Master's", ".warn", "hide")],
        columns=["", "University", "Posting", "Dept match", "Minimum requirements", "Salary",
                 "Deadline", "Status", "First seen"],
        rows=rows,
        empty_message="No matching postings found this run.",
        coverage_summary=f"Site coverage ({len(statuses)} universities)",
        coverage_columns=["University", "Site", "Pages", "Matches", "Career pages used", "Note"],
        coverage_rows=srows,
    )


# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m lecturer_scout", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default=str(HERE / "universities.csv"), help="CSV of universities")
    ap.add_argument("--out", default=str(ROOT / "output" / "lecturer"), help="output folder")
    ap.add_argument("--only", default="", help="comma-separated name substrings to crawl")
    ap.add_argument("--workers", type=int, default=8, help="universities crawled in parallel")
    ap.add_argument("--render", action="store_true", help="render JS-heavy pages with Playwright")
    ap.add_argument("--ocr", action="store_true", help="OCR image/scanned circulars (Tesseract)")
    ap.add_argument("--ignore-robots", action="store_true", help="do not consult robots.txt")
    ap.add_argument("--open", action="store_true", help="open report.html when done")
    ap.add_argument("--have-masters", action="store_true", help="stop warning about Master's requirements")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "pypdf"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    started = dt.datetime.now()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    unis = load_universities(Path(a.list), [s.strip() for s in a.only.split(",") if s.strip()])
    if not unis:
        sys.exit("No universities to crawl - check --list / --only")
    fetcher = Fetcher(UA, PRODUCT_TOKEN, render=a.render, ocr=a.ocr, respect_robots=not a.ignore_robots)
    if a.render:
        a.workers = min(a.workers, 3)

    all_jobs: list[Job] = []
    statuses: list[SiteStatus] = []
    log.info("Crawling %d universities with %d workers…", len(unis), a.workers)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futs = {}
        for u in unis:
            extra = [x.strip() for x in re.split(r"[;|\s]+", u.get("career_urls", "") or "") if x.strip()]
            futs[pool.submit(UniversityCrawler(fetcher, u["name"].strip(), u["homepage"].strip(), extra, a.have_masters).run)] = u["name"]
        for fut in as_completed(futs):
            jobs, st = fut.result()
            all_jobs.extend(jobs)
            statuses.append(st)
            log.info("%-60s %s  pages=%-3d matches=%d %s", st.university[:60],
                     "OK " if st.reachable else "DOWN", st.pages_scanned, st.matches, st.note)

    # NEW detection against earlier runs
    seen_path = out / "seen.json"
    seen = load_seen(seen_path)
    today = started.date().isoformat()
    mark_new(all_jobs, seen, today, key_of=lambda j: j.key,
             record_of=lambda j: {"university": j.university, "title": j.title, "url": j.url})
    save_seen(seen_path, seen)

    order = {"open": 0, "unknown": 1, "expired": 2}
    all_jobs.sort(key=lambda j: (not j.is_new, order[j.status], j.deadline or "9999", j.university))
    statuses.sort(key=lambda s: (s.reachable, s.university))

    write_csv(out / "jobs.csv", all_jobs)
    write_csv(out / "new_jobs.csv", [j for j in all_jobs if j.is_new])
    write_rows(out / "site_status.csv",
               ["university", "homepage", "reachable", "pages_scanned", "matches", "career_pages", "note"],
               [[s.university, s.homepage, s.reachable, s.pages_scanned, s.matches, " ".join(s.career_pages), s.note]
                for s in statuses])
    write_html(out / "report.html", all_jobs, statuses, started)
    write_history(out, started, all_jobs, CSV_COLS)

    new_n = sum(j.is_new for j in all_jobs)
    log.info("Done in %.0fs: %d postings (%d new). Report: %s",
             (dt.datetime.now() - started).total_seconds(), len(all_jobs), new_n, out / "report.html")
    if a.open:
        webbrowser.open((out / "report.html").resolve().as_uri())
    return new_n


if __name__ == "__main__":
    main()
