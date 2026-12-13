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
| **B6** | Open, Index Rebuild & Footprint | Reopening existing DB, rebuilding derived index, measuring memory and total disk footprint (`.bdb` vs `.sqlite` + `-wal` + `-shm`) | Open time (ms), peak RSS (MiB), total disk bytes |
| **B7** | Crash / Torn-Tail Recovery (Stage C) | Truncating final record mid-write & process kill in temp dir; verifying valid prefix count and error reporting | Recovered rev count, zero silent corruption |
| **B8** | Secondary Index Exact Lookup (P1 Optional) | Exact-match `find --field status --eq completed` vs indexed SQLite `json_extract` | Build time, p50/p95/p99 latency |

---

## 4. SQLite Baseline Schema & Pragmas (Verified Apples-to-Apples)

Our SQLite baseline (`benchmarks/baselines/sqlite_baseline.py`, running on SQLite **3.53.1** with native `JSONB`) implements two explicit variants, each tested under `TEXT` and `JSONB` payload storage:

1. **Current-state table (`docs_current`)** — for comparing non-versioned import/lookup:
   ```sql
   CREATE TABLE docs_current (
     id TEXT PRIMARY KEY,
     rev INTEGER NOT NULL,
     doc TEXT NOT NULL -- or BLOB storing jsonb(?)
   ) WITHOUT ROWID;
   ```
2. **Versioned history schema (`docs_current` + `doc_history`)** — exact semantic match for BloodDB (`put`, `get`, `get --rev`, `history`, `delete`, `restore`):
   ```sql
   CREATE TABLE docs_current (
     id TEXT PRIMARY KEY,
     latest_rev INTEGER NOT NULL,
     deleted INTEGER NOT NULL,
     doc TEXT -- or BLOB (jsonb), NULL when tombstoned
   ) WITHOUT ROWID;

   CREATE TABLE doc_history (
     rev INTEGER PRIMARY KEY,
     id TEXT NOT NULL,
     deleted INTEGER NOT NULL,
     doc TEXT -- or BLOB (jsonb), NULL when tombstoned
   );
   CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);
   ```

All SQLite runs use `PRAGMA journal_mode = WAL;` and prepared parameterized statements, with `PRAGMA synchronous` explicitly recorded as `OFF` (buffered ceiling), `NORMAL`, or `FULL` (`F_FULLFSYNC` on macOS).
