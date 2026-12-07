# Lecturer-scout regression check (record / replay)

`harness.py` records every HTTP response and Playwright render of a live run, then replays
them offline (no sleeps, date frozen to the recording day), so two versions of the code can
be compared byte for byte. Recordings are large and live in `output/regression/` (not in git).

Recorded on 2026-12-07 with the pre-restructure code:
- `rec_brac_ewu`: `--only "BRAC,East West" --render` (0 postings today)
- `rec_six_unis`: `--only "East Delta,First Capital,CCN,European University,Sikder,Asia Pacific" --render --ocr`
  (17 postings, 4 with a Master's warning)

Replay the current code and compare with the recorded baseline. Use an **empty** `--out`
folder: a `seen.json` left from an earlier replay turns every `is_new` to False.
Since Phase 1, `jobs.csv` has five salary columns, so compare it ignoring
`salary_*` (`site_status.csv` must still match byte for byte):
```bash
python tests/regression/harness.py replay output/regression/rec_six_unis --module lecturer_scout.scout --root . -- \
  --only "East Delta,First Capital,CCN,European University,Sikder,Asia Pacific" --render --ocr --out output/regression/replay_six
cmp output/regression/baseline_six_unis/jobs.csv output/regression/replay_six/jobs.csv
```
