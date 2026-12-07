"""Read job boards of applicant-tracking systems through their public endpoints.

Each ATS has a pure `parse_*` (JSON/HTML → Postings, tested on saved fixtures) and a
`fetch_*` that makes the requests through common.fetch (robots.txt, per-host throttle,
Crawl-delay, verified TLS). fetch_* return (postings, note); the note goes to site_status.
"""
from __future__ import annotations

import html as htmllib
import logging
import re

from bs4 import BeautifulSoup

from common.fetch import clean_url
from common.text import norm_space

from ..posting import Posting, html_to_text, iso_date, relative_posted
from ..structured import job_postings

log = logging.getLogger("scout.ats")

MAX_DETAIL_FETCHES = 40      # per board per run (SmartRecruiters, Workday detail pages)
WORKDAY_PAGE, WORKDAY_CAP = 20, 100


def _p(row: dict, **kw) -> Posting:
    return Posting(company=row["name"], category=row.get("category", ""), **kw)


# ---- Lever ----------------------------------------------------------------- #
def parse_lever(data: list, row: dict) -> list[Posting]:
    out = []
    for p in data or []:
        cat = p.get("categories") or {}
        locs = cat.get("allLocations") or ([cat["location"]] if cat.get("location") else [])
        parts = [p.get("descriptionPlain") or html_to_text(p.get("description", ""))]
        for lst in p.get("lists") or []:
            parts.append(norm_space(lst.get("text", "")) + "\n" + html_to_text(lst.get("content", "")))
        parts.append(p.get("additionalPlain") or html_to_text(p.get("additional", "")))
        sal = p.get("salaryRange") or {}
        sal_text = ""
        if sal.get("min") or sal.get("max"):
            sal_text = (f"Salary: {sal.get('currency', '')} {sal.get('min', '')}-{sal.get('max', '')} "
                        f"{str(sal.get('interval', '')).replace('-', ' ')}").strip()
        out.append(_p(row, title=norm_space(p.get("text", "")), url=p.get("hostedUrl", ""), source="lever",
                      location="; ".join(locs), country=p.get("country") or "",
                      workplace=(p.get("workplaceType") or "").replace("unspecified", ""),
                      department=cat.get("team") or cat.get("department") or "",
                      employment_type=cat.get("commitment") or "", posted=iso_date(p.get("createdAt")),
                      description="\n".join(x for x in parts if x), ats_job_id=p.get("id", ""),
                      salary_text=sal_text))
    return out


def fetch_lever(f, row: dict, ats_id: str):
    data = f.request_json("GET", f"https://api.lever.co/v0/postings/{ats_id}?mode=json")
    if not isinstance(data, list):
        return [], "lever: board did not answer"
    return parse_lever(data, row), f"lever: {len(data)} jobs on the board"


# ---- Greenhouse ------------------------------------------------------------ #
def parse_greenhouse(data: dict, row: dict) -> list[Posting]:
    out = []
    for j in (data or {}).get("jobs", []):
        offices = [o.get("location") or o.get("name", "") for o in j.get("offices") or []]
        loc = (j.get("location") or {}).get("name", "") or "; ".join(x for x in offices if x)
        emp = next((m.get("value") for m in j.get("metadata") or []
                    if "employment" in str(m.get("name", "")).lower() and m.get("value")), "")
        out.append(_p(row, title=norm_space(j.get("title", "")), url=j.get("absolute_url", ""), source="greenhouse",
                      location=loc, department=", ".join(d.get("name", "") for d in j.get("departments") or []),
                      employment_type=emp if isinstance(emp, str) else "",
                      posted=iso_date(j.get("first_published") or j.get("updated_at")),
                      deadline=iso_date(j.get("application_deadline")),
                      description=html_to_text(htmllib.unescape(j.get("content", ""))),
                      ats_job_id=str(j.get("id", ""))))
    return out


def fetch_greenhouse(f, row: dict, ats_id: str):
    data = f.request_json("GET", f"https://boards-api.greenhouse.io/v1/boards/{ats_id}/jobs?content=true")
    if not isinstance(data, dict):
        return [], "greenhouse: board did not answer"
    return parse_greenhouse(data, row), f"greenhouse: {len(data.get('jobs', []))} jobs on the board"


