"""seen.json: memory of postings already reported, used for NEW detection.

Format: {key: {"first_seen": "YYYY-MM-DD", ...tool-specific fields...,
               "last_seen": "YYYY-MM-DD" (optional), "closed_on": "YYYY-MM-DD" (optional)}}
Never delete this file: every posting would show as NEW again.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Callable, Iterable

log = logging.getLogger("scout.seen")


def load_seen(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # Keep the unreadable file rather than overwrite it with an empty memory.
        backup = path.with_suffix(".json.corrupt")
        shutil.copyfile(path, backup)
        log.warning("%s could not be read; copied to %s and starting from empty", path, backup)
        return {}


def save_seen(path: Path, seen: dict):
    """Write atomically, so an interrupted run cannot leave a half-written file."""
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(seen, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def mark_new(items: Iterable, seen: dict, today: str,
             key_of: Callable[[object], str], record_of: Callable[[object], dict]):
    """Set item.first_seen / item.is_new from `seen`, add unseen items to it and update
    last_seen on the ones found again. `record_of(item)` gives the fields stored for a new key."""
    for it in items:
        k = key_of(it)
        if k in seen:
            it.first_seen = seen[k]["first_seen"]
            seen[k]["last_seen"] = today
            seen[k].pop("closed_on", None)
        else:
            it.first_seen = today
            it.is_new = True
            seen[k] = {"first_seen": today, **record_of(it), "last_seen": today}
