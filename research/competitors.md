# Competitive Landscape & Name Availability Audit

**Verified date:** 2026-12-13  
**Scope:** Primary-source verification of direct and adjacent local JSON/versioned/embedded storage engines, plus availability check for the working name `blooddb`.  
**Rule:** Never claim wins against tools running different durability, history, or query semantics.

---

## 1. Upstream Status Check: Blood Language (`anomalyco/blood`)

Verified on **2026-12-13** via `https://blood-lang.org/`, `https://blood-lang.org/bjq`, and GitHub API (`anomalyco/blood`):

| Field | Verified Value (2026-12-13) |
|---|---|
| Official website | `https://blood-lang.org/` |
| Official repository | `https://github.com/anomalyco/blood` (1,257 stars, default branch `main`) |
| Repository license | `MIT` (`LICENSE` file present) |
| Repository contents | `.github`, `LICENSE`, `README.md`, `SECURITY.md` only (commit `16bcbee`, `2026-12-12T01:27:03Z`: *"Initial public placeholder for Blood"*) |
| Published releases | None (`[]`) |
| Compiler & stdlib status | **Not yet published.** Official site & README state *"compiler and docs next week"* (target orientation ~2026-12-14, not contractually guaranteed). |
| Live binary tools | 5 CLI binaries (`bgrep`, `bfd`, `bdu`, `bjq` v0.1.1, `bawk`) distributed via Homebrew tap `anomalyco/tap/blood-tools` and install scripts. |
| Author claims (unverified until Stage B) | Native & WASM compilation, zero `unsafe`, no GC, refinement types eliminating proven redundant bounds/overflow checks, typed effects (`needs { Fs, Clock, ... }` / `fails`) with static-dispatch in-memory test handlers (`MemFs`, `FixedClock`), value semantics, incremental per-function caching. |

> **Important methodological note:** `bjq` v0.1.1 benchmarks (13–30× faster than `jq 1.8.2` on 22.7 MB warm NDJSON on M5 Max) measure pure streaming JSON query/reformat with a zero-DOM byte-scanner fast path (`std.json` + raw key scan). They are **not** database storage benchmarks and cannot be extrapolated to durable storage or random point lookups.

---

## 2. Verified Competitor Matrix (6 Systems)

All GitHub metadata and versions below were queried live on **2026-12-13**.

| System | Category / Language | Latest Release & Activity (as of 2026-12-13) | License | Storage Model | Built-in Document History & Restore | Durability & Concurrency | Runtime / Binary Footprint | Primary Strength & Where BloodDB Differs |
|---|---|---|---|---|---|---|---|---|
| **Plain JSONL + `jq` / `bjq`** | Flat file + CLI filter (C / Blood) | `jq 1.7.1` (local macOS), `bjq 0.1.1` (2026-12) | MIT | Append-only newline-delimited text file | None built-in (manual conventions) | OS buffered writes; no torn-tail framing or checksums | Single small CLI (`~1–2 MB`) | Zero setup and universal interoperability, but O(N) scan for every point lookup and no revision/restore semantics. Comparison shows **architecture value**, not language speed. |
| **SQLite (TEXT & JSONB)** | Embedded relational DB (C) | `3.53.1` (Python 3.14.5 local), CLI `3.51.0` | Public Domain | B-tree pages + WAL journal; binary `JSONB` format avoids reparsing | Not built-in: requires user-managed schema (`docs` + `doc_history(id, rev, payload)` + triggers/indexes) | Battle-tested ACID; WAL + `NORMAL` or `FULL` (`F_FULLFSYNC` on macOS); multi-reader | Tiny C library embedded everywhere | Gold standard for reliability, SQL, and ecosystem. BloodDB must **not** pretend to replace SQLite; its niche is out-of-the-box revisioned JSON UX, single-command history/restore, and testing whether an append-only Blood engine beats dual-table SQLite on write/history/open workloads at matched durability. |
| **SirixDB** (`sirixdb/sirix`) | Embedded bitemporal JSON/XML DB (Java) | `sirix-1.0.0-beta7` (2026-07-15), 1,223 stars, active (`pushed_at: 2026-12-13`) | BSD-3-Clause | Log-structured, copy-on-write page-level structural sharing (never overwrites) | **Direct functional benchmark:** full immutable revision snapshots, bitemporal queries, structural diffs, time-travel | Transactional commits, checksums, crash-safe log-structured pages | Heavyweight JVM runtime + Gradle/Java ecosystem | Closest functional match on immutable JSON versioning. BloodDB differentiates via **tiny standalone native CLI binary (no JVM)**, millisecond CLI startup, simple single-file `.bdb` workflow, and transparent format/effect-tested codec. |
| **opslog** (`backloghq/opslog`) | Embedded event-sourced document store (TypeScript / Node.js) | `v0.8.1` (2026-04-11), 0 stars, early indie project | MIT | Directory of JSONL op logs + periodic full-state JSONL snapshots (`manifest.json`, `ops/`, `snapshots/`) | Append-only op log, `undo()`, audit trail, snapshot replay (no native `get --rev` / single-binary CLI focus) | Single-writer + per-agent multi-writer op logs; Node.js FS semantics | Requires Node.js runtime; zero native deps | Good architectural reference for simple append-only local document logs, but bound to Node.js/TS runtime and multi-file directory layout. BloodDB targets native compiled speed, single-file binary framing with checksums, and first-class CLI workflows. |
| **redb** (`cberner/redb`) | Embedded KV store (Rust) | `v5.0.1` (2026-12-02), 5,135 stars, active (`pushed_at: 2026-12-11`) | Apache-2.0 OR MIT | Copy-on-write B+trees in a single file | None built-in (application must layer revision keys, JSON parsing, tombstones, CLI) | Full ACID, MVCC concurrent readers + writer, crash-safe by default, savepoints | Rust library crate (compiled into host app) | Strong pure-Rust baseline for safe embedded storage engineering. Not a JSON document store or CLI out of the box; useful as an architectural/performance reference for durable single-file KV operations. |
| **DuckDB** (`duckdb/duckdb`) | Embedded analytical OLAP DB (C++) | `v2.0.1` (2026-11-20), 43,958 stars, active (`pushed_at: 2026-12-11`) | MIT | Columnar vector storage + direct JSON/Parquet readers | None built-in for document-level OLTP revision chains | ACID for analytical tables; optimized for bulk scans/aggregations | Medium native binary / library (~30–60 MB) | Unbeatable for analytical SQL over huge JSON/Parquet files. **Not** an OLTP point-lookup or versioned document store; compare only on B2 analytical scan/projection if installed. |

