"""Crawl a company's own careers pages (HTML, PDF circulars, images with --ocr).

Order of trust on each page:
  1. schema.org JobPosting data (JSON-LD or microdata): taken as is. Failing that, job records in
     the page data of a JavaScript app (Inertia.js data-page, Next.js __NEXT_DATA__).
  2. A detail page: a job-like title (h1 / <title> / the link text that led here) AND the page
     reads like a job advert (≥ ADVERT_MIN cues: responsibilities, requirements, experience,
     apply, deadline, job type…).
  3. Inline listings on the careers page itself (accordions, cards) with a job title as their
     first line and enough advert cues.
Links whose text looks like a job title are followed (depth ≤ 2) within the company's own
sites; marketing links ("Hire Python Developers", "Our Services") are skipped, and any page
that does not read like an advert is dropped, so a "Developers" services page is not a posting.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from common.fetch import IMG_EXT, PDF_EXT, SKIP_EXT, clean_url
from common.text import find_deadline, norm_space

from .ats.detect import COMMON_CAREER_PATHS, DHAKA_RE, career_links, detect_ats
from .posting import Posting
from .structured import embedded_jobs, job_postings

log = logging.getLogger("scout.html")

MAX_PAGES_PER_COMPANY = 30
ADVERT_MIN = 3          # cues a detail page needs
INLINE_ADVERT_MIN = 3   # cues an inline listing needs

JOB_TITLE_RE = re.compile(
    r"\b(?:engineers?|developers?|programmers?|intern(?:ship)?s?|trainees?|analysts?|scientists?|officers?|"
    r"executives?|specialists?|associates?|consultants?|architects?|administrators?|admins?|designers?|"
    r"testers?|technicians?|managers?|leads?|coordinators?|assistants?|devops|sre|qa|sqa|"
    r"researchers?|instructors?|head\s+of|director|প্রকৌশলী|কর্মকর্তা)\b",
    re.I,
)
MARKETING_RE = re.compile(
    r"^\s*hire\b|\bhire\s+(?:a|an|our|dedicated|remote|top)\b|\bservices?\b|\bsolutions?\b|\bpricing\b|"
    r"\bplugin\b|\bpro\b|\bcase\s+stud|\bblog\b|\bwebinar|\bcourses?\b|\bbootcamp|\bpodcast|\bnewsletter|"
    r"\bour\s+team\b|\bmeet\s+(?:the|our)\b|\btestimonial|\bportfolio\b|\bproducts?\b",
    re.I,
)
ADVERT_CUES = [re.compile(p, re.I) for p in (
    r"responsibilit|what\s+you(?:'ll|\s+will)\s+do|your\s+role|role\s+overview|about\s+the\s+(?:role|job)",
    r"requirements?|qualifications?|who\s+you\s+are|what\s+we(?:'re|\s+are)\s+looking\s+for|must\s+have",
    r"\bexperience\b|years?\s+of",
    r"job\s+(?:type|nature|location|description|context|summary|status)|employment\s+(?:type|status)|full[\s-]?time|part[\s-]?time",
    r"\bapply\b|application|submit\s+(?:your\s+)?(?:cv|resume)",
    r"deadline|last\s+date|closing\s+date|apply\s+before",
    r"vacanc|no\.?\s+of\s+(?:positions?|vacancies)|positions?\s+available",
    r"salary|compensation|benefits|perks|remuneration",
    r"education(?:al)?\s+(?:requirements?|qualifications?)|\bbsc\b|bachelor|degree\s+in",
)]
FOLLOW_LISTING_RE = re.compile(
    r"open\s+positions|current\s+openings|job\s+openings|view\s+(?:all\s+)?(?:jobs|openings|positions)|"
    r"see\s+(?:all\s+)?(?:jobs|openings|positions)|all\s+jobs|vacancies|circulars?|job\s+circular|"
    r"browse\s+jobs|explore\s+(?:jobs|roles|opportunities)|join\s+(?:us|our\s+team)|we(?:'re|\s+are)\s+hiring",
    re.I,
)
NOISE_SELECTOR = ("nav, header, footer, script, style, noscript, "
                  "[class*=navbar], [class*=menu], [id*=menu], [class*=footer], [id*=footer], "
                  "[class*=breadcrumb], [class*=cookie], [class*=header], [id*=header]")
LOCATION_LINE_RE = re.compile(r"(?:job\s+|work\s+|office\s+)?location\s*[:\-–]\s*([^\n|•]{2,90})", re.I)
EMPLOYMENT_RE = re.compile(r"(?:job|employment)\s+(?:type|nature|status)\s*[:\-–]\s*([^\n|•]{2,40})", re.I)

# Listing cards: a job title with its short facts ('Dhaka · 3-5 Years Exp. · Apply Now') and no
# text of an advert. Kept when a card shows ≥ CARD_SIGNALS_MIN of these, or sits under an
# "Open positions" heading.
CARD_SIGNALS_MIN = 2
CARD_MAX_CHARS = 700
CARD_SIGNALS = [re.compile(p, re.I) for p in (
    r"closing\s+date|deadline|last\s+date|apply\s+before|expires?",
    r"\d\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|yrs?)\b|\bexp(?:erience)?\b|fresher|entry[\s-]level",
    r"full[\s-]?time|part[\s-]?time|\bcontract(?:ual)?\b|\binternship\b|permanent|\bremote\b|hybrid|on-?site",
    r"\bapply\b|view\s+details|see\s+details|learn\s+more|read\s+more",
    r"\bposted\b|\d+\s+days?\s+ago|vacanc|positions?\s*:",
)]
CARD_LINK_RE = re.compile(r"\bapply\b|details?|view|read\s+more|learn\s+more|see\s+more|know\s+more", re.I)
OPENINGS_HEAD_RE = re.compile(
    r"current\s+(?:job\s+)?openings|open\s+(?:positions|roles)|job\s+openings|available\s+positions|"
    r"current\s+vacancies|we(?:'re|\s+are)\s+hiring", re.I)
FORM_HOST_RE = re.compile(r"(?:^|\.)(?:forms\.gle|docs\.google\.com|forms\.office\.com|typeform\.com|jotform\.com)$", re.I)
NO_JOBS_RE = re.compile(
    r"no\s+(?:jobs?|openings?|positions?|vacanc\w*|job\s+openings)\s+(?:found|available|at\s+(?:the|this)\s+moment|right\s+now)|"
    r"(?:there\s+are\s+)?(?:currently\s+)?no\s+(?:current\s+|open\s+)?(?:openings|positions|vacancies|job\s+openings)\b|"
    r"not\s+hiring\s+(?:right\s+now|at\s+the\s+moment)", re.I)
BOT_WALL_RE = re.compile(
    r"testing\s+whether\s+you\s+are\s+a\s+human|are\s+you\s+(?:a\s+)?(?:robot|human)|verify\s+(?:that\s+)?you\s+are\s+(?:a\s+)?human|"
    r"what\s+code\s+is\s+in\s+the\s+image|request\s+rejected|access\s+denied|checking\s+your\s+browser", re.I)


def advert_score(text: str) -> int:
    return sum(1 for rx in ADVERT_CUES if rx.search(text or ""))


SENTENCE_RE = re.compile(
    r"\?|^(?:a|an|the|we|our|you|your|why|how|learning)\s|\b(?:is|are)\s+(?:hiring|being|looking)\b|"
    r"\bwe(?:'re|\s+are)\b|\blooking\s+for\b|\bcapable\b|\bto\s+lead\b|\bhire\s+in\b", re.I)


def is_job_title(text: str) -> bool:
    t = norm_space(text)
    return (bool(t) and len(t.split()) <= 14 and bool(JOB_TITLE_RE.search(t)) and not MARKETING_RE.search(t)
            and not SENTENCE_RE.search(t))


def is_card_title(text: str) -> bool:
    """Stricter, for card titles that have no advert text to back them up: 2–9 words."""
    return is_job_title(text) and 2 <= len(norm_space(text).split()) <= 9


def page_text(soup: BeautifulSoup) -> str:
    """Text with line breaks between blocks (for 'Location:' lines and deadline search)."""
    for br in soup.find_all("br"):
        br.replace_with("\n")
    raw = soup.get_text("\n")
    return "\n".join(x for x in (norm_space(l) for l in raw.splitlines()) if x)


TITLE_PREFIX_RE = re.compile(r"^(?:we(?:'re|\s+are)\s+hiring|now\s+hiring|hiring|job\s+opening|job|vacancy|"
                             r"position|career|opening)\s*[:\-–]?\s+", re.I)
TITLE_AT_RE = re.compile(r"\s+at\s+\S.*$", re.I)


def _clean_title(t: str, company: str, split: bool = True) -> str:
    """'Hiring Frontend Engineer at DSi' / 'Software Engineer | Acme Careers' → the job title.
    split=False keeps ' - UK and Ireland' parts (card titles, where they carry the place)."""
    t = norm_space(t)
    parts = [p.strip() for p in re.split(r"\s+[|–—-]\s+", t) if p.strip()]
    if split and len(parts) > 1:
        job = [p for p in parts if is_job_title(p) and company.lower()[:6] not in p.lower()]
        t = job[0] if job else parts[0]
    t = TITLE_PREFIX_RE.sub("", t)
    short = TITLE_AT_RE.sub("", t)
    if short != t and is_job_title(short):
        t = short
    return t[:200]


PLACE_RE = re.compile(
    DHAKA_RE.pattern + r"|bangladesh|remote|hybrid|on-?site|chatt?ogram|chittagong|\bctg\b|sylhet|khulna|rajshahi|"
    r"barishal|barisal|rangpur|mymensingh|cumilla|comilla|gazipur|narayanganj|savar|ashulia|tongi|division", re.I)


def split_place(title: str) -> tuple[str, str]:
    """'Project coordinator · Dhaka' -> ('Project coordinator', 'Dhaka')."""
    parts = [p.strip() for p in re.split(r"\s+[·•]\s+", title) if p.strip()]
    if len(parts) > 1 and is_job_title(parts[0]) and all(PLACE_RE.search(p) for p in parts[1:]):
        return parts[0], ", ".join(parts[1:])
    return title, ""


def link_place(a) -> str:
    """Place names that follow the title inside a job link ('… · Dhaka, Dhaka Division')."""
    frags = list(a.stripped_strings)[1:]
    parts: list[str] = []
    for fr in frags:
        if PLACE_RE.search(fr) or (parts and fr in {",", "-", "|", "·"}):
            parts.append(fr)
        elif parts:
            break
    return norm_space(" ".join(parts)).replace(" ,", ",").strip(" ,|-·")


def block_lines(el) -> list[str]:
    """An element's text as lines, without changing the tree (page_text replaces <br>)."""
    return [x for x in (norm_space(l) for l in el.get_text("\n").splitlines()) if x]


