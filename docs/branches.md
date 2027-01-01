# Working with histories

## Change feed

`blooddb changes DB [--branch NAME] [--since COMMIT] [--prefix KEY] [--limit N]` reads a locked Format 2 view. It defaults to the active branch and commit zero. Each NDJSON mutation has a commit generation, revision, physical key, operation, kind and deletion flag. Memory keys use the same `@vector/` and `@edge/` names as diff. Prefix matching uses the complete stored key.

```jsonl
{"commit":4,"rev":2,"key":"note/1","op":"put","kind":"text","deleted":false}
{"cursor":4,"branch":"draft","count":1,"more":true}
```

Read oldest first along the first-parent chain. A merge reports the changes actually applied to the target. An unrelated or missing cursor fails with `ERR_HEAD_CHANGED`. A retained database can only supply the history it still has. Limit counts whole commits including filtered or empty commits. A page may contain zero events and still advance. Save the summary cursor after processing the entire page, then use it as the exclusive `--since` with the same database, branch and filter. Ignore an unfinished page on failure. Coordinate consumer side effects with saving the cursor if they need exactly-once processing.

```sh
blooddb changes notes.bdb --branch main --since 4 --follow --poll-ms 100 --max-events 10 --idle-ms 5000
```

CLI follow keeps the initial branch, releases the lock between polls and fails closed on replacement, regressing generation or lost ancestry. Poll every 1 to 60,000 ms (default 250). Optional idle timeout ranges from 1 to 86,400,000 ms. The event budget stops after the transaction containing the last requested event. A busy lock can delay delivery. A new process must verify it is resuming against the same file. The numeric cursor alone cannot detect an unrelated replacement.

## Branch delta bundles

The following example uses two independent files with identical empty bases.

```sh
b=./build/blooddb
"$b" init author.bdb --memory
"$b" init peer.bdb --memory
"$b" branch author.bdb create draft
"$b" put author.bdb booking/1 '{"arrival":1,"departure":3}' --branch draft
"$b" bundle create author.bdb draft --base main --output draft.delta
"$b" bundle inspect draft.delta
"$b" bundle apply peer.bdb draft.delta --branch main --create-branch proposal --if-head 0 --dry-run
"$b" bundle apply peer.bdb draft.delta --branch main --create-branch proposal --if-head 0
"$b" review peer.bdb proposal --assert 'booking/:arrival<@departure' --no-dangling-edges
# After checking ours=0 and theirs=2 in this fresh example
"$b" merge peer.bdb proposal --assert 'booking/:arrival<@departure' --no-dangling-edges --if-head 0 --if-source 2
```

Create defaults to the active view (`@`) and binary stdout. Base also accepts a branch, `branch:NAME`, `snapshot:NAME` or `commit:N`. Output paths must be new. Inspect and apply read stdin when the path is omitted. Inspection validates the complete binary without opening a database and reports the version, base digest, both generations, counts by kind, keys, first path segments and size.

Version 1 bundles contain the sorted net changes in visible values. Intermediate revisions and branch history stay local. Byte strings, JSON number spellings, UTF-8, packed vectors and edge properties keep their bytes. Removing a visible value produces a tombstone. The format uses a SHA-256 trailer over every preceding byte. It provides integrity only. Verify the source separately and treat the plaintext as sensitive. The delta must fit one transaction (65,536 rows and 32 MiB including frame overhead).

Apply checks memory mode, base commit generation and a SHA-256 digest of the complete visible base, including the index field, sorted keys, types and payloads. Matching logical bases can have different file UUIDs. The optional `--if-head` also guards the chosen branch. A mismatch fails before publication. Applying directly writes one transaction. With `--create-branch`, the target is the parent and remains unchanged. Native files use a locked temporary copy in the same directory and atomic rename, requiring space for a second file and changing file identity. WASM uses the volume's command rollback. Dry run validates and stages edits without publication or a space guarantee. Review and merge separately with the same [retrieval gates](#retrieval-gates) and invariants. For pinned MCP access see [the inline tools](../mcp/README.md#change-feeds-and-proposals).

## Branch basics

A database has one active branch, initially `main`. Branches point to writable heads. A named snapshot keeps the view it was given until dropped. All names, data and indexes live in the same file. These commands use format 2.

