# Corporate Scout — specification

## 1. Goal
Every day, find **entry-level jobs (0–2 years of experience) that a CSE graduate can apply
for at companies located in Dhaka**. Read the **employers' own career pages and
their applicant-tracking systems (ATS)**, because LinkedIn and bdjobs alone miss many
postings. Show each posting with a **tentative salary** and say where that number came from.

Target employers:
- **Software / IT services / product companies:** local firms and the Dhaka offices of foreign ones
- **Telecom & ISP:** mobile operators, tower companies, vendors (Huawei, Ericsson, Nokia…), ISPs
- **Fintech / MFS / e-commerce / startups**
- **Any large company with an IT department:** banks, conglomerates, FMCG, pharma.
  Include their technology management-trainee programmes.

## 2. Sources, in priority order
1. **ATS JSON APIs**, found from the company's careers page. Verify every endpoint by
   fetching it; these are starting points, not guarantees:
   - Lever: `https://api.lever.co/v0/postings/{company}?mode=json`
   - Greenhouse: `https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true`
   - Workable: `https://apply.workable.com/api/v3/accounts/{subdomain}/jobs` (POST) or the widget API
   - SmartRecruiters: `https://api.smartrecruiters.com/v1/companies/{id}/postings`
   - Recruitee: `https://{sub}.recruitee.com/api/offers/`
   - Workday: `https://{tenant}.wd{N}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` (POST, JSON body)
   - Others to detect, where feasible: BambooHR, Teamtailor, Breezy, Personio, Zoho Recruit,
     SAP SuccessFactors. If an ATS can't be read reliably, log it in `site_status.csv`.
2. **Company careers pages (HTML/PDF)**. Reuse the lecturer scout's approach: discover
   the careers link from the homepage, follow detail pages and PDF circulars, and use
   Playwright rendering only when a page is JS-built.
3. **Company job lists hosted on job boards.** Many BD companies' "Career" link points
   to their bdjobs company page. Follow it only if robots.txt allows. Source = `bdjobs (company page)`.
4. **Optional, off by default:** keyword search on bdjobs for discovery, and only if
   allowed. Never LinkedIn.

## 3. Company list — `corporate_scout/companies.csv`
Columns: `name, category, homepage, careers_url, ats, ats_id, dhaka_office, notes, verified_on`
- `category`: software | telecom | isp | fintech | ecommerce | bank | conglomerate | fmcg | pharma | other
- `ats`: lever | greenhouse | workable | smartrecruiters | recruitee | workday | html | bdjobs | unknown
- `dhaka_office`: yes | hq_elsewhere | unknown. Check where the office is, not where it's registered.
- Build it from `docs/company-seed-list.md`, then **grow it with web research**: the BASIS
  member directory, the "careers" pages of well-known Dhaka tech firms, and telecom/bank
  lists. Target: **≥120 companies** with a verified official domain. Show the list to
  the user before crawling.
- A `companies_extra.csv` (same columns) lets the user add companies by hand.

## 4. Filters (all configurable in `corporate_scout/config.yaml`)
A posting is kept when **all** of these pass. Each rejection reason is logged (with `-v`)
so filters can be tuned.

**4.1 Location — must be in Dhaka**
- Keep: Dhaka, plus area names such as Gulshan, Banani, Baridhara, Bashundhara, Mohakhali,
  Tejgaon, Karwan Bazar, Dhanmondi, Mirpur, Uttara, Motijheel, Badda, Niketan, Panthapath,
  Farmgate, Mohammadpur, Rampura, Khilgaon.
- Tag `greater-dhaka` (kept, with a flag): Gazipur, Savar, Ashulia, Narayanganj, Tongi, Keraniganj.
- Tag `remote`: remote jobs open to people in Bangladesh (kept, with a flag).
- Drop: other cities (Chattogram, Sylhet, Khulna, Rajshahi…) and foreign locations.
  Drop multi-city posts only if Dhaka isn't one of the cities.
- If location is missing, take the company's Dhaka office location and tag `location assumed`.

**4.2 Experience — 0 to 2 years**
- Parse "0-2 years", "1+ years", "at least 2 years", "fresh graduate(s)", "freshers",
  "entry level", "no experience required", "trainee", "intern", "junior", "associate".
- Keep if the **minimum** required years is ≤ 2, or an entry-level phrase appears.
- Experience not stated: keep and tag `experience not stated`, unless the title says
  Senior/Lead/Principal/Manager/Head/Architect, in which case drop it.
- Internships: separate type `internship`, on by default and filterable in the report.

**4.3 Role — fits a CSE graduate**
- Keep titles and bodies about: software/backend/frontend/full-stack/mobile/web engineer
  or developer, SQA/QA/test automation, DevOps/SRE/cloud, data engineer/analyst/scientist,
  ML/AI/computer vision/NLP engineer, research engineer, database/DBA, network/system
  engineer/administrator, IT officer/executive/support, cyber security/SOC, ERP/SAP,
  technical support engineer, solutions/pre-sales engineer, telecom engineer (core, RAN,
  OSS/BSS, NOC), business/systems analyst, product/technical trainee, Management
  Trainee in Technology/IT/Digital, Graduate Trainee Engineer.
