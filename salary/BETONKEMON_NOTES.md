# betonkemon.com — investigation (2026-12-07)

Checked from Jabir's PC with the scouts' User-Agent (`… JobScout/1.0`), one request each,
5–10 s apart: robots.txt, the homepage, the legal page (Bangla and English). No login, cookie,
header trick or proxy was used.

## What was found
| check | result |
|---|---|
| robots.txt | `User-Agent: *` · `Allow: /` · `Disallow: /admin` · `Disallow: /api` · `Crawl-delay: 10` |
| homepage | HTTP 200 (Vercel), redirects to `/bn`; server-rendered HTML (~300 KB, 65 scripts); sections Companies, Roles (`/bn/roles`), Departments, Compare, Benchmark |
| login | not needed to read pages; no login wall seen |
| blocking | none on these requests (in Phase 0 two quick fetches got HTTP 429) |
| terms (`/en/legal`, "Last updated: May 2026") | §5 Intellectual property: **"You may not scrape, copy, or redistribute the data in bulk without written permission. You're welcome to cite individual statistics for personal or journalistic use with credit to Beton Kemon."** §4 also forbids bots for mass-submitting. |

## Decision
robots.txt alone would allow polite page reads, but **the terms forbid scraping without written
permission**. So, as the plan says, **no automated betonkemon client is built**:
`salary.betonkemon.enabled: false` in `corporate_scout/config.yaml`, and every run logs why.
Nothing works around this.

## What is allowed, and how the scouts use it
- Citing individual statistics for personal use, with credit. Jabir can look up a role or company
  on betonkemon.com **in his browser** and add the figure to `salary/salary_reference.csv` with
  `source = betonkemon.com (manual, YYYY-MM-DD)` and the page URL. Those rows are used like any
  other reference row and say where they came from.
- If Beton Kemon ever gives written permission (or offers a public API for this), revisit this file
  before building anything; keep ≥10 s between requests (Crawl-delay) and stay out of `/api`.
