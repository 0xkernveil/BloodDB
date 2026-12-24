---
name: blooddb
description: Use BloodDB (.bdb) through its CLI or embedded Python client for local versioned state, reversible agent edits, branch review and merge, configuration or artifact snapshots, and semantic memory with caller-supplied vectors and directed edges.
---

# BloodDB

Use one local file for related state that needs history. Give parallel agents separate writable branches and serialize file access. Branches isolate edits within the database. They provide no access control and cannot undo changes to external files or services.

**v0.4.1 experimental** · Tested on macOS arm64 and Linux x86-64 with pre-alpha Blood 0.0.19. In a checkout, run `make bootstrap` once if needed, then `make build` and `./build/blooddb --help`. The [checked workflow](examples/agent_workflow.sh) needs Python 3 and creates its own temporary database.

## Before touching data

- **Put the path immediately after the verb.** Use `blooddb put DB ID VALUE`, `blooddb branch DB create NAME` and `blooddb vector DB search ARRAY`. There is no BloodDB `--db` option.
- **Keep secrets and API keys out.** Databases, snapshots, embeddings, dumps and backups are plaintext. Delete appends a tombstone. Old revisions survive in the original file. Keep a separate backup. Stable sync has no verified physical power-loss guarantee.
- **Inspect the target.** Run `status DB` and `branch DB list` on format 2. Check the active branch and memory flag. Take a uniquely named snapshot of the intended active view before risky writes. Coordinate changes to the shared active branch. Use explicit `--branch` options for independent clients.
- **Guard every supported write.** One writer holds the file lock. Contention fails immediately even across branches. Use the reviewed commit with `--if-head`. On `ERR_HEAD_CHANGED`, reread, recompute and review the change before a bounded retry. Serialize repeated contention. Never substitute a newer guard without review.
- **Stop on an ambiguous outcome.** After I/O failure, interruption or `ResponseTooLarge`, a write may already have committed. Reopen, inspect `status`, the target's `branch DB list` entry, `log`, `get` and affected memory rows. Never replay a confirmed write. If the result is still uncertain, stop and report it.

## Golden safe-agent workflow

Run these blocks in order in the same shell from the checkout. The disposable example uses synthetic data. On a real file, skip initialization and seeding, coordinate the active branch and use fresh names.

### 1. Pin a baseline and isolate the edits

```sh
set -eu
b=./build/blooddb
work=$(mktemp -d)
db="$work/state.bdb"
field() {
    python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}
"$b" init "$db" --memory
"$b" put "$db" config '{"limit":1}' --branch main --if-head 0
"$b" status "$db"
"$b" snapshot "$db" create before > "$work/base"
"$b" branch "$db" create agent-1 --snapshot before > "$work/fork"
start=$(field commit < "$work/fork")
"$b" batch "$db" --atomic --branch agent-1 --if-head "$start" <<'JSONL'
{"op":"put","id":"config","doc":{"limit":2}}
{"op":"put","id":"note","text":"Review the limit"}
{"op":"vector","id":"note","vector":[1,0]}
{"op":"edge","from":"note","relation":"explains","to":"config"}
JSONL
```

### 2. Inspect both heads and preview the exact merge

```sh
"$b" diff "$db" main agent-1 --values > "$work/diff"
"$b" merge "$db" agent-1 --branch main --json-fields --dry-run > "$work/plan"
cat "$work/diff" "$work/plan"
```

Review all keys, including the independent vector and edge rows. A successful dry run can still list conflicts. Stop if anything is unexpected. `status DB` gives the active branch's **commit**. For any named branch read `commit` from `branch DB list`. A preview gives the target as **ours** (H) and source as **theirs** (S). Neither `latest_rev` nor `head_rev` is a commit ID.

### 3. Publish only the reviewed pair

```sh
H=$(field ours < "$work/plan")
S=$(field theirs < "$work/plan")
test "$(field conflicts < "$work/plan")" = '[]'
test "$(field from < "$work/diff")" = "$H"
test "$(field to < "$work/diff")" = "$S"
"$b" merge "$db" agent-1 --branch main --json-fields --if-head "$H" --if-source "$S" > "$work/merged"
M=$(field commit < "$work/merged")
"$b" get "$db" config --commit "$M"
"$b" vector "$db" search --id note --commit "$M"
"$b" edge "$db" list note --commit "$M"
"$b" verify "$db"
```

### 4. Undo at the right scope

```sh
# Append a new revision of config only. The other keys stay on main.
"$b" snapshot "$db" create after-merge
N=$(field rev < "$work/base")
"$b" restore "$db" config --rev "$N" --branch main --if-head "$M"
"$b" get "$db" config --branch main

# Read the entire old view or resume writing from a fork of it.
"$b" get "$db" config --snapshot before
"$b" branch "$db" create rollback --snapshot before
"$b" scan "$db" --branch rollback --keys
```

