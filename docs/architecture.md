# BloodDB v0.9.0 architecture

[Path C](decisions/ADR-006-embedded-versioned-evolution-path-c.md) separates the history of values from indexes that can be rebuilt. A file contains its own roots, named references, history and data. A verified logical archive can recreate a format 2 file including its page layout. See the [source map](../src/README.md) and [wire format](format-v2.md).

## Boundaries

The CLI, native ABI and memory-backed WebAssembly module dispatch the same commands. The core asks Blood for filesystem, randomness and standard I/O services. Native file locking and sync belong to the system filesystem implementation. The fault suite replaces that service with a simulated disk. The browser replaces it with a single volatile volume. The product core has no SQL runtime, remote service or model inference. The default lock path does not wait. Optional `--lock-timeout-ms` uses a monotonic clock only while retrying contended advisory locks.

The pure codec validates framing and checksums. The payload layer validates JSON objects, text and optional memory records at write time and during replay. Raw bytes use the same record structure. The primary tree maps keys to tagged offsets, including tombstones. An optional secondary tree maps scalar hash and ID to the same rows. The catalog tree holds named references. Each root points into the same file.

## Opening a view

1. Open a regular file, acquire a cooperative lock and measure its length under lock. The default lock attempt is nonblocking. `--lock-timeout-ms` may retry contention up to the requested deadline. Read the header and check its required features.
2. On format 2, validate both publication slots, select the newest generation, check the last seal and committed end, then resolve the active head. A named lookup can select another head without changing the file.
3. Rebuild only the pending overlay for that view. With packed pages the upper bounds are 512 rows, 512 KiB of frame bytes and 512 commits. The reader prefetches a contiguous region before the tip, following older interleaved commits separately when needed.
4. Look in the overlay and descend the immutable primary tree on a miss. Verify visited pages and target records. A historical read additionally walks previous offsets for that key. Revision and byte offsets decrease along this path.

The cost of a current point read depends on the bounded overlay, tree height and value size. Reading an arbitrary commit by number can require a backwards seal walk. `verify` rebuilds all groups and compares them byte for byte. It can detect old or unrelated damage that a point lookup would miss. [Format 1](file-format.md) still checks all records and builds a keyed RAM index on every open.

### Reusing a locked view

A [native session](embedding.md) reopens and locks the path on every command. File identity, size, metadata and the selected publication must agree before it can retain the active view. A single read covers the header and both slots on a possible format 2 hit. A miss rebuilds the view and discards the old page cache. A scoped read restores the active view before the next request.

The session keeps at most 64 verified 4 KiB pages. Each lookup checks the file tag, page offset, page tag, level and parent bounds. A miss validates the entire page before making it available. A failed replacement leaves no valid cache entry for the failed read. A transaction uses its own short-lived cache for staging. The tags detect accidental damage. They provide no authentication against an adversary.

## A transaction

1. Hold the exclusive file lock. Validate the selected head and optional write guards. Stage validated rows with global revisions and previous offsets. Later writes to the same key in a group see the earlier staged heads.
2. Either extend the bounded overlay or fold its changes into sorted page updates. Copy affected tree paths, reusing untouched older children. An indexed view also updates the scalar tree. A snapshot writes a reference to a commit and copies a bounded catalog path. It copies no values.
3. Append the logical command, rows, derived pages and seal. In durable mode request Stable sync. Consume a linear `PreparedRoot` permit to publish the next slot, then sync again. Advance the handle and acknowledge. On failure discard the handle. See [ambiguous outcomes](durability.md).
4. The resulting data commit has one parent, or two for a merge. A scoped writer can advance an inactive branch while keeping the active head fixed. The last scoped commit is implicit until superseded or materialized in the catalog. This avoids a checksum cycle.

The [commit graph](branches.md) supplies ancestry for merge bases and log traversal. Per-key history follows the destination's first parent, with accepted source edits materialized at new revisions. Equality uses value kind and exact bytes. Optional JSON reconciliation compares top-level properties.

## Space and work bounds

- Point reads need bounded metadata plus the value and output. Multi-key operations may collect matching key metadata, commit paths or merge candidates. A single-key history may hold all offsets for that key.
- Atomic transactions hold staged frames, a change map, generated pages and responses. Limits apply to the encoded input. They do not cap total process memory.
- [Lexical retrieval](query-engine.md#text-and-hybrid-search) counts terms in physical read order and breaks ties by UTF-8 key order. Small cutoffs use a heap of scores and document positions. Hybrid retrieval ranks both complete channels, then prunes candidates that provably cannot reach the requested cutoff.
- [Evaluation](query-engine.md#shared-retrieval-work) scans the selected corpus once per distinct view. Storage grows with matching term counts and the number of matching vectors per distinct embedding. The cross-view memo has separate limits.
- [Graph context](memory.md#graph-context-in-one-call) expands ranked seeds breadth-first using one locked view. Its output limits exclude intermediate work. Native sessions cache reverse adjacency by immutable tree root and merge a separate pending directory at traversal time.
- [Vector search](memory.md) collects candidate offsets, scans matching embeddings and retains a bounded top K. Outgoing edges use a prefix. Incoming edges inspect the edge namespace.
- The append log retains superseded pages, revisions and dropped references. [Compaction](branches.md#compaction-and-retention) verifies a new output file. Space savings depend on group size and workload. [Mac measurements](../benchmarks/results/v041.md) include both the cost of individual commits and grouped writes.
