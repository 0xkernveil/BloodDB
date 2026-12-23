# Competitive Landscape & Name Availability Audit (13 Systems)

**Verified date:** 2026-12-13  
**Scope:** Primary-source verification of 13 direct and adjacent embedded, JSON, KV, and versioned database systems, plus locked name (`BloodDB`) and license (`MIT`) status.  
**Rule:** Never claim wins against tools running different durability, history, or query semantics. Document where competitors already excel rather than hand-waving them away.

---

## 1. Upstream Status Check: Blood Language (`anomalyco/blood`)

Verified on **2026-12-13** via `https://blood-lang.org/`, `https://blood-lang.org/bjq`, and GitHub API (`anomalyco/blood`):

| Field | Verified Value (2026-12-13) |
|---|---|
| Official website | `https://blood-lang.org/` |
| Official repository | `https://github.com/anomalyco/blood` (1,257 stars, default branch `main`) |
| Repository license | `MIT` |
| Repository contents | `.github`, `LICENSE`, `README.md`, `SECURITY.md` only (commit `16bcbee`, `2026-12-12T01:27:03Z`: *"Initial public placeholder for Blood"*) |
| Published releases | None (`[]`) |
| Compiler & stdlib status | **Not yet published.** Official site states *"compiler and docs next week"* (target orientation ~2026-12-14, unguaranteed). |
| Live binary tools | 5 CLI binaries (`bgrep`, `bfd`, `bdu`, `bjq` v0.1.1, `bawk`) via Homebrew tap `anomalyco/tap/blood-tools`. |
| Unverified author claims (to test in Stage B) | Native & WASM compilation, zero `unsafe`, no GC, refinement types, typed effects (`needs` / `fails` with in-memory static-dispatch test handlers), metaprogramming, zero-cost worktrees, semantic merging, SQLite-stored content-addressable compiler IR. |

---

## 2. Verified Competitor Matrix (13 Systems)

All GitHub metadata and versions below were queried live via GitHub API on **2026-12-13**.

### A. Versioned & Branching Databases (Direct Functional Orientation)

| System | Language & License | Latest Release & Activity (2026-12-13) | Storage & Versioning Architecture | Branching & Deduplication | Query / Model | Trade-offs vs. BloodDB |
|---|---|---|---|---|---|---|
| **SirixDB** (`sirixdb/sirix`) | Java · BSD-3-Clause | `sirix-1.0.0-beta7` (2026-07), 1,223 ★, active (`2026-12-13`) | Log-structured CoW page-level structural sharing; immutable revision snapshots; never overwrites | Full bitemporal history, structural diffs, page-level sharing | JSON & XML + XQuery/JSONiq | Closest functional rival for immutable JSON history. Heavy **JVM runtime** & Gradle footprint; BloodDB targets a tiny standalone native CLI with millisecond startup and minimal operational complexity. |
| **Dolt** (`dolthub/dolt`) | Go · Apache-2.0 | `v2.8.3` (2026-12-11), 25,118 ★, very active | Content-addressed **Prolly trees** (chunked Merkle B-trees) | Full Git-for-SQL: branches, commits, 3-way row/cell merges, remotes, chunk dedup | Relational SQL (MySQL-compatible) | Proven production answer to *"Git for relational tables"*. Heavy Go binary + SQL server/table schema overhead. BloodDB does **not** compete on SQL; it targets schema-free local JSON documents with minimal footprint. |
| **TerminusDB** (`terminusdb/terminusdb`) | Prolog + Rust · Apache-2.0 | `v12.0.9` (2026-10-28), 3,503 ★, active (`2026-12-11`) | Immutable succinct layers (Rust `terminus-store`), delta-encoded graph/JSON layers | Full Git-like branches, diffs, structural merges, time-travel | JSON documents + Knowledge Graph + Datalog/WOQL | **Strongest existing rival to JSON branching + semantic merge.** Server/Prolog runtime complexity is high; BloodDB differentiates via zero-server single-file CLI simplicity and fast append-only ingest rather than trying to out-graph TerminusDB in MVP. |
| **opslog** (`backloghq/opslog`) | TypeScript · MIT | `v0.8.1` (2026-04-11), 0 ★, early indie | Multi-file directory of JSONL op logs + periodic full-state snapshots | Undo/audit trail; no branching or dedup | JS/TS object store | Good reference for minimal event-sourced local docs, but bound to Node.js runtime and multi-file directory layout. |

### B. General-Purpose Embedded SQL & Document Databases

| System | Language & License | Latest Release & Activity (2026-12-13) | Storage & Durability | Versioning / Branching / Dedup | Query / Indexing | Trade-offs vs. BloodDB |
|---|---|---|---|---|---|---|
| **SQLite (TEXT & JSONB)** | C · Public Domain | `3.53.1` local (CLI `3.51.0`) | Single-file B-tree + WAL; battle-tested ACID (`NORMAL`, `FULL`, and macOS `PRAGMA fullfsync=ON` for true `F_FULLFSYNC`) | **None built-in** (user designs either single-table `doc_history` or dual-table `docs_current` + `doc_history`) | Full SQL, JSONB, expression indexes | Gold standard for reliability and SQL. Note critical audit finding: a compact **single-table SQLite JSONB `history_only`** schema uses comparable disk space to BloodDB (`~43.4 MiB` vs `~43.7 MiB` on `standard_100k`, `~89.3 MiB` vs `~84.4 MiB` on `history_10k_x10`)! BloodDB must compete on **zero-schema versioned CLI ergonomics, sequential B4 mutation speed (benchmarked against native SQLite C/CLI as well as Python), and verifiable Blood safety/DST** — NOT a strawman 2× disk claim. |
| **DuckDB** (`duckdb/duckdb`) | C++ · MIT | `v2.0.1` (2026-11-20), 43,958 ★, very active | Columnar vector storage + direct JSON/Parquet readers; OLAP ACID | None for document-level OLTP revision chains | Analytical SQL, vectorized scans | Unbeatable for OLAP scans/aggregations over huge JSON/Parquet; poor fit for OLTP single-doc updates and per-ID revision history. |
| **LiteDB** (`mbdavid/LiteDB`) | C# / .NET · MIT | `v5.0.21` (2024-07, active push `2026-12-13`), 9,498 ★ | Single-file BSON document store (page-based B-tree) | None built-in | BSON queries, indexes, LINQ | Direct single-file local JSON/BSON UX cousin, but locked to `.NET` runtime and lacks native document versioning. |