```sh
b=./build/blooddb
db=example.bdb
"$b" init "$db"
"$b" put "$db" config '{"mode":"review","limit":1}'
"$b" snapshot "$db" create base
"$b" branch "$db" create agent --snapshot base
"$b" put "$db" config '{"mode":"review","limit":2}' --branch agent
"$b" put "$db" config '{"mode":"live","limit":1}'
"$b" diff "$db" main agent --values
"$b" merge "$db" agent --dry-run
"$b" merge "$db" agent --json-fields --if-head 5 --if-source 4
"$b" get "$db" config
"$b" get "$db" config --snapshot base
"$b" log "$db"
"$b" verify "$db"
```

The dry run reports a conflict on `config`. The field merge combines independent changes, yielding `{"limit":2,"mode":"live"}`. The snapshot still has the original. The head numbers in this example assume a fresh file. In a client, take `ours` and `theirs` from the preview.

## Choosing a view

- `branch DB create NAME` forks the current view. An optional `--from BRANCH` or `--snapshot NAME` selects another starting view. `use DB NAME` changes the file's active branch for every caller. Separate clients can avoid that shared state by supplying `--branch NAME` to individual operations. `branch DB list` marks the active branch. It cannot be dropped.
- `snapshot DB create NAME` pins the active view. `snapshot DB list` shows revision and commit. `snapshot DB drop NAME` or `branch DB drop NAME` removes a name. Old commits are still in the file. Neither operation securely erases data.
- `get`, `history`, `scan`, `export` and `find` accept one of `--branch NAME`, `--snapshot NAME` and `--commit N`. Commit 0 is the empty view. `log DB [--branch NAME | --snapshot NAME] [--limit N]` follows both parents, newest first, once per commit. Explicit commit lookup walks the seal history.
- `put`, `delete`, `restore`, `batch`, `import` and `merge` accept `--branch NAME` and `--if-head N`. The latter checks the selected destination after the file lock is acquired. A stale head returns `ERR_HEAD_CHANGED` with the actual commit and exit 5. The check is per invocation. Use `batch --atomic` for all-or-nothing publication. Lock contention returns immediately unless `--lock-timeout-ms` is set.
- Revisions count value edits and tombstones across the file. A transaction can contain several revisions. Commits identify published views within one database. Metadata consumes generations, so commit numbers can have gaps. `get DB ID --rev R` follows the selected first-parent history up to R. It cannot cross into a sibling. A merge copies accepted values into fresh revisions on the target and links both parents. `history DB ID` shows the key's first-parent chain.

## Reading keys across branches

`get-many` opens one format 2 file, pins all selected heads under one shared read lock and reuses the page and record windows. It leaves the active branch unchanged. Try it on a fresh file.

```sh
b=./build/blooddb
db=points.bdb
"$b" init "$db"
"$b" put "$db" meta '{"n":1.2300}'
"$b" branch "$db" create release-a
"$b" delete "$db" meta --branch release-a
"$b" get-many "$db" --branches main,release-a --keys meta
```

The last command emits one NDJSON row per branch and key. The value is still live on `main`.

```jsonl
{"branch":"main","commit":1,"key":"meta","found":true,"rev":1,"kind":"json","doc":{"n":1.2300}}
{"branch":"release-a","commit":3,"key":"meta","found":false}
```

For several keys on every matching branch, use `"$b" get-many "$db" --branches-prefix release- --keys meta,item/alpha --limit 20`. Each branch returns keys in request order. Choose exactly one selector.

- `--branches` preserves list order and checks every name before output, including names beyond the limit. An unknown or dropped branch returns `ERR_NOT_FOUND` (exit 3).
- `--branches-prefix` selects live branches in ascending UTF-8 byte order. An empty prefix selects all branches. No matches means success with empty output. Snapshots are excluded.

The head's `commit` can differ from the value's `rev`. A hit carries `kind` and the same value field as `get` (`json` → `doc`, `text` → `text`, `bytes` → `base64`). JSON tokens and number spellings are preserved. As in `export`, literal CR and LF in JSON whitespace become spaces to keep one physical line per row. Missing keys and tombstones have only `branch`, `commit`, `key` and `found: false`.

