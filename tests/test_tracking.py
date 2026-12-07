"""seen.json NEW tracking: two keys, and closing only for companies that were read."""
from corporate_scout.tracking import alias_key, canonical_url, primary_key, track


def job(company="Acme", title="Software Engineer", url="https://acme.com/jobs/1?utm_source=x", src="careers page",
        ats_id="", location="Dhaka"):
    return {"company": company, "title": title, "url": url, "source": src, "ats_job_id": ats_id,
            "location": location}


def test_keys():
    assert canonical_url("https://WWW.Acme.com/jobs/1/?utm_source=li&id=7") == "https://acme.com/jobs/1?id=7"
    assert primary_key("Acme Ltd", "lever", "abc", "u") == "acme ltd|lever:abc"
    assert alias_key("Acme", "Software Engineer (Java)", "Dhaka") == "acme|software engineer java|dhaka"


def test_new_then_seen_then_moved_url():
    seen = {}
    a = [job()]
    track(a, seen, "2026-12-07", {"Acme"})
    assert a[0]["is_new"] and a[0]["first_seen"] == "2026-12-07"
    b = [job(url="https://acme.com/jobs/1")]                     # same page, tracking params gone
    track(b, seen, "2026-12-08", {"Acme"})
    assert not b[0]["is_new"] and b[0]["first_seen"] == "2026-12-07"
    c = [job(url="https://acme.com/careers/software-engineer")]  # new URL, same title + location
    track(c, seen, "2026-12-09", {"Acme"})
    assert not c[0]["is_new"] and len(seen) == 1


def test_closing_only_when_company_was_read():
    seen = {}
    track([job(), job(company="Beta")], seen, "2026-12-07", {"Acme", "Beta"})
    closed = track([], seen, "2026-12-08", {"Acme"})             # Beta unreachable today
    assert [r["company"] for r in closed] == ["Acme"]
    assert all(r.get("closed_on") is None for r in seen.values() if r["company"] == "Beta")
    again = [job()]
    track(again, seen, "2026-12-09", {"Acme"})                   # back again: reopened, not NEW
    assert not again[0]["is_new"] and "closed_on" not in next(r for r in seen.values() if r["company"] == "Acme")