- The education field, if present, must accept CSE/CS/SWE/IT/ICT/EEE-or-CSE. Drop if it
  requires only non-CSE degrees (e.g. "BBA/MBA only").
- Drop: sales/marketing/HR/finance roles that only *mention* IT.

**4.4 Flags (kept but marked ⚠ in the report)**
- `masters_required`: the user has no Master's. Reuse the lecturer scout's requirement detector.
- `experience > 2` when the posting says "2–3 years". These are close calls; show them, don't hide them.
- `deadline passed`. Hidden by default in the report.

**4.5 Nice to have: `fit` highlight**
Bump postings that mention computer vision, CUDA/GPU, PyTorch, deep learning, NLP, ML or
research. These match the user's background.

## 5. Tentative salary — new columns (both scouts)
| column | meaning |
|---|---|
| `salary_listed` | the raw text from the posting ("Tk. 35,000–45,000 (Monthly)", "Negotiable") or empty |
| `salary_min_bdt`, `salary_max_bdt` | **monthly** BDT. Yearly figures are ÷12; lakh/k notation is parsed |
| `salary_source` | `posting` · `betonkemon: company+role` · `betonkemon: role` · `reference table` · `none` |
| `salary_note` | e.g. "Negotiable in posting; estimate shown", sample size or date from betonkemon if shown |

Lookup order:
1. **The posting itself.** Parse BDT amounts, ranges, "Negotiable", monthly/yearly. If it
   says Negotiable, still look up an estimate and say so in `salary_note`.
2. **betonkemon.com.** *First investigate the site*: its structure, URL patterns for
   company and role pages, whether data is server-rendered or JS, robots.txt, and
   terms. Write the findings in `salary/BETONKEMON_NOTES.md`. Then build `salary/betonkemon.py`:
   - Look up by company + closest role (normalised titles: "Software Engineer",
     "Junior Software Engineer", "SQA Engineer", "Network Engineer"…), then by role only.
     Prefer entry-level / 0–2 yrs figures if the site splits by experience.
   - Cache results in `output/salary_cache.json` for 30 days. Allow at most 1 request
     every 2 s and stop after N lookups per run.
   - If the site disallows bots, needs a login, or blocks requests, **don't work around
     it.** Disable this source, log why, and fall back to step 3.
3. **`salary/salary_reference.csv`**: a small table the user can edit, keyed by
   role × experience band × company category. Fill it with clearly sourced figures
   and a `source,date` column. Label results as `reference table`.
4. Otherwise `none`.

In the report, show estimates in *italics* with "est." and their source on hover.
An estimate must never look like an advertised salary.

## 6. Output — `output/corporate/`
- `report.html`: same look and feel as the lecturer report. Columns: NEW, company,
  category, title, location tag, experience asked, deadline, **tentative salary**,
  flags (⚠), fit, link. Filters: hide expired, only new, hide ⚠ Master's/>2 yrs,
  category, internships, remote.
- `jobs.csv`, `new_jobs.csv`, `site_status.csv`, `seen.json`, `history/jobs_YYYY-MM-DD.csv`.
- Optional: one combined `output/index.html` linking both reports, with today's NEW counts.

## 7. Dedup & NEW tracking
- Key = company + normalised title + (ATS job id or canonical URL). The same job found
  through the ATS and the HTML page counts once; prefer the ATS record.
- Postings first seen today are marked NEW. Keep `first_seen` and `last_seen`. Postings
  no longer listed get `closed_on` in the history.

## 8. CLI
```
python -m corporate_scout [--only "A,B"] [--category software,telecom] [--render] [--ocr]
                          [--no-salary] [--include-boards] [--open] [-v]
```

## 9. Build phases (stop after each one for the user's OK)
1. **Refactor:** move shared code into `common/` and add the salary columns to the
   lecturer scout. *Check:* pytest, and that a lecturer run with `--only` matches its old output.
2. **Company list:** research and build `companies.csv` (≥120, verified, with ATS detected).
   *Check:* a table summary by category and ATS. The user reviews it.
3. **Crawlers:** ATS adapters + HTML crawler. *Check:* fixture tests, plus a live run on
   5 companies (one per ATS type).
4. **Filters:** *Check:* a labelled test set of ≥40 real titles/snippets (keep/drop with
   reasons), ≥90% agreement. Print the mismatches.
5. **Salary:** investigate betonkemon, build the client, cache and fallback. *Check:*
   10 sample lookups printed with their sources.
6. **Report + schedule:** HTML report, `run_daily` scripts that run both scouts, README update.
   *Check:* a full live run, report screenshot, counts, and the unreachable-sites list.

## 10. Known limits to state in the README
- Image-only circulars and Facebook-only posts are missed (OCR is optional).
- Salary estimates are rough guides from crowd-sourced data, not offers.
- Some ATS (SuccessFactors, Taleo, custom portals) may only work with `--render`, or not at all.
