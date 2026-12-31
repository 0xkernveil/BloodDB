# BloodDB Roadmap, Rejected Alternatives & Open Questions

**v0.9.0 experimental** · See the [validation record](validation.md) and [platform matrix](platforms.md) for results by version and host.

---

## 1. Phased Roadmap

### Stage A — Pre-Release Preparation (`Gate G0`: COMPLETE 2026-12-13)
- Product spec, layered architecture, normative semantics, initial v0 wire format, durability/DST matrix, security model, ADRs `001–005`.
- 13-system verified competitor audit (`research/competitors.md`) + 20-capability Stage B audit runbook (`research/blood-capabilities.md`).
- Zero-dependency Python behavioral oracle (`reference/model.py`), language-agnostic conformance + differential fuzzer (`reference/conformance.py`), golden/edge/corrupt fixtures, 250-step property tests.
- Deterministic dataset generator (`benchmarks/generate.py`, including unique, history, and repetitive profiles) + verified Apple M4 baselines (SQLite 3.53.1 TEXT & JSONB + JSONL, SHA-256 parity proven).

### Stage B — G1 completed on macOS arm64

[Blood 0.0.19 audit](../research/blood-capabilities.md) and [captured probes](../research/probes/macos-arm64.txt) support two **GO WITH LIMITATIONS** decisions. The append-only core can proceed under the documented I/O and parser constraints. The page and ownership probes support further experiments only. [v0](file-format.md) is locked. The public compiler is still pre-alpha.

### Stage C — v0.1 prototype

- **G2 passed locally.** [Production code](../src/README.md) implements the JSON CLI, checked append log, RAM index, batch stream, JSONL import/export and non-destructive recovery. `make test` runs conformance, native fault and process tests. [Fault coverage](durability.md) excludes F13, which requires atomic batches.
- **G3 measured locally.** The [M4 results](../benchmarks/results/native_summary.md) separate prepared SQLite C, CLI process costs, Python automation, JSONL and per-record sync. The product case is the document history and restore workflow. No general engine speed claim.

### v0.2 through v0.4.1 on the Mac

| Version | Implemented | Evidence and boundaries |
| --- | --- | --- |
| v0.2 · `4835512` | Typed [format 2](format-v2.md), immutable 4 KiB pages, bounded overlay, scalar equality, snapshots, verify, lossless migration and recovery | Snapshot creation copies a bounded reference path. Format 1 keeps its full replay. |
| v0.3 · `f4579e3` | [Writable branches](branches.md), per-invocation selection, commit DAG and diff over the CoW index | Two publication slots protect whole groups. Writers take turns under one file lock. |
| v0.4 · `54ebbd0` | Three-way merge, explicit conflict choices, compaction, retention, [native and browser hosts](embedding.md) | C ABI, Python via ctypes, JavaScript plus WebAssembly. Browsers use a volatile single-file adapter. |
| v0.4.1 · `0e96b8a`, `9042e8c`, `193a539` | [Versioned vectors and edges](memory.md), bounded bulk staging, balanced page splits and coalesced pending reads | [Local admission checks](../research/vector-readiness.md) passed for an opt-in module. Search is exhaustive. Applications supply their own embeddings. |

[ADR-006](decisions/ADR-006-embedded-versioned-evolution-path-c.md) remains the design decision. The implementation introduced publication slots and grouped CoW pages in the v0.2 storage work, then added branch operations in v0.3. See [validation](validation.md) and [repeated measurements](../benchmarks/results/v041.md).

### G4: Public experimental release published on GitHub

