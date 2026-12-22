# BloodDB v0.1 · native measurements on Apple Silicon

2026-12-22 UTC · Apple M4 · 16 GiB · macOS 26.6.2 arm64 · APFS · blood 0.0.19 (#54f5e63e, store vintage #c0ae8ad1) · SQLite CLI 3.53.1 · Python 3.14.5 with SQLite 3.53.1.

Reproduce with `make benchmark`. See the [method](../../docs/benchmark-methodology.md) and raw [100k profiles](native_standard.json), [sync matrix](native_scale.json), [open and CLI](native_open.json) and [summary CSV](native_summary.csv). All profiles use one worker with unflushed caches. Each configuration discards one warmup. Ranges give minimum and maximum around the median. Timings are local observations on a fanless machine and may vary with system load and temperature.

## B1 and B4 · 100,000 documents or mutations

Five timed runs. BloodDB opens an empty initialized log. SQLite C creates a WAL database with one indexed history table. Both include process overhead and close. Only the BloodDB mutation run writes a response for every operation. SQLite groups 1,000 writes per transaction. BloodDB commits independently. These counters describe the full workflows with different validation and transaction costs.

| Input and writer | Seconds | Rows/s | Input MiB/s | Peak MiB | Active / closed MiB |
|---|---:|---:|---:|---:|---:|
| Docs · BloodDB import, buffered | 0.232 [0.228–0.257] | 430,407 | 167.19 | 15.14 | 44.09 / 44.09 |
| Docs · SQLite C JSONB, OFF | 0.178 [0.175–0.179] | 562,807 | 218.62 | 4.98 | 47.30 / 43.37 |
| History · BloodDB batch, buffered | 0.402 [0.400–0.419] | 248,528 | 206.93 | 3.23 | 84.80 / 84.80 |
| History · SQLite C JSONB, OFF | 0.427 [0.425–0.435] | 234,086 | 194.90 | 5.06 | 94.27 / 89.25 |

B4 contains 10,000 IDs with ten versions each, including 4,441 tombstones. Normalized full logs matched between the BloodDB CLI and native SQLite for both inputs.

## B2 · scan and project, with Python automation costs

Scan and SHA-256 over 100,000 live rows in ID order. BloodDB performs a full CLI reopen and export, then Python projects three fields. SQLite projects in SQL. JSONL scans and sorts in Python. Python write timings use the existing baseline workers and exclude database setup. Plain JSONL has no versioned history.

| Workflow | B2 projection, seconds | B1 Python import, seconds | B4 Python writes, seconds |
|---|---:|---:|---:|
| BloodDB CLI + Python | 0.421 [0.417–0.443] | — | — |
| Python JSONL | 0.220 [0.219–0.242] | 0.182 [0.181–0.187] | — |
| Python SQLite TEXT, OFF | 0.164 [0.162–0.166] | 0.315 [0.312–0.342] | 1.012 [1.009–1.026] |
| Python SQLite JSONB, OFF | 0.131 [0.130–0.132] | 0.363 [0.362–0.366] | 1.167 [1.079–1.175] |

## B3 and B4 · steady-state reads

Microseconds per query. Each cell is the median of five per-run percentiles, with 1,000 queries per workload per run. BloodDB engine timing ends at a verified frame. SQLite C obtains JSON text in a prepared read transaction. Batch includes the round trip through two pipes. Python SQLite includes execute and fetch. Each handle is already open. The C timer on this Mac returned whole microseconds for the reported percentiles. Treat sub-microsecond comparisons cautiously.

| Operation | p50 | p95 | p99 |
|---|---:|---:|---:|
| Get · BloodDB engine | 0.92 | 1.17 | 1.33 |
| Get · SQLite C JSONB | 2.00 | 4.00 | 5.00 |
| Get · BloodDB batch | 6.08 | 8.04 | 10.75 |
| History · BloodDB batch | 31.38 | 34.92 | 37.42 |
| As of revision · BloodDB batch | 12.21 | 17.00 | 19.04 |
| Get · Python SQLite TEXT | 3.92 | 4.63 | 5.63 |
| History · Python SQLite TEXT | 16.13 | 17.96 | 20.71 |
| As of revision · Python SQLite TEXT | 4.00 | 4.50 | 5.75 |
| Get · Python SQLite JSONB | 4.21 | 5.04 | 6.12 |
| History · Python SQLite JSONB | 24.04 | 27.79 | 35.50 |
| As of revision · Python SQLite JSONB | 4.92 | 5.62 | 7.54 |

The unindexed Python JSONL sample took 27.49 **ms** per full scan at p50 (25 lookups). BloodDB's 100k-file open alone took 66.28 [66.16–66.47] ms. All normalized query digests matched across the comparable profiles.

## B5 · 10,000 documents, ten rounds per setting

Wall time includes import or prepared C insert workload, process costs and close. Stable requests a full sync per record with possible fsync fallback. FULL_FULLFSYNC requests SQLite WAL FULL plus fullfsync. Neither proves physical power-loss safety. Buffered, OFF and NORMAL offer different guarantees. Larger SQLite transactions change both acknowledgement granularity and atomicity.

| Writer / mode / records per commit | Seconds | Rows/s | Amortized ms/commit |
|---|---:|---:|---:|
| blooddb/buffered/1 | 0.024 [0.023–0.037] | 425,407 | 0.0024 |
| blooddb/durable/1 | 42.734 [39.835–56.752] | 234 | 4.2734 |
| sqlite/FULL_FULLFSYNC/1 | 41.235 [38.240–73.146] | 243 | 4.1235 |
| sqlite/FULL_FULLFSYNC/100 | 0.540 [0.422–1.459] | 18,510 | 5.4044 |
| sqlite/FULL_FULLFSYNC/1000 | 0.107 [0.088–0.521] | 93,441 | 10.7021 |
| sqlite/FULL_FULLFSYNC/10000 | 0.068 [0.052–0.343] | 146,290 | 68.3575 |
| sqlite/NORMAL/1 | 0.118 [0.117–2.265] | 84,743 | 0.0118 |
| sqlite/NORMAL/100 | 0.027 [0.026–0.038] | 374,944 | 0.2667 |
| sqlite/NORMAL/1000 | 0.025 [0.024–0.086] | 407,903 | 2.4516 |
| sqlite/NORMAL/10000 | 0.025 [0.024–0.673] | 406,038 | 24.6284 |
| sqlite/OFF/1 | 0.078 [0.076–0.109] | 128,919 | 0.0078 |
| sqlite/OFF/100 | 0.025 [0.024–0.089] | 408,140 | 0.2450 |
| sqlite/OFF/1000 | 0.024 [0.023–0.093] | 423,324 | 2.3623 |
| sqlite/OFF/10000 | 0.024 [0.023–0.108] | 423,497 | 23.6129 |

## B6 · one process per command

Milliseconds, ten rounds at each initial log size. Both systems receive the same documents. Each round adds one small buffered record. BloodDB verifies all frames and JSON on open. SQLite reads the schema in a transaction. The end-to-end columns are separate fresh CLI invocations including startup and output. RSS is measured in isolated open helpers.

| Initial MiB | System | Open | CLI get | CLI put | Open peak MiB | Active / closed MiB |
|---:|---|---:|---:|---:|---:|---:|
| 1 | BloodDB | 0.38 [0.34–0.41] | 2.67 [2.38–2.94] | 2.66 [2.34–3.14] | 2.02 | 1.00 / 1.00 |
| 1 | SQLite | 0.35 [0.31–0.37] | 3.48 [3.18–3.79] | 3.56 [3.33–3.84] | 2.34 | 1.08 / 1.02 |
| 10 | BloodDB | 3.02 [3.00–3.06] | 5.12 [5.00–5.17] | 5.16 [5.04–5.23] | 2.39 | 10.00 / 10.00 |
| 10 | SQLite | 0.31 [0.30–0.33] | 3.30 [3.19–3.43] | 3.37 [3.25–3.63] | 2.34 | 11.91 / 10.09 |
| 100 | BloodDB | 30.68 [30.44–30.86] | 33.20 [33.01–33.52] | 33.18 [32.99–33.42] | 5.41 | 100.00 / 100.00 |
| 100 | SQLite | 0.32 [0.32–0.33] | 3.94 [3.71–4.14] | 3.89 [3.80–4.21] | 2.34 | 102.47 / 100.80 |
| 1000 | BloodDB | 312.75 [309.65–316.47] | 317.09 [315.70–328.40] | 316.36 [314.72–318.72] | 28.45 | 1000.00 / 1000.00 |
| 1000 | SQLite | 0.32 [0.31–0.34] | 4.03 [3.83–5.64] | 3.84 [3.60–4.00] | 2.34 | 1012.67 / 1008.62 |

The 1,000 MiB test took 317.1 ms for a standalone get and 312.7 ms for the separately measured open. The 4 KiB test uses simple padded documents. The 100k corpus has many more keys per MiB and a different JSON shape. Costs per MiB need not transfer between these workloads.

For repeated requests, keep one batch process open. The cost of revalidating the entire log on every command motivates the proposed v0.2 checkpoint. Use the full history and restore workflow to evaluate v0.1. No general speed or durability advantage follows from these results.

## B7 · recovery

Run `make test` separately. See the [fault matrix and limits](../../docs/durability.md). Process termination and simulated disk crashes do not test physical power loss. B8 requires a secondary index and is outside v0.1.
