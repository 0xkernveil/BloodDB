# Baseline Benchmark Summary (`standard`)

- **Timestamp (UTC):** 2026-12-13T09:10:05.204465+00:00
- **Hardware / OS:** Apple M4, 16.0 GiB RAM, Darwin 26.6.2 (arm64)
- **Toolchain:** Python 3.14.5, SQLite 3.53.1 (WAL + native JSONB)
- **Iterations:** 5 timed runs after warmup (`warm_repeated_after_warmup`)
- **Documents dataset:** `standard_100k` (100,000 docs, 38.84 MiB, SHA-256 `da6188c2a292...`)
- **History dataset:** `history_10k_x10` (100,000 ops = 10,000 IDs × 10 versions, 4,441 tombstones)
- **Output Hash Parity:** VERIFIED across all engines (`B2=4ac47e72c76a`, `B3=82ed4efa628c`)

## B1 / B2 / B3 / B6 — Documents Workload

| Engine | Schema | Sync | B1 Import (s) | B1 docs/s | B1 MB/s | B2 Scan (s) | B3 p50 (µs) | B3 p95 (µs) | B6 Reopen (ms) | Disk (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `jsonl_python_unindexed` | unindexed | OS_BUFFERED | 0.1806 | 553,747.2 | 215.1 | 0.2152 | 27,036.0 | 27,914.0 | — | 38.84 |
| `sqlite_text` | current_only | NORMAL | 0.3464 | 288,663.9 | 112.13 | 0.1366 | 3.88 | 4.92 | 5.728 | 44.79 |
| `sqlite_jsonb` | current_only | NORMAL | 0.3848 | 259,880.8 | 100.95 | 0.0999 | 4.25 | 5.37 | 5.34 | 41.12 |
| `sqlite_text` | versioned | OFF | 0.4611 | 216,887.1 | 84.25 | 0.1377 | 4.08 | 5.13 | 7.153 | 92.51 |
| `sqlite_jsonb` | versioned | OFF | 0.539 | 185,530.6 | 72.07 | 0.1006 | 4.25 | 5.37 | 6.552 | 84.58 |
| `sqlite_text` | versioned | NORMAL | 0.5471 | 182,795.5 | 71.01 | 0.1384 | 4.0 | 5.12 | 7.325 | 92.51 |
| `sqlite_jsonb` | versioned | NORMAL | 0.6126 | 163,244.8 | 63.41 | 0.1008 | 4.29 | 5.42 | 6.702 | 84.58 |
| `sqlite_text` | versioned | FULL | 0.5422 | 184,440.7 | 71.65 | 0.1376 | 4.04 | 5.0 | 7.423 | 92.51 |
| `sqlite_jsonb` | versioned | FULL | 0.6163 | 162,246.6 | 63.02 | 0.1002 | 4.33 | 5.42 | 6.894 | 84.58 |

## B4 — Versioned History & Time-Travel Workload

| Engine | Sync | Write (s) | Mutations/s | `history(id)` p50 / p95 (µs) | `get(id, rev)` p50 / p95 (µs) | Disk (MiB) |
|---|---|---:|---:|---:|---:|---:|
| `sqlite_text` | OFF | 2.3982 | 41,697.4 | 15.29 / 16.33 | 3.75 / 4.08 | 123.05 |
| `sqlite_text` | NORMAL | 4.4837 | 22,302.8 | 15.17 / 16.33 | 3.71 / 4.04 | 123.05 |
| `sqlite_text` | FULL | 7.0136 | 14,257.9 | 15.08 / 16.25 | 3.67 / 4.08 | 123.05 |
| `sqlite_jsonb` | OFF | 2.4918 | 40,131.3 | 19.67 / 20.96 | 4.17 / 4.54 | 115.72 |
| `sqlite_jsonb` | NORMAL | 5.542 | 18,044.0 | 19.46 / 20.88 | 4.13 / 4.54 | 115.72 |
| `sqlite_jsonb` | FULL | 7.0416 | 14,201.3 | 19.71 / 21.12 | 4.25 / 4.62 | 115.72 |

## B5 — Batch Commit Scaling (`sqlite_jsonb`, versioned schema)

| Sync | Batch Size | Docs | Throughput (docs/s) | ms / commit |
|---|---:|---:|---:|---:|
| OFF | 1 | 2000 | 70,755.2 | 0.014 |
| OFF | 100 | 10000 | 263,448.5 | 0.38 |
| OFF | 1000 | 10000 | 275,503.6 | 3.63 |
| OFF | 10000 | 10000 | 236,504.9 | 42.282 |
| NORMAL | 1 | 2000 | 46,166.9 | 0.022 |
| NORMAL | 100 | 10000 | 196,107.8 | 0.51 |
| NORMAL | 1000 | 10000 | 221,387.1 | 4.517 |
| NORMAL | 10000 | 10000 | 176,927.2 | 56.52 |
| FULL | 1 | 200 | 9,940.0 | 0.101 |
| FULL | 100 | 10000 | 126,206.7 | 0.792 |
| FULL | 1000 | 10000 | 169,201.5 | 5.91 |
| FULL | 10000 | 10000 | 151,887.9 | 65.838 |

### Methodological Caveats
- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).
- SQLite `FULL` invokes `F_FULLFSYNC` on macOS APFS; `batch_size=1` under `FULL` reflects genuine per-commit physical barrier latency.
- JSONL unindexed B3 latency reflects O(N) linear scan and demonstrates index architecture value, not language runtime speed.
