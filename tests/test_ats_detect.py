"""corporate_scout/ats/detect.py: ATS detection, careers links, email-CV pages, Dhaka evidence."""
import pytest

from common.fetch import clean_url
from corporate_scout.ats.detect import career_links, detect_ats, dhaka_evidence, email_cv


@pytest.mark.parametrize("html,ats,ats_id", [
    ('<a href="https://jobs.lever.co/pathao">Jobs</a>', "lever", "pathao"),
    ('<a href="https://jobs.eu.lever.co/acme/123-abc">x</a>', "lever", "acme"),
    ('<script src="https://boards.greenhouse.io/embed/job_board/js?for=optimizely"></script>', "greenhouse", "optimizely"),
    ('<iframe src="https://job-boards.greenhouse.io/fieldnation"></iframe>', "greenhouse", "fieldnation"),
    (r'"url":"https:\/\/apply.workable.com\/cefalo\/"', "workable", "cefalo"),
    ('<a href="https://shopup.workable.com/">Careers</a>', "workable", "shopup"),
    ('<a href="https://jobs.smartrecruiters.com/Optimizely">Open roles</a>', "smartrecruiters", "Optimizely"),
    ('<a href="https://acme.recruitee.com/o/backend-dev">x</a>', "recruitee", "acme"),
    ('<a href="https://hsbc.wd3.myworkdayjobs.com/en-US/external">x</a>', "workday", "hsbc/wd3/external"),
    ('<a href="https://acme.bamboohr.com/careers">x</a>', "bamboohr", "acme"),
    ('<a href="https://jobs.bdjobs.com/companyjobs.asp?id=123">See our jobs on bdjobs</a>', "bdjobs",
     "https://jobs.bdjobs.com/companyjobs.asp?id=123"),
    ('<a href="https://career5.successfactors.eu/career?company=nestle">x</a>', "successfactors",
     "career5.successfactors.eu/career?company=nestle"),
])
def test_detect(html, ats, ats_id):
    hits = detect_ats(html)
    assert hits and (hits[0].ats, hits[0].ats_id) == (ats, ats_id)


def test_marketing_links_are_not_tenants():
    assert detect_ats('<a href="https://www.workable.com/">Powered by Workable</a>') == []
    assert detect_ats('<a href="https://apply.workable.com/">x</a> <a href="https://help.recruitee.com">y</a>') == []


def test_page_url_counts():
    assert detect_ats("", "https://jobs.lever.co/chaldal")[0].ats_id == "chaldal"


def test_career_links_ranked():
    html = ('<a href="/about">About</a><a href="/blog/career-tips">Career tips</a>'
            '<a href="/join-us">Join us</a><a href="/careers">Careers</a>'
            '<a href="https://jobs.lever.co/x">Open positions</a>')
    links = [u for u, _ in career_links(html, "https://a.com/", clean_url)]
    assert links[0] == "https://jobs.lever.co/x"
    assert links[1] == "https://a.com/careers"
    assert "https://a.com/blog/career-tips" not in links and "https://a.com/about" not in links


def test_email_cv_and_dhaka():
    assert email_cv("Please send your updated CV to hr@acme.com.bd with the position name") == "hr@acme.com.bd"
    assert email_cv("Drop your resume at career@acme.io") == "career@acme.io"
    assert email_cv("Contact us at info@acme.com") == ""
    assert "Gulshan" in dhaka_evidence("Head office: House 12, Road 5, Gulshan-1, Dhaka 1212")
    assert dhaka_evidence("Office: 10 Market St, San Francisco") == ""


@pytest.mark.parametrize("url,ats,ats_id", [
    ("https://shikho.freshteam.com/jobs", "freshteam", "shikho"),
    ("https://therap.hire.trakstar.com/", "trakstar", "therap"),
    ("https://app.hrythmic.com/recruit/openings/company/dsinnovators/", "hrythmic", "dsinnovators"),
])
def test_hosted_html_boards(url, ats, ats_id):
    h = detect_ats("", url)[0]
    assert (h.ats, h.ats_id, h.supported) == (ats, ats_id, False)


def test_marketing_copy_is_not_a_careers_link():
    html = '<a href="/webinar/ccna">Build your career with our CCNA webinar</a><a href="/join">Join us</a>'
    assert [u for u, _ in career_links(html, "https://a.com/", clean_url)] == ["https://a.com/join"]
