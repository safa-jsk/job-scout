# Job Scouts

Two daily scrapers that look for jobs on employers' own websites:

| tool | finds | status |
|---|---|---|
| `lecturer_scout/` | **Lecturer / Contractual Lecturer** posts in **CSE, CS, CE, SWE, IT** and related departments at Bangladeshi private universities. Each posting has its minimum requirements and a **⚠ warning when a Master's degree is required**. | working |
| `corporate_scout/` | Entry-level (0–2 yrs) CSE-graduate jobs at Dhaka companies (software, telecom, companies with IT departments), with a tentative salary | usable, still being built: crawler, filters, NEW tracking, salary and report done (spec: `docs/corporate-scout-spec.md`) |

## Layout
```
common/              shared code: fetching, robots.txt, requirements, seen.json, CSV, HTML report
salary/              salary parsing, display, estimates (salary_reference.csv)
lecturer_scout/      university scout: scout.py, universities.csv
corporate_scout/     company scout: companies.csv, config.yaml (filter settings)
tests/               pytest, offline (fixtures in tests/fixtures/); regression/ replays recorded runs
docs/                specs and the company seed list
tessdata/            OCR language data (English + Bangla), shared
output/lecturer/     report.html, jobs.csv, new_jobs.csv, site_status.csv, seen.json, history/
output/corporate/    the same for the corporate scout
output/index.html    one page linking both reports with their NEW counts
```

## Quick start
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m lecturer_scout --open
python -m corporate_scout --open
```
Run commands from the repo root. Open `output/lecturer/report.html` or `output/corporate/report.html`.
**NEW** marks postings first seen on this run. Use the checkboxes to hide expired posts or posts that
need a Master's. In the corporate report, eligible postings come first and ⚠ close calls (Master's,
more than 2 years) after. Its salary column shows a **bold** figure when the posting states one, and an
*italic "est."* range from public salary surveys otherwise (hover for the source): an estimate is
never an offer.

Optional extras for JavaScript-built pages and scanned/image circulars:
```bash
pip install -r requirements-extras.txt
python -m playwright install chromium     # for --render
# --ocr also needs Tesseract: https://github.com/UB-Mannheim/tesseract/wiki
```

## Run it daily
- **Windows:** double-click `schedule_windows.bat` once. It registers the `JobScout` task
  for 9:00 every day. Remove it with `schtasks /Delete /TN JobScout /F`.
- **Linux:** `chmod +x run_daily.sh` and add to `crontab -e`:
  `0 9 * * * /full/path/to/repo/run_daily.sh`

The daily run runs both scouts, then writes `output/index.html`. Logs go to
`output/corporate/last_run.log` and `output/lecturer/last_run.log`.

## With Claude Code (VS Code or Claude Desktop)
Open this folder and ask, e.g.:
- "Run the lecturer scout and summarise the new postings."
- "Fix the unreachable universities in site_status.csv."
- "Add <University> to the list."

`CLAUDE.md` (and `lecturer_scout/CLAUDE.md`) tell Claude how to run, maintain and report on it.

## Tests
```bash
pip install -r requirements-dev.txt
pytest -q
```

## Lecturer scout options
| flag | what it does |
|---|---|
| `--only "BRAC,NSU"` | crawl only universities whose name contains these words |
| `--open` | open the report when done |
| `--render` | render JavaScript-heavy pages (needs Playwright) |
| `--ocr` | read image/scanned circulars (needs Tesseract) |
| `--have-masters` | turn off the Master's warning (once you have one) |
| `-v` | verbose log |

## Limits
- Circulars posted only on Facebook or as images are missed unless you use `--ocr`.
  Some universities only post on bdjobs.com, whose robots.txt disallows crawlers.
- **Salary** is shown only when the circular states it (column source `posting`); most don't.
  Estimates, when they arrive, are shown in italics as *est. …* with their source on hover,
  never like an advertised salary.
- Requirement extraction uses keyword rules. "not stated on page" means read the
  circular yourself.
- Homepages in `lecturer_scout/universities.csv` came from a best-effort list. Check
  `output/lecturer/site_status.csv` now and then and fix any unreachable ones.