- Request 1–256 distinct keys and up to 256 branches. Commas separate list items, with no escaping or trimming. Use `get` for an individual name or key containing a comma. Empty items, duplicates and repeated options are invalid. Keys are limited to 256 UTF-8 bytes, names and prefixes to 96. All exclude NUL, CR and LF. Names and prefixes also exclude `:`.
- `--limit N` takes 1–65,536 and caps total rows, including misses. It can stop within a branch. By default all pairs are returned. The branch and key bounds still apply with a small limit.
- Encoded output is capped at 64 MiB. An oversized selection or stream fails with `ERR_LIMIT_EXCEEDED`. As with other streams, check the exit code before using any rows. A late error can follow partial output. Format 1 returns `ERR_INVALID_ARG` (exit 2).

## Comparing and merging

`diff DB [FROM] TO [--values] [--prefix KEY]` compares visible values. It accepts a branch name, `branch:NAME`, `snapshot:NAME`, `commit:N` and `@` for the active view (the default FROM). Missing and deleted keys compare equal. Both the type and the exact payload bytes must match. Values are omitted by default. Candidate keys come from the divergent first-parent paths.

`merge DB SOURCE [--branch TARGET]` uses the maximal common ancestor of both heads in the commit DAG. If there are multiple maximal bases, `ERR_AMBIGUOUS_BASE` lists them. Supply `--base N` to choose one of those candidates. No arbitrary older revision can be forced as a base.

1. Unchanged source keys and equal values need no edits. A source change with an unchanged target is accepted, including deletion.
2. By default, different concurrent changes on one key are conflicts, including delete versus edit. `--json-fields` can combine disjoint changes to top-level properties when all three versions are JSON objects. Field names are decoded, sorted and re-encoded. Raw tokens, including number spellings, arrays and nested objects, compare as units. An absent field differs from JSON null.
3. `--dry-run` reports proposed changes, both heads, the base and sorted conflicts. It writes nothing. `--resolve ID ours|theirs` resolves one conflict. Repeat for more keys. `--ours` or `--theirs` supplies a default for remaining conflicts. Unused or duplicate explicit choices are errors. `--if-source N` can guard the other reviewed head too.
4. Any unresolved conflict aborts the whole operation with `ERR_CONFLICT` and exit 5. An unfiltered merge appends one two-parent commit, even if only ancestry changed. Re-merging an ancestor is a no-op. The destination keeps its own index declaration. The operation must fit a single transaction.

## Review and selective merge

Since v0.7.0, `review DB SOURCE [--into TARGET] [--protect PREFIX]...` reports proposed changes relative to the same three-way base as merge. TARGET defaults to the active branch. Identical target values and unchanged source values are omitted. `base`, `ours` and `theirs` are commit generations. Review leaves both heads unchanged.

- Document and vector lists contain logical IDs. Edge lists use complete escaped `@edge/` keys. Property changes appear under `edges.updated`. All default key conflicts appear in `documents.conflicts` with the stored key, three cell summaries, overlapping JSON field names and `auto_mergeable` for the optional field policy. An empty field list can also indicate a non-JSON conflict. If the combined set exceeds 65,536 field names or the merged object exceeds 16 MiB, review reports `auto_mergeable: false`, `reason: "field_limit_exceeded"` and an empty field list for that key. The verdict stays `BLOCKED` and review continues with the remaining keys. Exclude that key to preview and merge independent changes with `--json-fields`.
- `vectors.stale_embeddings` flags a proposed document addition or update with a live target embedding and no selected source vector rewrite since the base. For example, `--exclude=@vector/a` leaves the target embedding in place when updating `a`. With `--only=a`, a source rewrite counts even if it restores the original vector bytes. Semantic embedding quality requires separate evaluation.
- `--protect` checks the stored key, logical vector ID and both decoded edge endpoints using case-sensitive prefixes. Matching changes appear once by stored key. A conflict or protected change yields `BLOCKED`. Otherwise any deletion or stale embedding yields `REVIEW_REQUIRED`. Remaining reviews are `CLEAN`. Protection is advisory. The caller must enforce the verdict.