Snapshots are read-only. Direct subsequent work to `--branch rollback`. Only use `use DB rollback` if changing the active branch for every caller is intended. This leaves main intact. The example database remains under `$work` for inspection.

## Command reference

Prefix each command with `blooddb [--durability durable|buffered]`. Default durable uses Stable sync. Buffered skips sync. Brackets mean optional arguments, pipes denote alternatives. In the syntax below, expand these placeholders only where shown.

- `VIEW` = one of `--branch NAME`, `--snapshot NAME`, `--commit N`. Commit 0 is the empty view.
- `WRITE` = `[--branch NAME] [--if-head N]`. The guard is checked once per invocation under lock.

### Keys, typed payloads and streams

```text
init DB [--format v2] [--memory]
init DB --format v0
put DB ID (VALUE | --stdin | --file PATH) [--type json|text|bytes] [WRITE]
get DB ID [--rev N] [--raw] [VIEW]
history DB ID [VIEW]
delete DB ID [WRITE]
restore DB ID --rev N [WRITE]
scan DB [--keys] [--prefix KEY] [VIEW]
import DB JSONL --id-field FIELD [WRITE]
export DB --format jsonl [--all-revisions] [--prefix KEY] [VIEW]
batch DB [--atomic] [WRITE]
```

Use format 2 (default) for this guide. `v0` creates a legacy format 1 file. IDs are 1–256 UTF-8 bytes without NUL, CR or LF. Values are at most 16 MiB. Default JSON requires an object without duplicate keys. Text is UTF-8. Use stdin or a file for arbitrary bytes, long values or leading options. Normal get returns an envelope with `doc`, `text` or `base64`. Raw get returns exact bytes without a newline.

A revision is a file-wide edit number. Get and restore resolve the last live value at or before N on the chosen first-parent path and fail if the resolved record is a tombstone. History includes deletes. Scan returns live rows in UTF-8 key order. Import takes raw objects with a string ID field and can commit a prefix. Export emits envelopes, optionally including first-parent history. Use dump/load for backups.

**JSONL on stdin** · One object per nonblank line. These are individual request shapes. The examples with `rev` assume a live value at revision 1.

```jsonl
{"op":"put","id":"a","doc":{"state":"done"}}
{"op":"put","id":"b","text":"hello"}
{"op":"put","id":"c","base64":"AAE="}
{"op":"get","id":"a","rev":1}
{"op":"history","id":"a"}
{"op":"delete","id":"a"}
{"op":"restore","id":"a","rev":1}
{"op":"vector","id":"a","vector":[1,0]}
{"op":"vector","id":"b","base64":"AACAPwAAAAA="}
{"op":"edge","from":"a","relation":"links","to":"b","doc":{"weight":1}}
{"op":"unedge","from":"a","relation":"links","to":"b"}
{"op":"unvector","id":"a"}
```

- Regular batch publishes each edit separately. Check every reply for inline errors and check the final exit code. Get accepts optional `rev`.
- Atomic batch accepts mutations only, excluding get and history. Earlier staged edits are visible to later edits, while restore reads committed history. Limit 65,536 frames and 32 MiB of encoded rows. A format 2 input line is capped at 32 MiB. Rejected input reports a physical line number. Replies follow publication.
- Supply exactly one payload per put or vector. Memory operations require memory mode. Edge properties default to `{}`.

### Snapshots, branches, diff and three-way merge

```text
status DB
snapshot DB create NAME
snapshot DB list
snapshot DB drop NAME
branch DB create NAME [--from BRANCH | --snapshot NAME]
branch DB list
branch DB drop NAME
use DB BRANCH
log DB [--branch NAME | --snapshot NAME] [--limit N]
diff DB [FROM] TO [--values] [--prefix KEY]
merge DB SOURCE [--dry-run] [--json-fields] [--ours | --theirs]
    [--resolve ID ours|theirs] [--base N] [--if-source N] [WRITE]
```

Snapshot creation pins the active view. Branch creation defaults to that view. Dropping a name keeps history on disk. The active branch cannot be dropped. Log traverses both parents. Diff compares types and exact bytes, with endpoints `NAME`, `branch:NAME`, `snapshot:NAME`, `commit:N` or `@` (active, default FROM).

Merge uses the maximal common ancestor. On `ERR_AMBIGUOUS_BASE`, review and choose one reported candidate with `--base`. Field merge combines independent top-level JSON object edits. Nested objects, arrays and number spellings compare as whole tokens. Resolve reviewed keys individually with repeated `--resolve`. Global ours/theirs sets the default for remaining conflicts. Preview again with the same choices before writing. Unresolved conflicts abort publication.

### Scalar equality

```text
index DB create --field FIELD
find DB --field FIELD --eq JSON_SCALAR [VIEW]
```

