#!/usr/bin/env bash
# Demo with synthetic data. Never overwrite an existing user database.

set -euo pipefail

BLOODDB="${BLOODDB_BIN:-./build/blooddb}"
TEMP_DIR=$(mktemp -d)
cleanup_demo() {
  rm -f "$TEMP_DIR/demo.bdb" "$TEMP_DIR/before.bdb" "$TEMP_DIR/torn.bdb" "$TEMP_DIR/recovered.bdb"
  rmdir "$TEMP_DIR"
}
trap cleanup_demo EXIT
DB_FILE=${1-"$TEMP_DIR/demo.bdb"}
FIXTURE="tests/fixtures/tiny_events.jsonl"

if [ ! -x "$BLOODDB" ]; then
  echo "Build BloodDB first with make build" >&2
  exit 1
fi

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

cp "$DB_FILE" "$TEMP_DIR/before.bdb"
echo "7) Non-destructive restore back to REV1=$REV1"
"$BLOODDB" restore "$DB_FILE" task-42 --rev "$REV1"

echo "8) Confirm history preserved all 3 revisions"
"$BLOODDB" history "$DB_FILE" task-42

echo "9) Read the intermediate and current values in a single batch"
"$BLOODDB" batch "$DB_FILE" <<JSONL
{"op":"get","id":"task-42","rev":$REV2}
{"op":"get","id":"task-42"}
JSONL

echo "10) Recover a crash between data writes and root publication"
python3 - "$DB_FILE" "$TEMP_DIR/torn.bdb" "$TEMP_DIR/before.bdb" <<'PY'
from pathlib import Path
import sys
source, torn, before = map(Path, sys.argv[1:])
# A committed root pointing past EOF is corruption. Model a real interrupted
# commit by keeping the previously published slots and part of the next TXN2.
prefix = before.read_bytes()
torn.write_bytes(prefix + source.read_bytes()[len(prefix):-1])
PY
"$BLOODDB" recover "$TEMP_DIR/torn.bdb" --output "$TEMP_DIR/recovered.bdb"
cmp "$TEMP_DIR/before.bdb" "$TEMP_DIR/recovered.bdb"
echo "    Recovered the exact file through revision $REV2"

echo "11) Export the original database with the restore still present"
"$BLOODDB" export "$DB_FILE" --format jsonl
