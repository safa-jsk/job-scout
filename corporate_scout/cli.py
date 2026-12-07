"""Corporate Scout command line.

    python -m corporate_scout                          # every company in companies.csv (+ companies_extra.csv)
    python -m corporate_scout --only "Pathao,Field Nation" -v
    python -m corporate_scout --category software,telecom --render

Writes to output/corporate/: report.html (open it in a browser; NEW marks postings first seen
today), jobs.csv (postings that pass the filters, eligible first), new_jobs.csv, rejected.csv (with
the reason), postings_raw.csv, site_status.csv, seen.json and history/jobs_YYYY-MM-DD.csv.
Filter and salary settings: corporate_scout/config.yaml. Salary reference: salary/salary_reference.csv.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import logging
import sys
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from common.fetch import Fetcher
from common.output import write_csv, write_history, write_rows
from common.seen import load_seen, save_seen
from salary.estimate import load_reference, salary_for

from . import HERE, PRODUCT_TOKEN, ROOT, UA
from .crawl import run_company
from .filters import WARN_FLAGS, clean_text, evaluate, load_config
from .html_crawler import CompanyStatus
from .posting import Posting
from .report import status_of, write_report
from .tracking import track

log = logging.getLogger("scout")

RAW_COLS = ["company", "category", "title", "location", "country", "workplace", "department",
            "employment_type", "posted", "deadline", "deadline_text", "source", "url", "ats_job_id",
            "salary_text", "source_page", "description"]
JOB_COLS = ["is_new", "first_seen", "company", "category", "title", "label", "status", "location", "location_tag",
            "experience", "job_type", "flags", "tags", "fit", "fit_terms", "salary_listed", "salary_min_bdt",
            "salary_max_bdt", "salary_source", "salary_note", "deadline", "deadline_text", "posted", "workplace",
            "employment_type", "source", "url", "ats_job_id", "snippet"]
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


def make_snippet(p: Posting) -> str:
    """A short taste of the advert: its first real sentences, not the title or menu crumbs."""
    out = []
    for line in (p.description or "").splitlines():
        line = line.strip()
        if len(line) < 30 or line.lower().startswith(p.title.lower()[:20]):
            continue
        out.append(line)
        if sum(len(x) for x in out) > 240:
            break
    return " ".join(out)[:280]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m corporate_scout", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default=str(HERE / "companies.csv"), help="CSV of companies")
    ap.add_argument("--extra", default=str(HERE / "companies_extra.csv"), help="your own extra companies")
    ap.add_argument("--out", default=str(ROOT / "output" / "corporate"), help="output folder")
    ap.add_argument("--config", default=str(HERE / "config.yaml"), help="filter settings")
    ap.add_argument("--only", default="", help="comma-separated name substrings")
    ap.add_argument("--category", default="", help="comma-separated categories, e.g. software,telecom")
    ap.add_argument("--workers", type=int, default=8, help="companies crawled in parallel (max 8; 3 with --render)")
    ap.add_argument("--render", action="store_true", help="render JS-built careers pages with Playwright")
    ap.add_argument("--ocr", action="store_true", help="OCR image / scanned circulars (Tesseract)")
    ap.add_argument("--open", action="store_true", help="open report.html when done")
    ap.add_argument("--have-masters", action="store_true", help="stop warning about Master's requirements")
    ap.add_argument("--no-salary", action="store_true", help="skip salary estimates (posting salaries still shown)")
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
    cfg = load_config(Path(a.config))
    bk = (cfg.raw.get("salary") or {}).get("betonkemon") or {}
    salary_note = ""
    if not bk.get("enabled"):
        salary_note = f"betonkemon.com is not used: {bk.get('reason', 'disabled in config.yaml')}"
        log.info("Salary: %s", salary_note)
    ref_rows = [] if a.no_salary else load_reference()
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
    by_name = {r["name"]: r for r in rows}
    jobs, rejected = [], []
    for p in postings:
        v = evaluate(p, by_name.get(p.company, {}), cfg, today)
        if not v.keep:
            log.debug("drop %-28s %-50s %s: %s", p.company[:28], p.title[:50], v.stage, v.reason)
            rejected.append({"company": p.company, "title": p.title, "location": p.location, "stage": v.stage,
                             "reason": v.reason, "experience": v.experience, "source": p.source, "url": p.url})
            continue
        flags = [x for x in v.flags if not (a.have_masters and x == "Master's required")]
        label = "warn" if any(x in WARN_FLAGS for x in flags) else "keep"
        sal = salary_for(p.title, clean_text(p), p.category, ref_rows, p.salary_text)
        jobs.append(dict(asdict(p), location_tag=v.location_tag, experience=v.experience, job_type=v.job_type,
                         exp_sort=f"{v.exp_min:05.1f}" if v.exp_min is not None else "",
                         flags="; ".join(flags), tags="; ".join(v.tags), fit=v.fit,
                         fit_terms=", ".join(v.fit_terms), label=label, snippet=make_snippet(p),
                         status=status_of({"deadline": p.deadline}, today.isoformat()),
                         salary_listed=sal.listed, salary_min_bdt=sal.min_bdt, salary_max_bdt=sal.max_bdt,
                         salary_source=sal.source, salary_note=sal.note))
    seen_path = out / "seen.json"
    seen = load_seen(seen_path)
    closed = track(jobs, seen, today.isoformat(), {s.company for s in statuses if s.scanned_ok})
    # Eligible and open first, then close calls; expired last; NEW first; better fit first; nearest deadline.
    jobs.sort(key=lambda j: (j["label"] != "keep", j["status"] == "expired", not j["is_new"], -j["fit"],
                             j["deadline"] or "9999", j["company"].lower(), j["title"].lower()))
    write_csv(out / "jobs.csv", jobs, JOB_COLS)
    write_csv(out / "new_jobs.csv", [j for j in jobs if j["is_new"]], JOB_COLS)
    write_csv(out / "rejected.csv", sorted(rejected, key=lambda r: (r["stage"], r["company"].lower())), REJECT_COLS)
    write_history(out, started, jobs, JOB_COLS)
    save_seen(seen_path, seen)

    postings.sort(key=lambda p: (p.company.lower(), p.title.lower()))
    statuses.sort(key=lambda s: (s.reachable or s.ats == "bdjobs", s.company.lower()))
    write_csv(out / "postings_raw.csv", [dict(asdict(p), description=p.description[:3000]) for p in postings], RAW_COLS)
    write_rows(out / "site_status.csv", STATUS_COLS,
               [[s.company, s.category, s.ats, s.homepage, s.reachable, s.scanned_ok, s.pages_scanned,
                 s.postings, " ".join(s.careers_pages), s.note] for s in statuses])
    kept_by_company: dict[str, int] = {}
    for j in jobs:
        kept_by_company[j["company"]] = kept_by_company.get(j["company"], 0) + 1
    report = out / "report.html"
    write_report(report, jobs, statuses, started, kept_by_company, salary_note)

    down = sum(not s.reachable and s.ats != "bdjobs" for s in statuses)
    eligible = sum(j["label"] == "keep" and j["status"] != "expired" for j in jobs)
    new_n = sum(j["is_new"] for j in jobs)
    log.info("Done in %.0fs: %d raw postings from %d companies (%d unreachable) -> %d kept (%d eligible & open, "
             "%d with a warning), %d new, %d rejected, %d closed. Report: %s",
             (dt.datetime.now() - started).total_seconds(), len(postings), len(rows), down, len(jobs), eligible,
             sum(j["label"] == "warn" for j in jobs), new_n, len(rejected), len(closed), report)
    if a.open:
        webbrowser.open(report.resolve().as_uri())
    return new_n