```sh
blooddb review notes.bdb agent --into main --protect policy/
blooddb merge notes.bdb agent --branch main --preview --json-fields --only guide --only faq
# Substitute both commit numbers from that preview before applying.
blooddb merge notes.bdb agent --branch main --json-fields --only guide --only faq --if-head 5 --if-source-head 4
```

Use repeated `--only ID` to admit matches or repeated `--exclude ID` to skip them. The inline forms `--only=ID` and `--exclude=ID` treat the entire suffix as a literal ID. Use them for IDs starting with `--`. For example, `--exclude=--preview --preview` previews a merge that skips the key named `--preview`. Bare operands starting with `--`, empty IDs and mixing modes return `ERR_INVALID_ARG`.

Matching includes the exact stored key and, in memory databases, the vector for a selected ID and any edge incident to it. An edge matches either endpoint. Excluding one endpoint excludes the whole edge. This never selects the document at the opposite end implicitly. A filtered merge stages selected keys together, aborts on any unresolved selected conflict, and publishes one ordinary first-parent edit if anything changed. It leaves the merge base intact so later reviews can still see omitted changes. Further edits to copied keys may require explicit resolution. `--preview` aliases `--dry-run` and `--if-source-head` aliases `--if-source`.

## Merge gates

Two valid edits can yield an invalid booking. Given June 10–20, moving arrival to June 18 on main and departure to June 15 on the agent branch leaves zero overlapping fields. Try this in the local Studio **Merge Gates** scenario. The following commands inspect its downloaded database.

```sh
set -- --json-fields --assert 'booking/:arrival<@departure' --unique-relation tier
blooddb review travel.bdb agent-travel --into main "$@" --overlap-threshold 0.95
blooddb merge travel.bdb agent-travel --branch main "$@" --dry-run
```

The preview has an empty `conflicts` list, a failed booking assertion and two targets for the customer’s tier. Correct the data or adjust the selection, then repeat the preview. After approval, repeat the same flags with `--if-head OURS --if-source THEIRS` in place of `--dry-run`. Gates apply to **one command**. No rules are stored in the file. A client that needs mandatory constraints must supply them on every apply.

