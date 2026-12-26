#!/usr/bin/env bash
# One-shot: generate a synthetic corpus, ingest it, write the base-rate report.
# For REAL data: skip generate_runs.py, put parsed run JSONs in ./runs/ (same step schema,
# no _ground_truth.json), then run ingest_runs.py + report.py — the report drops the injected column.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
N="${1:-50}"
python3 -I "$HERE/generate_runs.py" --n "$N"
python3 -I "$HERE/ingest_runs.py"
python3 -I "$HERE/report.py"
echo "Done. See run_corpus/out/report.md and run_corpus/out/baserate.html"
