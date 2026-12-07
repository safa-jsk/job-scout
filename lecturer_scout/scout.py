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
import io
import json
import logging
import os
import re
import sys
import time
import urllib.robotparser
import warnings
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

try:
    from dateutil import parser as dateparser
except ImportError:  # optional
    dateparser = None

try:
    from pypdf import PdfReader
except ImportError:  # optional
    PdfReader = None

HERE = Path(__file__).resolve().parent   # lecturer_scout/ package folder
ROOT = HERE.parent                        # repo root (tessdata/, output/)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 LecturerScout/1.0")
TIMEOUT = 25
MAX_PAGES_PER_SITE = 30
MAX_PDF_BYTES = 15 * 1024 * 1024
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
# Department keywords. Long phrases are case-insensitive; acronyms are case-sensitive
# so that the English word "it" does not match "IT".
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
# Words that make "SE"/"AI"/"DS"/"CS" etc. acronyms trustworthy only near a dept context.
WEAK_ACRONYMS = {"SE", "AI", "DS", "CS", "IT", "CEN", "AIDS", "IIT"}
DEPT_CONTEXT_RE = re.compile(r"department|dept|faculty|school|program|discipline|বিভাগ", re.I)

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
SKIP_EXT = re.compile(r"\.(?:zip|rar|docx?|xlsx?|pptx?|mp4|mp3|avi|css|js|ico|svg)(?:\?|$)", re.I)
IMG_EXT = re.compile(r"\.(?:jpe?g|png|webp|gif)(?:\?|$)", re.I)
PDF_EXT = re.compile(r"\.pdf(?:\?|$)", re.I)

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


# --------------------------------------------------------------------------- #
# Minimum-requirement extraction
# --------------------------------------------------------------------------- #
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