def listing_cards(soup) -> list[dict]:
    """Job cards on a listing page: {'title', 'lines', 'el', 'under_openings'}.

    The card is the largest ancestor of a job-title text that still holds only that one job
    title, is short and starts with it. Signals are counted later by the caller."""
    cards, taken = [], set()
    for node in soup.find_all(string=True):
        t = norm_space(str(node))
        if (not t or node.parent is None or node.parent.name in ("option", "title", "label", "script", "style")
                or not is_card_title(t)):
            continue
        card, el = None, node.parent
        for _ in range(6):
            if el is None or el.name in ("body", "html", "[document]"):
                break
            lines = block_lines(el)
            if (not lines or sum(len(l) for l in lines) > CARD_MAX_CHARS or lines[0] != t
                    or sum(1 for l in lines if is_job_title(l)) != 1):
                break
            card, el = el, el.parent
        if card is None or id(card) in taken:
            continue
        taken.add(id(card))
        under = False
        anc = card.parent
        for _ in range(4):
            if anc is None or anc.name in ("body", "html", "[document]"):
                break
            head = anc.find(["h1", "h2", "h3", "h4", "h5", "h6", "strong", "p", "div", "span"],
                            string=OPENINGS_HEAD_RE)
            if head is not None and len(anc.get_text(" ")) <= 4000:
                under = True
                break
            anc = anc.parent
        cards.append({"title": t, "lines": block_lines(card), "el": card, "under_openings": under})
    return cards


