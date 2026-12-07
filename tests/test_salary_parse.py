"""salary/parse.py: salaries stated in postings, as monthly BDT."""
import pytest

from salary.parse import parse_salary


@pytest.mark.parametrize("text,lo,hi", [
    ("Salary: Tk. 35,000-45,000 (Monthly)", 35000, 45000),
    ("Salary Range: BDT 25000 - 35000 per month. Deadline: 25 Dec 2026", 25000, 35000),
    ("Salary ৳30,000 – ৳40,000", 30000, 40000),
    ("Salary: 35-45k", 35000, 45000),
    ("Salary: 30k to 40k BDT", 30000, 40000),
    ("Compensation: Tk 50,000/- monthly", 50000, 50000),
    ("Salary: BDT 3.5 lakh per annum", 29167, 29167),
    ("Annual salary: Tk 6,00,000", 50000, 50000),
    ("Salary: Tk 1.2 lakh per month", 120000, 120000),
    ("বেতন: ৩৫,০০০ টাকা (মাসিক)", 35000, 35000),
    ("Pay scale: Tk 22,000-53,060", 22000, 53060),
    ("Remuneration: Negotiable (expected range Tk 40,000 - 60,000)", 40000, 60000),
    ("Monthly stipend: BDT 15,000 for interns", 15000, 15000),
    ("Salary: 25000 Taka", 25000, 25000),
])
def test_amounts(text, lo, hi):
    s = parse_salary(text)
    assert (s.min_bdt, s.max_bdt) == (lo, hi), s
    assert s.found and s.listed


def test_lakh_without_period_is_read_as_yearly_with_note():
    s = parse_salary("Salary: Tk 6 lakh")
    assert (s.min_bdt, s.max_bdt) == (50000, 50000)
    assert "yearly" in s.note


def test_negotiable_only():
    s = parse_salary("Job Type: Full time. Salary: Negotiable. Experience: 1-2 years")
    assert s.negotiable and s.min_bdt is None
    assert s.listed == "Salary: Negotiable"
    assert s.note == "Negotiable in posting"


def test_negotiable_with_range_keeps_both():
    s = parse_salary("Salary: Tk 30,000-40,000 (Negotiable)")
    assert s.negotiable and (s.min_bdt, s.max_bdt) == (30000, 40000)


@pytest.mark.parametrize("text", [
    "Salary: As per company policy",
    "Salary & benefits: as per university rules",
    "Compensation: Competitive salary and benefits",
])
def test_policy_wording_is_not_a_salary(text):
    s = parse_salary(text)
    assert not s.found and s.min_bdt is None
    assert s.note.startswith("posting says:")


@pytest.mark.parametrize("text", [
    "Application fee: Tk 500 (non-refundable). Apply by 30 December 2026.",
    "We are hiring 3 Software Engineers with 2 years experience. Call 01711-000000.",
    "Salary: Negotiable. Deadline: 31 December 2026",   # the year is not an amount
    "Salary grade 9 as per pay scale 2015",
    "Pay the bank draft of Tk 1,000 to the Registrar",
])
def test_no_false_amounts(text):
    s = parse_salary(text)
    assert s.min_bdt is None


def test_listed_text_is_the_postings_own_words():
    s = parse_salary("Location: Dhaka. Salary: Tk. 35,000-45,000 (Monthly). Deadline: 1 Jan 2027")
    assert s.listed.startswith("Salary: Tk. 35,000-45,000")
    assert "Deadline" not in s.listed


def test_empty():
    s = parse_salary("")
    assert not s.found and s.listed == "" and s.note == ""
