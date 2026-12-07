"""schema.org JobPosting data embedded in careers pages, as JSON-LD or as microdata
(itemprop attributes). Many job boards add it for Google Jobs, and it is far more reliable than
guessing from the page layout. Also: job lists in Inertia.js / Next.js page data (embedded_jobs)."""
from __future__ import annotations

import json
import re
from html import unescape

from bs4 import BeautifulSoup

from common.text import find_deadline, norm_space

from .posting import html_to_text, iso_date


def _as_list(x):
    return x if isinstance(x, list) else [x] if x else []


def _place(loc) -> tuple[str, str]:
    """(location text, country) from a schema.org Place / PostalAddress."""
    parts, country = [], ""
    for p in _as_list(loc):
        addr = p.get("address", p) if isinstance(p, dict) else {}
        if isinstance(addr, str):
            parts.append(addr)
            continue
        c = addr.get("addressCountry", "")
        c = c.get("name", "") if isinstance(c, dict) else c
        country = country or c
        bits = [addr.get("addressLocality", ""), addr.get("addressRegion", ""), c]
        parts.append(", ".join(dict.fromkeys(b for b in bits if b)))
    return "; ".join(dict.fromkeys(x for x in parts if x)), country


def _from_ld(d: dict) -> dict:
    loc, country = _place(d.get("jobLocation"))
    if not loc and str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        loc = "Remote"
    req = d.get("applicantLocationRequirements")
    if req and not loc:
        loc = "Remote - " + ", ".join(r.get("name", "") for r in _as_list(req) if isinstance(r, dict))
    sal = d.get("baseSalary") or {}
    sal_text = ""
    if isinstance(sal, dict):
        v = sal.get("value") or {}
        if isinstance(v, dict):
            lo, hi, unit = v.get("minValue"), v.get("maxValue"), v.get("unitText", "")
            if lo or hi or v.get("value"):
                sal_text = f"Salary: {sal.get('currency', '')} {lo or v.get('value')}-{hi or lo or v.get('value')} per {unit}".strip()
    org = d.get("hiringOrganization") or {}
    return {
        "title": norm_space(d.get("title", "")),
        "description": html_to_text(d.get("description", "")),
        "location": loc,
        "country": country,
        "workplace": "remote" if str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE" else "",
        "posted": iso_date(d.get("datePosted")),
        "deadline": iso_date(d.get("validThrough")),
        "employment_type": ", ".join(_as_list(d.get("employmentType"))),
        "salary_text": sal_text,
        "organization": org.get("name", "") if isinstance(org, dict) else str(org),
    }


def _walk_ld(obj):
    if isinstance(obj, list):
        for x in obj:
            yield from _walk_ld(x)
    elif isinstance(obj, dict):
        types = _as_list(obj.get("@type"))
        if "JobPosting" in types:
            yield obj
        for k in ("@graph", "itemListElement", "item"):
            if k in obj:
                yield from _walk_ld(obj[k])


def _prop(el, name):
    tag = el.find(attrs={"itemprop": name})
    if not tag:
        return ""
    return tag.get("content") or tag.get("datetime") or tag.get_text(" ")


def job_postings(html: str) -> list[dict]:
    """All JobPosting records on a page (JSON-LD first, then microdata)."""
    out = []
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html or "", re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        out += [_from_ld(d) for d in _walk_ld(data)]
    if out or "schema.org/JobPosting" not in (html or ""):
        return [p for p in out if p["title"]]
    soup = BeautifulSoup(html, "html.parser")
    for el in soup.find_all(attrs={"itemtype": re.compile(r"schema\.org/JobPosting", re.I)}):
        locs = []
        country = ""
        for place in el.find_all(attrs={"itemprop": "jobLocation"}):
            bits = [norm_space(_prop(place, k)) for k in ("addressLocality", "addressRegion", "addressCountry")]
            country = country or bits[2]
            locs.append(", ".join(dict.fromkeys(b for b in bits if b)))
        desc = "\n".join(html_to_text(str(t)) for k in ("description", "responsibilities", "qualifications",
                                                          "experienceRequirements", "educationRequirements",
                                                          "incentives")
                         for t in el.find_all(attrs={"itemprop": k}))
        out.append({
            "title": norm_space(_prop(el, "title")),
            "description": desc,
            "location": "; ".join(dict.fromkeys(x for x in locs if x)),
            "country": country,
            "workplace": "",
            "posted": iso_date(norm_space(_prop(el, "datePosted"))),
            "deadline": iso_date(norm_space(_prop(el, "validThrough"))),
            "employment_type": norm_space(_prop(el, "employmentType")),
            "salary_text": "",
            "organization": norm_space(_prop(el, "name")),
        })
    return [p for p in out if p["title"]]


