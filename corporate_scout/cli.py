"""Corporate Scout command line.

    python -m corporate_scout                          # every company in companies.csv (+ companies_extra.csv)
    python -m corporate_scout --only "Pathao,Field Nation" -v
    python -m corporate_scout --category software,telecom --render

Writes to output/corporate/: jobs.csv (postings that pass the filters, eligible first),
new_jobs.csv, rejected.csv (with the reason), postings_raw.csv, site_status.csv, seen.json and
history/jobs_YYYY-MM-DD.csv. Filter settings: corporate_scout/config.yaml.
Salary (Phase 5) and the HTML report (Phase 6) come next.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from common.fetch import Fetcher
from common.output import write_csv, write_history, write_rows
from common.seen import load_seen, save_seen

from . import HERE, PRODUCT_TOKEN, ROOT, UA
from .crawl import run_company
from .filters import evaluate, load_config
from .html_crawler import CompanyStatus
from .posting import Posting
from .tracking import track

log = logging.getLogger("scout")

RAW_COLS = ["company", "category", "title", "location", "country", "workplace", "department",
            "employment_type", "posted", "deadline", "deadline_text", "source", "url", "ats_job_id",
            "salary_text", "source_page", "description"]
JOB_COLS = ["is_new", "first_seen", "company", "category", "title", "location", "location_tag", "experience",
            "job_type", "flags", "tags", "fit", "fit_terms", "deadline", "posted", "workplace", "employment_type",
            "source", "url", "ats_job_id", "deadline_text", "salary_text"]
REJECT_COLS = ["company", "title", "location", "stage", "reason", "experience", "source", "url"]
STATUS_COLS = ["company", "category", "ats", "homepage", "reachable", "scanned_ok", "pages_scanned",
               "postings", "careers_pages", "note"]


def load_companies(paths: list[Path], only: list[str], categories: list[str]) -> list[dict]:
    rows, seen = [], set()
    for p in paths:
        if not p.exists():
            continue
        with p.open(newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                n = (r.get("name") or "").strip()
                if not n or n.lower() in seen or not (r.get("homepage") or r.get("careers_url")):
                    continue
                seen.add(n.lower())
                rows.append({k: (v or "").strip() for k, v in r.items()})
    if only:
        rows = [r for r in rows if any(o in r["name"].lower() for o in only)]
    if categories:
        rows = [r for r in rows if r.get("category", "").lower() in categories]
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m corporate_scout", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default=str(HERE / "companies.csv"))
    ap.add_argument("--extra", default=str(HERE / "companies_extra.csv"))
    ap.add_argument("--out", default=str(ROOT / "output" / "corporate"))
    ap.add_argument("--config", default=str(HERE / "config.yaml"), help="filter settings")
    ap.add_argument("--only", default="", help="comma-separated name substrings")
    ap.add_argument("--category", default="", help="comma-separated categories, e.g. software,telecom")
    ap.add_argument("--workers", type=int, default=8, help="companies crawled in parallel (max 8; 3 with --render)")
    ap.add_argument("--render", action="store_true", help="render JS-built careers pages with Playwright")
    ap.add_argument("--ocr", action="store_true", help="OCR image / scanned circulars (Tesseract)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "pypdf"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    started = dt.datetime.now()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = load_companies([Path(a.list), Path(a.extra)],
                          [s.strip().lower() for s in a.only.split(",") if s.strip()],
                          [s.strip().lower() for s in a.category.split(",") if s.strip()])
    if not rows:
        sys.exit("No companies to crawl - check --list / --only / --category")
    f = Fetcher(UA, PRODUCT_TOKEN, render=a.render, ocr=a.ocr)
    workers = max(1, min(a.workers, 8, 3 if a.render else 8))

    postings: list[Posting] = []
    statuses: list[CompanyStatus] = []
    log.info("Crawling %d companies with %d workers…", len(rows), workers)
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(run_company, f, r): r["name"] for r in rows}
        for fut in as_completed(futs):
            posts, st = fut.result()
            postings += posts
            statuses.append(st)
            log.info("%-38s %-16s %s pages=%-3d postings=%-3d %s", st.company[:38], st.ats[:16],
                     "OK " if st.reachable else ("-- " if st.ats == "bdjobs" else "DOWN"),
                     st.pages_scanned, st.postings, st.note[:110])

    today = dt.date.today()
    cfg = load_config(Path(a.config))
    by_name = {r["name"]: r for r in rows}
    jobs, rejected = [], []
    for p in postings:
        v = evaluate(p, by_name.get(p.company, {}), cfg, today)
        if not v.keep:
            log.debug("drop %-28s %-50s %s: %s", p.company[:28], p.title[:50], v.stage, v.reason)
            rejected.append({"company": p.company, "title": p.title, "location": p.location, "stage": v.stage,
                             "reason": v.reason, "experience": v.experience, "source": p.source, "url": p.url})
            continue
        jobs.append(dict(asdict(p), location_tag=v.location_tag, experience=v.experience, job_type=v.job_type,
                         flags="; ".join(v.flags), tags="; ".join(v.tags), fit=v.fit,
                         fit_terms=", ".join(v.fit_terms), label=v.label))
    seen_path = out / "seen.json"
    seen = load_seen(seen_path)
    closed = track(jobs, seen, today.isoformat(), {s.company for s in statuses if s.scanned_ok})
    # Eligible first, then close calls; NEW first; better fit first; then the nearest deadline.
    jobs.sort(key=lambda j: (j["label"] != "keep", not j["is_new"], -j["fit"], j["deadline"] or "9999",
                             j["company"].lower(), j["title"].lower()))
    write_csv(out / "jobs.csv", jobs, JOB_COLS)
    write_csv(out / "new_jobs.csv", [j for j in jobs if j["is_new"]], JOB_COLS)
    write_csv(out / "rejected.csv", sorted(rejected, key=lambda r: (r["stage"], r["company"].lower())), REJECT_COLS)
    write_history(out, started, jobs, JOB_COLS)
    save_seen(seen_path, seen)

    postings.sort(key=lambda p: (p.company.lower(), p.title.lower()))
    statuses.sort(key=lambda s: (s.reachable, s.company.lower()))
    write_csv(out / "postings_raw.csv", [dict(asdict(p), description=p.description[:3000]) for p in postings], RAW_COLS)
    write_rows(out / "site_status.csv", STATUS_COLS,
               [[s.company, s.category, s.ats, s.homepage, s.reachable, s.scanned_ok, s.pages_scanned,
                 s.postings, " ".join(s.careers_pages), s.note] for s in statuses])
    down = sum(not s.reachable and s.ats != "bdjobs" for s in statuses)
    eligible = sum(j["label"] == "keep" for j in jobs)
    log.info("Done in %.0fs: %d raw postings from %d companies (%d unreachable) -> %d kept (%d eligible, "
             "%d with a warning), %d new, %d rejected, %d closed. Files: %s",
             (dt.datetime.now() - started).total_seconds(), len(postings), len(rows), down, len(jobs), eligible,
             len(jobs) - eligible, sum(j["is_new"] for j in jobs), len(rejected), len(closed), out)
    return len(jobs)
