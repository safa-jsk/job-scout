#!/usr/bin/env bash
# Daily run of both job scouts (cron). Uses ./.venv if present.
# Reports: output/index.html (links both), output/corporate/report.html, output/lecturer/report.html
cd "$(dirname "$0")"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
mkdir -p output/lecturer output/corporate
"$PY" -m corporate_scout --render > output/corporate/last_run.log 2>&1
"$PY" -m lecturer_scout --render --ocr > output/lecturer/last_run.log 2>&1
"$PY" -m common.index >> output/corporate/last_run.log 2>&1