RATING_LINE_RE = re.compile(r"^(?:[1-5](?:\.\d)?|[1-5](?:\.\d)?\s*/\s*5|★+☆*)$")
REVIEW_CLASS_RE = re.compile(r"review|testimonial|rating|quote", re.I)


def is_review(el, lines: list[str]) -> bool:
    """Employee reviews / testimonials ('Project coordinator · Dhaka / 3.0 / Great learning…')."""
    if any(RATING_LINE_RE.match(l) for l in lines[:6]):
        return True
    for e in [el] + list(el.parents)[:3]:
        if REVIEW_CLASS_RE.search(" ".join(e.get("class") or []) + " " + (e.get("id") or "")):
            return True
    return False


def card_signals(lines: list[str]) -> int:
    """Short fact lines under the title ('Dhaka', '3-5 Years Exp.', 'Closing date: …', 'Apply Now').
    Long prose lines don't count, so a programme blurb is not a job card."""
    facts = "\n".join(l for l in lines[1:] if len(l) <= 60)
    n = sum(1 for rx in CARD_SIGNALS if rx.search(facts))
    return n + (1 if PLACE_RE.search(facts) else 0)


def link_label(a) -> str:
    """A link's job title: its first text fragment when that is a title ('Software Engineer' out of
    'Software Engineer · Banani, Dhaka · Full-time'), else its whole text."""
    first = norm_space(next(a.stripped_strings, ""))
    return first if is_job_title(first) else norm_space(a.get_text(" "))


