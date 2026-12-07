# Prompts to paste into Claude Code (VS Code)

Put `CLAUDE.md` in the repo root, replacing the old one, and the `docs/` folder next to it.
Then open the repo in VS Code, start Claude Code, press **Shift+Tab** until it says
**plan mode**, and paste Prompt 1.

---

## Prompt 1 — plan (paste this first)

```
Read CLAUDE.md, docs/corporate-scout-spec.md and docs/company-seed-list.md, then look
through the existing lecturer_scout.py and its output folder.

I want a second tool in this repo, the Corporate Scout. It finds entry-level jobs
(0–2 years of experience) for a CSE graduate at companies in Dhaka: software
companies, telecoms, and any company with an IT department. It reads the companies'
own career pages and job systems (ATS), not just job boards. It also adds a
"tentative salary" column. The salary comes from the posting if it's listed,
otherwise it's an estimate from betonkemon.com, labelled as an estimate. Add the same
salary column to the lecturer scout too.

Before writing any code, give me a plan that covers:
1. How you'll split shared code (fetching, robots.txt, seen/NEW tracking, report,
   history) into a common module without breaking lecturer_scout.py.
2. Which ATS platforms you'll support and how you'll detect each one from a career page.
3. How you'll check betonkemon.com (structure, robots.txt, terms) and the fallback if
   scraping it isn't allowed or doesn't work.
4. The filter logic for Dhaka location, 0–2 years of experience, and CSE-relevant roles.
5. The phases from docs/corporate-scout-spec.md §9, with what I'll be able to test
   after each one.
List anything in the spec you think is wrong or risky. Don't start building until I approve.
```

## Prompt 2 — after you approve the plan

```
Approved. Build it phase by phase as in the spec. After each phase, run the tests
and the check listed for that phase, show me the result, and stop for my OK
before the next phase. Phase 2 (the company list) needs real web research: show me
companies.csv before any crawling.
```

## Prompts for later

- Daily use: `Run both scouts and give me today's new postings: corporate first, sorted by deadline, with the salary column.`
- Grow the list: `Add 30 more Dhaka software/IT companies from the BASIS member directory to companies.csv. Verify each careers page.`
- Fix gaps: `Look at output/corporate/site_status.csv and fix every unreachable or "no careers page found" company.`
- Tune: `<Company> posted "<job title>" and the scout missed it. Find out why and fix the filter.`
