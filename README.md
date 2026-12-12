# Job Scouts

Two daily scrapers that look for jobs on employers' own websites:

| tool | finds | status |
|---|---|---|
| `lecturer_scout/` | **Lecturer / Contractual Lecturer** posts in **CSE, CS, CE, SWE, IT** and related departments at Bangladeshi private universities. Each posting has its minimum requirements and a **⚠ warning when a Master's degree is required**. | working |
| `corporate_scout/` | Entry-level (0–2 yrs) CSE-graduate jobs at Dhaka companies (software, telecom, companies with IT departments), with a tentative salary | working: crawler, filters, NEW tracking, salary and report (spec: `docs/corporate-scout-spec.md`) |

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

## Setup (once)
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```
Optional extras for JavaScript-built pages and scanned/image circulars (recommended: the daily
run uses `--render`):
```bash
pip install -r requirements-extras.txt
python -m playwright install chromium     # for --render
# --ocr also needs Tesseract: https://github.com/UB-Mannheim/tesseract/wiki
```
Run every command from the repo root, with the virtual environment activated.

## Run it
```bash
# Corporate scout: entry-level CSE jobs at Dhaka companies
python -m corporate_scout --render --open              # full run (about 5 min), opens the report
python -m corporate_scout --open                       # faster, but misses JavaScript-built careers pages
python -m corporate_scout --only "LEADS,Vivasoft" -v   # a few companies, verbose log
python -m corporate_scout --category software,telecom  # only some categories

# Lecturer scout: lecturer posts at private universities
python -m lecturer_scout --render --ocr --open         # full run, opens the report
python -m lecturer_scout --only "BRAC,East West" -v    # a few universities

# One page linking both reports, with today's NEW counts
python -m common.index                                 # writes output/index.html

# Both scouts and the index, as the daily task does
run_daily.bat                                          # Linux/macOS: ./run_daily.sh
```

### Reading the reports
Open `output/index.html`, or `output/corporate/report.html` / `output/lecturer/report.html`.
- **NEW** marks postings first seen on this run; run it again and they lose the badge.
  "Only new" shows just those.
- Eligible postings come first. **⚠ close calls** follow: Master's required, more than 2 years
  (a minimum of 3 at most), a senior title, or a talent pool / CV bank. Jobs outside Dhaka are
  dropped; remote jobs open to Bangladesh are tagged `remote`.
- Checkboxes hide expired posts, ⚠ close calls or internships; a drop-down picks a category;
  click a column heading to sort.
- **Salary:** a **bold** figure is stated in the posting. An *italic "est."* range is a rough
  estimate from public salary surveys (hover for the source), never an offer.
- The "Site coverage" table at the bottom lists every company or university and why it gave
  nothing (unreachable, blocked, no careers page, needs `--render`).

Each scout also writes CSVs to its `output/` folder: `jobs.csv` (what the report shows),
`new_jobs.csv`, `site_status.csv`, `seen.json` (what has been seen before: don't delete it, or
everything shows as NEW again) and `history/`. The corporate scout adds `rejected.csv` (every
posting it dropped, and why) and `postings_raw.csv`.

### Corporate scout options
| flag | what it does |
|---|---|
| `--only "Pathao,Therap"` | crawl only companies whose name contains these words |
| `--category software,telecom` | crawl only these categories (from `companies.csv`) |
| `--render` | render JavaScript-built careers pages (needs Playwright) |
| `--ocr` | read image/scanned circulars (needs Tesseract) |
| `--open` | open the report when done |
| `--have-masters` | turn off the Master's warning (once you have one) |
| `--no-salary` | skip salary estimates (salaries stated in postings are still shown) |
| `--out FOLDER` | write to another folder instead of `output/corporate/` |
| `--workers N` | companies crawled in parallel (max 8; 3 with `--render`) |
| `--config FILE` | filter settings (default `corporate_scout/config.yaml`) |
| `--list FILE` / `--extra FILE` | company list (default `companies.csv`) / your own extra companies (`companies_extra.csv`) |
| `-v` | verbose log: shows every dropped posting and why |

### Lecturer scout options
| flag | what it does |
|---|---|
| `--only "BRAC,NSU"` | crawl only universities whose name contains these words |
| `--render` | render JavaScript-heavy pages (needs Playwright) |
| `--ocr` | read image/scanned circulars (needs Tesseract) |
| `--open` | open the report when done |
| `--have-masters` | turn off the Master's warning (once you have one) |
| `--out FOLDER` | write to another folder instead of `output/lecturer/` |
| `--workers N` | universities crawled in parallel |
| `--list FILE` | university list (default `lecturer_scout/universities.csv`) |
| `-v` | verbose log |

### Adding companies and salary figures
- Add a company to `corporate_scout/companies_extra.csv` (same columns as `companies.csv`:
  name, category, homepage, careers_url…). Leave `careers_url` empty and it will be looked for.
- Check the company list now and then: `python -m corporate_scout.verify`
  (report: `output/corporate/verify_companies.csv`).
- Filter settings (job titles, experience limits, locations, skills that raise the fit score)
  are in `corporate_scout/config.yaml`.
- Salary figures you look up yourself (e.g. on betonkemon.com, which may not be scraped) go in
  `salary/salary_reference.csv` with their source and date; see `salary/BETONKEMON_NOTES.md`.

## Run it daily
- **Windows:** double-click `schedule_windows.bat` once. It registers the `JobScout` task
  for 9:00 every day. Remove it with `schtasks /Delete /TN JobScout /F`.
- **Linux:** `chmod +x run_daily.sh` and add to `crontab -e`:
  `0 9 * * * /full/path/to/repo/run_daily.sh`

The daily run runs both scouts (with `--render`), then writes `output/index.html`. Logs go to
`output/corporate/last_run.log` and `output/lecturer/last_run.log`.

## With Claude Code (VS Code or Claude Desktop)
Open this folder and ask, e.g.:
- "Run both scouts and summarise the new postings."
- "Fix the unreachable companies in output/corporate/site_status.csv."
- "Add <Company> to the corporate scout." / "Add <University> to the list."

`CLAUDE.md` (and `lecturer_scout/CLAUDE.md`, `corporate_scout/CLAUDE.md`) tell Claude how to
run, maintain and report on it.

## Tests
```bash
pip install -r requirements-dev.txt
pytest -q
```

## Limits
- Circulars posted only on Facebook or as images are missed unless you use `--ocr`.
- bdjobs.com's robots.txt disallows crawlers, so companies and universities that post only
  there appear as a link, never read. LinkedIn is not scraped.
- Some sites block automated visitors (HTTP 403, CAPTCHA, login walls: bKash, Unilever,
  Bangladesh Bank, Robi…). These are reported in "Site coverage" and not worked around.
- **Salary:** the lecturer report shows a salary only when the circular states it. Corporate
  estimates come from a small reference table (`salary/salary_reference.csv`) of survey figures:
  rough, by role, not by company.
- Requirement extraction uses keyword rules. "not stated on page" means read the
  circular yourself.
- Homepages in `lecturer_scout/universities.csv` came from a best-effort list. Check
  `output/lecturer/site_status.csv` now and then and fix any unreachable ones.
