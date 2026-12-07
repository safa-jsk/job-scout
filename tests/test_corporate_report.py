"""report.html for the corporate scout: NEW badges, ⚠ rows, estimate styling, filters, category select."""
import datetime as dt
import re

from corporate_scout.html_crawler import CompanyStatus
from corporate_scout.report import write_report


def job(**kw):
    j = {"company": "Acme", "category": "software", "title": "Junior Software Engineer", "url": "https://acme.com/j/1",
         "label": "keep", "is_new": True, "first_seen": "2026-12-07", "job_type": "job", "location": "Dhaka",
         "location_tag": "dhaka", "experience": "0-2 yrs", "flags": "", "tags": "", "fit": 0, "fit_terms": "",
         "deadline": "2026-12-20", "deadline_text": "", "source": "lever", "snippet": "Build things.",
         "salary_listed": "", "salary_min_bdt": 23333, "salary_max_bdt": 39918,
         "salary_source": "reference table: payscale.com", "salary_note": "software engineer, entry level"}
    j.update(kw)
    return j


def test_report(tmp_path):
    jobs = [job(),
            job(title="Data Engineer", label="warn", flags=">2 yrs", is_new=False, category="telecom",
                salary_listed="Tk 50,000", salary_min_bdt=50000, salary_max_bdt=50000, salary_source="posting"),
            job(title="Old SQA", deadline="2026-11-01", flags="deadline passed", job_type="internship",
                tags="internship", location_tag="remote")]
    st = [CompanyStatus("Acme", "software", "lever", "https://acme.com", reachable=True, scanned_ok=True,
                        postings=3, careers_pages=["https://jobs.lever.co/acme"]),
          CompanyStatus("Down Ltd", "bank", "html", "https://down.bd", note="homepage unreachable (timeout)")]
    out = tmp_path / "report.html"
    write_report(out, jobs, st, dt.datetime(2026, 12, 7, 9, 0), {"Acme": 3}, "betonkemon.com is not used")
    h = out.read_text(encoding="utf-8")
    assert h.count('<span class="new">NEW</span>') == 2
    assert '<tr class="warnrow" data-cat="telecom">' in h and "⚠ asks for more than 2 years" in h
    assert '<tr class="expired intern remote" data-cat="software">' in h
    assert 'class="sal-est"' in h and '<span class="sal" title="In the posting: Tk 50,000">৳50,000/mo</span>' in h
    assert '<select id="cat"><option value="">all</option><option value="software">software</option>' in h
    assert 'id="hideExp" checked' in h and "betonkemon.com is not used" in h
    assert "Down Ltd" in h and "unreachable" in h
    # The filter script the page runs: rows hidden by "Hide expired" (ticked by default).
    rows = re.findall(r'<tr class="([^"]*)" data-cat', h)
    assert [("expired" in r) for r in rows] == [False, False, True]


def test_lecturer_report_unchanged_without_new_options(tmp_path):
    from common.report import Filter, render_report
    out = tmp_path / "r.html"
    render_report(out, page_title="t", heading="h", subtitle="s", kpis=[(1, "x")], search_placeholder="p",
                  filters=[Filter("a", "A", ".a")], columns=["c"], rows=["<tr><td>1</td></tr>"], empty_message="e",
                  coverage_summary="cs", coverage_columns=["cc"], coverage_rows=[])
    h = out.read_text(encoding="utf-8")
    assert "<select" not in h and "const S=" not in h and '<div class="kpis"><div class="kpi"><b>1</b>' in h
