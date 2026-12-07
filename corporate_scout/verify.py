"""Check every company in companies.csv: is the homepage reachable, where is the careers page,
which ATS does it use (and does its endpoint answer), does the page only say "email your CV",
and is there a Dhaka address on the site?

    python -m corporate_scout.verify                       # all companies → output/corporate/verify_companies.csv
    python -m corporate_scout.verify --only "bKash,Pathao" -v
    python -m corporate_scout.verify --render              # JS-built careers pages (slower)
    python -m corporate_scout.verify --apply               # also fill EMPTY cells of companies.csv

--apply never overwrites a value already in companies.csv: hand edits win. Run it again
monthly to catch moved careers pages.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from common.fetch import Fetcher, clean_url, same_site
from common.output import write_csv

from . import COMPANY_COLUMNS, HERE, PRODUCT_TOKEN, ROOT, UA
from .ats.detect import COMMON_CAREER_PATHS, HTML_BOARDS, RENDER_ONLY, SUPPORTED, career_links, detect_ats, dhaka_evidence, email_cv
from .ats.probe import probe

log = logging.getLogger("scout.verify")


@dataclass
class Check:
    name: str
    category: str
    homepage: str
    home_ok: bool = False
    home_final: str = ""
    careers_url: str = ""
    careers_ok: bool = False
    ats: str = ""
    ats_id: str = ""
    ats_ok: str = ""          # yes / no / "" (nothing to check)
    ats_jobs: str = ""
    other_ats: str = ""
    email_cv: str = ""
    dhaka: str = ""           # snippet with a Dhaka address
    suggested_ats: str = ""
    notes: list[str] = field(default_factory=list)


def page_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return " ".join(soup.get_text(" ").split())


def contact_link(html: str, base: str) -> str | None:
    soup = BeautifulSoup(html or "", "html.parser")
    for a in soup.find_all("a", href=True):
        hay = " ".join(a.get_text(" ").split()) + " " + a["href"]
        if "contact" in hay.lower():
            u = clean_url(base, a["href"])
            if u and same_site(u, base):
                return u
    return None


def check_company(f: Fetcher, row: dict) -> Check:
    c = Check(row["name"], row.get("category", ""), row["homepage"])
    htmls: list[tuple[str, str]] = []          # (url, html) of the pages read
    home = f.get_html(row["homepage"])
    if home:
        c.home_ok, c.home_final = True, home[0]
        htmls.append(home)
    else:
        c.notes.append(f"homepage: {f.failures.get(row['homepage'], 'not HTML / unreachable')}")

    cands = [row["careers_url"]] if row.get("careers_url") else []
    if home:
        cands += [u for u, _ in career_links(home[1], home[0], clean_url)][:4]
        if not cands:   # menus built by JavaScript: try the usual paths
            base = "{0.scheme}://{0.netloc}".format(urlparse(home[0]))
            cands += [f"{base}/{p}" for p in COMMON_CAREER_PATHS]
    for u in dict.fromkeys(cands):
        if detect_ats("", u):
            c.careers_url = c.careers_url or u     # an ATS board link: no HTML fetch needed
            break
        res = f.get_html(u)
        if res:
            c.careers_url, c.careers_ok = res[0], True
            htmls.append(res)
            # One more hop: "View open positions" / "Apply" links on the careers page.
            for v, label in career_links(res[1], res[0], clean_url)[:6]:
                if detect_ats("", v):
                    htmls.append((v, ""))
                    break
            break
    if not c.careers_url and cands:
        c.notes.append("careers link found but did not load: " +
                       f.failures.get(cands[0], "not HTML") if row.get("careers_url") or home and
                       career_links(home[1], home[0], clean_url) else "no careers page at the usual paths")
    elif not cands:
        c.notes.append("no careers link on homepage")

    hits = []
    for u, h in htmls:
        hits += [x for x in detect_ats(h, u) if x not in hits]
    if c.careers_url:
        hits = [x for x in detect_ats("", c.careers_url) if x not in hits] + hits
    if hits:
        best = next((x for x in hits if x.supported), None) or next(
            (x for x in hits if x.ats in RENDER_ONLY), None) or hits[0]
        c.ats, c.ats_id = best.ats, best.ats_id
        c.other_ats = "; ".join(f"{x.ats}:{x.ats_id}" for x in hits if x != best)[:200]
        if best.supported:
            p = probe(f, best)
            c.ats_ok, c.ats_jobs = ("yes" if p.ok else "no"), ("" if p.jobs is None else str(p.jobs))
            c.notes.append(p.note)

    texts = [page_text(h) for _, h in htmls if h]
    if c.careers_ok:
        c.email_cv = email_cv(texts[-1] if len(texts) > 1 else "")
    for t in texts:
        c.dhaka = dhaka_evidence(t)
        if c.dhaka:
            break
    if not c.dhaka and home:
        cu = contact_link(home[1], home[0])
        res = f.get_html(cu) if cu else None
        if res:
            c.dhaka = dhaka_evidence(page_text(res[1]))

    if c.ats in SUPPORTED and c.ats_ok == "yes":
        c.suggested_ats = c.ats
    elif c.ats == "bdjobs":
        c.suggested_ats = "bdjobs"
    elif c.ats in HTML_BOARDS:
        c.suggested_ats = "html"
        c.notes.append(f"hosted board ({c.ats}): crawled as HTML")
    elif c.ats in RENDER_ONLY:
        c.suggested_ats = "html"
        c.notes.append(f"ATS {c.ats}: render-only / not supported")
    elif c.careers_ok:
        c.suggested_ats = "html"
    else:
        c.suggested_ats = "unknown"
    if c.email_cv and c.suggested_ats == "html" and not c.ats:
        c.notes.append(f"careers page asks for CVs by email ({c.email_cv})")
    return c


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("name") or "").strip()]


def apply(path: Path, checks: dict[str, Check], today: str) -> int:
    rows = load_rows(path)
    changed = 0
    for r in rows:
        c = checks.get(r["name"])
        if not c:
            continue
        before = dict(r)
        if c.careers_url and not r.get("careers_url"):
            r["careers_url"] = c.careers_url
        if not r.get("ats") and c.suggested_ats:
            r["ats"] = c.suggested_ats
            if c.suggested_ats in SUPPORTED or c.suggested_ats == "bdjobs":
                r["ats_id"] = r.get("ats_id") or c.ats_id
        if not r.get("dhaka_office") and c.dhaka:
            r["dhaka_office"] = "yes"
        if not r.get("notes"):
            r["notes"] = "; ".join(n for n in c.notes if "endpoint OK" not in n)[:200]
        if not r.get("verified_on") and c.home_ok and (c.careers_url or c.ats):
            r["verified_on"] = today
        changed += r != before
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COMPANY_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m corporate_scout.verify", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default=str(HERE / "companies.csv"))
    ap.add_argument("--out", default=str(ROOT / "output" / "corporate" / "verify_companies.csv"))
    ap.add_argument("--only", default="")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--apply", action="store_true", help="fill empty cells of --list from the results")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "pypdf"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    rows = load_rows(Path(a.list))
    only = [s.strip().lower() for s in a.only.split(",") if s.strip()]
    if only:
        rows = [r for r in rows if any(o in r["name"].lower() for o in only)]
    if not rows:
        sys.exit("No companies to check - check --list / --only")
    f = Fetcher(UA, PRODUCT_TOKEN, render=a.render)
    workers = min(a.workers, 3 if a.render else 8)
    checks: dict[str, Check] = {}
    log.info("Checking %d companies with %d workers…", len(rows), workers)
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(check_company, f, r): r["name"] for r in rows}
        for fut in as_completed(futs):
            try:
                c = fut.result()
            except Exception as e:  # noqa: BLE001 - one bad site must not stop the run
                log.exception("check failed for %s", futs[fut])
                c = Check(futs[fut], "", "", notes=[f"error: {e!r}"[:150]])
            checks[c.name] = c
            log.info("%-38s home=%-3s careers=%-3s ats=%-15s ok=%-3s dhaka=%-3s %s", c.name[:38],
                     "ok" if c.home_ok else "--", "ok" if c.careers_ok else "--",
                     f"{c.ats}:{c.ats_id}"[:15] if c.ats else "-", c.ats_ok or "-",
                     "yes" if c.dhaka else "-", "; ".join(c.notes)[:90])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = [k for k in Check.__dataclass_fields__]
    write_csv(out, [dict(asdict(c), notes="; ".join(c.notes)) for c in
                    sorted(checks.values(), key=lambda c: c.name.lower())], cols)
    log.info("Report: %s", out)
    if a.apply:
        n = apply(Path(a.list), checks, dt.date.today().isoformat())
        log.info("Filled empty cells in %d rows of %s", n, a.list)


if __name__ == "__main__":
    main()
