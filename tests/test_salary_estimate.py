"""Salary lookup order: posting → reference table → none; estimates never look listed."""
from salary.display import salary_cell
from salary.estimate import RefRow, canonical_role, load_reference, reference_estimate, salary_for

ROWS = [
    RefRow("software engineer", "0-2", "any", 23333, 39918, "averages", "payscale.com", "u", "2026-12-07"),
    RefRow("software engineer", "all", "any", 15816, 66925, "80% range", "paylab.com", "u", "2026-12-07"),
    RefRow("it (any role)", "all", "any", 14985, 65223, "80% range", "paylab.com", "u", "2026-12-07"),
]


def test_roles():
    assert canonical_role("Junior Machine Learning Engineer") == "machine learning engineer"
    assert canonical_role("Software Quality Assurance Engineer (SQA)") == "software engineer"
    assert canonical_role("Senior DevOps Engineer") == "devops engineer"
    assert canonical_role("Database Administrator (MSSQL)") == "database administrator"
    assert canonical_role("Management Trainee (Intern)") == "it (any role)"


def test_posting_salary_wins():
    s = salary_for("Junior Software Engineer", "Salary: Tk. 30,000-40,000 per month", "software", ROWS)
    assert (s.source, s.min_bdt, s.max_bdt) == ("posting", 30000, 40000)


def test_estimate_prefers_entry_level_and_says_so():
    s = salary_for("Junior Software Engineer", "Build web apps.", "software", ROWS)
    assert s.source == "reference table: payscale.com" and (s.min_bdt, s.max_bdt) == (23333, 39918)
    assert "entry level (0-2 yrs)" in s.note and s.listed == ""
    cell = salary_cell(s.listed, s.min_bdt, s.max_bdt, s.source, s.note)
    assert 'class="sal-est"' in cell and "est. ৳23k–40k/mo" in cell and "payscale.com" in cell


def test_negotiable_keeps_posting_and_notes_estimate():
    s = salary_for("Software Engineer", "Salary: Negotiable", "software", ROWS)
    assert s.source == "posting" and s.min_bdt is None and s.note.startswith("Negotiable in posting; estimate:")
    assert 'class="sal-neg"' in salary_cell(s.listed, s.min_bdt, s.max_bdt, s.source, s.note)


def test_fallback_and_none():
    assert reference_estimate("Technical Writer II", "software", ROWS).role == "it (any role)"
    assert salary_for("Technical Writer II", "", "software", []).source == "none"


def test_shipped_reference_table_is_sourced():
    rows = load_reference()
    assert len(rows) >= 8
    for r in rows:
        assert r.source and r.url.startswith("https://") and r.date and r.basis and 0 < r.min_bdt <= r.max_bdt < 500000
