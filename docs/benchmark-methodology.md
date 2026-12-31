# BloodDB Benchmark Methodology

## Branch history space

Run `make benchmark-branch-space` with Python assertions enabled. The [driver](../benchmarks/run_branch_space.py) measures logical file length for the [roadmap's space question](roadmap-and-open-questions.md#3-findings-and-remaining-questions), not allocated blocks, latency or a disk budget.

Each fresh format 2 file starts with 1,024 JSON keys in one atomic batch, an optional scalar index on `state`, and snapshot `base`. One writer sends the same 16,384 updates in 256 buffered atomic batches of 64, either all to `main` or round-robin across `main` and 15 forks. Seed 42 samples distinct keys within each batch. Documents hold the revision number and its remainder modulo seven. Total writes match, but each branch in the second schedule gets less history.

`build/branch-space.json` records bytes after setup and every 4,096 updates. Growth per edit excludes setup. `pages` gives the counts from `verify` before and after [full-retention compaction](branches.md#compaction-and-retention). On both files the driver checks branch and snapshot revisions, then compares normalized SHA-256 hashes of scans and full first-parent exports against the generated edits.

| Branches | Scalar index | Growth (bytes/edit) | Final bytes | Compacted bytes |
| ---: | :--- | ---: | ---: | ---: |
| 1 | off | 122.45 | 2,121,762 | 1,343,970 |
| 1 | on | 1,750.70 | 28,844,519 | 1,459,111 |
| 16 | off | 164.29 | 2,875,454 | 2,875,454 |
| 16 | on | 1,643.29 | 27,152,899 | 27,152,899 |

Indexing added 1,628.25 bytes per update on one branch and 1,479 on 16. Compaction can combine adjacent groups on the same branch. The indexed single-branch file went from 6,699 pages to 41. With branches alternating every batch, neither file shrank. These observations apply to this schedule and payload, not to all branched histories.

Five consecutive runs gave [identical reports](../benchmarks/results/branch-space-linux.json) on BloodDB v0.7.0 (`809feab`), Blood 0.0.23 (`304e45c1`), Clang 23.1.7 and Python 3.14.10. Host: Arch Linux x86-64 7.3.10-arch1-1, Ryzen AI 9 HX 370, Btrfs. No cache eviction or timing measurements.

## Peak memory for branch reads on Linux

After `make bootstrap`, run these commands from the repository root with Python assertions enabled:

```sh
make build
cc -std=c11 -O2 -Wall -Wextra -Werror benchmarks/peak.c -o build/peak
python3 benchmarks/history.py
```

The [driver](../benchmarks/history.py) seeds 2,048 keys, takes a snapshot and distributes 128 atomic batches of 128 edits across four sibling branches (seed 42, buffered writes). Each indexed and unindexed pair uses the same edits. The update pool covers either the first 128 keys or all 2,048. The driver checks the snapshot and each branch, then reads `w0` with a full history export, a `k00` prefix export and a scan. It checks every read against the generated revisions or latest documents.

Each JSON line includes the logical file length, normalized output hash and ten peak RSS samples after one warmup. The [helper](../benchmarks/peak.c) uses Linux `wait4` to measure one fresh CLI child in KiB. This includes startup, opening the file and producing output, but not the Python reader. The OS cache is not flushed. These small fixtures do not establish a RAM budget.

## Multi-branch CLI reads

On macOS arm64, run `make benchmark-get-many` with Python assertions enabled. The [driver](../benchmarks/run_get_many.py) builds fresh format 2 fixtures with 1, 10 and 100 sibling branches. Seed 42 shuffles creation order. Each branch has a distinct JSON value for `meta`. Setup uses default durable writes and verification outside the timer.

Compare a sequential loop of `get --branch` processes, one `get-many --branches` process and one `get-many --branches-prefix` process on each unchanged file. Timings cover process launch through exit and output capture. Run each mode once to warm up, then rotate the order over 33 measured rounds without evicting caches. No writers run during measurement. With concurrent writers, separate calls could observe different sets of heads.

After each timing, check every row and a normalized SHA-256 against the generated answers. For single reads, supply the branch and its independently checked head from the fixture. The driver writes `build/get-many-measurements.json` with the commit, toolchain, host, file sizes, all samples, median, nearest-rank p95 and p99, and a separate peak RSS sample (largest child for the loop). The comparison includes CLI startup overhead.

## v0.4.1 on Apple Silicon

Use the [current measurement report](../benchmarks/results/v041.md) for v0.4.1. The original Stage A and v0.1 reports below are historical. Run these commands on a quiet Mac, with several GiB free and the pinned tools. Each command builds the CLI first and writes new results under `build/`.

```sh
make benchmark          # build/v4-measurements.json
make benchmark-memory   # build/memory-measurements.json
make benchmark-history  # build/history-measurements.json
```

- [Storage](../benchmarks/run_v4.py) checks the source of the vector kernel by hash and looks for four-lane f32 multiply/add instructions in the compiled probe. It times a synthetic matrix and checks the result against f64. The file test imports a seed-42 profile and a generated corpus with exactly 4 KiB per format 1 frame, compares all original payloads and revision envelopes, reads one key, verifies, snapshots, forks, diffs, merges and verifies again. The `1000MiB` label counts legacy frames. It excludes the 64-byte header.
- [Agent memory](../benchmarks/run_memory.py) uses seed 3917, 20 atomic groups of 500 shuffled embeddings and three independent f64 rankings. The timed search uses one stored query on a branch. Version checks also cover deletion, snapshot stability, an edge, compaction and dump/load.
- [History](../benchmarks/run_history.py) compares independent commits and atomic groups with identical seed-42 input. It checks every reply, every historical row and the complete live state. One additional test opens an overlay of 512 commits. Two separate compacted outputs check full and pruned history.
- Use Python with assertions enabled. Launches are sequential. Warm CLI timing measures process startup through exit after an untimed check, with no cache eviction. p95 uses nearest rank. Import, verify, history writes and RSS samples include BSD `/usr/bin/time -l`. RSS is the child peak in bytes. In-process SIMD timing excludes file open. The budget values in [the admission note](../research/vector-readiness.md) are local engineering checks.
- To include v0.1.0, pass `--legacy PATH` to the storage and history scripts after building the CLI. This option is absent from the default targets because an old executable is not part of a fresh checkout. The report stores both executable hashes. `--quick` on the storage or memory script is for a smoke run only. The history runner always uses the full stream.
- Timings are end-to-end costs on synthetic data. Report file size, history and sync policy together. The original v0.1 path replays every row on open. Format 2 has a fast read path plus full verification. The tests do not compare a cold disk, multiple writers or a remote filesystem.

---

## Historical v0.1 native G3 and Stage A baselines
**Primary Test Host:** MacBook Air M4, 16 GB RAM, macOS 26.6.2 (arm64, APFS)  
**Tested platform** · macOS only. Linux results would need a separate run.

---

### Reproduce the native v0.1 G3 run

From the historical checkout at `2c1ce2c` with the pinned Blood toolchain, Apple command line tools, Homebrew SQLite with JSONB and a Python build with SQLite JSONB support, run `make benchmark`. This [builds the database with a fresh compiler store](../scripts/build-native.sh) and compiles two standalone SQLite C comparators. See [build identity](validation.md) for the local comparison with the incremental store. It creates temporary data under `build/`, verifies seed-42 manifests and records [raw results](../benchmarks/results/native_summary.md). Allow several GiB free. The per-commit sync test takes many minutes and can affect disk latency for other programs. Run it on a quiet machine.

The [driver](../benchmarks/run_native.py) accepts `--phase standard`, `--phase open` and `--phase scale` for independent reruns. `--smoke` uses reduced iterations and scale sizes and writes only under `build/`. The original `benchmarks/run_baselines.py` measures earlier baseline-only configurations separately.

- **B1 and B4.** Five measured 100k streams after warmup. BloodDB runs as a buffered CLI against an empty initialized file. B1 uses import. B4 sends the generated mutation stream through batch, captures every acknowledgement to a file, and checks all IDs, operations and revisions outside the timer. The [C writer](../benchmarks/baselines/sqlite_native.c) creates an empty WAL database, prepares one insert, binds the generated valid JSON, extracts fields using SQL and stores JSONB in groups of 1,000. It emits one summary. Native wall times include process launch, I/O, close and the same `/usr/bin/time -l` wrapper. SQLite includes schema setup. BloodDB init runs separately. The C worker also reports just its insert-loop time. Validation policies and atomicity differ. Compare workload costs without inferring an engine speedup.
- **B2.** A complete BloodDB CLI export is projected and hashed by Python. The SQLite script projects fields in SQL and hashes in Python. JSONL uses Python scan, sort, projection and hashing. The BloodDB measurement includes reopening, full replay, output formatting and pipe transport.
- **B3 and B4 reads.** Each 100k run includes 1,000 seeded lookups, 1,000 histories and 1,000 as-of lookups. The [Blood meter](../benchmarks/measure.blood) compiles the production modules with a clock-enabled entry point. It times lookup through a verified frame, excluding JSON output. [Native SQLite reads](../benchmarks/baselines/sqlite_read.c) time binding and stepping a prepared statement in a read transaction through obtaining JSON text. Neither timer includes client-side verification. Batch timing spans send, flush and receipt of a full response line after a discarded lookup. It excludes Python response decoding. SQLite Python timing covers execute and fetch. These are different boundaries.
- **B5.** The same first 10,000 documents run in 14 configurations, in rotating order, with one warmup and ten measured rounds. BloodDB always commits each record. SQLite changes transaction size. The WAL mode and sync pragmas are checked at runtime. `FULL_FULLFSYNC` requests FULL and fullfsync. Neither the PRAGMA nor Blood's Stable request proves a physical power-loss guarantee.
- **B6.** A synthetic file uses 256 fixed 4 KiB frames per MiB plus a 64-byte header. SQLite ingests the same objects. Ten rounds after warmup each append one small probe. BloodDB open includes lock, key generation, full validation and index rebuild. SQLite open includes read-only open, BEGIN and the first schema read, without a data scan. Each end-to-end CLI get and buffered put uses a fresh process, with parsed output verified. The caches are unflushed. Input generation is excluded.
- **Integrity.** The driver compares canonical SHA-256 digests of complete logs in B1, B4 and B5, plus projected documents in B2, and queries in B3 and B4. A mismatch fails the run. The meter also checks every resolved revision against input order. The unindexed JSONL sample scans 25 IDs, with a prefilter specialized to the generated layout.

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
| `standard_100k` | 100,000 docs (mix of 128 B flat & ~1 KiB nested JSON, repeated + random fields) | 40.7 MB | Primary repeatable M4 baseline |
| `history_10k_x10` | 10,000 unique IDs × 10 versions each (100k total mutations, incl. size changes & 5% tombstones) | 87.3 MB | Primary versioning/history/restore benchmark |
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
- `FULL_FULLFSYNC`: `PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA fullfsync = ON;` (requests the stronger macOS sync path)

### Post-Release G3 Native Comparison Requirement
Gate G3 separates three comparison layers.
1. Native SQLite C API (prepared statements) vs BloodDB internal/batch API.
2. End-to-end SQLite CLI process vs BloodDB CLI process (including open time on 1/10/100/1000 MiB DBs).
3. Real-world Python/shell automation workloads.
