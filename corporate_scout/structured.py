"""schema.org JobPosting data embedded in careers pages, as JSON-LD or as microdata
(itemprop attributes). Many job boards add it for Google Jobs, and it is far more reliable than
guessing from the page layout."""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from common.text import norm_space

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
