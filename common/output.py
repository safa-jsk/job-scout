"""CSV outputs: jobs.csv / new_jobs.csv / history snapshots and site_status.csv."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Iterable, Sequence


def write_csv(path: Path, items: Iterable, cols: Sequence[str]):
    """One row per item (dataclass or dict); columns not in `cols` are left out."""
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cols), extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow(asdict(it) if is_dataclass(it) else it)


def write_rows(path: Path, header: Sequence[str], rows: Iterable[Sequence]):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def write_history(out: Path, started: dt.datetime, items: Iterable, cols: Sequence[str]) -> Path:
    """Dated snapshot history/jobs_YYYY-MM-DD.csv (a second run on the same day replaces it)."""
    dated = out / "history"
    dated.mkdir(exist_ok=True)
    path = dated / f"jobs_{started:%Y-%m-%d}.csv"
    write_csv(path, items, cols)
    return path
