# Corporate Scout — instructions for Claude

General rules (Jabir's profile, politeness, salary honesty, never deleting `seen.json` /
`history/`) are in the root `CLAUDE.md`. The spec is `docs/corporate-scout-spec.md`.
Status: Phase 2 (company list) done; the crawler (Phase 3) is not built yet.

## Files
- `companies.csv`: the company list. Columns: `name, category, homepage, careers_url, ats,
  ats_id, dhaka_office, notes, verified_on`. `verified_on` empty = not yet verified.
- `companies_extra.csv`: same columns, for companies Jabir adds by hand.
- `verify.py`: checks each company (homepage, careers page, ATS + endpoint, "email your CV",
  Dhaka address). `ats/detect.py` (detection) and `ats/probe.py` (endpoint check).

## ats values
`lever` `greenhouse` `workable` `smartrecruiters` `recruitee` `workday` (+ personio, bamboohr,
breezy, teamtailor): read from the board. `html`: crawl `careers_url` (also used for hosted
boards without JSON: Freshteam, Trakstar, Hrythmic, Google Forms, and render-only ATS such as
SuccessFactors / Oracle, which `notes` names). `bdjobs`: link only, never fetched (robots.txt
disallows all bots). `unknown`: no careers page found; the company recruits via bdjobs,
LinkedIn or email.

## Facts found while building the list (2026-12-07)
- `api.smartrecruiters.com` robots.txt allows only LinkedInBot: read the public
  `careers.smartrecruiters.com/{id}` / `jobs.smartrecruiters.com/{id}` pages instead.
- `api.lever.co` sets `Crawl-delay: 1`; the fetcher honours Crawl-delay (capped at 10 s).
- Standard Chartered's SuccessFactors portal disallows bots in robots.txt: not readable.
- bKash, Unilever BD, Nestlé BD, PwC BD, Singer, Pubali and foodpanda BD answer HTTP 403 to
  automated requests. Don't work around it (no header tricks, proxies or browser fakes).
- Several BD sites time out from this PC (Teletalk, PRAN-RFL, Summit, aamarPay…): retried each run.
- Dropped companies and reasons: `output/corporate/dropped_companies.csv`.

## Maintaining the list (monthly)
```bash
python -m corporate_scout.verify               # report: output/corporate/verify_companies.csv
python -m corporate_scout.verify --render --only "Name1,Name2" --apply
```
`--apply` fills only empty cells; hand edits win. To re-detect a company, clear its
`careers_url`/`ats`/`ats_id` cells first. Use official domains only.