@dataclass
class CompanyStatus:
    company: str
    category: str
    ats: str
    homepage: str
    reachable: bool = False
    scanned_ok: bool = False      # careers page / board read this run: allows closing old postings
    pages_scanned: int = 0
    postings: int = 0
    careers_pages: list[str] = field(default_factory=list)
    note: str = ""


class HtmlCrawler:
    def __init__(self, f, row: dict, max_pages: int = MAX_PAGES_PER_COMPANY):
        self.f = f
        self.row = row
        self.name = row["name"]
        self.max_pages = max_pages
        self.scopes: set[str] = set()
        for u in (row.get("homepage", ""), row.get("careers_url", "")):
            if u:
                self.scopes.add(urlparse(u).netloc.lower().removeprefix("www."))
        self.visited: set[str] = set()
        self.postings: dict[str, Posting] = {}
        self.pages_scanned = 0
        self.ats_hits = []        # ATS boards referenced by the careers pages
        self.notes: list[str] = []
        self.blocked = False      # a CAPTCHA / firewall page instead of the careers page
        self.home_ok = False      # homepage loaded (when the careers page had to be looked for)

    # ---- scope ---------------------------------------------------------- #
    def in_scope(self, url: str) -> bool:
        host = urlparse(url).netloc.lower().removeprefix("www.")
        return any(host == s or host.endswith("." + s) or s.endswith("." + host) for s in self.scopes)

    def allow_host(self, url: str):
        self.scopes.add(urlparse(url).netloc.lower().removeprefix("www."))

    # ---- discovery ------------------------------------------------------ #
    def start_pages(self) -> list[str]:
        if self.row.get("careers_url"):
            return [self.row["careers_url"]]
        home = self.f.get_html(self.row["homepage"])
        if not home:
            return []
        self.home_ok = True
        cands = [u for u, _ in career_links(home[1], home[0], clean_url) if not SKIP_EXT.search(u)][:3]
        if not cands:
            base = "{0.scheme}://{0.netloc}".format(urlparse(home[0]))
            for p in COMMON_CAREER_PATHS:
                r = self.f.get_html(f"{base}/{p}")
                if r:
                    cands.append(r[0])
                    break
        return cands

    # ---- posting creation ----------------------------------------------- #
    def _add(self, p: Posting, key: str | None = None):
        key = key or (p.url if p.url else f"{p.source_page}#{p.title.lower()}")
        if key in self.postings and len(self.postings[key].description) >= len(p.description):
            return
        self.postings[key] = p

    def _from_text(self, title: str, url: str, source: str, text: str, source_page: str) -> Posting:
        loc = LOCATION_LINE_RE.search(text)
        emp = EMPLOYMENT_RE.search(text)
        dl_text, dl = find_deadline(norm_space(text))
        return Posting(company=self.name, category=self.row.get("category", ""), title=title, url=url,
                       source=source, location=norm_space(loc.group(1)) if loc else "",
                       employment_type=norm_space(emp.group(1)) if emp else "",
                       deadline=dl.isoformat() if dl else "", deadline_text=dl_text,
                       description=text[:15000], source_page=source_page)

    # ---- scanning ------------------------------------------------------- #
    def scan(self, url: str, depth: int, queue: list, title_hint: str = "", place_hint: str = ""):
        if url in self.visited or len(self.visited) >= self.max_pages:
            return
        self.visited.add(url)
        if PDF_EXT.search(url) or IMG_EXT.search(url):
            text = self.f.get_pdf_text(url) if PDF_EXT.search(url) else self.f.get_image_text(url)
            self.pages_scanned += 1
            if text and advert_score(text) >= ADVERT_MIN:
                first = next((l for l in (norm_space(x) for x in text.splitlines()) if is_job_title(l)), "")
                title = title_hint if is_job_title(title_hint) else first
                if title:
                    kind = "careers page (PDF)" if PDF_EXT.search(url) else "careers page (image)"
                    self._add(self._from_text(_clean_title(title, self.name), url, kind, text, url))
            return
        res = self.f.get_html(url)
        if not res:
            return
        final, html = res
        self.pages_scanned += 1
        if depth == 0:
            self.allow_host(final)    # careers page may redirect to a hosted board
            self.ats_hits += [h for h in detect_ats(html, final) if h not in self.ats_hits]

        structured = job_postings(html)
        embedded = [] if structured else embedded_jobs(html)
        for sd in embedded:
            url = (clean_url(final, sd["url"]) or "") if sd["url"] else ""
            p = Posting(company=self.name, category=self.row.get("category", ""),
                        title=_clean_title(sd["title"], self.name, split=False), url=url or final,
                        source="careers page (page data)", location=sd["location"],
                        employment_type=sd["employment_type"], posted=sd["posted"], deadline=sd["deadline"],
                        description=sd["description"][:15000], salary_text=sd["salary_text"], source_page=final)
            if not p.deadline:
                dl_text, dl = find_deadline(norm_space(sd["description"]))
                p.deadline, p.deadline_text = (dl.isoformat() if dl else ""), dl_text
            self._add(p, key=None if url else f"{final}#{p.title.lower()}")
        if embedded:
            return   # the page data lists every vacancy in full; the visible page is an empty shell
        for sd in structured:
            p = Posting(company=self.name, category=self.row.get("category", ""), title=sd["title"],
                        url=final, source="careers page", location=sd["location"], country=sd["country"],
                        workplace=sd["workplace"], employment_type=sd["employment_type"], posted=sd["posted"],
                        deadline=sd["deadline"], description=sd["description"][:15000],
                        salary_text=sd["salary_text"], source_page=final)
            if not p.deadline:
                dl_text, dl = find_deadline(norm_space(sd["description"]))
                p.deadline, p.deadline_text = (dl.isoformat() if dl else ""), dl_text
            self._add(p)
        if structured and len(structured) == 1 and depth > 0:
            return   # a detail page fully described by its structured data

        soup = BeautifulSoup(html, "html.parser")
        page_title = norm_space(soup.title.get_text()) if soup.title else ""
        h1 = soup.find("h1")
        h1_text = norm_space(h1.get_text(" ")) if h1 else ""
        for el in soup.select(NOISE_SELECTOR):
            el.decompose()
        text = page_text(soup)
        if depth == 0:
            if len(text) < 800 and BOT_WALL_RE.search(text):
                self.blocked = True
                self.notes.append(f"{final} shows a CAPTCHA / firewall page to bots (not worked around)")
                return
            m = NO_JOBS_RE.search(text)
            if m and not structured:
                self.notes.append(f"careers page says '{norm_space(m.group(0))}'")

        # A detail page: one job, described on this page.
        if depth > 0 and not structured:
            # Only the <title> tag is split on ' | ' / ' - ' ('Job | Company Careers'); in an h1 or a
            # link, 'Manager – Finance & Accounts' is the whole job title.
            cands = [_clean_title(h1_text, self.name, split=False), _clean_title(title_hint, self.name, split=False),
                     _clean_title(page_title, self.name)]
            title = next((t for t in cands if is_job_title(t)), "")
            if title and advert_score(text) >= ADVERT_MIN:
                title, place = split_place(title)
                p = self._from_text(title, final, "careers page", text, final)
                p.location = p.location or place_hint or place
                self._add(p)
                return

        follow: list[tuple[str, str, str]] = []
        for a in soup.find_all("a", href=True):
            label = link_label(a)
            link = clean_url(final, a["href"])
            if not link or SKIP_EXT.search(link) or link == final:
                continue
            ok_host = self.in_scope(link) or PDF_EXT.search(link) or (depth == 0 and detect_ats("", link))
            if not ok_host:
                continue
            if is_job_title(label) or (PDF_EXT.search(link) and (is_job_title(label) or "circular" in label.lower())):
                follow.append((link, label, link_place(a)))
            elif FOLLOW_LISTING_RE.search(label) and depth == 0:
                follow.append((link, "", ""))
                if detect_ats("", link):
                    self.allow_host(link)

        # Inline listings: cards/accordions whose first line is a job title.
        if not follow or depth == 0:
            for el in soup.select("article, li, details, section, div[class*=job], div[class*=position], "
                                  "div[class*=career], div[class*=vacanc], div[class*=accordion], div[class*=card]"):
                t = page_text(el)
                if not (80 <= len(t) <= 6000):
                    continue
                first = t.splitlines()[0]
                if is_review(el, t.splitlines()):
                    continue
                if is_job_title(first) and advert_score(t) >= INLINE_ADVERT_MIN and not el.find("a", string=re.compile(re.escape(first[:40]))):
                    anchor = re.sub(r"\W+", "-", first.lower())[:60]
                    self._add(self._from_text(_clean_title(first, self.name), f"{final}#{anchor}",
                                              "careers page", t, final))

        # Listing cards (title + place / experience / deadline, no advert text) on a listing page.
        if depth == 0 or (depth == 1 and not title_hint):
            followed = {u for u, _, _ in follow}
            for c in listing_cards(soup):
                lines = c["lines"]
                if is_review(c["el"], lines):
                    continue
                if card_signals(lines) < CARD_SIGNALS_MIN and not c["under_openings"]:
                    continue
                title = _clean_title(c["title"], self.name, split=False)
                place = next((l for l in lines[1:] if PLACE_RE.search(l) and len(l) <= 60), "")
                link = self._card_link(c["el"], final)
                anchor = re.sub(r"\W+", "-", title.lower()).strip("-")[:60]
                url = link if link and not FORM_HOST_RE.search(urlparse(link).netloc) else f"{final}#{anchor}"
                if url != final and (url in self.postings or url in self.visited):
                    continue          # already read from its detail page
                p = self._from_text(title, url, "careers page (listing)", "\n".join(lines), final)
                p.location = p.location or place
                if link and link != url:
                    p.extra["apply_url"] = link
                self._add(p)
                if (link and url == link and link not in followed and link not in self.visited
                        and (depth == 0 or self.in_scope(link))):
                    follow.append((link, title, place))   # its detail page (may be another host)

        if depth < 2:
            for link, label, place in follow:
                if link not in self.visited:
                    queue.append((link, depth + 1, label, place))

    @staticmethod
    def _card_link(card, base: str) -> str:
        """The card's own link: the title link, or its Apply / Details button."""
        links = ([card] if card.name == "a" and card.get("href") else []) + card.find_all("a", href=True)
        for a in links:
            u = clean_url(base, a["href"])
            if not u or u.split("#")[0] == base.split("#")[0] or SKIP_EXT.search(u):
                continue
            if a is card or is_job_title(link_label(a)) or CARD_LINK_RE.search(a.get_text(" ")):
                return u
        return ""

    def run(self) -> tuple[list[Posting], list[str]]:
        starts = self.start_pages()
        queue = [(u, 0, "", "") for u in starts]
        while queue and len(self.visited) < self.max_pages:
            url, depth, hint, place = queue.pop(0)
            self.scan(url, depth, queue, hint, place)
        return list(self.postings.values()), starts