### C. Embedded Key-Value Storage Engines & Flat Files (Architectural Benchmarks)

| System | Language & License | Latest Release & Activity (2026-12-13) | Storage Engine | Durability & Concurrency | Trade-offs & Lessons for BloodDB |
|---|---|---|---|---|---|
| **LMDB** (`LMDB/lmdb`) | C · OpenLDAP | Active mirror (`2026-10-20`), 3,069 ★ | Memory-mapped CoW B+tree (zero-copy reads) | ACID, single-writer, multi-reader | Extreme warm read speed, but requires upfront max map size, has cross-platform `mmap` I/O-error/SIGBUS hazards, and offers raw KV bytes only (no JSON/versioning). |
| **RocksDB** (`facebook/rocksdb`) | C++ · Apache-2.0 / GPL-2.0 | `v11.14.0` (2026-12-02), 32,468 ★ | LSM-tree (memtables + WAL + SSTable compaction) | Tunable WAL sync; high write throughput | Heavyweight C++ library with multi-file directory, compaction tuning, and write amplification complexity. Raw KV only. |
| **redb** (`cberner/redb`) | Rust · Apache-2.0 OR MIT | `v5.0.1` (2026-12-02), 5,135 ★ | Single-file CoW B+tree in pure Rust | Full ACID, MVCC, crash-safe, savepoints | Best-in-class pure-Rust safe KV baseline. Library-only (no CLI, no JSON validation, no native revision chains). |
| **Fjall** (`fjall-rs/fjall`) | Rust · Apache-2.0 | `3.1.13` (2026-10-25), 2,479 ★ | Pure-Rust LSM-tree (multi-file partition storage) | ACID keyspaces, WAL, snapshots | Modern Rust LSM-tree alternative to RocksDB; multi-file directory, KV-only (no JSON/document history). |
| **sled** (`spacejam/sled`) | Rust · Apache-2.0 | `v0.34.7` (2021-09-12; slow rewrite), 9,282 ★ | Lock-free pagecache + log-structured B-tree | Beta / long-stalled pre-1.0 | **Critical cautionary tale:** Over-ambitious lock-free storage abstractions delayed stability for years. Directly motivates BloodDB's simple, verifiable append-only v0 architecture! |
| **Plain JSONL + `jq` / `bjq`** | C / Blood · MIT | `jq 1.7.1`, `bjq 0.1.1` | Flat append-only text file | OS buffered; no framing/checksums | Universal simplicity, zero indexing (`27 ms` p50 linear scan on 100k docs vs `4 µs` indexed SQLite). |

---

## 3. Critical Architectural Takeaways from the 13-System Audit

1. **Versioning & branching are NOT novel on their own:** Dolt (SQL), SirixDB (JSON/XML on JVM), and TerminusDB (JSON/Graph on Prolog+Rust) already implement full versioning, structural sharing, and branching.
2. **Where a real, unserved gap exists:** A developer who wants local versioned JSON documents via CLI without designing SQL tables, indexes, and revision triggers — backed by:
   - **One standalone native CLI binary** (zero JVM/Node/.NET/Prolog runtime),
   - **One local `.bdb` file** with out-of-the-box JSON validation, `put/get/history/get --rev/delete/restore`, `batch` mode, and safe `recover --output`,
   - **Zero-`unsafe` core + deterministic `FaultFs` crash testing at every persistence boundary** (if Stage B verifies Blood's `Fs` effect handlers),
   - **Honest competitive guardrails:** Do NOT claim 2× disk savings or speed wins before measuring against single-table SQLite JSONB (both Python and native C/CLI) AND measuring real single-invocation CLI open-time latency (`O(S)`).
   - **Strongest real rival:** Even more than raw SQLite, a thin CLI wrapper over single-table SQLite JSONB offers similar UX with instant B-tree open times — making BloodDB's P0 `batch` mode and P1 persisted checkpoint essential for real-world utility.
3. **What we explicitly reject for MVP based on competitor lessons:**
   - Do **not** build a Prolly-tree/Merkle-DAG branching engine (Dolt/TerminusDB territory) in P0 — see `sled` cautionary tale on premature complexity.
   - Do **not** depend on `mmap` in P0 — see LMDB's SIGBUS/safety trade-offs and Blood's zero-`unsafe` goal.

---

## 4. Locked Project Identity & Name Availability (Checked 2026-12-13)

- **Locked Name:** `BloodDB` (with explicit non-affiliation disclaimer: *"Not officially affiliated with Anomaly or the Blood language team"*).
- **Locked License:** `MIT` ([`LICENSE`](../LICENSE)).
- **Publication Status:** Published as public experimental release (`v0.4.1`, MIT) at `https://github.com/0xkernveil/BloodDB` (Gate G4 complete).
- **Availability Check (read-only 2026-12-13, nothing reserved):** `0xkernveil/blooddb` (404), npm (404), PyPI (404), crates.io (404), Homebrew Core (404). Global GitHub search returned 17 low-activity 0–1 ★ repos (mostly student blood-bank homework); no competing database engine.
