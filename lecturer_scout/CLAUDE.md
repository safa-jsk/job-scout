# Lecturer Scout — instructions for Claude

The general rules for this repo (the user's profile, politeness, salary honesty, never deleting
`seen.json` / `history/`) are in the root `CLAUDE.md`. This file covers the lecturer scout only.

This package checks the career/job pages of Bangladeshi private universities for
**Lecturer / Contractual Lecturer** (and প্রভাষক) openings only.
Senior, Adjunct, Part-time, Visiting and Guest Lecturer posts are deliberately
excluded, because Jabir doesn't qualify for them. Openings must be in **CSE, CS, Computer Engineering,
Software Engineering, IT, ICT, CSIT, Data Science, AI, Cyber Security** and similar
departments. It records each posting's minimum requirements and warns when a
Master's degree is required.

The user (Jabir) has a BSc in CSE and **no Master's degree yet**. Postings that
*require* a Master's must stay in the results, marked with a warning. Never hide
them. "Master's preferred" and "BSc/MSc" postings are ones he can apply for.

## Files (paths from the repo root)
- `lecturer_scout/scout.py`: the scraper (Python 3.10+). Run it as `python -m lecturer_scout`.
  Fetching, robots.txt, requirement detection, seen.json, CSV and the HTML report are shared
  with the corporate scout in `common/`; salary parsing is in `salary/`.
- `lecturer_scout/universities.csv`: list of universities: `name,homepage,career_urls,city`.
  `career_urls` holds the university's dedicated career/job-circular pages, separated by
  spaces or `;`. Fill it in for every university: most don't post circulars on the
  homepage. They may be on another host (e.g. `career.bracu.ac.bd`, `jobs.northsouth.edu`,
  a Google Sites page). Links under those hosts are followed too.
- `output/lecturer/report.html`: the report to open in a browser
- `output/lecturer/jobs.csv`, `new_jobs.csv`, `site_status.csv`
- `output/lecturer/seen.json`: memory of postings already reported. Don't delete it, or
  every posting will show as NEW again.
- `output/lecturer/history/jobs_YYYY-MM-DD.csv`: one snapshot per run

## First-time setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```
Render + OCR extras (installed on Jabir's PC; the daily run uses `--render --ocr`):
```bash
pip install -r requirements-extras.txt
python -m playwright install chromium
```
- `--render` uses headless Chromium for pages whose content or links are built by JavaScript
  (e.g. BRAC's `career.bracu.ac.bd` with `#/` hash routes, Southeast, ADUST, UCTC). It caps
  workers at 3, so a full run takes about 30–40 minutes.
- `--ocr` needs the Tesseract program. It is found automatically on PATH or in
  `C:\Program Files\Tesseract-OCR`. The repo's `tessdata/` folder has English + Bangla
  (`ben.traineddata` from github.com/tesseract-ocr/tessdata_fast), so Bangla circulars are read too.
  Scanned PDFs are rasterised with `pypdfium2`; Poppler is not needed.

## Running (from the repo root)
```bash
python -m lecturer_scout --render --ocr --open   # full run (as scheduled), opens the report
python -m lecturer_scout --only "BRAC,East West" -v   # quick test on a few sites
```
A full run of ~70 universities takes about 20 minutes without the extras and 30–40
minutes with `--render --ocr`. That is longer than the 10-minute foreground limit,
so run it in the background and wait for the completion notice.

## What to tell the user after a run
1. Read `output/lecturer/new_jobs.csv` (and `jobs.csv` if asked for everything).
2. Summarise the **new, non-expired** postings in a short table: university,
   position, department, deadline, minimum requirements, link.
3. Put **⚠ Requires a Master's degree** clearly next to any posting where
   `warning` is set. List the ones he is eligible for first.
4. Where `requirements` says "not stated on page", open the posting URL (or its
   PDF circular) and read the real requirements before summarising. Circulars
   are often PDFs or images.
5. Mention briefly how many sites were unreachable (from `site_status.csv`).

## Maintaining the university list (do this monthly)
- Open `output/lecturer/site_status.csv`. For every row with `reachable=False` or the note
  "no career page found", search the web for that university's official website
  and careers/recruitment page. Fix `homepage` and/or fill `career_urls` in
  `lecturer_scout/universities.csv`, then re-run with `--only "<name>"` to confirm.
- The UGC Bangladesh website lists all approved private universities. Add missing
  ones whose programmes include CSE/CS/SWE/IT. Use the official domain only.
- Many BD universities post circulars only on Facebook or bdjobs.com. The scraper
  cannot read Facebook, and bdjobs.com's robots.txt disallows crawlers. If the user wants it,
  check bdjobs.com in the browser ("Lecturer CSE") and add those results to the summary,
  saying where they came from.

## Tuning the matching
These regexes decide what matches: `POSITION_RE` (job titles) in `lecturer_scout/scout.py`,
`DEPT_PHRASES_RE` / `DEPT_ACRONYM_RE` (departments) in `common/cse.py`, and
`MASTERS_RE` / `PREFERRED_RE` (requirement detection) in `common/requirements.py`.
The last two are shared with the corporate scout, so run `pytest -q` and the replay check in
`tests/regression/README.md` after changing them. If the user reports a
missed posting or a false match, adjust these. Then re-test on that university
with `--only` and `-v`.

## Rules
- Be polite to the sites. Keep the built-in delays and robots.txt checks. Don't
  raise `--workers` above 8 or remove `REQUEST_GAP`.
- Don't submit applications or fill in forms on the user's behalf.
- Never delete `output/lecturer/seen.json` or `output/lecturer/history/` unless the user asks.
