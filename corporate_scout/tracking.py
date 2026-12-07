"""NEW / seen tracking for the corporate scout (spec §7, plan Phase 4).

seen.json: {primary_key: {"first_seen", "last_seen", "closed_on"?, "company", "title", "url", "alias"}}
- primary key = company + ATS job id, or company + canonical URL
- alias key   = company + normalised title + location; a posting is "seen" if either key matches, so
  the same job found again under a new URL (or once on the ATS, once on the careers page) is not NEW.
- closed_on is set only for companies whose careers page / board was read in this run
  (CompanyStatus.scanned_ok): one unreachable day must not close every posting it has.
Never delete seen.json: everything would show as NEW again.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from common.text import norm_space

TRACKING_PARAMS = re.compile(r"^(?:utm_\w+|gh_src|lever-source|source|ref|fbclid|gclid|src)$", re.I)


def canonical_url(url: str) -> str:
    u = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)]
    path = u.path.rstrip("/") or "/"
    return urlunparse((u.scheme.lower(), u.netloc.lower().removeprefix("www."), path, "", urlencode(q), u.fragment))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", norm_space(s).lower()).strip()


def primary_key(company: str, source: str, ats_job_id: str, url: str) -> str:
    ident = f"{source}:{ats_job_id}" if ats_job_id else canonical_url(url)
    return f"{_norm(company)}|{ident}"


def alias_key(company: str, title: str, location: str) -> str:
    return f"{_norm(company)}|{_norm(title)}|{_norm(location)}"


def track(jobs: list[dict], seen: dict, today: str, scanned_ok: set[str]) -> list[dict]:
    """Set job['is_new'] / job['first_seen'], update seen in place. Returns the seen records closed today."""
    by_alias = {rec.get("alias"): k for k, rec in seen.items() if rec.get("alias")}
    found_today = set()
    for j in jobs:
        k = primary_key(j["company"], j["source"], j.get("ats_job_id", ""), j["url"])
        a = alias_key(j["company"], j["title"], j.get("location", ""))
        hit = k if k in seen else by_alias.get(a)
        if hit:
            rec = seen[hit]
            j["first_seen"], j["is_new"] = rec["first_seen"], False
            rec["last_seen"] = today
            rec.pop("closed_on", None)
            rec["url"] = j["url"]
            found_today.add(hit)
        else:
            j["first_seen"], j["is_new"] = today, True
            seen[k] = {"first_seen": today, "last_seen": today, "company": j["company"], "title": j["title"],
                       "url": j["url"], "alias": a}
            by_alias[a] = k
            found_today.add(k)
    closed = []
    scanned = {_norm(c) for c in scanned_ok}
    for k, rec in seen.items():
        if k in found_today or rec.get("closed_on") or _norm(rec.get("company", "")) not in scanned:
            continue
        rec["closed_on"] = today
        closed.append(rec)
    return closed
