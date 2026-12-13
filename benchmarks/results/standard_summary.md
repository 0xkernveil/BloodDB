# Baseline Benchmark Summary (`standard` — Hardened Post-Audit)

- **Timestamp (UTC):** 2026-12-13T11:23:40.290530+00:00
- **Hardware / OS:** Apple M4, 16.0 GiB RAM, Darwin 26.6.2 (arm64)
- **Toolchain:** Python 3.14.5, SQLite 3.53.1 (WAL + native JSONB)
- **Execution:** 5 timed runs after warmup; **isolated child process per configuration** for accurate peak RSS
- **Documents dataset:** `standard_100k` (100,000 docs, 38.84 MiB, SHA-256 `da6188c2a292...`)
- **History dataset:** `history_10k_x10` (100,000 ops = 10,000 IDs × 10 versions, 4,441 tombstones)
- **Full-Content SHA-256 Parity:** VERIFIED (`B2=4ac47e72c76a`, `B3=82ed4efa628c`, `B4_hist=76d3d8e38649`, `B4_rev=89b425c27cfc`)

## B1 / B2 / B3 / B6 — Documents Workload

| Engine | Schema | Sync (`fullfsync`) | B1 Import (s) | B1 docs/s | B2 Scan (s) | B3 p50/p95 (µs) | B6 Open (ms) | Disk Closed (MiB) | Isolated RSS (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `jsonl_python_unindexed` | unindexed | OS_BUF | 0.1791 | 558,438.4 | 0.2165 | 26,271 / 27,251 *(n=10)* | — | 38.84 | — |
| `sqlite_text` | `current_only` | NORMAL (`0`) | 0.3455 | 289,394.0 | 0.136 | 3.88 / 4.92 | 0.272 | 44.79 | 30.22 |
| `sqlite_jsonb` | `current_only` | NORMAL (`0`) | 0.3784 | 264,291.8 | 0.0995 | 4.17 / 5.25 | 0.267 | 41.12 | 30.45 |
| `sqlite_text` | `history_only` | OFF (`0`) | 0.3155 | 316,953.9 | 0.1605 | 3.88 / 4.54 | 0.279 | 47.48 | 32.33 |
| `sqlite_jsonb` | `history_only` | OFF (`0`) | 0.361 | 276,996.7 | 0.1264 | 4.21 / 5.04 | 0.28 | 43.37 | 32.28 |
| `sqlite_text` | `history_only` | NORMAL (`0`) | 0.3459 | 289,084.9 | 0.1622 | 3.92 / 4.58 | 0.253 | 47.48 | 32.36 |
| `sqlite_jsonb` | `history_only` | NORMAL (`0`) | 0.4061 | 246,254.0 | 0.1278 | 4.21 / 5.0 | 0.251 | 43.37 | 32.44 |
| `sqlite_text` | `history_only` | FULL (`0`) | 0.3498 | 285,865.8 | 0.1655 | 3.96 / 4.58 | 0.26 | 47.48 | 32.3 |
| `sqlite_jsonb` | `history_only` | FULL (`0`) | 0.3882 | 257,609.5 | 0.1257 | 4.25 / 5.13 | 0.263 | 43.37 | 32.39 |
| `sqlite_jsonb` | `history_only` | FULL_FULLFSYNC (`1`) | 0.868 | 115,208.7 | 0.1282 | 4.12 / 4.96 | 0.307 | 43.37 | 32.52 |
| `sqlite_jsonb` | `dual_table` | NORMAL (`0`) | 0.6199 | 161,324.1 | 0.1006 | 4.21 / 5.33 | 0.259 | 84.58 | 30.33 |
| `sqlite_jsonb` | `dual_table` | FULL (`0`) | 0.6298 | 158,774.5 | 0.1003 | 4.25 / 5.38 | 0.283 | 84.58 | 30.5 |

## B4 — Versioned History & Time-Travel Workload

| Engine | Schema | Sync (`fullfsync`) | Write (s) | Mutations/s | `history(id)` p50/p95 (µs) | `get(id, rev)` p50/p95 (µs) | Disk Closed (MiB) | Isolated RSS (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `sqlite_text` | `history_only` | OFF (`0`) | 1.0149 | 98,533.6 | 16.29 / 17.63 | 3.92 / 4.37 | 95.63 | 30.7 |
| `sqlite_text` | `history_only` | NORMAL (`0`) | 1.3363 | 74,834.6 | 16.17 / 17.29 | 3.96 / 4.38 | 95.63 | 30.62 |
| `sqlite_text` | `history_only` | FULL (`0`) | 1.3289 | 75,250.0 | 16.04 / 17.21 | 3.92 / 4.33 | 95.63 | 30.69 |
| `sqlite_jsonb` | `history_only` | OFF (`0`) | 1.0728 | 93,209.8 | 21.5 / 22.96 | 4.54 / 5.0 | 89.25 | 30.69 |
| `sqlite_jsonb` | `history_only` | NORMAL (`0`) | 1.3668 | 73,162.1 | 21.04 / 22.62 | 4.46 / 4.92 | 89.25 | 30.69 |
| `sqlite_jsonb` | `history_only` | FULL (`0`) | 1.3885 | 72,020.6 | 21.25 / 23.08 | 4.46 / 4.92 | 89.25 | 30.81 |
| `sqlite_jsonb` | `history_only` | FULL_FULLFSYNC (`1`) | 2.0461 | 48,873.6 | 21.58 / 23.04 | 4.58 / 5.04 | 89.25 | 30.78 |
| `sqlite_jsonb` | `dual_table` | NORMAL (`0`) | 4.4799 | 22,322.1 | 21.38 / 22.58 | 4.54 / 5.0 | 106.48 | 30.62 |
| `sqlite_jsonb` | `dual_table` | FULL (`0`) | 4.458 | 22,431.4 | 20.87 / 22.79 | 4.42 / 4.83 | 106.48 | 30.88 |

## B5 — Batch Commit Scaling (`sqlite_jsonb`, `history_only` schema, with warmup)

| Sync (`fullfsync`) | Batch Size | Docs | Throughput (docs/s) | ms / commit |
|---|---:|---:|---:|---:|
| OFF (`0`) | 1 | 2000 | 110,486.8 | 0.009 |
| OFF (`0`) | 100 | 10000 | 512,359.6 | 0.195 |
| OFF (`0`) | 1000 | 10000 | 517,463.3 | 1.933 |
| OFF (`0`) | 10000 | 10000 | 515,713.1 | 19.391 |
| NORMAL (`0`) | 1 | 2000 | 79,045.1 | 0.013 |
| NORMAL (`0`) | 100 | 10000 | 464,927.1 | 0.215 |
| NORMAL (`0`) | 1000 | 10000 | 478,026.7 | 2.092 |
| NORMAL (`0`) | 10000 | 10000 | 139,616.6 | 71.625 |
| FULL (`0`) | 1 | 200 | 6,507.3 | 0.154 |
| FULL (`0`) | 100 | 10000 | 369,407.0 | 0.271 |
| FULL (`0`) | 1000 | 10000 | 425,666.3 | 2.349 |
| FULL (`0`) | 10000 | 10000 | 298,603.3 | 33.489 |
| FULL_FULLFSYNC (`1`) | 1 | 50 | 248.8 | 4.019 |
| FULL_FULLFSYNC (`1`) | 100 | 10000 | 23,589.1 | 4.239 |
| FULL_FULLFSYNC (`1`) | 1000 | 10000 | 124,969.7 | 8.002 |
| FULL_FULLFSYNC (`1`) | 10000 | 10000 | 207,928.3 | 48.094 |

### Methodological Disclosures
- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).
- `FULL` (`fullfsync=0`) syncs the WAL via POSIX `fsync()`; `FULL_FULLFSYNC` (`fullfsync=1`) invokes macOS `fcntl(F_FULLFSYNC)` physical write-cache flush.
- Python `json.loads` + loop overhead is part of the SQLite timings above; Gate G3 requires native SQLite C/CLI comparison as well as BloodDB CLI end-to-end open-time benchmarks.
