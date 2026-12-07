"""seen.json handling (common/seen.py) and lecturer Job.make_key() stability."""
import json
from types import SimpleNamespace

from common.seen import load_seen, mark_new, save_seen
from conftest import FIXTURES
from lecturer_scout.scout import Job


def test_lecturer_keys_unchanged():
    """Keys recomputed from real past jobs.csv rows must all be in the real seen.json, or
    every known posting would show as NEW again."""
    fx = json.loads((FIXTURES / "lecturer" / "key_stability.json").read_text(encoding="utf-8"))
    assert len(fx["rows"]) >= 40
    seen_keys = set(fx["seen_keys"])
    for r in fx["rows"]:
        assert Job(r["university"], r["title"], "", r["url"], r["source_page"]).make_key() in seen_keys, r


def _item(k):
    return SimpleNamespace(key=k, first_seen="", is_new=False, title=k)


def test_mark_new_and_last_seen(tmp_path):
    seen = {"a": {"first_seen": "2026-11-01", "title": "A", "closed_on": "2026-11-20"}}
    items = [_item("a"), _item("b")]
    mark_new(items, seen, "2026-12-07", key_of=lambda i: i.key, record_of=lambda i: {"title": i.title})
    a, b = items
    assert (a.is_new, a.first_seen) == (False, "2026-11-01")
    assert (b.is_new, b.first_seen) == (True, "2026-12-07")
    assert seen["a"]["last_seen"] == "2026-12-07" and "closed_on" not in seen["a"]
    assert seen["b"] == {"first_seen": "2026-12-07", "title": "b", "last_seen": "2026-12-07"}

    p = tmp_path / "seen.json"
    save_seen(p, seen)
    assert load_seen(p) == seen
    assert not (tmp_path / "seen.json.tmp").exists()


def test_corrupt_seen_is_kept_aside(tmp_path):
    p = tmp_path / "seen.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_seen(p) == {}
    assert (tmp_path / "seen.json.corrupt").read_text(encoding="utf-8") == "{not json"