def has_department(text: str) -> str | None:
    """Return the department keyword found in text, or None."""
    m = DEPT_PHRASES_RE.search(text)
    if m:
        return m.group(0)
    for m in DEPT_ACRONYM_RE.finditer(text):
        tok = m.group(0)
        if tok not in WEAK_ACRONYMS:
            return tok
        window = text[max(0, m.start() - 60): m.end() + 60]
        if DEPT_CONTEXT_RE.search(window) or POSITION_RE.search(window):
            return tok
    return None


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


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
    first_seen: str = ""
    is_new: bool = False
    key: str = ""

    def make_key(self) -> str:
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
# Fetching
# --------------------------------------------------------------------------- #
class Fetcher:
    def __init__(self, render: bool = False, ocr: bool = False, respect_robots: bool = True):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept-Language": "en,bn;q=0.8"})
        self.render = render
        self.ocr = ocr
        self.respect_robots = respect_robots
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._pw = None
        self._browser = None
        if render:
            try:
                from playwright.sync_api import sync_playwright  # noqa: F401
            except ImportError:
                log.warning("--render needs `pip install playwright && playwright install chromium`; ignoring")
                self.render = False
        self.ocr_lang = "eng"
        self.ocr_config = ""
        if ocr:
            self.ocr = self._setup_ocr()

    def _setup_ocr(self) -> bool:
        """Find Tesseract (it is often installed but not on PATH) and pick languages.
        A project-local ./tessdata folder (eng + ben) is used when present."""
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
        except ImportError:
            log.warning("--ocr needs `pip install pytesseract pillow pypdfium2`; ignoring")
            return False
        import shutil
        cmd = shutil.which("tesseract")
        if not cmd:
            for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                      r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                      os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
                if os.path.exists(p):
                    cmd = p
                    break
        if not cmd:
            log.warning("--ocr: Tesseract not found (install it from "
                        "https://github.com/UB-Mannheim/tesseract/wiki); ignoring")
            return False
        pytesseract.pytesseract.tesseract_cmd = cmd
        local = ROOT / "tessdata"
        if local.is_dir():
            # Env var, not --tessdata-dir: pytesseract mangles quoted paths on Windows.
            os.environ["TESSDATA_PREFIX"] = str(local)
        try:
            langs = set(pytesseract.get_languages(config=self.ocr_config))
        except Exception as e:  # noqa: BLE001
            log.warning("--ocr: Tesseract failed to start (%s); ignoring", e)
            return False
        self.ocr_lang = "+".join(l for l in ("eng", "ben") if l in langs) or "eng"
        log.info("OCR enabled: %s, languages %s", cmd, self.ocr_lang)
        return True

    def _ocr_image(self, img) -> str:
        import pytesseract
        return pytesseract.image_to_string(img, lang=self.ocr_lang, config=self.ocr_config)

    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.session.get(root + "/robots.txt", timeout=10, verify=False)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[root] = rp
                else:
                    self._robots[root] = None
            except requests.RequestException:
                self._robots[root] = None
        rp = self._robots[root]
        return True if rp is None else rp.can_fetch(UA, url)

    def get(self, url: str) -> requests.Response | None:
        """GET with retries. Many BD university sites have broken TLS chains, so
        we retry without certificate verification (read-only public pages)."""
        if not self.allowed(url):
            log.debug("robots.txt disallows %s", url)
            return None
        for attempt in range(2):
            for verify in (True, False):
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        r = self.session.get(url, timeout=TIMEOUT, verify=verify, allow_redirects=True)
                    if r.status_code >= 400:
                        log.debug("HTTP %s for %s", r.status_code, url)
                        return None
                    return r
                except requests.exceptions.SSLError:
                    continue
                except requests.RequestException as e:
                    log.debug("fetch error %s: %s", url, e)
                    break
            time.sleep(1.5 * (attempt + 1))
        return None

    def get_html(self, url: str) -> tuple[str, str] | None:
        """Return (final_url, html)."""
        r = self.get(url)
        if r is None:
            return None
        ctype = r.headers.get("content-type", "")
        if "html" not in ctype and "xml" not in ctype and ctype:
            return None
        text = r.text
        final = r.url
        spa_route = "#/" in url or "#!/" in url
        if spa_route:
            final = url  # requests drops the #/route; the browser needs it
        if self.render and (spa_route or self._needs_render(text)):
            rendered = self._render(final)
            if rendered:
                text = rendered
        return final, text

    @staticmethod
    def _needs_render(html: str) -> bool:
        """True for pages whose content/links are built by JavaScript: little visible
        text or almost no links once <script>/<style> are removed."""
        soup = BeautifulSoup(html, "html.parser")
        for t in soup(["script", "style", "noscript", "template"]):
            t.decompose()
        visible = len(soup.get_text(" ", strip=True))
        links = len(soup.find_all("a", href=True))
        return visible < 400 or links < 5

    def _render(self, url: str) -> str | None:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                b = pw.chromium.launch()
                try:
                    pg = b.new_page(user_agent=UA, ignore_https_errors=True)
                    # "networkidle" never fires on sites with constant analytics
                    # traffic, so wait for load and then give scripts a moment.
                    pg.goto(url, timeout=45000, wait_until="load")
                    try:
                        pg.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:  # noqa: BLE001 - busy page; use what has rendered
                        pass
                    pg.wait_for_timeout(1500)
                    return pg.content()
                finally:
                    b.close()
        except Exception as e:  # noqa: BLE001
            log.debug("render failed %s: %s", url, e)
            return None

    def get_pdf_text(self, url: str) -> str:
        if PdfReader is None:
            return ""
        r = self.get(url)
        if r is None or len(r.content) > MAX_PDF_BYTES:
            return ""
        try:
            reader = PdfReader(io.BytesIO(r.content))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:15])
        except Exception as e:  # noqa: BLE001
            log.debug("pdf parse failed %s: %s", url, e)
            return ""
        if len(text.strip()) < 40 and self.ocr:
            text = self._ocr_pdf(r.content) or text
        return text

    def _ocr_pdf(self, data: bytes) -> str:
        """OCR the first 4 pages of a scanned PDF. Uses pypdfium2 (pip only, no
        Poppler needed); falls back to pdf2image if that is what's installed."""
        try:
            try:
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(data)
                pages = [doc[i].render(scale=200 / 72).to_pil() for i in range(min(4, len(doc)))]
            except ImportError:
                from pdf2image import convert_from_bytes
                pages = convert_from_bytes(data, dpi=200, first_page=1, last_page=4)
            return "\n".join(self._ocr_image(p) for p in pages)
        except Exception as e:  # noqa: BLE001
            log.debug("pdf ocr failed: %s", e)
            return ""

    def get_image_text(self, url: str) -> str:
        if not self.ocr:
            return ""
        r = self.get(url)
        if r is None or len(r.content) > MAX_PDF_BYTES:
            return ""
        try:
            from PIL import Image
            return self._ocr_image(Image.open(io.BytesIO(r.content)))
        except Exception as e:  # noqa: BLE001
            log.debug("image ocr failed %s: %s", url, e)
            return ""


