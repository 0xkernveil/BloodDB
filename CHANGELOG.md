# Changelog

## [Unreleased] · 0.10.0-dev

- Added a [standalone MCP server](mcp/README.md) with one pinned database, a warm native session and an optional read-only catalog. The Python server remains available.
- Added a [first-parent change feed](docs/branches.md#change-feed) with commit cursors, prefix filters and CLI follow mode.
- Added [SHA-256 branch delta bundles](docs/branches.md#branch-delta-bundles) with offline inspection, guarded application and isolated proposal branches. One-shot feeds and bundles work through the existing C ABI, Python, Node, WASM and MCP.
- Blood stays at 0.0.28. Format 2 and the public C signatures are unchanged. See [local verification](docs/validation.md).

## [0.9.0] - 2026-12-30

- Pinned Blood 0.0.28 and locked its Parquet and Snappy packages. Format 2 and the C ABI signatures are unchanged.
- Native sessions reuse [lexical postings and reverse adjacency](docs/query-engine.md#native-session-indexes) across searches, context expansion and view changes.
- Added [retrieval gates](docs/branches.md#retrieval-gates) to review, merge preview and apply across the CLI, C ABI, Python, Node, MCP and Studio.
- Added [streaming Parquet export](docs/parquet.md) with typed values, revision ceilings and branch, snapshot or commit selection. See the [local validation record](docs/validation.md).

## [0.8.0] - 2026-12-28

- Added opt-in [merge gates](docs/branches.md#merge-gates) for cross-field post-merge assertions (`--assert`, e.g. `booking/:arrival<@departure`), graph ontology constraints (`--unique-relation`, `--disjoint-relations`, `--no-dangling-edges`), entity-level `--atomic-prefix` guards, and deterministic `semantic_overlaps` warnings (`--overlap-threshold`) with shared graph neighbors. Includes a **Merge Gates (Write-Skew & Ontology)** demo in BloodDB Studio.
- Added [metadata predicates](docs/query-engine.md#filtering-by-metadata) (`--where`) across search, vector search, context, and retrieval regression tools, plus [`--explain`](docs/query-engine.md#explaining-a-ranking) for per-term BM25, cosine, and RRF breakdowns.
- Added [`context`](docs/memory.md#graph-context-in-one-call) (`blooddb_context`) for single-call bounded versioned Graph-RAG expansion under one read lock, and [`blame`](docs/branches.md#field-provenance) (`blooddb_blame`) for first-parent JSON field provenance. Both work across CLI, C ABI, native sessions, Python, Node/TS, WASM, Studio, and MCP.
- Major performance optimizations with SHA-256 output parity: single-pass batched `eval` (up to 46.6× faster on mixed suites, 26.5× on distinct hybrid suites), bounded immutable CoW page reuse in native sessions (7.4× on repeated snapshot reads), faster `review` (17.6×), `bisect` (12.9×), `verify` (9.2×), `merge --dry-run` (9.1×), single-call `context` (7.0×), and SIMD vector scoring with precomputed query norms. Fixed stale Format 1 session index reuse after in-place restores and hardened MCP session eviction without retrying uncertain writes.
- Pinned verified **Blood `0.0.25`** across macOS arm64, Linux x86-64, and Linux arm64 with extra bootstrap download retries. Format 2 feature masks and C ABI signatures remain unchanged and bidirectionally compatible with `v0.7.0`. See [validation record](docs/validation.md) and [Apple M4 measurements](benchmarks/results/v080-dev.md).
- Merged community testing and benchmark contributions from [@willbohn](https://github.com/willbohn): offline Chrome responsive layout checks for Studio ([PR #13](https://github.com/0xkernveil/BloodDB/pull/13)), sandboxed Codex CLI MCP verification ([PR #14](https://github.com/0xkernveil/BloodDB/pull/14)), branch-history space benchmark ([PR #15](https://github.com/0xkernveil/BloodDB/pull/15)), and cross-version format 2 file-exchange checker ([PR #16](https://github.com/0xkernveil/BloodDB/pull/16)).

## [0.7.0] - 2026-12-27

- Added [retrieval regression tools](docs/query-engine.md#retrieval-regression) (`search-diff`, `bisect`, `eval`). Compare ranked hits across branches, snapshots, or revisions, trace first-parent history with exact culprit commit generations, and evaluate JSONL suites with Recall@K, MRR@K, and NDCG@K plus an optional `--fail-on-regression` gate (exit 1).
- Added [branch review and selective merges](docs/branches.md#review-and-selective-merge) (`review`, `merge --only/--exclude`) covering documents, stale embeddings, graph edges, protected prefixes, and per-key conflict isolation.
- Upgraded the offline/GitHub Pages WASM playground into **BloodDB Studio** with local drag-and-drop `.bdb` import/export, Explorer & Timeline scrubber, Memory Review with guarded selective merge, Search Lab (`search-diff` + `bisect` + `eval`), and an interactive SVG knowledge graph.
- BM25 now folds uppercase Cyrillic and Latin-1 Supplement letters. Format 2 and required feature bits remain unchanged and compatible with `v0.6.0`.
- Exposed the new commands through the native C ABI, reusable native session handles, Python, Node/TypeScript, WebAssembly, and read-only MCP tools (`blooddb_review`, `blooddb_search_diff`, `blooddb_bisect`, `blooddb_eval`).
- Added reusable native session handles (`blooddb_open`, `blooddb_handle_exec`, `blooddb_close`), optional `--lock-timeout-ms` busy timeouts, `get-many` cross-branch point reads, Linux CI sanitizers, standalone release packaging workflow, and pinned Blood `0.0.23`.

## [0.6.0] - 2026-12-24

- Added deterministic [BM25 and hybrid search](docs/query-engine.md#text-and-hybrid-search) to the CLI, C ABI, Python, Node/TypeScript, WASM and MCP. Hybrid search compares exact RRF fractions before breaking ties by ID. MCP rejects NUL in search text before dispatch. Format 2 is unchanged.
- Pinned Blood 0.0.22 and versioned the bootstrap cache. Existing database writes and repair now return `ERR_IO` when the locked descriptor reports zero or multiple hard links.

## [0.5.1] - 2026-12-24

### Fixed

Thanks to @drj613 and the `crip` fault-injection tool for reporting and reproducing [#2](https://github.com/0xkernveil/BloodDB/issues/2), [#3](https://github.com/0xkernveil/BloodDB/issues/3), [#4](https://github.com/0xkernveil/BloodDB/issues/4) and [#5](https://github.com/0xkernveil/BloodDB/issues/5).

- **#2** — Format 2 recovery and repair discard corrupt unpublished tails, including a full 64-byte header or longer. Damage to published records or seals still stops replay.
- **#3** — Recovery and repair can reconstruct a missing root generation after a failed sync and retry. They verify the full chain through the newest valid slot.
- **#4** — Help and documentation warn that a power cut after a buffered write can make the whole file unreadable. Explicit `recover --fallback-slot` can salvage an older verified root into a new file and reports the discarded generation. Default recovery and repair still reject a published end beyond EOF.
- **#5** — Readers and writers check file identity after locking. If repair replaced the path during open, the command returns `ERR_IO` before reading or writing the obsolete file.
- Linux CI selects Clang, LLVM and LLD 20 or 19 for WASM. Clang 18 rejects the `getelementptr nuw` emitted by Blood 0.0.19.

## [0.5.0] - 2026-12-24

### Added

- The [MCP server](mcp/README.md) exposes 19 tools over stdio. Scope access to one database or a trusted directory. The server uses the C ABI when available, selects a CLI fallback at startup and never retries a write after an uncertain result.
- The [interactive WASM playground](docs/embedding.md#offline-playground) walks through rejecting or merging an agent's edits, restoring a key and comparing vector and graph results across branches. Run `make wasm` to build a self-contained offline page and an identical GitHub Pages artifact.
- The [Node.js and TypeScript SDK](bindings/node/README.md) provides `openCli(path)` for a native file and `await openWasm()` for an in-memory database. The checkout-local ES module includes declarations and has no npm dependencies.
- Linux x86-64 builds and [native verification](docs/validation.md) from [@SemihMutlu07](https://github.com/SemihMutlu07) in [PR #1](https://github.com/0xkernveil/BloodDB/pull/1). Linux arm64 also has pinned compiler downloads and a native CI target.
- [GitHub Actions CI](.github/workflows/ci.yml) targets macOS arm64 and both Linux architectures. A separate [Pages workflow](.github/workflows/pages.yml) tests the generated playground before deployment from `main`.

### Changed

- One [bootstrap script](scripts/bootstrap.sh) selects the host, verifies the release manifest, archive and compiler, and supports `--print` for inspecting pins. The original macOS entry point still works.
- Native builds and Python select `libblooddb.so` on Linux and `libblooddb.dylib` on macOS. The on-disk format and sync policy are unchanged.
- The [agent skill](skills/blooddb/SKILL.md) covers guarded merges, rollback and recovery after an interrupted response.

### Fixed

- MCP preserves JSON numbers across both backends and negotiates away from unsupported protocol revisions.
- Node merge review rejects a source branch that changes between diff and preview.
- WASM accepts literal keys and branches named `--file` while rejecting filesystem input.

### Known limitations

- The integrated suite ran on macOS arm64. Linux x86-64 results cover PR #1. Linux arm64 has cross-link evidence only. Hosted CI, browser layout checks for the new guides and in-app agent tests are pending. See [validation](docs/validation.md).
- Files and history are plaintext. Each file allows one writer at a time. Physical power-loss durability is unverified. Export WASM data before closing the page.

## [0.4.1] - 2026-12-23

### Added

- [Versioned memory](docs/memory.md) stores embeddings and directed links alongside documents. Atomic batches update all three together. Exact cosine search and graph queries follow the selected branch or historical view.
- [Apple M4 benchmarks](benchmarks/results/v041.md) cover storage, history and vector workloads. The [verification record](docs/validation.md) includes native bindings, browser interchange, fault injection and file compatibility on macOS arm64.

### Changed

- Bounded bulk staging, balanced page splits and coalesced reads reduce work on large histories. Compaction can emit packed pages that older readers reject with `ERR_UNSUPPORTED_VERSION`. Keep the original file when testing upgrades.
