"""robots.txt: RFC 9309 group merging and longest-match rules (common/robots.py)."""
import urllib.robotparser

import pytest

from common.robots import RobotsTxt
from conftest import FIXTURES

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 LecturerScout/1.0")


@pytest.mark.parametrize("name,url", [
    ("bdjobs_www.txt", "https://www.bdjobs.com/jobsearch.asp?fcatId=8"),
    ("bdjobs_jobs.txt", "https://jobs.bdjobs.com/jobdetails.asp?id=1234567"),
])
def test_bdjobs_blocks_generic_bots(name, url):
    """bdjobs puts `Disallow: /` in a SECOND `User-agent: *` group."""
    text = (FIXTURES / "robots" / name).read_text(encoding="utf-8")
    assert not RobotsTxt(text).can_fetch("LecturerScout", url)
    assert not RobotsTxt(text).can_fetch("JobScout", url)
    # Named crawlers keep their own group (Googlebot is allowed most paths).
    assert RobotsTxt(text).can_fetch("Googlebot", "https://www.bdjobs.com/")


def test_stdlib_robotparser_gets_bdjobs_wrong():
    """Documents why common/robots.py exists: the stdlib ignores the second * group."""
    text = (FIXTURES / "robots" / "bdjobs_www.txt").read_text(encoding="utf-8")
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(text.splitlines())
    assert rp.can_fetch(UA, "https://www.bdjobs.com/jobsearch.asp")


def test_longest_match_wins_and_allow_wins_ties():
    r = RobotsTxt("User-agent: *\nDisallow: /careers\nAllow: /careers/jobs\nDisallow: /x\nAllow: /x\n")
    assert not r.can_fetch("JobScout", "https://a.com/careers/team")
    assert r.can_fetch("JobScout", "https://a.com/careers/jobs/42")
    assert r.can_fetch("JobScout", "https://a.com/x")


def test_wildcards_and_end_anchor():
    r = RobotsTxt("User-agent: *\nDisallow: /*.pdf$\nDisallow: /search*q=\n")
    assert not r.can_fetch("JobScout", "https://a.com/files/circular.pdf")
    assert r.can_fetch("JobScout", "https://a.com/files/circular.pdf?v=2")
    assert not r.can_fetch("JobScout", "https://a.com/search?page=1&q=cse")
    assert r.can_fetch("JobScout", "https://a.com/search?page=1")


def test_named_group_replaces_star_groups():
    r = RobotsTxt("User-agent: *\nDisallow: /\n\nUser-agent: jobscout\nDisallow: /private\n")
    assert r.can_fetch("JobScout", "https://a.com/careers")
    assert not r.can_fetch("JobScout", "https://a.com/private/x")
    assert not r.can_fetch("OtherBot", "https://a.com/careers")


def test_consecutive_agents_share_a_group_and_empty_disallow():
    r = RobotsTxt("User-agent: a\nUser-agent: *\nDisallow: /tmp\n\nUser-agent: b\nDisallow:\n")
    assert not r.can_fetch("JobScout", "https://a.com/tmp/1")
    assert r.can_fetch("b", "https://a.com/tmp/1")


def test_no_rules_and_robots_txt_itself():
    assert RobotsTxt("").can_fetch("JobScout", "https://a.com/anything")
    assert RobotsTxt("User-agent: *\nDisallow: /\n").can_fetch("JobScout", "https://a.com/robots.txt")


def test_percent_encoding_is_normalised():
    r = RobotsTxt("User-agent: *\nDisallow: /job%20list\n")
    assert not r.can_fetch("JobScout", "https://a.com/job list")
    assert not r.can_fetch("JobScout", "https://a.com/job%20list")


def test_crawl_delay_of_the_applicable_group():
    r = RobotsTxt("User-agent: *\nAllow: /\nCrawl-delay: 1\n\nUser-agent: slowbot\nCrawl-delay: 30\n")
    assert r.crawl_delay("JobScout") == 1.0
    assert r.crawl_delay("slowbot") == 30.0
    assert RobotsTxt("User-agent: *\nDisallow: /x\n").crawl_delay("JobScout") is None