---

## 3. Recommended Positioning Niche for BloodDB

Versioning JSON documents is **not** a novel idea — SirixDB already solves full bitemporal structural-sharing versioning on the JVM, and SQLite JSONB can emulate history with two tables.

BloodDB's defensible niche — one that stays useful **even if you remove the words "written in Blood"** — is the intersection of four traits none of the above combines in one package:

1. **Single tiny native CLI binary (~2–5 MB target, zero JVM/Node/Python runtime)** with fast cold CLI startup.
2. **One local `.bdb` file with native, zero-schema document versioning** (`put`, `get`, `get --rev`, `history`, `delete`, `restore`, JSONL `import`/`export`).
3. **Strict, inspectable append-only binary format with per-record checksums and honest torn-tail recovery**, designed for local developer tools, workflow state, and small-to-medium structured corpora.
4. **Verifiable engineering story in Blood (contingent on Stage B):** zero `unsafe` in core codec/storage, compile-time bounds/refinement checks where supported, and deterministic typed-effect fault-injection testing (`MemFs` / `EIO` / short writes) without slow disk flakiness.

### Honest Go/Kill Criterion for Positioning
- If BloodDB is merely slower than dual-table SQLite JSONB on every workload *and* cannot demonstrate stronger compile-time or fault-injection guarantees, it should be published honestly as an **experimental Blood systems study**, not hyped as a SQLite replacement.
- The strongest realistic differentiation targets for G3 are:
  1. **Zero-schema versioned ergonomics** (1 command vs managing dual SQLite tables/triggers),
  2. **Bulk versioned ingestion & history-chain retrieval** on append-only workloads (matched durability),
  3. **Tiny native binary + deterministic effect-injected crash/corruption test suite** (zero `unsafe`).

---

## 4. Working Name & Registry Availability Check (`blooddb`)

Checked read-only on **2026-12-13** (no names reserved or registered):

| Registry / Platform | Query | Status (2026-12-13) | Notes |
|---|---|---|---|
| GitHub (`0xkernveil/blooddb`) | `repos/0xkernveil/blooddb` | **AVAILABLE (404)** | Owner's namespace is free. |
| GitHub Global (`blooddb in:name`) | `search/repositories?q=blooddb+in:name` | **17 low-activity repos** | Mostly 0-star student blood-bank/donor SQL homework (`Blood Donor Database`, `BloodDB`) and 1-star empty TS repo `blood-tools/blooddb`. No active competing database engine. |
| npm | `registry.npmjs.org/blooddb` | **AVAILABLE (404)** | Free. |
| PyPI | `pypi.org/pypi/blooddb/json` | **AVAILABLE (404)** | Free. |
| crates.io | `crates.io/api/v1/crates/blooddb` | **AVAILABLE (404)** | Free. |
| Homebrew Core | `formulae.brew.sh/api/formula/blooddb.json` | **AVAILABLE (404)** | Free. |

### Open Brand / Trademark Questions (Owner Decision Required Before G4)
1. **Affiliation disclaimer:** Using `BloodDB` clearly signals the Blood ecosystem, so README/docs must prominently state *"Not officially affiliated with Anomaly or the Blood language team."*
2. **Trademark check:** No formal USPTO/EUIPO trademark search has been performed; before commercializing or registering packages, consider whether to keep `BloodDB` (strong immediate discoverability in the Blood launch wave) or pick a neutral product brand if Anomaly publishes trademark guidelines alongside the compiler.
3. **License choice:** `anomalyco/blood` is **MIT**. Recommended options for BloodDB: **MIT** (simplest ecosystem match) or **dual MIT / Apache-2.0** (like `redb`). Needs owner sign-off prior to G4.

---

## 5. Sources Verified (2026-12-13)

1. Blood official site — `https://blood-lang.org/` (fetched 2026-12-13)
2. Blood GitHub repository — `https://github.com/anomalyco/blood` (queried via GitHub API 2026-12-13, commit `16bcbee`)
3. bjq official page & benchmarks — `https://blood-lang.org/bjq` (fetched 2026-12-13)
4. SQLite JSONB, WAL & PRAGMA docs — `https://www.sqlite.org/jsonb.html`, `https://www.sqlite.org/wal.html`, `https://www.sqlite.org/pragma.html` (verified locally with SQLite 3.53.1)
5. SirixDB — `https://github.com/sirixdb/sirix` (queried 2026-12-13, `sirix-1.0.0-beta7`, BSD-3-Clause)
6. opslog — `https://github.com/backloghq/opslog` (queried 2026-12-13, `v0.8.1`, MIT)
7. redb — `https://github.com/cberner/redb` (queried 2026-12-13, `v5.0.1`, Apache-2.0/MIT)
8. DuckDB — `https://github.com/duckdb/duckdb` (queried 2026-12-13, `v2.0.1`, MIT)
