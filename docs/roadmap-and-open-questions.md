# BloodDB Roadmap, Rejected Alternatives & Open Questions

**v0.1 experimental** · Local Mac status on 2026-12-23

---

## 1. Phased Roadmap

### Stage A — Pre-Release Preparation (`Gate G0`: COMPLETE 2026-12-13)
- Product spec, layered architecture, normative semantics, DRAFT v0 wire format, durability/DST matrix, security model, ADRs `001–005`.
- 13-system verified competitor audit (`research/competitors.md`) + 20-capability Stage B audit runbook (`research/blood-capabilities.md`).
- Zero-dependency Python behavioral oracle (`reference/model.py`), language-agnostic conformance + differential fuzzer (`reference/conformance.py`), golden/edge/corrupt fixtures, 250-step property tests.
- Deterministic dataset generator (`benchmarks/generate.py`, including unique, history, and repetitive profiles) + verified Apple M4 baselines (SQLite 3.53.1 TEXT & JSONB + JSONL, SHA-256 parity proven).

### Stage B — G1 completed on macOS arm64

[Blood 0.0.19 audit](../research/blood-capabilities.md) and [captured probes](../research/probes/macos-arm64.txt) support two **GO WITH LIMITATIONS** decisions. The append-only core can proceed under the documented I/O and parser constraints. The page and ownership probes support further experiments only. [v0](file-format.md) is locked. The public compiler is still pre-alpha.

### Stage C — private v0.1

- **G2 passed locally.** [Production code](../src/README.md) implements the JSON CLI, checked append log, RAM index, batch stream, JSONL import/export and non-destructive recovery. `make test` runs conformance, native fault and process tests. [Fault coverage](durability.md) excludes F13, which requires atomic batches.
- **G3 measured locally.** The [M4 results](../benchmarks/results/native_summary.md) separate prepared SQLite C, CLI process costs, Python automation, JSONL and per-record sync. The product case is the document history and restore workflow. No general engine speed claim.
- **G4 pending.** The owner must review the artifact, limitations and suitability for public release. No alpha tag, external publication or announcement has been made.

### `v0.2` — Immutable Paged Index, Snapshots & Multi-Payload KV (Bridge to CoW)
- **Immutable 4 KiB Sorted On-Disk Paged Index** (binary search, prefix scans, lazy page reads, bounded log tail) — proposed to reduce the current O(S) open cost. Measure the effect and test page-bound checks before considering CoW.
- **Multi-Payload Support (Planned — beyond JSON):** Expose the byte-agnostic Versioned KV core to support `json` (default), `text` (Markdown, YAML/TOML configs, prompts), and opaque `bytes`/blobs (MessagePack, CBOR, Protobuf, binary artifacts) via explicit feature-gated content-type flags (`required_features` / `record_flags`) without altering the core value log.
- **O(1) Named Read-Only Snapshots** (`snapshot create/list`, `get --snapshot <name>`).
- **Lossless History Transfer (`dump` / `load`)** + explicit `verify` vs fast-open modes + in-place `repair`.

### `v0.3` — CoW Index & Writable Branches (True "SQLite Meets Git")
- **Batched CoW Persistent Index** over the same append-only value log + dual superblock atomic root switching + **Commit DAG (`CommitId`, `ParentCommit`, `Branch`)** → lightweight writable branches (`branch`, `use`, `diff`) across JSON, text, and binary values (key-level conflict flagging for opaque bytes).

### `v0.4+` — Merge, Retention, Embedded Library & Conditional Versioned AI Memory
- Explicit three-way `merge` with deterministic conflict surfacing, retention/compaction (`compact --output`), C-ABI / FFI bindings, and WASM `MemFs` playground.
- **Conditional (Blocker-Gated): Versioned AI-Agent Memory (Vectors + Lightweight Graph):** Store local `f32` embeddings alongside documents/text and optional versioned entity-relation edges on top of the exact same branchable KV engine, allowing parallel agents to branch, search, diff, and merge memory safely. **Gate criteria (must have zero blockers):** verified Blood SIMD/`f32` throughput (`C14`) without `unsafe`/C-FFI hacks, stable `v0.3` Commit DAG branching, and clean RAM/latency benchmarks.

---

## 2. Explicitly Rejected / Deferred Alternatives (and Why)

| Alternative | Status | Why Rejected / Deferred for MVP |
|---|---|---|
| **Copy-on-write B+tree / Prolly tree (LMDB / redb / Dolt style)** | Deferred / Rejected for v0 | High page-management complexity and B-tree write amplification on interleaved updates; append-only log wins on simplicity, auditability, and sequential B4 mutation speed. |
| **Structural JSON Merkle-DAG / page-level sharing (SirixDB / TerminusDB style)** | Rejected for MVP | Multi-year engineering scope; risks `sled`-style pre-1.0 stall on a brand-new compiler. |
| **Mandatory CAS dedup hash table on all writes** | Rejected for P0 | Adds ~64–80 MiB RAM per 1M unique keys and mandatory crypto-hash CPU tax on unique corpora; opt-in `PUT_REF` in P1 avoids taxing non-repetitive workloads. |
| **`mmap`-based storage engine** | Rejected for P0 | Cross-platform `SIGBUS` / error-handling hazards and tension with zero-`unsafe` guarantees. |
| **JIT query compiler / SQL engine** | Rejected | Out of product scope ("Do not replace SQLite/DuckDB/PostgreSQL"). |
| **Hidden SQLite/DuckDB/Rust backend** | Permanently Forbidden | Violates core mission: BloodDB's storage engine must be genuine Blood code. |

---

## 3. Findings and remaining questions

1. **Sync.** Stable attempts `F_FULLFSYNC` with a possible fallback to `fsync`. Actual physical power loss and device-specific fallback remain untested.
2. **Enforcement.** Compile-fail probes demonstrate service checks and specific ownership and guarded refinement cases. Production code keeps runtime length, CRC, chain and arithmetic checks. The cost of the effect boundary has not been isolated.
3. **Memory.** The 100k short-key map probe estimated approximately 122 bytes per key including allocator slack. Measure larger real key distributions and a million keys separately before promising a RAM budget.
4. **JSON.** The default cursor accepted inputs outside our contract. Strict Pull parsing with surrogate rejection, keyed duplicate detection, depth limits and numerical checks is used on ingest and replay.
5. **Performance.** G3 covers the current 100k profiles and one-shot reads and writes up to 1,000 MiB. The [1,000 MiB run](../benchmarks/results/native_summary.md) measured a median 317.09 ms standalone get and 312.75 ms open with full replay. The next comparison needs the same fixtures, a persisted index and an explicit full verification path.
6. **Checkpoint consistency.** A future checkpoint must bind to the exact database state. Recovery preserves UUID and offsets, so two copies can diverge at the same revision and size. Test stale, mismatched and torn checkpoints, divergent copies and unverified historical bytes.
7. **Migration.** Keep unsupported feature bits gated. Define lossless dump and load before changing the format. Exported envelopes cannot be fed directly to import to recreate history.
8. **Versioned AI memory.** Keep this gated on measured SIMD and vector throughput, stable branching, practical RAM use and representative workloads. The scalar C14 probe alone does not establish feasibility.
