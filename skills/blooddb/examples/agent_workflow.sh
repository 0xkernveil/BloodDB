#!/bin/sh
# A disposable, checked review cycle. Run from any directory after make build.
set -eu
root=$(CDPATH='' cd "$(dirname "$0")/../../.." && pwd)
b="$root/build/blooddb"
test -x "$b" || { echo 'Run make build in the BloodDB checkout first.' >&2; exit 1; }
scratch=$(mktemp -d "${TMPDIR:-/tmp}/blooddb-agent.XXXXXXXX")
trap 'rm -rf "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
db="$scratch/work.bdb"

field() {
    python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

# Seed a fresh target and fork the exact pinned view.
"$b" init "$db" --memory
"$b" put "$db" config '{"mode":"safe","limit":1}' --branch main --if-head 0
"$b" snapshot "$db" create before
fork=$("$b" branch "$db" create agent --snapshot before)
start=$(printf '%s\n' "$fork" | field commit)
"$b" batch "$db" --atomic --branch agent --if-head "$start" <<'JSONL'
{"op":"put","id":"config","doc":{"mode":"safe","limit":2}}
{"op":"put","id":"note","text":"Review the limit"}
{"op":"vector","id":"note","vector":[1,0]}
{"op":"edge","from":"note","relation":"explains","to":"config"}
JSONL

# Simulate a separate change to another field on main. Save its revision for undo.
edit=$("$b" put "$db" config '{"mode":"review","limit":1}' --branch main --if-head "$start")
undo=$(printf '%s\n' "$edit" | field rev)
"$b" snapshot "$db" create premerge
"$b" diff "$db" main agent --values > "$scratch/diff"
"$b" merge "$db" agent --branch main --json-fields --dry-run > "$scratch/plan"
cat "$scratch/diff" "$scratch/plan"
python3 - "$scratch" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
diff, plan = (json.loads((root / name).read_bytes()) for name in ("diff", "plan"))
if (diff["from"], diff["to"]) != (plan["ours"], plan["theirs"]) or plan["conflicts"]:
    sys.exit("Heads changed or conflicts remain. Review again.")
changes = {item["id"]: item["after"] for item in diff["changes"]}
if (set(changes) != {"config", "note", "@vector/note", "@edge/note/explains/config"}
        or changes["config"]["doc"] != {"mode": "safe", "limit": 2}
        or changes["note"]["text"] != "Review the limit"
        or changes["@vector/note"]["base64"] != "AACAPwAAAAA="
        or changes["@edge/note/explains/config"]["doc"] != {}):
    sys.exit("Unexpected edits")
PY
H=$(field ours < "$scratch/plan")
S=$(field theirs < "$scratch/plan")
merged=$("$b" merge "$db" agent --branch main --json-fields --if-head "$H" --if-source "$S")
printf '%s\n' "$merged"
head=$(printf '%s\n' "$merged" | field commit)
"$b" get "$db" config --commit "$head" > "$scratch/merged"
"$b" vector "$db" search --id note --commit "$head" > "$scratch/search"
"$b" edge "$db" list note --commit "$head" > "$scratch/edge"

# Undo only the config edit. The note, vector and edge remain on main.
"$b" snapshot "$db" create merged
"$b" restore "$db" config --rev "$undo" --branch main --if-head "$head"
"$b" get "$db" config --branch main > "$scratch/restored"
"$b" get "$db" config --snapshot premerge > "$scratch/expected"

# For a full return to the original view, fork it without moving main.
"$b" branch "$db" create rollback --snapshot before
"$b" get "$db" config --branch rollback > "$scratch/original"
"$b" scan "$db" --keys --branch rollback > "$scratch/keys"
python3 - "$scratch" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
def read(name):
    return json.loads((root / name).read_bytes())
if (read("merged")["doc"] != {"mode": "review", "limit": 2}
        or read("search")["hits"][0]["id"] != "note"
        or read("edge")["to"] != "config"
        or read("restored")["doc"] != read("expected")["doc"]
        or read("restored")["rev"] <= read("merged")["rev"]
        or read("original")["doc"] != {"mode": "safe", "limit": 1}
        or read("keys")["id"] != "config"):
    sys.exit("Unexpected merge, memory or undo result")
PY
"$b" verify "$db"
echo 'PASS: isolated batch, guarded merge, memory reads and both undo paths'
