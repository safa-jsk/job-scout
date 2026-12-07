"""common/fetch.py: per-host throttle, robots.txt use and the TLS fallback (no network)."""
import threading
import time

import requests

from common.fetch import Fetcher, HostThrottle, clean_url, same_site


def test_throttle_spaces_requests_to_one_host_across_threads():
    th = HostThrottle(gap=0.2)
    stamps = []
    lock = threading.Lock()

    def hit():
        th.wait("https://api.lever.co/v0/postings/x")
        with lock:
            stamps.append(time.monotonic())

    ts = [threading.Thread(target=hit) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    stamps.sort()
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert all(g >= 0.18 for g in gaps), gaps


def test_throttle_does_not_slow_other_hosts():
    th = HostThrottle(gap=5)
    t0 = time.monotonic()
    th.wait("https://a.com/1")
    th.wait("https://b.com/1")
    assert time.monotonic() - t0 < 0.5


class _Resp:
    def __init__(self, status=200, text="", ctype="text/html"):
        self.status_code, self.text, self.url = status, text, ""
        self.headers = {"content-type": ctype}


def _fetcher(monkeypatch, robots_text, calls):
    f = Fetcher("UA/1.0 JobScout/0.1", "JobScout", min_host_gap=0)

    def fake_get(url, **kw):
        calls.append((url, kw.get("verify")))
        if url.endswith("/robots.txt"):
            return _Resp(200, robots_text, "text/plain")
        if kw.get("verify"):
            raise requests.exceptions.SSLError("bad chain")
        return _Resp(200, "<html>ok</html>")
    monkeypatch.setattr(f.session, "get", fake_get)
    return f


def test_robots_disallow_stops_the_request(monkeypatch):
    calls = []
    f = _fetcher(monkeypatch, "User-agent: *\nDisallow: /\n", calls)
    assert f.get("https://www.bdjobs.com/jobs") is None
    assert [u for u, _ in calls] == ["https://www.bdjobs.com/robots.txt"]


def test_tls_fallback_only_when_insecure_ok(monkeypatch):
    calls = []
    f = _fetcher(monkeypatch, "", calls)
    assert f.get("https://uni.ac.bd/career") is not None          # HTML site: retried with verify=False
    assert ("https://uni.ac.bd/career", False) in calls
    calls.clear()
    assert f.get("https://api.example.com/jobs", insecure_ok=False) is None   # API: never unverified
    assert all(v is not False for u, v in calls if not u.endswith("robots.txt"))


def test_url_helpers():
    assert same_site("https://career.bracu.ac.bd/x", "https://www.bracu.ac.bd")
    assert not same_site("https://bdjobs.com", "https://bracu.ac.bd")
    assert clean_url("https://a.com/x/", "#/jobs-details/249") == "https://a.com/x/#/jobs-details/249"
    assert clean_url("https://a.com/x/", "#top") is None
    assert clean_url("https://a.com/x/", "mailto:hr@a.com") is None


def test_robots_served_as_html_is_ignored_and_crawl_delay_sets_gap(monkeypatch):
    f = Fetcher("UA/1.0 JobScout/0.1", "JobScout", min_host_gap=0)
    pages = {"https://a.com/robots.txt": _Resp(200, "<html>User-agent: *\nDisallow: /</html>"),
             "https://b.com/robots.txt": _Resp(200, "User-agent: *\nCrawl-delay: 3\n", "text/plain")}
    monkeypatch.setattr(f.session, "get", lambda url, **kw: pages[url])
    assert f.allowed("https://a.com/careers")
    assert f.allowed("https://b.com/careers")
    assert f.throttle._host_gap["b.com"] == 3.0


def _resp(body: bytes, ctype: str):
    import requests
    r = requests.Response()
    r._content = body
    r.headers["content-type"] = ctype
    r.encoding = requests.utils.get_encoding_from_headers(r.headers)
    return r


def test_decode_html_charsets():
    from common.fetch import decode_html
    page = '<html><head><meta charset="UTF-8"></head><body>Manager – Finance · Dhaka</body></html>'
    # No charset in the header: requests would say ISO-8859-1 and garble this.
    assert "Manager – Finance · Dhaka" in decode_html(_resp(page.encode("utf-8"), "text/html"))
    no_meta = "<p>Jr. Executive – ঢাকা</p>"
    assert decode_html(_resp(no_meta.encode("utf-8"), "text/html")) == no_meta
    latin = "<meta charset='iso-8859-1'><p>Café</p>"
    assert "Café" in decode_html(_resp(latin.encode("latin-1"), "text/html"))
    # A charset in the header wins, as before.
    assert decode_html(_resp("Café".encode("latin-1"), "text/html; charset=ISO-8859-1")) == "Café"
