#!/usr/bin/env bash
# Apply the SF process mechanics to an IAIso Layer 0 governor checkout.
# Usage:  ./apply.sh /path/to/iaiso-governor
# Idempotent: copies the plugin under integrations/sf-process/ where the governor auto-loads it,
# runs the plugin self-tests, then runs the governor's own selftest to confirm nothing regressed.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
GOV="${1:-}"

echo "== SF process-governor :: apply =="

# 1. self-tests (standalone, no governor needed)
echo "-- plugin self-tests"
python3 -I "$HERE/tests/test_sf_process.py"

if [[ -z "$GOV" ]]; then
  echo
  echo "No governor path given. The package is validated and importable standalone:"
  echo "    PYTHONPATH=$HERE python3 -c 'import sf_process; print(sf_process.__version__)'"
  echo "To wire it into the Layer 0 governor:  ./apply.sh /path/to/iaiso-governor"
  exit 0
fi

[[ -d "$GOV" ]] || { echo "ERROR: $GOV is not a directory"; exit 1; }

# 2. drop the plugin where the governor's load_plugins() discovers it
DEST="$GOV/integrations/sf-process"
mkdir -p "$DEST"
cp -r "$HERE/sf_process" "$DEST/"
# the governor looks for integrations/<name>/*.py with register(); expose ours
cat > "$DEST/__init__.py" <<'PY'
from .sf_process.plugin import register   # noqa: F401
PY
echo "-- installed plugin at $DEST"

# 3. prove the governor still passes its own selftest with the plugin present
echo "-- governor selftest (with plugin loaded)"
( cd "$GOV" && python3 -m governor selftest ) || {
  echo "governor selftest reported failures — review above"; exit 1; }

echo
echo "DONE. The governor now loads the SF process mechanics as a plugin."
echo "Confirm it is active:   cd $GOV && python3 -m governor status | grep -i plugin"