# ---- job lists embedded as page data (Inertia.js / Next.js) ------------------------------- #
# Some careers pages are JavaScript apps that ship their data inside the HTML: Inertia.js in a
# data-page="{json}" attribute (LEADS), Next.js in <script id="__NEXT_DATA__">. The plain page then
# shows only a heading, but the vacancies are all there. A record counts as a job only if it has a
# title, a description and at least one job-specific field (deadline, location, job type,
# department, how to apply…), so nav items, blog posts and news cards are skipped.
TITLE_KEYS = ("title", "jobTitle", "job_title", "position", "designation")
DESC_KEYS = ("description", "jobDescription", "job_description", "responsibilities", "requirements")
DEADLINE_KEYS = ("closesAt", "closes_at", "deadline", "validThrough", "closingDate", "closing_date",
                 "expiresAt", "expires_at", "endDate", "end_date", "applicationDeadline", "lastDate")
LOCATION_KEYS = ("location", "jobLocation", "job_location", "city", "office")
TYPE_KEYS = ("type", "employmentType", "employment_type", "jobType", "job_type")
JOB_ONLY_KEYS = DEADLINE_KEYS + LOCATION_KEYS + TYPE_KEYS + (
    "department", "applicationInstructions", "application_instructions", "experience", "vacancies",
    "salary", "applyUrl", "apply_url")
URL_KEYS = ("url", "applyUrl", "apply_url", "link")
EXTRA_TEXT_KEYS = ("requirements", "responsibilities", "qualifications", "experience", "benefits",
                   "applicationInstructions", "application_instructions")


def _first(d: dict, keys) -> object:
    return next((d[k] for k in keys if d.get(k) not in (None, "", [], {})), "")


def _text(v) -> str:
    if isinstance(v, dict):
        v = v.get("name") or v.get("title") or v.get("city") or ""
    if isinstance(v, list):
        return "; ".join(t for t in (_text(x) for x in v) if t)
    return html_to_text(str(v)) if v not in (None, "") else ""


def _is_job(d: dict) -> bool:
    title = _first(d, TITLE_KEYS)
    return (isinstance(title, str) and bool(title.strip()) and bool(_first(d, DESC_KEYS))
            and any(d.get(k) not in (None, "", [], {}) for k in JOB_ONLY_KEYS))


def _from_embedded(d: dict) -> dict:
    lines = [_text(_first(d, ("description", "jobDescription", "job_description")))]
    if d.get("department"):
        lines.insert(0, f"Department: {_text(d['department'])}")
    for k in EXTRA_TEXT_KEYS:
        if d.get(k) and k != "description":
            lines.append(_text(d[k]))
    for feat in d.get("features") or []:          # [{"label": "Salary", "value": "As per policy"}]
        if isinstance(feat, dict) and feat.get("label") and feat.get("value"):
            lines.append(f"{norm_space(str(feat['label']))}: {norm_space(str(feat['value']))}")
    raw_deadline = str(_first(d, DEADLINE_KEYS))
    deadline = iso_date(raw_deadline)
    if raw_deadline and not deadline:
        found = find_deadline("Deadline: " + raw_deadline)[1]
        deadline = found.isoformat() if found else ""
    url = _first(d, URL_KEYS)
    return {
        "title": norm_space(str(_first(d, TITLE_KEYS))),
        "description": "\n".join(x for x in lines if x),
        "location": _text(_first(d, LOCATION_KEYS)),
        "country": "",
        "workplace": "",
        "posted": iso_date(d.get("postedAt") or d.get("posted_at") or d.get("datePosted")),
        "deadline": deadline,
        "employment_type": _text(_first(d, TYPE_KEYS)),
        "salary_text": _text(d.get("salary")) if isinstance(d.get("salary"), (str, dict)) else "",
        "organization": "",
        "url": url if isinstance(url, str) and url.startswith(("http://", "https://", "/")) else "",
    }


def _walk_jobs(obj, depth: int = 0):
    if depth > 8:
        return
    if isinstance(obj, dict):
        if _is_job(obj):
            yield obj
            return
        for v in obj.values():
            yield from _walk_jobs(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_jobs(v, depth + 1)


def embedded_jobs(html: str) -> list[dict]:
    """Job records from Inertia.js / Next.js page data. Same keys as job_postings(), plus 'url'."""
    roots = []
    m = re.search(r"""<[^>]+\sdata-page=(["'])(.*?)\1""", html or "", re.S)
    if m:
        try:
            roots.append(json.loads(unescape(m.group(2))).get("props", {}))
        except (ValueError, AttributeError):
            pass
    m = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    if m:
        try:
            roots.append(json.loads(m.group(1)).get("props", {}).get("pageProps", {}))
        except (ValueError, AttributeError):
            pass
    out, seen = [], set()
    for root in roots:
        for d in _walk_jobs(root):
            rec = _from_embedded(d)
            key = (rec["title"].lower(), rec["url"])
            if rec["title"] and key not in seen:
                seen.add(key)
                out.append(rec)
    return out
