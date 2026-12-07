"""Filters on labelled real postings (tests/fixtures/filters/cases.yaml) plus unit checks."""
import datetime as dt

import pytest
import yaml

from conftest import FIXTURES
from corporate_scout.filters import evaluate, experience_mentions, load_config
from corporate_scout.posting import Posting

TODAY = dt.date(2026, 12, 7)
CFG = load_config()
CASES = yaml.safe_load((FIXTURES / "filters" / "cases.yaml").read_text(encoding="utf-8"))


def posting(c: dict) -> Posting:
    return Posting(company=c["company"], category=c.get("category", ""), title=c["title"], url="",
                   source=c.get("source", ""), location=c.get("location", ""), country=c.get("country", ""),
                   workplace=c.get("workplace", ""), deadline=c.get("deadline", ""),
                   description=c.get("description", ""))


def run(c: dict):
    return evaluate(posting(c), {"dhaka_office": c.get("dhaka_office", "unknown")}, CFG, TODAY)


def test_labelled_cases_agreement(capsys):
    assert len(CASES) >= 40
    misses = []
    for c in CASES:
        v = run(c)
        if v.label != c["expect"]:
            misses.append(f"  #{c['id']:<3} {c['company'][:22]:22} {c['title'][:50]:50} expected {c['expect']:4} "
                          f"got {v.label:4} | {v.reason or ', '.join(v.flags + v.tags)} | label: {c['why']}")
    agree = 1 - len(misses) / len(CASES)
    with capsys.disabled():
        print(f"\nfilter agreement: {agree:.1%} ({len(CASES) - len(misses)}/{len(CASES)})")
        for m in misses:
            print(m)
    assert agree >= 0.90


@pytest.mark.parametrize("text,expected", [
    ("Experience Requirements:\n1 to 2 year(s)\nAge 25 to 40 years", [(1, 2)]),
    ("Three (03) to Six (06) years of industry experience.", [(3, 6)]),
    ("Experience\nMid-level (3-5 years)", [(3, 5)]),
    ("Over the past five years, we have served 200+ clients.", []),
    ("At least 1 year of experience in IT support\ntechnical operations (2 years preferred).", [(1, 1)]),
    ("- 6 months to 1 year of experience in live chat handling.", [(0.5, 1)]),
    ("2+ or more years building cloud-native applications", [(2, 2)]),
    ("Minimum 4–6 years in DevOps or infrastructure engineering roles.", [(4, 6)]),
    ("Two festival bonuses a year. 3 weeks paid leave per year.", []),
])
def test_experience_mentions(text, expected):
    assert [(m[0], m[1]) for m in experience_mentions(text)] == expected


def one(title="Software Engineer", location="", country="", workplace="", desc="", office="yes"):
    p = Posting("Acme", "software", title, "", "x", location=location, country=country, workplace=workplace,
                description=desc)
    return evaluate(p, {"dhaka_office": office}, CFG, TODAY)


def test_locations():
    assert one(location="House 5, Road 2, Gulshan-1").location_tag == "dhaka"
    assert one(location="Gazipur").location_tag == "greater-dhaka"
    assert one(location="Chattogram").reason == "outside Dhaka (Chattogram)"
    assert one(location="Dhaka / Chattogram").keep
    assert one(location="Remote", country="BD").location_tag == "remote"
    assert one(location="Remote - US", country="US").reason == "remote, limited to US"
    assert one(location="Remote (Anywhere)").location_tag == "remote"
    assert one(location="Mumbai", country="India").reason.startswith("outside Bangladesh")
    assert one(location="Head Office").location_tag == "location assumed"
    assert one(location="", office="unknown").location_tag == "location unknown"
    assert one(location="", desc="Job Location: Banani, Dhaka").location_tag == "dhaka"


def test_masters_and_deadline_flags():
    v = one(location="Dhaka", desc="Education: M.Sc in CSE is required. Experience: 1 year.")
    assert "Master's required" in v.flags and v.label == "warn"
    v = one(location="Dhaka", desc="B.Sc/M.Sc in CSE. Good knowledge of MS SQL Server and master data.")
    assert "Master's required" not in v.flags and v.label == "keep"
    p = Posting("Acme", "software", "Software Engineer", "", "x", location="Dhaka", deadline="2026-12-01")
    assert "deadline passed" in evaluate(p, {}, CFG, TODAY).flags


def test_roles_and_types():
    assert one(title="Business Development Executive (IT Solutions)", location="Dhaka").reason.startswith("non-tech")
    assert one(title="Sales Engineer", location="Dhaka").keep
    assert one(title="Management Trainee Officer", location="Dhaka", desc="Rotations in sales and HR.").reason \
        == "generic management trainee (no tech / IT / digital work)"
    v = one(title="Intern - Software Development", location="Dhaka")
    assert v.keep and v.job_type == "internship" and "internship" in v.tags
    v = one(title="Machine Learning Engineer (Computer Vision)", location="Dhaka", desc="PyTorch, CUDA, research")
    assert v.fit >= 5 and "cuda" in v.fit_terms


def test_talent_pool_is_a_close_call():
    desc = ("Areas: software development, SQA, system engineering, networking, technical support and "
            "IT infrastructure. Programming in Java or Python. Submit your CV.")
    for title in ("Experienced Professionals – Talent Pool", "Join our Talent Community",
                  "General Application - Software", "CV Drop: Future Opportunities"):
        v = one(title=title, location="Dhaka", desc=desc)
        assert "talent pool" in v.flags and v.label == "warn", title
    assert "talent pool" not in one(title="Software Engineer", location="Dhaka", desc=desc).flags
