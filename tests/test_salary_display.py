"""salary/display.py: a listed salary and an estimate must never look alike."""
from salary.display import salary_cell, salary_sort_value


def test_listed_salary_is_plain():
    h = salary_cell("Salary: Tk 35,000-45,000", 35000, 45000, "posting", "")
    assert 'class="sal"' in h and "৳35,000–45,000/mo" in h
    assert "est." not in h and "sal-est" not in h


def test_estimate_is_marked_and_names_its_source():
    h = salary_cell("", 30000, 40000, "reference table", "Negotiable in posting; estimate shown")
    assert 'class="sal-est"' in h and "est. ৳30k–40k/mo" in h
    assert "Source: reference table" in h and "not from the posting" in h
    assert 'class="sal"' not in h


def test_negotiable_and_none():
    assert "Negotiable" in salary_cell("Salary: Negotiable", None, None, "posting", "Negotiable in posting")
    h = salary_cell("", None, None, "none", "posting says: Salary: As per company policy")
    assert "sal-none" in h and "As per company policy" in h


def test_csv_strings_are_accepted_and_sort_value():
    assert "৳35,000/mo" in salary_cell("x", "35000", "35000", "posting", "")
    assert salary_sort_value("35000") == "000035000"
    assert salary_sort_value(None) == "000000000"
