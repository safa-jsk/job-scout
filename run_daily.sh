#!/usr/bin/env bash
# Daily run for cron. Uses ./.venv if present.
# Phase 6 adds the corporate scout here.
cd "$(dirname "$0")"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
mkdir -p output/lecturer
"$PY" -m lecturer_scout --render --ocr > output/lecturer/last_run.log 2>&1
