# Job Scouts — instructions for Claude

This repo holds two scrapers that look for jobs for Jabir on the employers' own websites:

| tool | what it finds | status |
|---|---|---|
| `lecturer_scout/` | Lecturer / Contractual Lecturer posts in CSE, CS, SWE and IT departments at Bangladeshi private universities | working. Don't break it |
| `corporate_scout/` | Entry-level (0–2 yrs) CSE-graduate jobs at Dhaka companies: software, telecom, and companies with IT departments | being built (Phases 0–5 done). Spec: `docs/corporate-scout-spec.md` |

## The user (use for filtering and for flags in the report)
- BSc in CSE, BRAC University, graduated 2026, CGPA 3.97/4.00. **No Master's degree.**
- Experience: fresh graduate, roughly 0 years of full-time industry work. Student Tutor
  (Data Structures, Algorithms), research in computer vision (CUDA, 3D face reconstruction),
  NLP, human-centred AI.
- **Must be in Dhaka.** Jobs outside Dhaka are dropped. Remote roles open to people
  in Bangladesh are kept but tagged `remote`.
- Wants: roles a CSE graduate with 0–2 years can apply for. Postings that require a
  Master's or more than 2 years stay visible only if they are close calls, and are
  marked with a ⚠ warning. They are never shown as a normal match.

## Repo layout (target after the corporate build)
```
common/              shared code: fetching, robots.txt, seen/NEW tracking, report, history, salary
lecturer_scout/      university scout: scout.py, universities.csv, CLAUDE.md
                     (run as `python -m lecturer_scout`; flags must keep working exactly as before)
corporate_scout/     corporate scout package + companies.csv + config.yaml
salary/              salary lookups: betonkemon client, cache, salary_reference.csv
tests/               pytest with saved HTML/JSON fixtures, so tests don't hit the internet
output/lecturer/  output/corporate/   reports, CSVs, seen.json, history/
docs/                specs
```

## Commands
```bash
python -m venv .venv && .venv\Scripts\activate        # Windows (Linux: source .venv/bin/activate)
pip install -r requirements.txt
python -m lecturer_scout --open
python -m corporate_scout --open
python -m corporate_scout --only "Brain Station,Grameenphone" -v   # quick test
python -m common.index                               # output/index.html linking both reports
pytest -q
```

## Working rules
- **Plan first, then build in the phases in the spec.** Stop after each phase for the
  user's OK.
- **Check the lecturer scout doesn't break:** run `python -m lecturer_scout --only "BRAC,East West" --render`
  before and after any change to `common/`. Compare the outputs, ignoring the new
  salary columns.
- **Tests:** every parser, filter or ATS adapter gets a pytest with a saved fixture
  (`tests/fixtures/`). Tests must pass offline.
- **Show the real verification step:** the actual command and output. Don't claim
  something works without running it.
- **Be a polite scraper:** keep robots.txt checks, a real User-Agent, ≥0.5 s between
  requests to one host, ≤8 hosts in parallel, and caching. Prefer official JSON
  endpoints of an ATS over scraping HTML.
- **LinkedIn:** don't scrape it. It needs a login and its terms forbid scraping.
  Job boards such as bdjobs.com are a *secondary* source only. Use them only where
  robots.txt allows, and always label the source.
- **betonkemon.com:** read its robots.txt and terms before automating it. If it
  disallows bots, needs a login, or blocks requests, don't work around it (no fake
  logins, no CAPTCHA solving, no proxies). Use the fallback in the spec and tell the user.
- **Salary honesty:** the salary column must always say where the number came from.
  An estimate must never look like an advertised salary.
- Never delete `seen.json` or `history/` unless the user asks.
- Don't apply for jobs or submit forms on the user's behalf.

## After a run, report to the user
1. New, non-expired postings, corporate first: company, title, location, experience
   asked, deadline, **tentative salary + its source**, link.
2. ⚠ flags (Master's required, >2 yrs, outside Dhaka) shown clearly. Postings he is
   eligible for come first.
3. Number of unreachable sites (from `site_status.csv`) and anything that needs fixing.

## Daily schedule
`run_daily.bat` / `run_daily.sh` run both scouts. On Windows, `schedule_windows.bat`
registers a 9:00 daily task (`JobScout`). On Linux, use cron. Logs go to
`output/lecturer/last_run.log` and `output/corporate/last_run.log`.
