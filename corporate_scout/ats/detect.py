"""Find which applicant-tracking system (ATS) a careers page uses, from its links, iframe /
script sources and inline JSON. Also: careers-link discovery, "email your CV" pages and Dhaka
address evidence. Pure functions over HTML text, so they are tested offline."""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

# Supported: a JSON/XML endpoint is read in Phase 3.
SUPPORTED = ("lever", "greenhouse", "workable", "smartrecruiters", "recruitee", "workday",
             "personio", "bamboohr", "breezy", "teamtailor")
# Detected and logged only: read with --render as HTML, or not at all.
RENDER_ONLY = ("successfactors", "taleo", "oracle", "avature", "eightfold", "icims", "zoho")
# Hosted job boards with server-rendered pages but no public JSON: crawled as HTML from the
# board's own URL (the careers_url).
HTML_BOARDS = ("freshteam", "trakstar", "hrythmic", "googleforms")

_SUB = r"([a-z0-9][a-z0-9-]*)"
_NOT_TENANT = {"www", "apply", "jobs", "careers", "help", "resources", "support", "api", "app",
               "boards", "job-boards", "static", "cdn", "assets", "blog", "embed", "widgets", "status"}

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("lever", re.compile(r"(?:jobs(?:\.eu)?\.lever\.co|api(?:\.eu)?\.lever\.co/v0/postings)/([A-Za-z0-9_.-]+)", re.I)),
    ("greenhouse", re.compile(
        r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)|"
        r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)", re.I)),
    ("workable", re.compile(
        r"apply\.workable\.com/(?:api/v\d+/(?:widget/)?accounts/)?([A-Za-z0-9_-]+)|"
        rf"(?<![\w.-]){_SUB}\.workable\.com", re.I)),
    ("smartrecruiters", re.compile(
        r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)|"
        r"api\.smartrecruiters\.com/v1/companies/([A-Za-z0-9_-]+)", re.I)),
    ("recruitee", re.compile(rf"(?<![\w.-]){_SUB}\.recruitee\.com", re.I)),
    ("workday", re.compile(
        r"([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:wday/cxs/[a-z0-9-]+/)?(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)", re.I)),
    ("personio", re.compile(rf"(?<![\w.-]){_SUB}\.jobs\.personio\.(?:de|com)", re.I)),
    ("bamboohr", re.compile(rf"(?<![\w.-]){_SUB}\.bamboohr\.com", re.I)),
    ("breezy", re.compile(rf"(?<![\w.-]){_SUB}\.breezy\.hr", re.I)),
    ("teamtailor", re.compile(rf"(?<![\w.-]){_SUB}\.teamtailor\.com", re.I)),
    ("successfactors", re.compile(r"(career\d*\.successfactors\.(?:com|eu)[^\s\"'<>]*|jobs\.sap\.com[^\s\"'<>]*|"
                                  r"[a-z0-9.-]+\.(?:sapsf|successfactors)\.(?:com|eu))", re.I)),
    ("taleo", re.compile(rf"(?<![\w.-]){_SUB}\.taleo\.net", re.I)),
    ("oracle", re.compile(r"([a-z0-9-]+(?:\.[a-z0-9-]+)*\.oraclecloud\.com)/hcmUI/CandidateExperience", re.I)),
    ("avature", re.compile(rf"(?<![\w.-]){_SUB}\.avature\.net", re.I)),
    ("eightfold", re.compile(rf"(?<![\w.-]){_SUB}\.eightfold\.ai", re.I)),
    ("icims", re.compile(rf"(?<![\w.-]){_SUB}\.icims\.com", re.I)),
    ("zoho", re.compile(rf"(?<![\w.-]){_SUB}\.zohorecruit\.(?:com|in|eu)", re.I)),
    ("freshteam", re.compile(rf"(?<![\w.-]){_SUB}\.freshteam\.com", re.I)),
    ("trakstar", re.compile(rf"(?<![\w.-]){_SUB}\.hire\.trakstar\.com", re.I)),
    ("hrythmic", re.compile(r"app\.hrythmic\.com/recruit/openings/company/([A-Za-z0-9_-]+)", re.I)),
    ("googleforms", re.compile(r"(docs\.google\.com/forms/[^\s\"'<>]+|forms\.gle/[A-Za-z0-9]+)", re.I)),
    ("bdjobs", re.compile(r"((?:https?://)?(?:www\.|jobs\.)?bdjobs\.com/[^\s\"'<>]*)", re.I)),
]

CAREER_LINK_RE = re.compile(
    r"career|jobs?\b|job[-_ ]?(?:opening|board|circular|list)|recruit|vacanc|join\s*(?:us|our\s+team)|"
    r"work\s*(?:with|at)\s*us|opportunit|hiring|open\s+positions|life\s+at|talent|চাকরি|নিয়োগ",
    re.I,
)
COMMON_CAREER_PATHS = ["careers", "career", "jobs", "join-us", "about/careers", "company/careers",
                       "about-us/careers", "career-opportunities", "work-with-us"]
