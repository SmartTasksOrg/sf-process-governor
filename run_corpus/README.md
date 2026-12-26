# run_corpus — base-rate harness

Turns a directory of agent-run transcripts into cross-run base rates + a bigmac fleet package.

## Synthetic (pipeline validation only)
```
./study.sh 50        # generate 50 synthetic runs -> ingest -> report
```
The synthetic corpus proves the **pipeline** works; its numbers are injected knobs, **not** evidence
about the world. The report is banner-marked SYNTHETIC and shows injected-vs-recovered.

## Real data (the measurement that actually counts)
1. Parse each real transcript into `./runs/<id>.json` with the step schema:
   `{i, category, cmd, outcome, cost_s, pack, endpoint, peak_gb}`
   (the parser used on e2bccfe8 emits exactly this; `outcome` in
   {ok, oom, timeout, format, error, fail, anchor_fail, threshold}).
2. Do **not** include `_ground_truth.json` (that's synthetic-only).
3. `python3 -I ingest_runs.py && python3 -I report.py`
   → `out/report.md` now reports measured base rates (no injected column), plus
   `out/fleet_package/{seed_learnings.jsonl,fleet_policy.json}` calibrated from real data.

## Outputs (in ./out)
- `report.md` / `baserate.html` / `baserate.json` — the base-rate report
- `perrun_metrics.json` — per-run raw metrics (mechanics-independent)
- `telemetry.jsonl` — the full telemetry stream (what NATS/bigmac would carry)
- `fleet_package/` + `fleet_update.json` — bigmac's reduction of the corpus

## Honest note
Endpoint error rates are confounded by agent-side failures on endpoint-using steps unless the
transcript tags the failure source. Add that tag to the real emitter before trusting endpoint rates
in isolation. Inter-agent emergence and warm-pool takeover are **not** modelled here.
