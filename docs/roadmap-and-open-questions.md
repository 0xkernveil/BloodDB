# BloodDB Roadmap, Rejected Alternatives & Open Questions

**Version:** 0.1 (Stage A — Pre-Release)  
**Date:** 2026-12-13  

---

## 1. Phased Roadmap

### Stage A — Pre-Release Preparation (`Gate G0`: COMPLETE 2026-12-13)
- Product spec, layered architecture, normative semantics, DRAFT v0 wire format, durability/DST matrix, security model, ADRs `001–005`.
- 13-system verified competitor audit (`research/competitors.md`) + 20-capability Stage B audit runbook (`research/blood-capabilities.md`).
- Zero-dependency Python behavioral oracle (`reference/model.py`), language-agnostic conformance + differential fuzzer (`reference/conformance.py`), golden/edge/corrupt fixtures, 250-step property tests.
- Deterministic dataset generator (`benchmarks/generate.py`, including unique, history, and repetitive profiles) + verified Apple M4 baselines (SQLite 3.53.1 TEXT & JSONB + JSONL, SHA-256 parity proven).

### Stage B — Blood Compiler Capability Audit (`Gate G1`: Post-Release)
- Safely inspect and install official `anomalyco/blood` compiler release.
- Execute all P0 probes (`C01–C12`, `C18` locking, `C19` CRC32C + open-throughput) plus `C21–C27` (ownership, linear `WriteTxn`, page-slice lifetimes & refinements) per [ADR-006](decisions/ADR-006-embedded-versioned-evolution-path-c.md).
- Record two independent G1 verdicts (`Append-Only Core` vs `Page/CoW Index`) and promote `docs/file-format.md` from `DRAFT` to `LOCKED v0`.

### Stage C — `v0.1` Vertical Slice (`Gate G2` → `Gate G3` → `Gate G4`)
1. Pure `codec` + CRC32C checksum + compile-fail purity/refinement probes.
2. Append-only value log `storage` + `Fs` boundary + systematic `FaultFs` boundary sweep (F1–F14).
3. Clean internal boundary (`JSON layer -> Versioned KV -> Value Log + Derived Index`) + `put --stdin`/`get`/`history`/`get --rev`/`delete`/`restore`/`batch`/`recover --output`.
4. Full CLI + streaming JSONL `import`/`export` passing `reference/conformance.py --target cli --diff`.
5. Honest Apple M4 benchmarks vs single-table `history_only` SQLite (Python + native C/CLI) and end-to-end CLI latency.
6. Quality-first owner review before public release (no rushing an unconvincing Day-1 prototype).

### `v0.2` — Immutable Paged Index, Snapshots & Multi-Payload KV (Bridge to CoW)
- **Immutable 4 KiB Sorted On-Disk Paged Index** (binary search, prefix scans, lazy page reads, bounded log tail) — solves single-invocation CLI `O(S)` open latency AND proves Blood fixed-page refinement types without CoW split/freelist complexity.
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

## 3. Open Questions Requiring Empirical Answers

1. **Q1 (Stage B `C05`):** Does Blood's macOS sync primitive call `fcntl(F_FULLFSYNC)` or only POSIX `fsync()`? *(Determines exact durability claims & SQLite `NORMAL` vs `FULL` pairing.)*
2. **Q2 (Stage B `C06–C08`):** Which exact storage invariants can Blood's refinement types prove statically, and can a user-defined `FaultFs` effect handler intercept every `Fs` call with zero runtime overhead?
3. **Q3 (Stage B `C10`):** What is the actual per-entry memory footprint of Blood's stdlib `HashMap<String, IndexEntry>` at 100k and 1M keys?
4. **Q4 (Stage B `C12`):** Does Blood's `std.json` reject duplicate JSON keys and bound nesting depth natively, or must BloodDB wrap it with a custom byte-level validator?
5. **Q5 (Stage C G3):** On Apple M4, how does BloodDB compare against compact single-table **`history_only` SQLite JSONB** (`257.6k docs/s` B1 / `43.37 MiB` disk; `72.0k mut/s` B4 `FULL` / `48.9k mut/s` `FULL_FULLFSYNC` / `89.25 MiB` disk; `30.7–32.5 MiB` isolated RSS) — both in Python and native SQLite C/CLI — at matched durability?
6. **Q6 (P1 Checkpoint vs Verify):** On 1, 10, 100, and 1,000 MiB `.bdb` files, what is the exact single-invocation CLI `get` / `put` latency with full open scan vs persisted checkpoint?
7. **Q7 (Post-Release Migration):** When format evolves from `v0` (`format_version = 1`) to `v1` (or activates multi-payload `required_features` bits), enforce strict `ERR_UNSUPPORTED_VERSION` gating and provide lossless history migration via dedicated P1 **`blooddb dump` / `blooddb load`** (NOT `export --all-revisions | import`, which treats metadata envelopes as user documents and converts tombstones into live records!).
8. **Q8 (Blocker Gate for Conditional `v0.4+` Versioned AI Memory — Vectors & Graph):** Does Blood deliver fast, zero-`unsafe` `f32` SIMD/auto-vectorized cosine similarity (`C14`: e.g., 10k × 768-dim exact scan latency and RSS), and does exact scan suffice for local agent workspaces (`< 100k` vectors) without introducing complex mutable HNSW graphs that fight CoW branching? If blocked on compiler/perf or complexity, keep BloodDB strictly focused on Versioned KV + Multi-Payload (`json`/`text`/`bytes`).