# Links that only look like career links.
CAREER_LINK_EXCLUDE_RE = re.compile(r"career[-_ ]?(?:tips|advice|counsel)|jobseeker|job[-_ ]?seeker|"
                                    r"\.(?:pdf|jpe?g|png|docx?)(?:\?|$)", re.I)
EMAIL_CV_RE = re.compile(
    r"(?:send|email|e-mail|mail|drop|submit|forward)\s+(?:us\s+)?(?:your\s+)?(?:updated\s+|detailed\s+)?"
    r"(?:cv|resume|résumé|curriculum)[^@]{0,80}?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)|"
    r"(?:cv|resume)s?\s+(?:to|at)\s*:?\s*([\w.+-]+@[\w-]+(?:\.[\w-]+)+)",
    re.I,
)
DHAKA_RE = re.compile(
    r"\bDhaka\b|ঢাকা|\bGulshan\b|\bBanani\b|\bBaridhara\b|\bBashundhara\b|\bMohakhali\b|\bTejgaon\b|"
    r"\bKa?r?wan\s*Bazar\b|\bDhanmondi\b|\bMirpur\b|\bUttara\b|\bMotijheel\b|\bNiketan\b|\bPanthapath\b|"
    r"\bFarmgate\b|\bBadda\b|\bMohammadpur\b|\bRampura\b|\bKhilgaon\b|\bShantinagar\b|\bPaltan\b|\bAgargaon\b",
    re.I,
)


@dataclass(frozen=True)
class AtsHit:
    ats: str
    ats_id: str
    evidence: str   # the matched URL fragment

    @property
    def supported(self) -> bool:
        return self.ats in SUPPORTED


def _sources(html: str) -> str:
    """Raw HTML plus decoded attribute values (hrefs, iframe/script src, data-*), so that
    escaped JSON (`https:\\/\\/jobs.lever.co\\/x`) is matched too."""
    return html.replace("\\/", "/").replace("&amp;", "&")


def detect_ats(html: str, page_url: str = "") -> list[AtsHit]:
    """All ATS boards referenced by the page (and by its own URL), most specific first."""
    text = page_url + "\n" + _sources(html or "")
    hits: dict[tuple[str, str], AtsHit] = {}
    for ats, rx in PATTERNS:
        for m in rx.finditer(text):
            groups = [g for g in m.groups() if g]
            if not groups:
                continue
            if ats == "workday":
                tenant, wd, site = m.group(1), m.group(2), m.group(3)
                if site.lower() in ("wday", "cxs"):
                    continue
                ats_id = f"{tenant.lower()}/{wd.lower()}/{site}"
            elif ats in ("bdjobs", "successfactors", "oracle", "googleforms"):
                ats_id = groups[0]
            else:
                ats_id = groups[0]
                if ats_id.lower() in _NOT_TENANT:
                    continue
                if ats in ("recruitee", "personio", "bamboohr", "breezy", "teamtailor", "taleo",
                           "avature", "eightfold", "icims", "zoho", "workable"):
                    ats_id = ats_id.lower()
            hits.setdefault((ats, ats_id.lower()), AtsHit(ats, ats_id, m.group(0)[:160]))
    order = {a: i for i, (a, _) in enumerate(PATTERNS)}
    return sorted(hits.values(), key=lambda h: order[h.ats])


def career_links(html: str, base_url: str, clean_url) -> list[tuple[str, str]]:
    """(url, link text) for links that look like a careers / jobs page, best first."""
    soup = BeautifulSoup(html or "", "html.parser")
    out: list[tuple[int, str, str]] = []
    seen = set()
    for a in soup.find_all("a", href=True):
        label = " ".join(a.get_text(" ").split())[:80]
        href = a["href"]
        hay = label + " " + href
        if not CAREER_LINK_RE.search(hay) or CAREER_LINK_EXCLUDE_RE.search(hay):
            continue
        u = clean_url(base_url, href)
        if not u or u in seen:
            continue
        seen.add(u)
        score = 0
        short = len(label.split()) <= 3   # "Careers", "Join us"; not a sentence of marketing copy
        if short and re.search(r"\bcareers?\b", label, re.I):
            score += 3
        if re.search(r"/careers?\b|/jobs?\b", u, re.I):
            score += 2
        if short and re.search(r"open\s+positions|current\s+openings|vacanc|job\s+openings", label, re.I):
            score += 2
        if detect_ats("", u):
            score += 4
        if score == 0 and not short:
            continue   # marketing copy that merely mentions careers ("Build your career with CCNA")
        out.append((-score, u, label))
    out.sort()
    return [(u, label) for _, u, label in out]


def email_cv(text: str) -> str:
    """The address a page asks CVs to be emailed to, or ''."""
    m = EMAIL_CV_RE.search(text or "")
    return (m.group(1) or m.group(2)) if m else ""


def dhaka_evidence(text: str) -> str:
    """A short snippet showing a Dhaka address, or ''."""
    t = " ".join((text or "").split())
    m = DHAKA_RE.search(t)
    if not m:
        return ""
    return t[max(0, m.start() - 60): m.end() + 40]
