# BloodDB Benchmark Methodology

**Version:** 0.1 (Stage A)  
**Primary Test Host:** MacBook Air M4, 16 GB RAM, macOS 26.6.2 (arm64, APFS)  
**Secondary Host (post-toolchain confirmation):** Linux x86_64/arm64 (reported separately — never blend cross-OS numbers)

---

## 1. Core Fairness Principles

1. **Match Semantics Strictly:**
   - Never compare BloodDB `buffered` against SQLite `PRAGMA synchronous=FULL` as equivalent durability.
   - Separate **current-state-only** benchmarks from **full-versioned-history** benchmarks.
   - Separate **per-record commit** (P0 BloodDB) from **multi-record atomic transactions** (SQLite batch `BEGIN/COMMIT`) unless explicitly labeled as non-equivalent atomicity.
   - JSONL baseline has no primary index — it measures the **architectural advantage** of indexed storage, not Blood vs C/Python speed.
2. **Verify Output Equivalence:**
   - Every benchmark that produces query/projection output (especially B2, B3, B4) MUST verify a deterministic **normalized SHA-256 hash** (canonical JSON key ordering + UTF-8 LF lines) against the reference oracle / sibling baselines. Never hash raw unnormalized JSON text across engines with different whitespace or key order.
3. **Full Transparency:**
   - Publish exact hardware, OS, filesystem, engine versions, pragmas/flags, batch size, durability mode, thread count, cache state (`first-run` vs `warm`), dataset manifest SHA-256, raw CSV/JSON results, and a single reproduction command.
   - **Never hide workloads where BloodDB loses.**
4. **Statistical Rigor:**
   - Short workloads (tiny / query suites): **≥ 10 timed iterations** after warmup.
   - Large workloads (100k / 1M / 1 GB+): **≥ 5 timed iterations** after warmup (or explicitly labeled cold/first-run).
   - Report **median**, **IQR / min–max spread**, **p95 & p99 latency** for individual lookup/history operations, **peak RSS (MiB)**, and **total bytes on disk** (including SQLite `-wal` and `-shm` files!).
   - Separate CLI startup overhead from steady-state throughput. Never include dataset generation time in one engine's timing.
   - Note thermal throttling risk on fanless MacBook Air M4 during sustained multi-minute runs.

---

## 2. Dataset Profiles (`benchmarks/generate.py`)

All datasets are synthetic, deterministic (`--seed 42`), and accompanied by a `manifest.json` (doc count, byte size, SHA-256, payload byte-size quantiles). Large files (`benchmarks/data/`) are gitignored and generated on demand.

| Profile | Description | Approximate Size | Purpose |
|---|---|---:|---|
| `smoke` (`tiny`) | 1,000 docs (~300 B avg) + 200 updates | ~0.4 MB | Fast CI/smoke validation |
| `standard_100k` | 100,000 docs (mix of 128 B flat & ~1 KiB nested JSON, repeated + random fields) | ~65 MB | Primary repeatable M4 baseline |
| `history_10k_x10` | 10,000 unique IDs × 10 versions each (100k total mutations, incl. size changes & 5% tombstones) | ~65 MB | Primary versioning/history/restore benchmark |
| `history_10k_x100` | 10,000 unique IDs × 100 versions each (1M total mutations) | ~650 MB | Deep history chain & write-amplification test |
| `standard_1m` | 1,000,000 docs (~1 KiB avg) | ~1.0 GB | On-demand large-scale test (P1/G3) |
| `large_10g` | ~10,000,000 docs (~1 KiB avg) | ~10 GB | Stretch target validation on demand |

---

## 3. Workload Matrix (B1 – B8)

