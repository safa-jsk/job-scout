"""HTML careers crawler and schema.org JobPosting reader, offline on saved pages."""
import json

from conftest import FIXTURES
from corporate_scout.crawl import dedupe
from corporate_scout.html_crawler import HtmlCrawler, _clean_title, advert_score, is_job_title
from corporate_scout.posting import Posting
from corporate_scout.structured import embedded_jobs, job_postings

H = FIXTURES / "html"


def read(name):
    return (H / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages; every other URL fails like an unreachable page."""
    render = False

    def __init__(self, pages):
        self.pages = pages
        self.failures = {}
        self.requested = []

    def get_html(self, url):
        self.requested.append(url)
        if url in self.pages:
            return url, self.pages[url]
        self.failures[url] = "HTTP 404"
        return None

    def get_pdf_text(self, url):
        return ""

    def get_image_text(self, url):
        return ""


def test_microdata_jobposting_smartrecruiters():
    sd = job_postings((FIXTURES / "ats" / "smartrecruiters_polygon_job.html").read_text(encoding="utf-8"))
    assert len(sd) == 1
    assert sd[0]["title"] == "Software Quality Assurance Engineer (SQA)"
    assert "Dhaka" in sd[0]["location"] and sd[0]["posted"]
    assert len(sd[0]["description"]) > 200


def test_jsonld_jobposting():
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"JobPosting",
      "title":"Junior Software Engineer","datePosted":"2026-12-01","validThrough":"2026-12-31T23:59",
      "description":"<p>Build things.</p>","employmentType":"FULL_TIME",
      "jobLocation":{"@type":"Place","address":{"addressLocality":"Dhaka","addressCountry":"BD"}},
      "baseSalary":{"currency":"BDT","value":{"minValue":40000,"maxValue":60000,"unitText":"MONTH"}}}]}</script>"""
    sd = job_postings(html)[0]
    assert sd["title"] == "Junior Software Engineer" and sd["location"] == "Dhaka, BD"
    assert sd["deadline"] == "2026-12-31" and sd["posted"] == "2026-12-01"
    assert sd["salary_text"] == "Salary: BDT 40000-60000 per MONTH" and sd["description"] == "Build things."


def test_titles():
    assert _clean_title("Hiring Frontend Engineer at Dynamic Solution Innovators (DSi)", "DSi") == "Frontend Engineer"
    assert _clean_title("Software Engineer at Therap (BD) Ltd.", "Therap (BD)") == "Software Engineer"
    assert _clean_title("Senior DevOps Engineer | Acme Careers", "Acme") == "Senior DevOps Engineer"
    assert is_job_title("Associate Oncall Engineer")
    assert not is_job_title("Hire Python Developers")
    assert not is_job_title("Our Services")
    assert not is_job_title("WP Project Manager Pro")


def test_trakstar_board_and_detail_page():
    board = "https://therap.hire.trakstar.com/"
    job = "https://therap.hire.trakstar.com/jobs/fk0hw8r/"
    f = FakeFetcher({board: read("therap_bd_careers.html"), job: read("therap_job.html")})
    c = HtmlCrawler(f, {"name": "Therap (BD)", "category": "software", "homepage": "https://www.therapbd.com",
                        "careers_url": board})
    posts, starts = c.run()
    assert starts == [board]
    assert job in f.requested                       # job links on the board are followed
    p = next(p for p in posts if p.url == job)
    assert p.title == "Software Engineer" and p.source == "careers page"
    assert advert_score(p.description) >= 3


def test_hrythmic_board_and_detail_page():
    board = "https://app.hrythmic.com/recruit/openings/company/dsinnovators/"
    job = "https://app.hrythmic.com/recruit/openings/8afe7644-8bf2-4d63-818e-e0b4716ec299/"
    f = FakeFetcher({board: read("dynamic_solution_innovators_dsi_careers.html"), job: read("dsi_job.html")})
    c = HtmlCrawler(f, {"name": "Dynamic Solution Innovators (DSi)", "category": "software",
                        "homepage": "https://www.dsinnovators.com", "careers_url": board})
    posts, _ = c.run()
    assert [p.title for p in posts if p.url == job] == ["Frontend Engineer"]
    # The other 7 openings were followed too (they 404 here, so they yield nothing).
    assert sum("/recruit/openings/" in u and "company" not in u for u in f.requested) == 8


def test_marketing_pages_are_not_postings():
    careers = "https://vivasoftltd.com/career/"
    f = FakeFetcher({careers: read("vivasoft_careers.html"),
                     "https://vivasoftltd.com/hire-python-developers/": read("vivasoft_hire_python.html")})
    c = HtmlCrawler(f, {"name": "Vivasoft", "category": "software", "homepage": "https://vivasoftltd.com",
                        "careers_url": careers})
    posts, _ = c.run()
    assert "https://vivasoftltd.com/hire-python-developers/" not in f.requested
    assert not any("hire" in p.title.lower() or "developers" == p.title.lower().split()[-1] for p in posts)


def test_dedupe_prefers_ats_record():
    a = Posting("Acme", "software", "Software Engineer", "https://acme.com/careers/se", "careers page", location="Dhaka")
    b = Posting("Acme", "software", "Software Engineer", "https://jobs.lever.co/acme/1", "lever", location="Dhaka")
    out = dedupe([a, b])
    assert len(out) == 1 and out[0].source == "lever"


def test_place_from_job_link():
    from bs4 import BeautifulSoup
    from corporate_scout.html_crawler import link_place
    a = BeautifulSoup('<a href="/j/1"><b>Associate Oncall Engineer</b><span>Dhaka</span><span>,</span>'
                      '<span>Dhaka Division</span><span>Software Development</span></a>', "html.parser").a
    assert link_place(a) == "Dhaka, Dhaka Division"


def crawl(name, url, fixture, extra_pages=None):
    pages = {url: read(fixture)}
    pages.update(extra_pages or {})
    f = FakeFetcher(pages)
    c = HtmlCrawler(f, {"name": name, "category": "software", "homepage": url, "careers_url": url})
    posts, _ = c.run()
    return posts, c, f


def test_listing_cards_with_apply_links_vivasoft():
    # Cards: title / 'Dhaka, Bangladesh' / '3-5 Years Exp.' / Apply Now -> a hosted job page.
    posts, c, f = crawl("Vivasoft", "https://vivasoftltd.com/career/", "vivasoft_careers.html")
    by_title = {p.title: p for p in posts}
    assert len(posts) == 7 and "Python Developer" in by_title
    p = by_title["Python Developer"]
    assert p.source == "careers page (listing)" and p.location == "Dhaka, Bangladesh"
    assert p.url == "https://app.novara.com.my/jobs/python-developer-15cc8706"
    assert "3-5 Years Exp." in p.description
    assert p.url in f.requested                     # the card's own job page is followed
    assert by_title["Senior SQA Engineer"].url == "https://vivasoftltd.com/career/#senior-sqa-engineer"


def test_listing_cards_without_links_grameenphone():
    posts, _, _ = crawl("Grameenphone", "https://career.grameenphone.com/", "grameenphone_careers_rendered.html")
    assert sorted((p.title, p.location, p.deadline) for p in posts) == [
        ("Chief Strategy & Transformation Officer", "Dhaka", "2026-12-08"),
        ("Head of Anti-Corruption Compliance and Integrity", "Dhaka", "2026-12-09")]


def test_title_only_cards_under_openings_heading_10ms():
    posts, _, _ = crawl("10 Minute School", "https://10minuteschool.com/career/", "10ms_careers_rendered.html")
    assert sorted(p.title for p in posts) == ["Intern, Affiliate Marketing", "Intern, Content Operations",
                                              "Intern, Digital Marketing", "Intern, Graphics Design",
                                              "Intern, Video Production"]


def test_programme_banner_is_not_a_posting_brac_bank():
    posts, _, _ = crawl("BRAC Bank", "https://www.bracbank.com/en/career", "brac_bank_careers_rendered.html")
    assert posts == []


def test_no_openings_pages_are_noted():
    for name, url, fx, said in [
            ("Pathao", "https://careers.pathao.com/", "pathao_careers.html", "No jobs found"),
            ("BJIT", "https://bjitgroup.com/career", "bjit_group_careers.html", "There are currently no vacancies"),
            ("weDevs", "https://wedevs.com/career", "wedevs_careers.html", "No open positions")]:
        posts, c, _ = crawl(name, url, fx)
        assert posts == [] and c.notes == [f"careers page says '{said}'"], name


def test_captcha_page_marks_the_scan_blocked():
    html = ("<html><body><p>The following question is for testing whether you are a human visitor and to "
            "prevent automated spam submission.</p><p>What code is in the image?</p><form><input></form>"
            "</body></html>")
    f = FakeFetcher({"https://erecruitment.example.bd/": html})
    c = HtmlCrawler(f, {"name": "Bank", "category": "bank", "homepage": "https://example.bd",
                        "careers_url": "https://erecruitment.example.bd/"})
    posts, _ = c.run()
    assert posts == [] and c.blocked and "CAPTCHA" in c.notes[0]


def test_card_signals_ignore_prose():
    from corporate_scout.html_crawler import card_signals
    assert card_signals(["Data Engineer", "Dhaka, Bangladesh", "3-5 Years Exp.", "Apply Now"]) == 3
    assert card_signals(["Chief Officer", "Dhaka", "Closing date: 08, December 2026", "Posted 12 days ago"]) == 3
    assert card_signals(["Internship Program", "At BRAC Bank our Internship Program is designed to help you "
                         "apply what you learn in Bangladesh and gain experience.", "Learn more"]) == 1


def test_no_careers_page_is_reachable_not_down():
    from corporate_scout.crawl import run_company
    home = "https://sheba.example/"
    f = FakeFetcher({home: "<html><body><a href='/about'>About us</a><p>Services</p></body></html>"})
    posts, st = run_company(f, {"name": "Sheba", "category": "software", "homepage": home, "ats": "unknown"})
    assert posts == [] and st.reachable and not st.scanned_ok and st.note == "no careers page found"
    f = FakeFetcher({})
    _, st = run_company(f, {"name": "Gone", "category": "software", "homepage": home, "ats": "unknown"})
    assert not st.reachable and st.note == "homepage unreachable (HTTP 404)"


def test_sentences_are_not_titles():
    from corporate_scout.html_crawler import is_card_title
    for s in ["Why Choose LEADS?", "Learning to lead", "Total Plus Bangladesh is hiring 02 experienced Senior Graphics",
              "A graphics designer capable of working with responsibility", "We are looking for Sales Executives",
              "Misty evergreen forest behind a call to talk with a 6sense consultant", "QA"]:
        assert not is_card_title(s), s
    for s in ["Junior Software Engineer", "Intern, Digital Marketing", "Sr. Software Engineer/Software Engineer (JAVA)",
              "Head of Anti-Corruption Compliance and Integrity", "Asst. Manager"]:
        assert is_card_title(s), s


def test_placeholder_deadlines_are_cleared():
    import datetime as dt
    from corporate_scout.crawl import tidy
    a = Posting("X", "software", "Data Analyst", "u1", "careers page", deadline="2126-12-07")
    b = Posting("X", "software", "Engineer", "u2", "careers page", deadline="2026-12-31")
    tidy([a, b], dt.date(2026, 12, 7))
    assert a.deadline == "" and a.extra["deadline_ignored"] == "2126-12-07" and b.deadline == "2026-12-31"


def test_detail_titles_keep_their_dash_parts():
    # eGeneration: <h1>Manager – Finance & Accounts</h1>; only the <title> tag is split.
    board, job = "https://eg.example/career.html", "https://eg.example/manager_finance.html"
    advert = ("<p>Job Responsibilities: lead the team.</p><p>Requirements: 5 years of experience.</p>"
              "<p>Job Type: Full-time</p><p>Apply before 31 December 2026</p>")
    f = FakeFetcher({
        board: f'<html><body><a href="{job}">Manager – Finance &amp; Accounts</a>'
               '<a href="/pc.html">Project coordinator · Dhaka</a></body></html>',
        job: f"<html><head><title>Manager – Finance &amp; Accounts | eGeneration</title></head>"
             f"<body><h1>Manager – Finance &amp; Accounts</h1>{advert}</body></html>",
        "https://eg.example/pc.html": f"<html><body><h1>Project coordinator · Dhaka</h1>{advert}</body></html>"})
    c = HtmlCrawler(f, {"name": "eGeneration", "category": "software", "homepage": "https://eg.example",
                        "careers_url": board})
    posts, _ = c.run()
    assert sorted((p.title, p.location) for p in posts) == [("Manager – Finance & Accounts", ""),
                                                           ("Project coordinator", "Dhaka")]


def test_employee_reviews_are_not_postings():
    page = ("<html><body><h2>Open positions</h2><div class='job'>Software Engineer<br>Dhaka<br>2-3 years experience"
            "<br>Apply Now</div><section><div>Project coordinator · Dhaka</div><div>3.0</div><p>Great learning "
            "opportunities. Opportunity to learn new skills and gain valuable experience. Chance to apply "
            "certifications; full-time benefits are good.</p></section></body></html>")
    f = FakeFetcher({"https://x.example/careers": page})
    c = HtmlCrawler(f, {"name": "X", "category": "software", "homepage": "https://x.example",
                        "careers_url": "https://x.example/careers"})
    posts, _ = c.run()
    assert [p.title for p in posts] == ["Software Engineer"]


def test_inertia_page_data_leads():
    """LEADS' careers page is an Inertia.js app: the visible page is only a heading, and the
    vacancies are in the data-page JSON."""
    jobs = embedded_jobs(read("leads_inertia_vacancies.html"))
    assert len(jobs) == 5
    j = next(j for j in jobs if j["title"].startswith("Intern/Junior-Software Engineer"))
    assert j["location"] == "Dhaka" and j["deadline"] == "2026-12-10"
    assert j["url"] == "https://www.leads.com.bd/careers/jobs/intern"
    assert "Department: Software Services Division" in j["description"]
    assert "Working Hours: 09AM- 06PM" in j["description"]           # the "features" list
    assert "<p>" not in j["description"]


def test_crawler_reads_inertia_vacancies_without_following_links():
    page = "https://www.leads.com.bd/careers/current-vacancies"
    f = FakeFetcher({page: read("leads_inertia_vacancies.html")})
    c = HtmlCrawler(f, {"name": "LEADS Corporation", "category": "software", "homepage": "https://www.leads.com.bd",
                        "careers_url": page})
    posts, _ = c.run()
    assert len(posts) == 5 and f.requested == [page]
    assert {p.source for p in posts} == {"careers page (page data)"}
    sqa = next(p for p in posts if "SQA" in p.title)
    assert sqa.url == "https://www.leads.com.bd/careers/jobs/intern%20SQA" and sqa.deadline == "2026-12-10"


def test_next_data_jobs_but_not_blog_cards():
    data = {"props": {"pageProps": {
        "nav": [{"title": "Careers", "href": "/careers"}],
        "posts": [{"title": "Our 10th anniversary", "description": "<p>We celebrated…</p>", "slug": "ten",
                   "category": "News", "url": "/blog/ten"}],
        "openings": [{"jobTitle": "Junior Backend Engineer", "jobDescription": "<ul><li>Build APIs</li></ul>",
                      "location": {"name": "Gulshan, Dhaka"}, "deadline": "2026-12-31", "applyUrl": "/jobs/42"}]}}}
    html = f'<html><body><div id="__next"></div><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'
    jobs = embedded_jobs(html)
    assert [j["title"] for j in jobs] == ["Junior Backend Engineer"]
    assert jobs[0]["location"] == "Gulshan, Dhaka" and jobs[0]["url"] == "/jobs/42" and "Build APIs" in jobs[0]["description"]
    assert embedded_jobs("<html><div id='app' data-page='not json'></div></html>") == []
