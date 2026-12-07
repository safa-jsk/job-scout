"""ATS adapters on real, trimmed board responses saved in tests/fixtures/ats/."""
import datetime as dt
import json

from conftest import FIXTURES
from corporate_scout.ats.adapters import (bangladesh_facets, parse_greenhouse, parse_lever, parse_recruitee,
                                          parse_smartrecruiters_board, parse_workable, parse_workday_detail)
from corporate_scout.posting import iso_date, relative_posted

ROW = {"name": "Acme", "category": "software"}
A = FIXTURES / "ats"


def load(name):
    return json.loads((A / name).read_text(encoding="utf-8"))


def test_lever_fieldnation_dhaka():
    ps = parse_lever(load("lever_fieldnation.json"), ROW)
    assert len(ps) == 4
    p = ps[0]
    assert p.source == "lever" and p.company == "Acme"
    assert p.title == "Customer Success Specialist (Night Shift)"
    assert p.location == "Dhaka" and p.country == "BD" and p.workplace == "hybrid"
    assert p.employment_type == "Full-time" and p.url.startswith("https://jobs.lever.co/fieldnation/")
    assert p.posted == iso_date(1794564239784) and len(p.ats_job_id) == 36
    assert "You might be a good fit if you have:" in p.description      # lists are kept
    assert any(x.location == "Minnesota" for x in ps)                  # the non-BD one, for the filters


def test_greenhouse():
    ps = parse_greenhouse(load("greenhouse_brainstation.json"), ROW)
    assert len(ps) == 3
    p = ps[0]
    assert p.title == "Event Coordinator" and p.location == "Toronto" and p.source == "greenhouse"
    assert p.employment_type == "Part-time" and p.posted == "2026-04-10"
    assert p.url.startswith("https://job-boards.greenhouse.io/brainstation/jobs/")
    assert "<p>" not in p.description and "&lt;" not in p.description and len(p.description) > 100


def test_workable():
    ps = parse_workable(load("workable_awesomemotive.json"), ROW)
    assert len(ps) == 3
    p = ps[0]
    assert p.title == "AI Engineer" and p.workplace == "remote" and p.country == "US"
    assert p.location == "Miami Beach, Florida, United States" and p.posted == "2026-11-09"
    assert p.extra["experience_level"] == "Mid-Senior level" and p.ats_job_id == "EAE33061D1"


def test_recruitee():
    ps = parse_recruitee(load("recruitee_bunq.json"), ROW)
    assert len(ps) == 3
    p = ps[0]
    assert p.title == "Product Owner - Reporting" and p.country == "NL"
    assert p.location.startswith("Amsterdam") and p.posted == "2026-12-03"
    assert p.url == "https://careers.bunq.com/o/product-owner-reporting"


def test_workday_detail_and_relative_dates():
    p = parse_workday_detail(load("workday_nvidia_detail.json"), ROW, "https://x")
    assert p.title == "Senior Security Engineer, Detection Engineering" and p.source == "workday"
    assert p.location.startswith("US, CA, Remote") and "US, TX, Remote" in p.location
    assert p.posted == "2026-11-25" and p.ats_job_id == "JR2022836"
    assert p.country == "United States of America" and len(p.description) > 200
    today = dt.date(2026, 12, 7)
    assert relative_posted("Posted 12 Days Ago", today) == "2026-11-25"
    assert relative_posted("Posted Yesterday", today) == "2026-12-06"
    assert relative_posted("Posted 30+ Days Ago", today) == "2026-11-07"


def test_workday_bangladesh_facet():
    data = {"facets": [
        {"facetParameter": "jobFamilyGroup", "values": [{"descriptor": "Engineering", "id": "e1"}]},
        {"facetParameter": "locationMainGroup", "values": [
            {"facetParameter": "locationCountry", "values": [
                {"descriptor": "India", "id": "in1"}, {"descriptor": "Bangladesh", "id": "bd1"}]}]}]}
    assert bangladesh_facets(data) == {"locationCountry": ["bd1"]}
    assert bangladesh_facets(load("workday_nvidia_list.json")) == {}    # NVIDIA has no BD location


def test_smartrecruiters_board():
    html = (A / "smartrecruiters_polygon_board.html").read_text(encoding="utf-8")
    jobs = parse_smartrecruiters_board(html, "https://careers.smartrecruiters.com/PolygonTechnology")
    assert len(jobs) == 8
    url, title, loc = next(j for j in jobs if "sqa" in j[0])
    assert title == "Software Quality Assurance Engineer (SQA)" and "Dhaka" in loc
    assert url.startswith("https://jobs.smartrecruiters.com/PolygonTechnology/744000158967569")
