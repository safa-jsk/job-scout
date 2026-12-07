"""output/index.html: one page linking both reports, with today's NEW counts.

    python -m common.index            # run by run_daily.* after both scouts
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCOUTS = [("corporate", "Corporate Scout", "entry-level CSE jobs at Dhaka companies"),
          ("lecturer", "Lecturer Scout", "lecturer posts in CSE / CS / SWE / IT at private universities")]


def _counts(folder: Path) -> tuple[int, int, str]:
    jobs = folder / "jobs.csv"
    if not jobs.exists():
        return 0, 0, ""
    with jobs.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    new = sum(r.get("is_new") in ("True", "true", "1") for r in rows)
    when = dt.datetime.fromtimestamp(jobs.stat().st_mtime).strftime("%d %b %Y, %H:%M")
    return len(rows), new, when


def write_index(out_root: Path = ROOT / "output") -> Path:
    e = html.escape
    cards = []
    for key, name, what in SCOUTS:
        folder = out_root / key
        total, new, when = _counts(folder)
        link = f"{key}/report.html"
        badge = f'<span class="new">{new} NEW</span>' if new else '<span class="none">no new postings</span>'
        cards.append(f'<a class="card" href="{e(link)}"><h2>{e(name)}</h2><p>{e(what)}</p>'
                     f'<p>{badge} · {total} postings · last run {e(when or "never")}</p></a>')
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Job Scouts</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif;background:#f7f8fb;color:#1c2330;margin:0;padding:32px}}
h1{{margin:0 0 18px}}.card{{display:block;background:#fff;border:1px solid #e3e7ee;border-radius:12px;padding:16px 20px;
margin-bottom:14px;color:inherit;text-decoration:none;max-width:720px}}.card:hover{{border-color:#1f5fbf}}
h2{{margin:0 0 4px;font-size:18px;color:#1f5fbf}}p{{margin:4px 0;color:#5d6878}}
.new{{background:#d9480f;color:#fff;border-radius:4px;padding:1px 7px;font-weight:600}}.none{{color:#5d6878}}
</style></head><body><h1>Job Scouts — {dt.date.today():%d %B %Y}</h1>
{''.join(cards)}</body></html>"""
    path = out_root / "index.html"
    out_root.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")
    return path


if __name__ == "__main__":
    print(write_index(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "output"))
