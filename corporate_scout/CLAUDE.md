# Corporate Scout — instructions for Claude

General rules (Jabir's profile, politeness, salary honesty, never deleting `seen.json` /
`history/`) are in the root `CLAUDE.md`. The spec is `docs/corporate-scout-spec.md`.
Status: Phase 3 (crawler) built: writes raw, unfiltered postings. Filters (Phase 4), salary
(Phase 5) and the report (Phase 6) are next.

## Files
- `companies.csv`: the company list. Columns: `name, category, homepage, careers_url, ats,
  ats_id, dhaka_office, notes, verified_on`. `verified_on` empty = not yet verified.
- `companies_extra.csv`: same columns, for companies Jabir adds by hand.
- `verify.py`: checks each company (homepage, careers page, ATS + endpoint, "email your CV",
  Dhaka address). `ats/detect.py` (detection) and `ats/probe.py` (endpoint check).
- `cli.py` (`python -m corporate_scout`): crawls every company, writes
  `output/corporate/postings_raw.csv` and `site_status.csv`.
- `crawl.py`: one company → ATS adapter, HTML crawler, or bdjobs link (never fetched); `dedupe`.
- `ats/adapters.py`: Lever, Greenhouse, Workable, Recruitee, Workday (CXS, Bangladesh facet),
  SmartRecruiters (public HTML board + schema.org detail pages, since its API is robots-blocked).
- `html_crawler.py`: careers pages. In order of trust: schema.org JobPosting → detail page
  (job title + ≥3 advert cues) → inline advert blocks → **listing cards** (a job-title line plus
  ≥2 short facts: place, "3-5 Years Exp.", closing date, job type, Apply; or title-only cards
  under an "Open positions" heading). A card's own Apply/Details link is followed (also to a
  hosted board such as Novara), never Google Forms. Cards are `source = careers page (listing)`
  and thin: title + facts only.
- `structured.py`: schema.org JobPosting (JSON-LD and microdata). `posting.py`: the `Posting` record.
- `site_status.csv` notes say when a page reads "No jobs found" (so 0 is real), when a
  CAPTCHA / firewall page was served (`scanned_ok` = false: nothing is closed from that run),
  and when a render-only ATS needs `--render`.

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

## Facts found while building the crawler (2026-12-07)
- Grameenphone (career.grameenphone.com) is a Vue app: job cards only appear with `--render`,
  and they have no links. Its JSON API (port 8447) is behind a firewall that rejects bots:
  don't call it.
- Bangladesh Bank's erecruitment.bb.org.bd serves a CAPTCHA to bots: not worked around.
- Robi's robicareer.com shows jobs only after logging in: 0 postings is expected.
- 10 Minute School / Pathao collect applications with Google Forms; 10MS cards are titles only.
- Vivasoft's Apply links go to app.novara.com.my (no robots.txt; JS pages, readable with `--render`).
- Unilever's Workday (`unilever/wd3/Unilever_Experienced_Professionals`) has no Bangladesh
  location facet and a search for "Bangladesh" returns 0.
- Some BD sites (eGeneration) send `text/html` without a charset: `common.fetch.decode_html`
  then uses the page's `<meta charset>` / UTF-8 (requests alone garbles "–" into "â").
- foodpanda's careers page lists Delivery Hero jobs abroad with `validThrough` 2126: deadlines
  more than 550 days away are cleared (`crawl.tidy`); abroad locations are left for the filters.
- Bikroy is a classifieds site: other companies' job ads on it are not Bikroy jobs.
- Employee-review widgets ("Project coordinator · Dhaka / 3.0 / …") are skipped (`is_review`).

## Maintaining the list (monthly)
```bash
python -m corporate_scout.verify               # report: output/corporate/verify_companies.csv
python -m corporate_scout.verify --render --only "Name1,Name2" --apply
```
`--apply` fills only empty cells; hand edits win. To re-detect a company, clear its
`careers_url`/`ats`/`ats_id` cells first. Use official domains only.