# ---- Workable (public widget API) ----------------------------------------- #
def parse_workable(data: dict, row: dict) -> list[Posting]:
    out = []
    for j in (data or {}).get("jobs", []):
        locs = j.get("locations") or [{"city": j.get("city"), "region": j.get("state"), "country": j.get("country")}]
        loc = "; ".join(", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x)
                        for l in locs if not l.get("hidden"))
        country = next((l.get("countryCode") or l.get("country") for l in locs if l.get("country")), "")
        p = _p(row, title=norm_space(j.get("title", "")), url=j.get("url") or j.get("shortlink", ""),
               source="workable", location=loc, country=country or "",
               workplace="remote" if j.get("telecommuting") else "", department=j.get("department") or "",
               employment_type=j.get("employment_type") or "", posted=iso_date(j.get("published_on") or j.get("created_at")),
               description=html_to_text(j.get("description", "")), ats_job_id=j.get("shortcode", ""))
        if j.get("experience"):
            p.extra["experience_level"] = j["experience"]   # e.g. "Entry level", "Mid-Senior level"
        out.append(p)
    return out


def fetch_workable(f, row: dict, ats_id: str):
    data = f.request_json("GET", f"https://apply.workable.com/api/v1/widget/accounts/{ats_id}?details=true")
    if not isinstance(data, dict) or "jobs" not in data:
        return [], "workable: board did not answer"
    if not data.get("name"):
        return [], f"workable: account '{ats_id}' has no name; check ats_id"
    return parse_workable(data, row), f"workable: {len(data['jobs'])} jobs on the board ({data['name']})"


# ---- Recruitee ------------------------------------------------------------- #
def parse_recruitee(data: dict, row: dict) -> list[Posting]:
    out = []
    for j in (data or {}).get("offers", []):
        wp = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else ""
        sal = j.get("salary") or {}
        sal_text = ""
        if isinstance(sal, dict) and (sal.get("min") or sal.get("max")):
            sal_text = f"Salary: {sal.get('currency', '')} {sal.get('min', '')}-{sal.get('max', '')} per {sal.get('period', '')}"
        out.append(_p(row, title=norm_space(j.get("title", "")), url=j.get("careers_url", ""), source="recruitee",
                      location=j.get("location") or "", country=j.get("country_code") or j.get("country") or "",
                      workplace=wp, department=j.get("department") or "",
                      employment_type=(j.get("employment_type_code") or "").replace("_", " "),
                      posted=iso_date(j.get("published_at")), deadline=iso_date(j.get("close_at")),
                      description=html_to_text((j.get("description") or "") + (j.get("requirements") or "")),
                      ats_job_id=str(j.get("id", "")), salary_text=sal_text))
    return out


def fetch_recruitee(f, row: dict, ats_id: str):
    data = f.request_json("GET", f"https://{ats_id}.recruitee.com/api/offers/")
    if not isinstance(data, dict):
        return [], "recruitee: board did not answer"
    return parse_recruitee(data, row), f"recruitee: {len(data.get('offers', []))} jobs on the board"


# ---- SmartRecruiters (public HTML: the API's robots.txt blocks bots) -------- #
def parse_smartrecruiters_board(html: str, base: str) -> list[tuple[str, str, str]]:
    """(url, title, location) for each job on a careers.smartrecruiters.com board page."""
    soup = BeautifulSoup(html or "", "html.parser")
    out = []
    for li in soup.select("li.opening-job"):
        a = li.find("a", href=True)
        if not a:
            continue
        title_el = li.find(class_=re.compile(r"job-title|details-title")) or li.find(["h4", "h3"])
        title = norm_space(title_el.get_text(" ") if title_el else a.get_text(" "))
        loc_el = li.find(class_=re.compile(r"job-desc|location"))
        out.append((clean_url(base, a["href"]), title, norm_space(loc_el.get_text(" ")) if loc_el else ""))
    return out


