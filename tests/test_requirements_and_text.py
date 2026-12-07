"""common/requirements.py, common/text.py and common/cse.py."""
import datetime as dt

import pytest

from common.cse import has_department
from common.requirements import analyze_requirements, requirements_summary
from common.text import find_deadline, to_ascii_digits
from lecturer_scout.scout import POSITION_RE


@pytest.mark.parametrize("text,masters", [
    ("Candidates must have a Master's degree in CSE.", "required"),
    ("MSc in CSE preferred.", "preferred"),
    ("BSc/MSc in Computer Science and Engineering.", "alternative"),
    ("Proficiency in MS Office is required.", ""),
    ("Master card holders get discounts", ""),
])
def test_masters_detection(text, masters):
    assert analyze_requirements(text)["masters"] == masters


def test_cgpa_experience_phd_summary():
    r = analyze_requirements("PhD required. Minimum CGPA 3.50 out of 4.00. At least 2 years of teaching experience. "
                             "Publications in journal articles are a plus.")
    assert r["phd"] == "required" and r["cgpa"] == "3.50/4.00" and r["experience"] == "2+ yrs"
    assert requirements_summary(r) == ("PhD required; CGPA 3.50/4.00; experience 2+ yrs; "
                                       "publications mentioned")


@pytest.mark.parametrize("text,iso", [
    ("Last date of application: 25 December 2026. Interviews in January.", "2026-12-25"),
    ("Apply on or before 05/01/2027", "2027-01-05"),      # day first
    ("Deadline: Jan 10, 2027", "2027-01-10"),
    ("Posted 2026-11-30", "2026-11-30"),                   # one date only
])
def test_find_deadline(text, iso):
    raw, d = find_deadline(text)
    assert raw and d == dt.date.fromisoformat(iso)


def test_find_deadline_none_when_ambiguous():
    assert find_deadline("Posted 1 Nov 2026; updated 3 Nov 2026") == ("", None)


def test_department_detection():
    assert has_department("Department of Computer Science and Engineering") == "Computer Science"
    assert has_department("Lecturer, CSE") == "CSE"
    assert has_department("We use it daily") is None
    assert has_department("Lecturer in IT", POSITION_RE) == "IT"   # weak acronym next to a position
    assert has_department("IT") is None


def test_bangla_digits():
    assert to_ascii_digits("৩৫,০০০") == "35,000"