# --------------------------------------------------------------------------- #
# Crawling one university
# --------------------------------------------------------------------------- #
def same_site(url: str, home: str) -> bool:
    a = urlparse(url).netloc.lower().removeprefix("www.")
    b = urlparse(home).netloc.lower().removeprefix("www.")
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def clean_url(base: str, href: str) -> str | None:
    if not href or href.startswith(("mailto:", "tel:", "javascript:")):
        return None
    if href.startswith("#") and not href.startswith(("#/", "#!/")):
        return None  # in-page anchor (but keep SPA hash routes)
    u, frag = urldefrag(urljoin(base, href.strip()))
    if frag.startswith(("/", "!/")):
        u += "#" + frag  # SPA hash route (e.g. career.bracu.ac.bd/#/jobs-details/249)
    return u if u.startswith("http") else None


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
                    if not job.deadline:
                        dl_text, dl = find_deadline(norm_space(full))
                        if dl_text:
                            job.deadline_text = dl_text
                            job.deadline = dl.isoformat() if dl else ""
                            job.status = "expired" if dl and dl < dt.date.today() else "open" if dl else "unknown"
            job.masters = req["masters"]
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


def load_seen(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def write_csv(path: Path, jobs: list[Job]):
    cols = ["is_new", "university", "title", "department_hint", "warning", "requirements", "masters",
            "status", "deadline", "deadline_text", "first_seen", "url", "source_page", "snippet"]
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for j in jobs:
            w.writerow(asdict(j))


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
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lecturer Scout — {started:%d %b %Y}</title>
<style>
:root{{--fg:#1c2330;--mut:#5d6878;--bd:#e3e7ee;--bg:#f7f8fb;--acc:#1f5fbf}}
*{{box-sizing:border-box}}body{{font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg);margin:0;padding:28px}}
h1{{margin:0 0 4px;font-size:22px}}.sub{{color:var(--mut);margin-bottom:18px}}
.kpis{{display:flex;gap:12px;margin:0 0 18px;flex-wrap:wrap}}.kpi{{background:#fff;border:1px solid var(--bd);border-radius:10px;padding:10px 16px}}
.kpi b{{display:block;font-size:22px}}.kpi span{{color:var(--mut);font-size:12px}}
.bar{{display:flex;gap:10px;margin-bottom:10px;flex-wrap:wrap;align-items:center}}
input[type=search]{{padding:8px 10px;border:1px solid var(--bd);border-radius:8px;min-width:280px}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--bd);border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:9px 10px;border-bottom:1px solid var(--bd);vertical-align:top}}
th{{background:#eef1f6;cursor:pointer;font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--mut)}}
a{{color:var(--acc);text-decoration:none}}a:hover{{text-decoration:underline}}
.snip{{color:var(--mut);font-size:12px;margin-top:3px}}.small{{font-size:12px;word-break:break-all}}
.new{{background:#d9480f;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px;font-weight:600}}
.st{{border-radius:20px;padding:1px 8px;font-size:12px}}.ok{{background:#e3f5e8;color:#1b7a3a}}.bad{{background:#fde8e8;color:#b42318}}.unk{{background:#eef1f6;color:var(--mut)}}
td[data-v]{{white-space:nowrap}}tr.expired td{{opacity:.55}}.warn{{display:block;background:#fff4e5;color:#9a4b00;border:1px solid #f5c98a;border-radius:6px;padding:2px 7px;font-size:12px;font-weight:600;margin-bottom:4px}}.req{{font-size:12px}}.pref{{color:#9a6b00}}.okreq{{color:#1b7a3a}}details{{margin-top:26px}}summary{{cursor:pointer;font-weight:600;margin-bottom:10px}}
</style></head><body>
<h1>Lecturer openings — CSE / CS / SWE / IT at private universities</h1>
<div class="sub">Run {started:%d %B %Y, %H:%M} · {len(statuses)} universities checked</div>
<div class="kpis"><div class="kpi"><b>{len(jobs)}</b><span>matching postings</span></div>
<div class="kpi"><b>{new_n}</b><span>new since last run</span></div>
<div class="kpi"><b>{open_n}</b><span>not expired</span></div>
<div class="kpi"><b>{sum(bool(j.warning) for j in jobs)}</b><span>need a Master's / PhD</span></div>
<div class="kpi"><b>{sum(not s.reachable for s in statuses)}</b><span>sites unreachable</span></div></div>
<div class="bar"><input type="search" id="q" placeholder="Filter by university, title, department…">
<label><input type="checkbox" id="hideExp" checked> Hide expired</label>
<label><input type="checkbox" id="onlyNew"> Only new</label>
<label><input type="checkbox" id="noWarn"> Hide postings that need a Master's</label></div>
<table id="jobs"><thead><tr><th></th><th>University</th><th>Posting</th><th>Dept match</th><th>Minimum requirements</th><th>Deadline</th><th>Status</th><th>First seen</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan=8>No matching postings found this run.</td></tr>'}</tbody></table>
<details><summary>Site coverage ({len(statuses)} universities)</summary>
<table><thead><tr><th>University</th><th>Site</th><th>Pages</th><th>Matches</th><th>Career pages used</th><th>Note</th></tr></thead>
<tbody>{''.join(srows)}</tbody></table></details>
<script>
const q=document.getElementById('q'),he=document.getElementById('hideExp'),on=document.getElementById('onlyNew'),nw=document.getElementById('noWarn');
function f(){{const s=q.value.toLowerCase();document.querySelectorAll('#jobs tbody tr').forEach(r=>{{
 const ok=r.textContent.toLowerCase().includes(s)&&!(he.checked&&r.classList.contains('expired'))&&!(on.checked&&!r.querySelector('.new'))&&!(nw.checked&&r.querySelector('.warn'));
 r.style.display=ok?'':'none';}});}}
[q,he,on,nw].forEach(x=>x.addEventListener('input',f));f();
document.querySelectorAll('#jobs th').forEach((th,i)=>th.addEventListener('click',()=>{{
 const tb=th.closest('table').tBodies[0],rs=[...tb.rows],asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
 const v=r=>(r.cells[i]?.dataset.v||r.cells[i]?.textContent||'').trim().toLowerCase();
 rs.sort((a,b)=>asc?v(a).localeCompare(v(b)):v(b).localeCompare(v(a)));rs.forEach(r=>tb.appendChild(r));}}));
</script></body></html>"""
    path.write_text(doc, encoding="utf-8")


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
    fetcher = Fetcher(render=a.render, ocr=a.ocr, respect_robots=not a.ignore_robots)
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
    for j in all_jobs:
        if j.key in seen:
            j.first_seen = seen[j.key]["first_seen"]
        else:
            j.first_seen = today
            j.is_new = True
            seen[j.key] = {"first_seen": today, "university": j.university, "title": j.title, "url": j.url}
    seen_path.write_text(json.dumps(seen, indent=1, ensure_ascii=False), encoding="utf-8")

    order = {"open": 0, "unknown": 1, "expired": 2}
    all_jobs.sort(key=lambda j: (not j.is_new, order[j.status], j.deadline or "9999", j.university))
    statuses.sort(key=lambda s: (s.reachable, s.university))

    write_csv(out / "jobs.csv", all_jobs)
    write_csv(out / "new_jobs.csv", [j for j in all_jobs if j.is_new])
    with (out / "site_status.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["university", "homepage", "reachable", "pages_scanned", "matches", "career_pages", "note"])
        for s in statuses:
            w.writerow([s.university, s.homepage, s.reachable, s.pages_scanned, s.matches, " ".join(s.career_pages), s.note])
    write_html(out / "report.html", all_jobs, statuses, started)
    dated = out / "history"
    dated.mkdir(exist_ok=True)
    write_csv(dated / f"jobs_{started:%Y-%m-%d}.csv", all_jobs)

    new_n = sum(j.is_new for j in all_jobs)
    log.info("Done in %.0fs: %d postings (%d new). Report: %s",
             (dt.datetime.now() - started).total_seconds(), len(all_jobs), new_n, out / "report.html")
    if a.open:
        webbrowser.open((out / "report.html").resolve().as_uri())
    return new_n


if __name__ == "__main__":
    main()