def fetch_smartrecruiters(f, row: dict, ats_id: str):
    board = f"https://careers.smartrecruiters.com/{ats_id}"
    res = f.get_html(board)
    if not res:
        return [], f"smartrecruiters: board page did not load ({f.failures.get(board, 'not HTML')})"
    jobs = parse_smartrecruiters_board(res[1], res[0])
    out = []
    for url, title, loc in jobs[:MAX_DETAIL_FETCHES]:
        det = f.get_html(url)
        sd = job_postings(det[1])[0] if det and job_postings(det[1]) else {}
        m = re.search(r"/(\d{6,})", url)
        out.append(_p(row, title=sd.get("title") or title, url=url, source="smartrecruiters",
                      location=sd.get("location") or loc, country=sd.get("country", ""),
                      employment_type=sd.get("employment_type", ""), posted=sd.get("posted", ""),
                      deadline=sd.get("deadline", ""), description=sd.get("description", ""),
                      ats_job_id=m.group(1) if m else "", source_page=res[0]))
    note = f"smartrecruiters: {len(jobs)} jobs on the board"
    if len(jobs) > MAX_DETAIL_FETCHES:
        note += f" (details read for the first {MAX_DETAIL_FETCHES})"
    return out, note


# ---- Workday (CXS JSON; only where robots.txt allows /wday/cxs) ------------- #
def bangladesh_facets(data: dict) -> dict:
    """appliedFacets selecting Bangladesh / Dhaka, from a Workday jobs response."""
    applied: dict[str, list[str]] = {}

    def walk(facet_param, values):
        for v in values or []:
            if not isinstance(v, dict):
                continue
            if re.search(r"bangladesh|dhaka", str(v.get("descriptor", "")), re.I) and v.get("id"):
                applied.setdefault(facet_param, []).append(v["id"])
            walk(v.get("facetParameter", facet_param), v.get("values"))
    for fc in (data or {}).get("facets", []):
        walk(fc.get("facetParameter", ""), fc.get("values"))
    # Prefer one location-type parameter, so facets are not AND-ed into nothing.
    for key in sorted(applied, key=lambda k: ("country" not in k.lower(), "location" not in k.lower())):
        return {key: applied[key]}
    return {}


def parse_workday_detail(data: dict, row: dict, base: str) -> Posting | None:
    j = (data or {}).get("jobPostingInfo") or {}
    if not j.get("title"):
        return None
    locs = [j.get("location", "")] + list(j.get("additionalLocations") or [])
    return _p(row, title=norm_space(j["title"]), url=j.get("externalUrl") or base, source="workday",
              location="; ".join(x for x in locs if x),
              country=(j.get("country") or {}).get("descriptor", ""),
              workplace=(j.get("remoteType") or "").lower(),
              employment_type=j.get("timeType", ""),
              posted=iso_date(j.get("startDate")) or relative_posted(j.get("postedOn", "")),
              deadline=iso_date(j.get("endDate")), description=html_to_text(j.get("jobDescription", "")),
              ats_job_id=j.get("jobReqId", ""))


def fetch_workday(f, row: dict, ats_id: str):
    tenant, wd, site = ats_id.split("/")
    api = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}"
    first = f.request_json("POST", api + "/jobs", json_body={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
    if not isinstance(first, dict):
        return [], "workday: board did not answer (or robots.txt disallows /wday/cxs)"
    facets = bangladesh_facets(first)
    body = {"appliedFacets": facets, "limit": WORKDAY_PAGE, "offset": 0, "searchText": "" if facets else "Bangladesh"}
    listed = []
    while body["offset"] < WORKDAY_CAP:
        page = f.request_json("POST", api + "/jobs", json_body=body)
        posts = (page or {}).get("jobPostings") or []
        listed += posts
        if len(posts) < WORKDAY_PAGE:
            break
        body["offset"] += WORKDAY_PAGE
    out = []
    for jp in listed[:MAX_DETAIL_FETCHES]:
        det = f.request_json("GET", api + jp.get("externalPath", ""))
        p = parse_workday_detail(det, row, api)
        if p:
            out.append(p)
    how = f"location facet {list(facets)}" if facets else "search 'Bangladesh'"
    return out, f"workday: {len(listed)} Bangladesh jobs ({how}), {first.get('total', '?')} worldwide"


ADAPTERS = {
    "lever": fetch_lever,
    "greenhouse": fetch_greenhouse,
    "workable": fetch_workable,
    "recruitee": fetch_recruitee,
    "smartrecruiters": fetch_smartrecruiters,
    "workday": fetch_workday,
}