[BloodDB v0.4.1 experimental](https://github.com/0xkernveil/BloodDB) is licensed under [MIT](../LICENSE). The original public release was tested on macOS arm64.

### v0.9.0 · Session indexes and interchange

Native sessions reuse [lexical postings](query-engine.md#native-session-indexes) and reverse adjacency. Applications can [gate a merge on retrieval quality](branches.md#retrieval-gates) and [export a selected view to Parquet](parquet.md).

### v0.8.0 · Scoped retrieval and graph context

[Metadata predicates and score details](query-engine.md#filtering-by-metadata), [graph context](memory.md#graph-context-in-one-call) and [field history](branches.md#field-provenance) operate on format 2 without new bits. [Reproducible measurements](../benchmarks/retrieval.md) separate local session performance, CLI startup and the cost of assembling a graph answer.

### v0.7.0 · Retrieval regression and review

[Search comparison, bisect and evaluation](query-engine.md#retrieval-regression) measure changes across versions. [Review and selective merging](branches.md#review-and-selective-merge) let an application inspect a proposal and accept specific keys.

### v0.6.0 · Local search

[BM25 and hybrid RRF](query-engine.md#text-and-hybrid-search) scan the selected format 2 view. Blood 0.0.22 also exposes the link count used to require exactly one link for writes to existing files. Search has no persistent text index.

### v0.5.1 · Recovery and Linux WASM builds

[Recovery](durability.md) handles corrupt unpublished tails and gaps between root generations. Rollback to an older root requires an explicit option. Commands check file identity after locking. Linux WASM builds require Clang and LLD 19+.

### v0.5.0 · Agent tools and Linux support

The [MCP server](../mcp/README.md), [Node.js SDK](../bindings/node/README.md) and [offline playground](embedding.md#offline-playground) use the existing storage format. PR #1 added Linux x86-64 support. The [platform matrix](platforms.md) tracks native tests and compiler pins. Hosted CI later passed on macOS arm64 and both Linux hosts. [Scripted Codex calls](validation.md#codex-mcp-preview) reached merge preview on Linux, and PR #13 added desktop Chrome viewport layout coverage for offline Studio. Other browsers, physical devices, and model-driven end-to-end sessions in all four documented agent applications remain open.

---

## 2. Original MVP decisions

| Alternative | Status | Why Rejected / Deferred for MVP |
|---|---|---|
| **Copy-on-write B+tree / Prolly tree (LMDB / redb / Dolt style)** | Deferred for v0, batched CoW implemented in format 2 | High page-management complexity and B-tree write amplification on interleaved updates; append-only log wins on simplicity, auditability, and sequential B4 mutation speed. |
| **Structural JSON Merkle-DAG / page-level sharing (SirixDB / TerminusDB style)** | Rejected for MVP | Multi-year engineering scope; risks `sled`-style pre-1.0 stall on a brand-new compiler. |
| **Mandatory CAS dedup hash table on all writes** | Rejected for P0 | Adds ~64–80 MiB RAM per 1M unique keys and mandatory crypto-hash CPU tax on unique corpora; no deduplication in the current file format. |
| **`mmap`-based storage engine** | Rejected for P0 | Cross-platform `SIGBUS` / error-handling hazards and tension with zero-`unsafe` guarantees. |
| **JIT query compiler / SQL engine** | Rejected | Out of product scope ("Do not replace SQLite/DuckDB/PostgreSQL"). |
| **Hidden SQLite/DuckDB/Rust backend** | Permanently Forbidden | Violates core mission: BloodDB's storage engine must be genuine Blood code. |

---

## 3. Findings and remaining questions

1. **Sync.** Stable attempts `F_FULLFSYNC` with a possible fallback to `fsync`. Actual physical power loss and device-specific fallback remain untested.
2. **Enforcement.** Compile-fail probes demonstrate service checks and specific ownership and guarded refinement cases. Production code keeps runtime length, CRC, chain and arithmetic checks. The cost of the effect boundary has not been isolated.
3. **Space.** Individual commits retain both values and old paths. Measure long-lived, branch-heavy workloads, especially with a scalar index, before setting a disk budget. Keep the archived v0.1 data as a reference.
4. **Resource limits.** Point reads have a bounded overlay. Scans, replay of large groups, merge candidate sets, deep histories and output capture have separate costs. Measure adversarial key distributions and multi-million-key collections before promising a RAM budget.
5. **Compatibility.** Keep known file layouts deterministic. Unknown required features must fail closed. Use dump/load for lossless transfer and compare revisions across readers. A new compaction output may have different commit IDs.
6. **Embedding.** Exercise additional operating systems, toolchains and host lifetimes. Native callers can run one command per open or reuse a [session handle](embedding.md#native-calls) across commands. The browser has a 64 MiB image limit and requires an explicit save.
7. **Application validation.** Compare search quality and throughput on representative local collections with an explicit embedding model and scale. Synthetic top-K accuracy alone cannot establish real retrieval quality. Keep numerical checks and the exact implementation as a reference.
8. **Distribution.** Review rights, archive contents, supported environments and compatibility expectations with the owner before distributing packages.
