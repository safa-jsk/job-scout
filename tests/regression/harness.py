"""Record/replay harness for lecturer-scout regression checks (lives outside the repo).

record: run the scout live, saving every HTTP response and Playwright render to REC_DIR.
replay: run the scout offline from REC_DIR, with sleeps off and today's date frozen to the
        recording date, so two code versions can be compared byte for byte.

Usage:
  python harness.py record REC_DIR (--file PATH | --module NAME) [--root DIR] -- <scout args>
  python harness.py replay REC_DIR (--file PATH | --module NAME) [--root DIR] -- <scout args>
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import importlib
import importlib.util
import json
import sys
import threading
import time
import types
from pathlib import Path

import requests
from requests.structures import CaseInsensitiveDict

ERRORS = {
    "SSLError": requests.exceptions.SSLError,
    "ConnectionError": requests.exceptions.ConnectionError,
    "Timeout": requests.exceptions.Timeout,
    "ReadTimeout": requests.exceptions.ReadTimeout,
    "ConnectTimeout": requests.exceptions.ConnectTimeout,
    "TooManyRedirects": requests.exceptions.TooManyRedirects,
}


def req_key(method, url, kw):
    verify = kw.get("verify", True)
    return f"{method.upper()} {url} verify={verify}"


def load_target(a):
    if a.root:
        sys.path.insert(0, a.root)
    if a.file:
        spec = importlib.util.spec_from_file_location("scout_under_test", a.file)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["scout_under_test"] = mod
        spec.loader.exec_module(mod)
        return mod
    return importlib.import_module(a.module)


def find_fetcher_classes(mod):
    """The Fetcher class used by the scout (it may be re-exported from common/)."""
    return [mod.Fetcher]


def freeze_dates(mod, day: _dt.date, now: _dt.datetime):
    class FDate(_dt.date):
        @classmethod
        def today(cls):
            return day

    class FDateTime(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    shim = types.SimpleNamespace(**{k: getattr(_dt, k) for k in dir(_dt) if not k.startswith("__")})
    shim.date = FDate
    shim.datetime = FDateTime
    for m in list(sys.modules.values()):
        if getattr(m, "dt", None) is _dt:
            m.dt = shim


def main():
    argv = sys.argv[1:]
    if "--" in argv:
        i = argv.index("--")
        argv, scout_args = argv[:i], argv[i + 1:]
    else:
        scout_args = []
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["record", "replay"])
    ap.add_argument("rec_dir")
    ap.add_argument("--file")
    ap.add_argument("--module")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    rec = Path(a.rec_dir)
    rec.mkdir(parents=True, exist_ok=True)
    index_path = rec / "index.json"
    lock = threading.Lock()
    orig_request = requests.Session.request
    mod = load_target(a)

    if a.mode == "record":
        store = {"meta": {"date": _dt.date.today().isoformat(),
                          "now": _dt.datetime.now().isoformat()},
                 "http": {}, "render": {}}

        def rec_request(self, method, url, **kw):
            key = req_key(method, url, kw)
            try:
                r = orig_request(self, method, url, **kw)
                item = {"status": r.status_code, "url": r.url, "encoding": r.encoding,
                        "headers": dict(r.headers),
                        "body": base64.b64encode(r.content).decode()}
            except requests.RequestException as e:
                item = {"error": type(e).__name__, "msg": str(e)[:300]}
                with lock:
                    store["http"].setdefault(key, []).append(item)
                raise
            with lock:
                store["http"].setdefault(key, []).append(item)
            return r

        requests.Session.request = rec_request
        for cls in find_fetcher_classes(mod):
            orig_render = cls._render

            def rec_render(self, url, _o=orig_render):
                out = _o(self, url)
                with lock:
                    store["render"].setdefault(url, []).append(out)
                return out
            cls._render = rec_render
        try:
            mod.main(scout_args)
        finally:
            index_path.write_text(json.dumps(store), encoding="utf-8")
            print(f"[harness] recorded {sum(len(v) for v in store['http'].values())} responses, "
                  f"{sum(len(v) for v in store['render'].values())} renders -> {rec}")
        return

    store = json.loads(index_path.read_text(encoding="utf-8"))
    counters: dict[str, int] = {}
    misses: list[str] = []

    def nxt(bucket, key):
        seq = store[bucket].get(key)
        if not seq:
            return None, False
        with lock:
            i = counters.get(bucket + key, 0)
            counters[bucket + key] = i + 1
        return seq[min(i, len(seq) - 1)], True

    def rep_request(self, method, url, **kw):
        key = req_key(method, url, kw)
        item, ok = nxt("http", key)
        if not ok:
            with lock:
                misses.append(key)
            raise requests.exceptions.ConnectionError(f"[replay miss] {key}")
        if "error" in item:
            raise ERRORS.get(item["error"], requests.exceptions.ConnectionError)(item["msg"])
        r = requests.Response()
        r.status_code = item["status"]
        r._content = base64.b64decode(item["body"])
        r.headers = CaseInsensitiveDict(item["headers"])
        r.url = item["url"]
        r.encoding = item["encoding"]
        r.request = requests.Request(method, url).prepare()
        return r

    requests.Session.request = rep_request
    for cls in find_fetcher_classes(mod):
        def rep_render(self, url):
            item, ok = nxt("render", url)
            if not ok:
                with lock:
                    misses.append("RENDER " + url)
            return item
        cls._render = rep_render
    time.sleep = lambda s: None
    freeze_dates(mod, _dt.date.fromisoformat(store["meta"]["date"]),
                 _dt.datetime.fromisoformat(store["meta"]["now"]))
    mod.main(scout_args)
    print(f"[harness] replay done; {len(misses)} misses")
    for m in misses[:40]:
        print("   miss:", m)


if __name__ == "__main__":
    main()
