# Versioned agent memory

Use this optional module to keep a local document, an embedding supplied by your application and directed links in the same versioned database. BloodDB runs an exhaustive cosine search. It has no model, automatic re-embedding or network dependency. The tests and demo use synthetic coordinates. Choose a consistent model and normalization policy in your application.

Run `make demo-memory` for a checked [branch review](../examples/agent_memory.py). It uses a temporary database and compares the transferred file byte-for-byte.

## Text and hybrid retrieval

BloodDB v0.9.0 (Blood 0.0.28) supports `search DB --text QUERY` on plain and memory-enabled format 2 databases. Add `--vector ARRAY` for reciprocal rank fusion of BM25 and exact SIMD cosine (k = 60). Both channels honor the same prefix and selected branch, snapshot, commit or revision. [Scoring rules](query-engine.md#text-and-hybrid-search) cover tokenization, ties, missing scores and cost. A vector-only result can lack a live document. Delete both records together when that matters.

In Python, call `db.search(text="installation", snapshot="baseline")` or `db.search(text="installation", vector=[1, 0, 0], branch="editor", limit=3)`. Use `at=3` for a revision ceiling. Positional `db.search("guide")` still uses the stored vector ID.

## Enable it

```sh
b=./build/blooddb
db=memory.bdb
"$b" init "$db" --memory
"$b" batch "$db" --atomic <<'JSONL'
{"op":"put","id":"guide","text":"Local installation guide"}
{"op":"vector","id":"guide","vector":[1,0,0]}
{"op":"put","id":"faq","doc":{"title":"Questions"}}
{"op":"vector","id":"faq","vector":[0.6,0.8,0]}
{"op":"edge","from":"guide","relation":"links","to":"faq","doc":{"weight":0.8}}
JSONL
"$b" snapshot "$db" create baseline
"$b" branch "$db" create editor
"$b" vector "$db" put faq '[0,1,0]' --branch editor
"$b" vector "$db" search '[1,0,0]' --branch editor --limit 2
"$b" vector "$db" search --id guide --snapshot baseline
"$b" search "$db" --text installation --vector '[1,0,0]' --snapshot baseline
"$b" edge "$db" list faq --incoming
"$b" diff "$db" main editor
"$b" merge "$db" editor --dry-run
"$b" merge "$db" editor --if-head 1 --if-source 4
"$b" verify "$db"
```

Every new memory file requires [format 2](format-v2.md) feature bit 16. Earlier readers fail closed. Use `status` to see `memory`. Plain databases keep unrestricted keys and reject domain commands with `ERR_MEMORY_DISABLED`. To enable the module for a plain format 2 file, use `compact old.bdb --output new.bdb --memory`. This creates a separate file with new commit IDs. It refuses to reinterpret existing names starting with `@vector/` or `@edge/`, even in deleted or unreferenced history. Migrate format 1 through `dump` and `load` first.

## Vectors

| Command after `vector DB` | Behavior |
| --- | --- |
| `put ID ARRAY` | Store a JSON array as 1–16,384 little-endian f32 components. |
| `put ID --stdin` or `put ID --f32le` | Read the JSON array or packed binary coordinates from stdin. |
| `get ID [--rev N] [--raw]` | Return decoded coordinates or exact packed bytes. Array output is for display and interchange. Use raw output for bitwise equality. |
| `search ARRAY [--limit N] [--prefix ID]` | Return at most N hits. Default 10, maximum 1,024. The prefix applies to logical vector IDs. |
| `search --stdin`, `search --f32le` or `search --id ID` | Supply the query by stdin or from the same selected view. A stored query can match itself. |
| `delete ID` | Append a vector tombstone. |

NaN, infinity, empty or zero-norm vectors and lengths that are not a multiple of four bytes fail with `ERR_INVALID_VECTOR`. JSON components are parsed as f64 and rounded to f32. A nonzero component that would become zero is rejected. Signed zeros are allowed inside a nonzero vector. The binary path preserves original bits. Oversized values fail with `ERR_LIMIT_EXCEEDED`.

Search examines the selected view after tombstones. Vectors with a different number of components are skipped and counted in `skipped_dimensions`. `scanned` counts scored vectors. Scores are ordered from highest to lowest, with ties broken by ascending UTF-8 bytes of the ID. Rounding can affect nearly equal scores. Equal dimensionality does not guarantee compatible models. Separate models with ID prefixes and use `--prefix`.

The [SIMD kernel](../src/vector_math.blood) folds groups of four f32 components into short partial sums and combines them in f64. Remainders use scalar operations. The engine computes the query norm once. During batched evaluation the first matching query also supplies the stored row’s squared norm to the other queries of the same dimension. Tiny norms or a nonfinite intermediate retry in f64. The [scanner](../src/vector.blood) sorts matching row offsets before reading, checks row CRCs, and keeps a bounded heap. Memory scales with matching key metadata, the read window and the requested top K. All matching vectors are read. There is no approximate index. See the [admission evidence](../research/vector-readiness.md).

## Directed edges

- `edge DB add FROM REL TO [JSON]` creates or replaces one directed relation. Properties default to `{}` and must be a valid JSON object.
- `edge DB list ID [--relation REL] [--incoming]` emits JSONL. The default lists outgoing edges via a prefix scan. The optional incoming view scans the edge namespace. Self-loops are valid.
- `edge DB remove FROM REL TO` appends a tombstone. There are no foreign keys or cascading deletes. An edge can precede its endpoints. Editing or deleting a document does not implicitly change vectors or links.

## Checking a proposed graph

On a memory database, [merge gates](branches.md#merge-gates) overlay selected changes and tombstones on the target. An unchanged target edge still participates when a related document changes. The checks use decoded node IDs and relation names.

- `--unique-relation tier` limits each touched source to one distinct outgoing target for that relation. The diagnostic lists all live targets in UTF-8 order.
- `--disjoint-relations approved,rejected` rejects both relations on the same directed pair when either endpoint is touched. Use two distinct names separated by one comma, with no trimming. Document changes, vector changes and incident edge edits mark nodes as touched.
- `--no-dangling-edges` checks new or updated edges and surviving edges incident to a deleted document. The `missing` value identifies `from`, `to` or `both`. Removing the edge in the same selection avoids the violation. Existing unrelated orphans are outside the check.

`review --overlap-threshold T` accepts a finite number in (0, 1]. Each selected source vector that changed since the base is a query, even if its key conflicts. The exact cosine scan compares it with other live candidate vectors of equal dimension. Self IDs are omitted. Two new vectors can each appear as the incoming side. Scores at least T appear in `semantic_overlaps`, ordered by descending cosine then UTF-8 `theirs_id` and `ours_id`. Each pair includes up to eight distinct common neighbors in UTF-8 order across both edge directions. The best 64 pairs are retained and `overlaps_truncated` indicates more hits. These warnings flag similarity for human review and never block publication.

Scan cost grows with incoming vectors times live vectors times dimension. Incoming queries are bounded to 65,536 vectors and 32 MiB of component bytes. Graph checks and neighbor lookup support up to 65,536 live candidate edges. Exceeding these bounds returns `ERR_LIMIT_EXCEEDED`. No embedding service is called.

## Graph context in one call

`context` ranks seeds, reads their documents and follows directed edges under one read lock on a memory-enabled format 2 file. All three stages share one branch, snapshot, commit or first-parent revision ceiling. No model or embedding service is invoked.

```sh
blooddb context memory.bdb --text installation --snapshot baseline --limit 1 --hops 2 --direction both
blooddb context memory.bdb --vector '[1,0,0]' --branch editor --relation links --max-nodes 16
blooddb context memory.bdb --text guide --id guide --rev 5 --explain
```

- Supply `--text`, `--vector` or both. The vector can be an array, `--stdin` or `--f32le`. Use `--id ID` in place of `--vector` for a stored embedding in the same view. `--limit` chooses the number of ranked seeds (default 10, maximum 1,024). `--explain` adds the same [scoring details](query-engine.md#explaining-a-ranking) as search.
- The result has `commit`, `rev`, `seeds`, `nodes`, `edges` and `truncated`. Seeds match the corresponding search hits. Nodes include the seeds at `hop: 0`, then neighbors at minimum distance. A live node has `id`, `hop`, `found: true`, `rev`, `type` and a `doc`, `text` or `base64` payload. An absent endpoint remains traversable with `found: false`. Physical vector and edge records never appear as node payloads.
- `--prefix` and repeated [`--where` predicates](query-engine.md#filtering-by-metadata) apply to **every** node. Out-of-scope nodes and their links are skipped. A filter also excludes missing endpoints. `--relation` is an exact, case-sensitive relation name. A filter constrains returned records and traversal, and does not provide authorization or redact properties of eligible edges.
- `--hops` is 1–8 (default 1). The default direction is `out`. Use `in` to traverse backwards or `both` for outgoing then incoming. Breadth-first traversal processes seeds in rank order, then nodes in discovery order. Each adjacency list follows encoded edge-key order. Cycles, self-loops and parallel relations are allowed. Each logical node and each directed edge appears at most once. Edges retain direction, revision and properties.
- `--max-nodes` includes seeds (default 64, range 1–1,024). `--max-edges` defaults to 128 (range 1–4,096). `truncated` is true when a budget suppresses eligible output. The requested seed limit and hop count define the query itself. The full response is limited to 16 MiB. A smaller host buffer can still reject it.
- Outgoing traversal uses primary-tree prefixes. Incoming or bidirectional traversal uses a reverse directory. Native sessions retain up to 8,192 tree entries and refresh pending edges separately on a tip change. A different tree root forces a rebuild. Its memory scales with the edge namespace. The limits bound returned nodes and edges, not the initial ranking scan or directory.

## Versioning and interoperability

Reads accept `--branch`, `--snapshot` or `--commit`. Writes accept `--branch` and `--if-head`. A single `batch --atomic` can combine documents, vectors and edges. A vector operation accepts either `vector` or `base64` (packed f32 LE). Delete with `{"op":"unvector","id":"guide"}` or `{"op":"unedge","from":"guide","relation":"links","to":"faq"}`. Batch replies show physical keys.

The opt-in module uses byte rows at `@vector/ID` and JSON rows at `@edge/FROM/REL/TO`. Edge segments replace `%` with `%25` and `/` with `%2F`, in that order. The full encoded key must fit 256 UTF-8 bytes. The reserved forms are validated on every write and during full replay. Raw KV commands, `history`, `restore`, `scan`, `diff` and `merge --resolve` use these physical keys. Vector conflicts use whole-value byte equality. Edge properties can use `--json-fields`. A document and its vector are independent keys even when written atomically. Review their combined diff before accepting concurrent edits.

The [C, Python and WASM interfaces](embedding.md) call the same engine. Python also exposes `db.batch(edits)`, `db.put_vector(key, values)`, `db.search(query, limit=10, prefix="")` and `db.edges(key)`. Supply a sequence, packed bytes or an existing vector ID for search. For larger responses set `capacity=` explicitly. No external service sees the plaintext data.
