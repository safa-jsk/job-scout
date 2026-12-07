"""The normalised posting every source (ATS adapter or HTML crawler) produces."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from common.text import norm_space


@dataclass
class Posting:
    company: str
    category: str
    title: str
    url: str
    source: str                 # lever / greenhouse / workable / smartrecruiters / recruitee / workday /
                                # "careers page" / "careers page (PDF)" / "careers page (image)"
    location: str = ""          # as the posting states it ("Dhaka, Bangladesh", "Remote - US")
    country: str = ""           # from a structured field when there is one (name or ISO code)
    workplace: str = ""         # remote / hybrid / onsite / "" (structured field only)
    department: str = ""
    employment_type: str = ""
    posted: str = ""            # ISO date
    deadline: str = ""          # ISO date
    deadline_text: str = ""
    description: str = ""       # plain text, used by the filters (Phase 4)
    ats_job_id: str = ""
    source_page: str = ""       # listing page the posting was found on
    salary_text: str = ""       # a structured salary field, if the source has one
    extra: dict = field(default_factory=dict, repr=False)


def html_to_text(html: str, _depth: int = 0) -> str:
    """Readable plain text from an HTML fragment: block elements become line breaks."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for el in soup.find_all(["p", "li", "div", "h1", "h2", "h3", "h4", "h5", "tr", "ul", "ol"]):
        el.insert_before("\n")
    lines = [norm_space(x) for x in soup.get_text().splitlines()]
    text = "\n".join(x for x in lines if x)
    # Double-escaped HTML ('&lt;br&gt;' in JSON-LD) comes out as literal tags: unwrap once more.
    if _depth < 1 and re.search(r"</?(?:br|p|li|strong|div|ul|span)\b[^>]*>", text, re.I):
        return html_to_text(text, _depth + 1)
    return text


def iso_date(value) -> str:
    """ISO date from an ISO datetime string, a 'YYYY-MM-DD…' prefix or epoch milliseconds."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value / 1000, tz=dt.timezone.utc).date().isoformat()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(value))
    return m.group(1) if m else ""


def relative_posted(text: str, today: dt.date | None = None) -> str:
    """Workday's 'Posted Today' / 'Posted Yesterday' / 'Posted 12 Days Ago' / '30+ Days Ago'."""
    today = today or dt.date.today()
    t = (text or "").lower()
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - dt.timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s+days?\s+ago", t)
    return (today - dt.timedelta(days=int(m.group(1)))).isoformat() if m else ""