| ID | Workload | What It Measures | Key Metrics |
|---|---|---|---|
| **B1** | Bulk JSONL Import (with JSON validation) | Ingesting fresh JSONL into a new DB (separately: current-state vs full-history schema, `buffered` vs `durable`) | Elapsed s, MB/s, docs/s, peak RSS, total disk bytes |
| **B2** | Sequential Scan & Field Projection | Reading all live documents and projecting `(id, status, score)` in deterministic order + normalized SHA-256 verification | Elapsed s, MB/s, hash parity |
| **B3** | Random Point Lookups (1,000 queries, seeded) | 80% existing IDs + 20% missing IDs; steady-state in-process & CLI invocation reported separately | p50, p95, p99 latency (µs/ms), queries/s |
| **B4** | Versioned Updates, History & Time-Travel | Applying update stream with full history, then 1,000 `history(id)` and 1,000 `get(id, rev)` queries | Update docs/s, history p50/p95/p99, historical `get --rev` p50/p95/p99, disk overhead ratio |
| **B5** | Batch Write Scaling (`1 / 100 / 1000 / 10000`) | Throughput vs commit granularity under `buffered` (`synchronous=OFF`), `NORMAL`, and `FULL` (`F_FULLFSYNC`) | docs/s, ms/batch, explicit atomicity label |
| **B6** | Open, Index Rebuild & Footprint | Pure DB open latency (separated from `COUNT(*)`), end-to-end CLI invocation latency (`start -> open -> get/put -> exit` on 1, 10, 100, 1000 MiB DBs), isolated per-process peak RSS (MiB), and both active & post-close total disk bytes (`.bdb` vs `.sqlite` + `-wal` + `-shm`) | Pure open ms, CLI e2e ms, isolated peak RSS (MiB), active & closed disk bytes |
| **B7** | Crash / Torn-Tail Recovery (Stage C) | Truncating final record mid-write, `FaultFs` boundary sweep (F1–F12), & `SIGKILL` in temp dir; verifying `recover --output` preserves exact durable prefix | Recovered rev count, zero silent corruption |
| **B8** | Secondary Index Exact Lookup (P1 Optional) | Exact-match `find --field status --eq completed` vs indexed SQLite `json_extract` | Build time, p50/p95/p99 latency |

---

## 4. SQLite Baseline Schemas & Pragmas (Hardened Apples-to-Apples)

Our SQLite baseline (`benchmarks/baselines/sqlite_baseline.py`, running on SQLite **3.53.1** with native `JSONB`) executes **each configuration in an isolated child process** (ensuring genuine per-engine peak RSS) and implements **three explicit schemas**, each tested under `TEXT` and `JSONB`:

1. **Current-state only (`current_only`)** — non-versioned baseline:
   ```sql
   CREATE TABLE docs_current (
     id TEXT PRIMARY KEY,
     rev INTEGER NOT NULL,
     doc TEXT NOT NULL -- or BLOB storing jsonb(?)
   ) WITHOUT ROWID;
   ```
2. **Single-table compact versioned (`history_only`)** — compact competitive schema without duplicating payloads:
   ```sql
   CREATE TABLE doc_history (
     rev INTEGER PRIMARY KEY,
     id TEXT NOT NULL,
     deleted INTEGER NOT NULL,
     doc TEXT -- or BLOB (jsonb), NULL when tombstoned
   );
   CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);
   ```
3. **Dual-table materialized versioned (`dual_table`)** — fast current-state lookup + full history table (`docs_current` + `doc_history`).

### Explicit SQLite Durability Modes (Reading Back Actual PRAGMAs)
Every run records actual read-back values of `journal_mode`, `synchronous`, `fullfsync`, and `checkpoint_fullfsync`:
- `OFF`: `PRAGMA synchronous = OFF;` (buffered OS-cache ceiling)
- `NORMAL`: `PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;`
- `FULL`: `PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA fullfsync = OFF;` (WAL sync per commit via POSIX `fsync`)
- `FULL_FULLFSYNC`: `PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA fullfsync = ON;` (true macOS `F_FULLFSYNC` physical write-cache barrier!)

### Post-Release G3 Native Comparison Requirement
Because Python loop + `json.loads` overhead accounts for ~25–36% of SQLite `OFF` runtime, Gate G3 requires **three** comparison layers before claiming any storage-engine speedup:
1. Native SQLite C API (prepared statements) vs BloodDB internal/batch API.
2. End-to-end SQLite CLI process vs BloodDB CLI process (including open time on 1/10/100/1000 MiB DBs).
3. Real-world Python/shell automation workloads.
