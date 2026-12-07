"""Check that a detected ATS board really answers: one small request to its public endpoint.
A detected ATS counts only when this succeeds (HTTP 200 + the expected JSON shape)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .detect import AtsHit


@dataclass
class Probe:
    ok: bool
    jobs: int | None = None    # jobs on the board (worldwide), when the endpoint says
    note: str = ""


def endpoint(hit: AtsHit) -> tuple[str, str, dict | None]:
    """(method, url, json body) of the board's public job list."""
    i = hit.ats_id
    if hit.ats == "lever":
        return "GET", f"https://api.lever.co/v0/postings/{i}?mode=json", None
    if hit.ats == "greenhouse":
        return "GET", f"https://boards-api.greenhouse.io/v1/boards/{i}/jobs", None
    if hit.ats == "workable":
        return "GET", f"https://apply.workable.com/api/v1/widget/accounts/{i}", None
    if hit.ats == "smartrecruiters":
        # api.smartrecruiters.com robots.txt allows only LinkedInBot, so read the public board page.
        return "HTML", f"https://jobs.smartrecruiters.com/{i}", None
    if hit.ats == "recruitee":
        return "GET", f"https://{i}.recruitee.com/api/offers/", None
    if hit.ats == "bamboohr":
        return "GET", f"https://{i}.bamboohr.com/careers/list", None
    if hit.ats == "breezy":
        return "GET", f"https://{i}.breezy.hr/json", None
    if hit.ats == "workday":
        tenant, wd, site = i.split("/")
        return ("POST", f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs",
                {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
    return "", "", None


def probe(fetcher, hit: AtsHit) -> Probe:
    method, url, body = endpoint(hit)
    if not url:
        return Probe(False, note=f"{hit.ats}: no public JSON endpoint checked")
    if method == "HTML":
        res = fetcher.get_html(url)
        if not res:
            return Probe(False, note=f"{hit.ats} board page did not load (or robots.txt disallows it)")
        n = len(set(re.findall(rf"jobs\.smartrecruiters\.com/{re.escape(hit.ats_id)}/(\d+)", res[1], re.I)))
        return Probe(True, n, f"{hit.ats} board page OK, {n} jobs linked")
    data = fetcher.request_json(method, url, json_body=body)
    if data is None:
        return Probe(False, note=f"{hit.ats} endpoint did not answer (or robots.txt disallows it)")
    n = None
    if isinstance(data, list):                       # lever, breezy
        n = len(data)
    elif isinstance(data, dict):
        for k in ("jobs", "offers", "result"):       # greenhouse, workable, recruitee, bamboohr
            if isinstance(data.get(k), list):
                n = len(data[k])
                break
        for k in ("totalFound", "total"):            # smartrecruiters, workday
            if isinstance(data.get(k), int):
                n = data[k]
    if n is None:
        return Probe(False, note=f"{hit.ats} endpoint answered with an unexpected shape")
    return Probe(True, n, f"{hit.ats} endpoint OK, {n} jobs on the board")
