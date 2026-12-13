#!/usr/bin/env bash
# BloodDB Planned CLI Demo Walkthrough (Post-Release G2 Template)
#
# NOTE: Do NOT execute before Stage C produces a compiled `blooddb` binary.
# Demonstrates dynamic revision capture (never hardcoding `--rev 1` after import).

set -euo pipefail

BLOODDB="${BLOODDB_BIN:-./build/blooddb}"
DB_FILE="${1:-/tmp/blooddb_demo.bdb}"
FIXTURE="tests/fixtures/tiny_events.jsonl"

if [ ! -x "$BLOODDB" ]; then
  echo "BloodDB binary not built yet at: $BLOODDB (awaiting Blood compiler release / Stage C)" >&2
  exit 1
fi

rm -f "$DB_FILE"

echo "1) Initialize database"
"$BLOODDB" init "$DB_FILE"

echo "2) Import JSONL fixture"
"$BLOODDB" import "$DB_FILE" "$FIXTURE" --id-field id

echo "3) Put initial and updated revisions of task-42 (capturing real revision numbers)"
REV1=$("$BLOODDB" put "$DB_FILE" task-42 '{"status":"pending","priority":2}' | python3 -c "import json,sys; print(json.load(sys.stdin)['rev'])")
REV2=$("$BLOODDB" put "$DB_FILE" task-42 '{"status":"completed","priority":2}' | python3 -c "import json,sys; print(json.load(sys.stdin)['rev'])")
echo "   task-42 revisions written: REV1=$REV1, REV2=$REV2"

echo "4) Fetch latest version"
"$BLOODDB" get "$DB_FILE" task-42

echo "5) Inspect full history"
"$BLOODDB" history "$DB_FILE" task-42

echo "6) Time-travel read at REV1=$REV1"
"$BLOODDB" get "$DB_FILE" task-42 --rev "$REV1"

echo "7) Non-destructive restore back to REV1=$REV1"
"$BLOODDB" restore "$DB_FILE" task-42 --rev "$REV1"

echo "8) Confirm history preserved all 3 revisions"
"$BLOODDB" history "$DB_FILE" task-42

echo "9) Export current live state to JSONL"
"$BLOODDB" export "$DB_FILE" --format jsonl
