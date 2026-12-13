# Baseline Benchmark Summary (`smoke`)

- **Timestamp (UTC):** 2026-12-13T09:09:42.885293+00:00
- **Hardware / OS:** Apple M4, 16.0 GiB RAM, Darwin 26.6.2 (arm64)
- **Toolchain:** Python 3.14.5, SQLite 3.53.1 (WAL + native JSONB)
- **Iterations:** 10 timed runs after warmup (`warm_repeated_after_warmup`)
- **Documents dataset:** `smoke_docs` (1,000 docs, 0.40 MiB, SHA-256 `7be7fb596d79...`)
- **History dataset:** `smoke_history` (1,000 ops = 200 IDs × 5 versions, 36 tombstones)
- **Output Hash Parity:** VERIFIED across all engines (`B2=ce2dc0728163`, `B3=9359817fe530`)

## B1 / B2 / B3 / B6 — Documents Workload

| Engine | Schema | Sync | B1 Import (s) | B1 docs/s | B1 MB/s | B2 Scan (s) | B3 p50 (µs) | B3 p95 (µs) | B6 Reopen (ms) | Disk (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `jsonl_python_unindexed` | unindexed | OS_BUFFERED | 0.0018 | 561,202.3 | 224.86 | 0.0021 | 253.0 | 274.0 | — | 0.40 |
| `sqlite_text` | current_only | NORMAL | 0.0028 | 352,123.0 | 141.08 | 0.0012 | 2.0 | 2.25 | 0.265 | 0.47 |
| `sqlite_jsonb` | current_only | NORMAL | 0.0033 | 306,996.5 | 123.0 | 0.0009 | 2.27 | 2.79 | 0.255 | 0.43 |
| `sqlite_text` | versioned | OFF | 0.0041 | 243,272.1 | 97.47 | 0.0012 | 2.06 | 2.35 | 0.373 | 0.96 |
| `sqlite_jsonb` | versioned | OFF | 0.0049 | 206,607.4 | 82.78 | 0.0009 | 2.29 | 2.83 | 0.354 | 0.88 |
| `sqlite_text` | versioned | NORMAL | 0.0041 | 244,345.4 | 97.91 | 0.0012 | 2.04 | 2.35 | 0.262 | 0.96 |
| `sqlite_jsonb` | versioned | NORMAL | 0.0049 | 205,649.0 | 82.4 | 0.0009 | 2.31 | 2.87 | 0.26 | 0.88 |
| `sqlite_text` | versioned | FULL | 0.0044 | 224,691.5 | 90.03 | 0.0012 | 2.06 | 2.29 | 0.272 | 0.96 |
| `sqlite_jsonb` | versioned | FULL | 0.0052 | 193,430.6 | 77.5 | 0.0009 | 2.38 | 2.92 | 0.26 | 0.88 |

## B4 — Versioned History & Time-Travel Workload

| Engine | Sync | Write (s) | Mutations/s | `history(id)` p50 / p95 (µs) | `get(id, rev)` p50 / p95 (µs) | Disk (MiB) |
|---|---|---:|---:|---:|---:|---:|
| `sqlite_text` | OFF | 0.01 | 99,982.2 | 3.83 / 4.25 | 2.19 / 2.5 | 1.43 |
| `sqlite_text` | NORMAL | 0.01 | 100,218.2 | 3.79 / 4.21 | 2.19 / 2.46 | 1.43 |
| `sqlite_text` | FULL | 0.0105 | 95,409.1 | 3.62 / 4.02 | 2.21 / 2.46 | 1.43 |
| `sqlite_jsonb` | OFF | 0.0112 | 89,690.1 | 5.94 / 6.58 | 2.67 / 2.94 | 1.37 |
| `sqlite_jsonb` | NORMAL | 0.0112 | 89,424.5 | 5.98 / 6.56 | 2.67 / 2.96 | 1.37 |
| `sqlite_jsonb` | FULL | 0.0121 | 82,745.5 | 5.81 / 6.54 | 2.71 / 2.96 | 1.37 |

## B5 — Batch Commit Scaling (`sqlite_jsonb`, versioned schema)

| Sync | Batch Size | Docs | Throughput (docs/s) | ms / commit |
|---|---:|---:|---:|---:|
| OFF | 1 | 500 | 59,959.8 | 0.017 |
| OFF | 100 | 500 | 295,137.6 | 0.339 |
| OFF | 1000 | 500 | 332,575.7 | 1.503 |
| OFF | 10000 | 500 | 343,033.6 | 1.458 |
| NORMAL | 1 | 500 | 39,861.4 | 0.025 |
| NORMAL | 100 | 500 | 273,491.8 | 0.366 |
| NORMAL | 1000 | 500 | 317,099.7 | 1.577 |
| NORMAL | 10000 | 500 | 324,710.5 | 1.54 |
| FULL | 1 | 200 | 13,437.7 | 0.074 |
| FULL | 100 | 500 | 250,229.4 | 0.4 |
| FULL | 1000 | 500 | 313,234.1 | 1.596 |
| FULL | 10000 | 500 | 317,872.4 | 1.573 |

### Methodological Caveats
- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).
- SQLite `FULL` invokes `F_FULLFSYNC` on macOS APFS; `batch_size=1` under `FULL` reflects genuine per-commit physical barrier latency.
- JSONL unindexed B3 latency reflects O(N) linear scan and demonstrates index architecture value, not language runtime speed.