- Both commands accept `--only`, `--exclude` and `--json-fields`. Review keeps its per-key conflict diagnostics. With `--json-fields`, an auto-mergeable row contributes the combined object and no longer blocks review. Unresolved keys retain the target value during checks of other changes. On apply the checks see all staged writes after explicit conflict resolution.
- `--assert '[PREFIX:]PREDICATE'` checks each matching live document written by the merge. Prefixes use case-sensitive UTF-8 bytes. The first colon before any of `= ! ? < > ~` separates a nonempty prefix. Those characters and colons cannot appear in the prefix. A colon after the operator stays in the literal, as in `site="https://example.org"`. Unscoped rules check every staged live document. Tombstones and reserved memory rows are skipped. Matched text or bytes yield `not_json`. A missing field or false [predicate](query-engine.md#filtering-by-metadata) yields `predicate_failed`. Each entry in `invariant_violations` carries `id`, the original `rule` and `reason`.
- `--atomic-prefix booking/` keeps divergent edits to matching stored keys in conflict even when `--json-fields` could combine them. Review reports `atomic_prefix`. An explicit whole-value resolution remains available. Equal versions still require no write.
- [Graph checks](memory.md#checking-a-proposed-graph) populate `ontology_violations`. Review can also request `--overlap-threshold 0.95`. Similarities are warnings.
- Each of `--assert`, `--atomic-prefix`, `--unique-relation` and `--disjoint-relations` accepts up to 16 occurrences. Repeated or reversed disjoint pairs count toward the limit and produce one diagnostic per violating edge pair, in the first specified relation order. Each assertion is at most 4,096 UTF-8 bytes including scope. Prefixes and relation names follow the 256-byte ID limit. Use inline operands for values starting with two hyphens, e.g. `--atomic-prefix=--private/`.
- With gates enabled, `ready` means no blocking finding. Unresolved conflicts, protected changes and constraint failures yield `BLOCKED` and `ready: false`. Warnings alone yield `REVIEW_REQUIRED` and `ready: true`. Review and dry run report violations without publishing. Apply checks again under the write lock. A violation returns `ERR_INVARIANT` (exit 5) with the arrays in `error` and leaves the file byte-identical.
- Materialized review candidates share the transaction limits of 65,536 writes and 32 MiB of encoded rows. Each violation list is bounded to 32 MiB. Oversized checks fail closed with `ERR_LIMIT_EXCEEDED`. Requesting no new options preserves the previous result shape.

## Field provenance

`blame DB ID [--branch NAME | --snapshot NAME | --commit N] [--rev R]` traces the top-level fields of a live JSON object along the selected branch’s first-parent history. The result names the `id`, selected tip `commit`, visible document `rev` and an array of `fields` in UTF-8 byte order. Each entry has `field`, `rev`, `commit` and `truncated`. A missing or deleted document returns `ERR_NOT_FOUND`. Text and byte documents return `ERR_INVALID_ARG`.

The field revision identifies the start of the current uninterrupted run of that exact JSON value. An equal rewrite or top-level key reorder preserves the earlier origin. Keys are escape-decoded. As in a field merge, comparisons use raw value tokens, including number spelling, string escapes and whitespace inside nested values. A missing field differs from null. Removing and restoring a key or field starts a new run. Repeated edits inside one batch can share a commit and have different revisions. A value accepted through a merge is attributed to the merge on the target branch. Dropped fields are absent from this report.

Commit IDs are local to the current file. Normal compaction can regroup edits. For rows synthesized by retention, the original publication ID is unavailable, so `commit` is null. A surviving anchor with unknown earlier history has `truncated: true` and its `rev` gives only the oldest confirmed observation. The command walks backward through relevant row versions and first-parent publications without writing an index. The field parser accepts up to 65,536 keys per version.

## Compaction and retention

`compact DB --output NEW_DB` verifies the source, combines adjacent edit groups on the same branch, rebuilds derived pages, then verifies and publishes a new file under an unused name. The original is unchanged. The new UUID and commit IDs are local to the result. Named snapshots, branches, merges, original revisions and the visible content of each named history survive. Saved commit IDs and prior transaction boundaries need not survive. Size can increase. Use `dump` and `load` when precise commit numbers matter.

`--keep-last N` requests a rolling window of positive global revision numbers. If this would trim any history, all other branches and all snapshots must have been dropped explicitly, otherwise `ERR_PINNED` aborts. The new database has one `main` branch based on the active view, with the original high-water mark, index field, changes after the floor and one anchor per key at or before it. This includes tombstones. An anchor can be older than the floor. Reads and restores by revision below the floor return `ERR_HISTORY_PRUNED`. `status` exposes `retained_from`. The retained output is not a secure erase of earlier data. Old files, archives and backups remain separate.

## Retrieval gates

Use the [evaluation JSONL format](query-engine.md#retrieval-regression) with one to 256 unique query IDs, at most 1 MiB total. The default K is 10 and each query can set its own K. Hybrid queries require memory. Use `--eval-suite -` for standard input. For paths starting with `--`, use the inline form, for example `--eval-suite=--dry-run` for a file named `--dry-run`.

```sh
printf '%s\n' '{"id":"q1","text":"setup","relevant":["guide"],"k":3}' > checks.jsonl
blooddb review notes.bdb draft --json-fields --eval-suite checks.jsonl
blooddb merge notes.bdb draft --json-fields --eval-suite checks.jsonl --dry-run
```

The baseline is the selected target head. The comparison overlays the staged writes, including deletes, vector changes, selected keys and resolved fields. Unresolved keys keep their target values for scoring and remain conflicts. The `retrieval` object gives `count`, `aggregate` (from, to and deltas), `regressed` and `query_drops` with IDs, cutoffs and metrics. Any decline in mean Recall, MRR or NDCG greater than 1e-12 blocks the proposal, matching `eval --fail-on-regression`. Individual drops can be offset by improvements on other queries.

Review and preview return `verdict: "BLOCKED"` on aggregate regression. Apply reruns the supplied gate before committing and returns `ERR_INVARIANT` (exit 5) with the report on failure. Checks are opt-in per invocation. Use the same immutable suite and selection on apply, with `--if-head` and `--if-source-head` set to the preview's `ours` and `theirs`. Studio's Review panel can use the current evaluation suite. Editing it invalidates a gated proposal.