One top-level scalar index per view. Create on the active branch. Branches inherit it and merges keep the destination declaration. Try `find DB --field state --eq '"done"'`. Numbers `1` and `1.0` differ. Missing indexes return `ERR_NO_INDEX`.

### Versioned vectors and directed edges

```text
vector DB put ID (ARRAY | --stdin | --f32le) [WRITE]
vector DB get ID [--rev N] [--raw] [VIEW]
vector DB delete ID [WRITE]
vector DB search (ARRAY | --stdin | --f32le | --id ID) [--limit N] [--prefix KEY] [VIEW]
edge DB add FROM REL TO [JSON] [WRITE]
edge DB list ID [--relation REL] [--incoming] [VIEW]
edge DB remove FROM REL TO [WRITE]
```

Use `init DB --memory` or `compact old.bdb --output new.bdb --memory` on plain format 2. Supply embeddings yourself. BloodDB runs exact exhaustive cosine search without a model or automatic re-embedding. Use 1–16,384 finite components with nonzero norm. Quote JSON arrays. Binary stdin and raw vector output use little-endian f32. Search defaults to 10 hits, maximum 1,024. Stored queries may match themselves. Check `skipped_dimensions` and isolate different models by ID prefix.

Edge properties are JSON objects. List emits outgoing JSONL by default. Incoming lookup scans the namespace. There are no foreign keys or cascading edits. Update related rows together. Batch replies, raw history, diff and conflict resolution use physical keys `@vector/ID` and `@edge/FROM/REL/TO`. Edge segments escape `%` as `%25`, then `/` as `%2F`. The entire encoded key must fit 256 bytes.

### Compaction, migration, verification and recovery

```text
compact DB --output NEW_DB [--keep-last N | --memory]
dump DB --output ARCHIVE
load NEW_DB ARCHIVE
verify DB
recover DB --output NEW_DB
repair DB [--backup PATH]
```

- Use unused output paths. Compaction creates a new UUID and can reassign commit IDs. Re-read all guards. Use dump/load for lossless exact-ID transfer of format 2 or to migrate format 1 before enabling memory. Memory conversion rejects existing reserved keys even in deleted history.
- Only request `--keep-last N` for intentional retention changes. Trimming keeps a global revision window plus anchors and fails with `ERR_PINNED` if other branches or snapshots remain. Never drop pins automatically. Check `retained_from`. Compaction leaves the source and backups intact and cannot securely erase data.
- Normal reads check only accessed paths. Verify performs full replay. On damage, preserve the original, recover to a fresh file, then verify and inspect the result. Unpublished work may be absent. Use repair only with authorization for in-place replacement. A changed file gets an exclusive backup (default `DB.bak`).

**Exit codes** · 0 success, 1 I/O or internal failure, 2 invalid input or limits, 3 missing or pruned data or unavailable index, 4 corruption or unsupported format, 5 conflict, ambiguous base, stale head or pinned history. Read standalone JSON errors on stderr. Check stream completion even when stdout contains rows.

## Embedded Python

Run `make bindings` first. The client calls the native library in-process, with one lock per call. This example uses a disposable single-client database.

```sh
PYTHONPATH=bindings/python python3 - <<'PY'
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from blooddb import BloodDBError, Database, ResponseTooLarge

with TemporaryDirectory() as tmp:
    db = Database(Path(tmp) / "notes.bdb")
    try:
        db.result("init", "--memory")
        db.put("topic", {"title": "Limits"}, "--if-head", 0)
        base = db.result("snapshot", "create", "before")
        db.batch([
            {"op": "put", "id": "note", "text": "Review the limit"},
            {"op": "vector", "id": "note", "vector": [1, 0]},
            {"op": "edge", "from": "note", "relation": "explains", "to": "topic"},
        ], "--if-head", base["commit"])
        head = db.result("status")["commit"]
        db.put_vector("topic", [0, 1], "--if-head", head)
        view = ("--commit", db.result("status")["commit"])
        print(json.loads(db.get("topic", *view)))
        print(db.search("note", *view, limit=2)["hits"])
        print(db.edges("topic", "--incoming", *view))
    except ResponseTooLarge as exc:
        print("Operation ran", exc.status, exc.size, db.result("status"))
        raise  # Inspect affected keys before deciding what to do.
    except BloodDBError as exc:
        print(exc.status, exc.code, exc.error)
        raise
PY
```

`put` accepts dict, str or bytes. `get` returns raw bytes and can retry a large read, so pin repeatable reads. `batch` is always atomic. `put_vector` takes coordinates or packed bytes. `search` also accepts a stored ID. `edges` returns a list. Use `execute` for bytes and `result` for one JSON value. Budget `capacity=` up front on batch, search, edges, execute or result (default 65,536 bytes).

See the [command contract](../../docs/semantics.md), [branches](../../docs/branches.md), [memory](../../docs/memory.md), [recovery](../../docs/format-v2.md) and [Python source](../../bindings/python/blooddb.py).
