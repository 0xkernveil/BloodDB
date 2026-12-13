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

### Stage B — Blood Compiler Capability Audit (`Gate G1`: Release Day)
- Safely inspect and install official `anomalyco/blood` compiler release.
- Execute P0 probes (`C01–C12`) + targeted P1 probes (`C18–C19` locks/checksums, quick check of `C13–C17`).
- Record `GO` / `GO WITH LIMITATIONS` / `NO-GO` verdict and promote `docs/file-format.md` from `DRAFT` to `LOCKED v0`.

### Stage C — P0 Vertical Slice (`Gate G2` → `Gate G3` → `Gate G4`)
1. Pure `codec` + CRC32C checksum + compile-fail purity/refinement probes.
2. Append-only `storage` + `Fs` effect boundary + systematic `FaultFs` boundary sweep (F1–F6).
3. Derived primary `index` + `put`/`get`/`history`/`get --rev`/`delete`/`restore`.
4. Full CLI + streaming JSONL `import`/`export` passing `reference/conformance.py --target cli --diff`.
5. Honest Apple M4 benchmarks vs SQLite TEXT, SQLite JSONB, and JSONL (matched durability & semantics).
6. Owner review & Gate G4 public alpha decision (`0xkernveil/blooddb`, MIT license).

### P1 — Practical Differentiation Extensions (Post-Alpha)
- **Persisted Index Checkpoint** (bound to `database_uuid` + `valid_end_offset` + checksum) with explicit **fast-open** vs full **`verify`** modes — top P1 priority to solve single-invocation CLI `O(S)` open scaling.
- **O(1) Named Read-Only Snapshots** (`snapshot create/list`, `get --snapshot <name>`) — O(1) append on open handle once snapshot semantics are locked (`ADR-005`).
- **Lossless History Transfer (`dump` / `load`)** — dedicated history-preserving backup/migration format, strictly separated from `export` / `import` (which cannot preserve tombstones or revisions).
- **Direct `PUT_REF` Optimization for `restore` (Optional)** — single-hop direct reference to an earlier full `PUT` frame (no chained refs), evaluated only after P0 profiling.
- **Basic Secondary Scalar Index** (`index create --field X`, `find --field X --eq Y`) + differential-tested zero-DOM byte-scanner projection fast path + streaming bounded `history --limit`.
- **In-Place `repair` (with automatic backup)** + P1 atomic multi-record batch commit protocol.

### P2 — Research Horizon (Strictly Post-MVP, Evidence-Gated)
- Universal content-addressable deduplication (only if real representative corpora prove net savings after CPU/RAM overhead; naive `id`-bearing whole-doc dedup yielded `0.44%` on `repetitive_100k`).
- Compile-time query & codec specialization via Blood metaprogramming (embedded Blood library API).
- Lightweight writable branches (`branch`, `use`, `diff`) using immutable revision DAG + overlay index.
- Deterministic three-way semantic JSON merging with explicit conflict reporting.
- C-ABI / FFI bindings (Python/Node/Rust) and WASM in-memory `MemFs` playground.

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
5. **Q5 (Stage C G3):** On Apple M4, what exact speedup does append-only BloodDB achieve over dual-table versioned SQLite (`14.2k–41.7k mutations/s`, `84.6–123.1 MiB` disk) on `standard_100k` and `history_10k_x10` at matched durability?
6. **Q6 (P1 Checkpoint vs Verify):** On 1, 10, 100, and 1,000 MiB `.bdb` files, what is the exact single-invocation CLI `get` / `put` latency with full open scan vs persisted checkpoint?
7. **Q7 (Post-Release Migration):** When format evolves from `v0` (`format_version = 1`) to `v1`, enforce strict `ERR_UNSUPPORTED_VERSION` gating and provide lossless history migration via dedicated P1 **`blooddb dump` / `blooddb load`** (NOT `export --all-revisions | import`, which treats metadata envelopes as user documents and converts tombstones into live records!).
