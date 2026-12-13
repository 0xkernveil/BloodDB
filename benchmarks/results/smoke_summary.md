# Baseline Benchmark Summary (`smoke` — Hardened Post-Audit)

- **Timestamp (UTC):** 2026-12-13T11:23:24.655205+00:00
- **Hardware / OS:** Apple M4, 16.0 GiB RAM, Darwin 26.6.2 (arm64)
- **Toolchain:** Python 3.14.5, SQLite 3.53.1 (WAL + native JSONB)
- **Execution:** 10 timed runs after warmup; **isolated child process per configuration** for accurate peak RSS
- **Documents dataset:** `smoke_docs` (1,000 docs, 0.40 MiB, SHA-256 `7be7fb596d79...`)
- **History dataset:** `smoke_history` (1,000 ops = 200 IDs × 5 versions, 36 tombstones)
- **Full-Content SHA-256 Parity:** VERIFIED (`B2=ce2dc0728163`, `B3=9359817fe530`, `B4_hist=9def4e0d7df8`, `B4_rev=7a5513e30938`)

## B1 / B2 / B3 / B6 — Documents Workload

| Engine | Schema | Sync (`fullfsync`) | B1 Import (s) | B1 docs/s | B2 Scan (s) | B3 p50/p95 (µs) | B6 Open (ms) | Disk Closed (MiB) | Isolated RSS (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `jsonl_python_unindexed` | unindexed | OS_BUF | 0.0019 | 542,369.2 | 0.0022 | 264 / 284 *(n=25)* | — | 0.40 | — |
| `sqlite_text` | `current_only` | NORMAL (`0`) | 0.0029 | 347,224.3 | 0.0013 | 2.0 / 2.31 | 0.209 | 0.47 | 28.28 |
| `sqlite_jsonb` | `current_only` | NORMAL (`0`) | 0.0034 | 298,033.1 | 0.001 | 2.38 / 2.96 | 0.209 | 0.43 | 28.39 |
| `sqlite_text` | `history_only` | OFF (`0`) | 0.0029 | 339,142.9 | 0.0016 | 2.38 / 2.71 | 0.21 | 0.49 | 28.55 |
| `sqlite_jsonb` | `history_only` | OFF (`0`) | 0.0033 | 299,483.5 | 0.0012 | 2.71 / 3.25 | 0.2 | 0.45 | 28.53 |
| `sqlite_text` | `history_only` | NORMAL (`0`) | 0.0029 | 346,599.8 | 0.0015 | 2.33 / 2.67 | 0.2 | 0.49 | 28.52 |
| `sqlite_jsonb` | `history_only` | NORMAL (`0`) | 0.0034 | 294,693.8 | 0.0012 | 2.67 / 3.25 | 0.207 | 0.45 | 28.45 |
| `sqlite_text` | `history_only` | FULL (`0`) | 0.0032 | 317,800.1 | 0.0015 | 2.33 / 2.65 | 0.202 | 0.49 | 28.58 |
| `sqlite_jsonb` | `history_only` | FULL (`0`) | 0.0035 | 285,507.0 | 0.0012 | 2.75 / 3.33 | 0.193 | 0.45 | 28.53 |
| `sqlite_jsonb` | `history_only` | FULL_FULLFSYNC (`1`) | 0.008 | 124,540.8 | 0.0015 | 3.23 / 3.9 | 0.272 | 0.45 | 28.45 |
| `sqlite_jsonb` | `dual_table` | NORMAL (`0`) | 0.0052 | 192,117.0 | 0.001 | 2.5 / 3.02 | 0.206 | 0.88 | 29.0 |
| `sqlite_jsonb` | `dual_table` | FULL (`0`) | 0.0054 | 186,800.2 | 0.001 | 2.42 / 2.94 | 0.206 | 0.88 | 29.36 |

## B4 — Versioned History & Time-Travel Workload

| Engine | Schema | Sync (`fullfsync`) | Write (s) | Mutations/s | `history(id)` p50/p95 (µs) | `get(id, rev)` p50/p95 (µs) | Disk Closed (MiB) | Isolated RSS (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `sqlite_text` | `history_only` | OFF (`0`) | 0.0078 | 126,972.8 | 4.5 / 4.88 | 2.33 / 2.6 | 0.97 | 29.09 |
| `sqlite_text` | `history_only` | NORMAL (`0`) | 0.008 | 124,402.4 | 4.52 / 4.94 | 2.31 / 2.58 | 0.97 | 29.14 |
| `sqlite_text` | `history_only` | FULL (`0`) | 0.0086 | 116,345.9 | 4.52 / 4.94 | 2.35 / 2.62 | 0.97 | 29.09 |
| `sqlite_jsonb` | `history_only` | OFF (`0`) | 0.0088 | 113,894.6 | 6.83 / 7.33 | 2.87 / 3.15 | 0.91 | 29.03 |
| `sqlite_jsonb` | `history_only` | NORMAL (`0`) | 0.0088 | 114,059.1 | 7.04 / 7.4 | 2.92 / 3.17 | 0.91 | 29.05 |
| `sqlite_jsonb` | `history_only` | FULL (`0`) | 0.009 | 110,290.4 | 6.81 / 7.35 | 2.83 / 3.1 | 0.91 | 29.23 |
| `sqlite_jsonb` | `history_only` | FULL_FULLFSYNC (`1`) | 0.014 | 71,527.5 | 7.02 / 7.54 | 2.9 / 3.13 | 0.91 | 28.98 |
| `sqlite_jsonb` | `dual_table` | NORMAL (`0`) | 0.0115 | 86,956.9 | 6.86 / 7.31 | 2.83 / 3.15 | 1.30 | 29.7 |
| `sqlite_jsonb` | `dual_table` | FULL (`0`) | 0.0122 | 82,562.0 | 6.73 / 7.25 | 2.83 / 3.15 | 1.30 | 29.58 |

## B5 — Batch Commit Scaling (`sqlite_jsonb`, `history_only` schema, with warmup)

| Sync (`fullfsync`) | Batch Size | Docs | Throughput (docs/s) | ms / commit |
|---|---:|---:|---:|---:|
| OFF (`0`) | 1 | 1000 | 99,566.5 | 0.01 |
| OFF (`0`) | 100 | 1000 | 533,132.1 | 0.188 |
| OFF (`0`) | 1000 | 1000 | 668,728.6 | 1.495 |
| OFF (`0`) | 10000 | 1000 | 655,684.0 | 1.525 |
| NORMAL (`0`) | 1 | 1000 | 72,733.4 | 0.014 |
| NORMAL (`0`) | 100 | 1000 | 549,086.1 | 0.182 |
| NORMAL (`0`) | 1000 | 1000 | 638,552.5 | 1.566 |
| NORMAL (`0`) | 10000 | 1000 | 632,094.5 | 1.582 |
| FULL (`0`) | 1 | 200 | 12,214.9 | 0.082 |
| FULL (`0`) | 100 | 1000 | 408,204.9 | 0.245 |
| FULL (`0`) | 1000 | 1000 | 596,288.4 | 1.677 |
| FULL (`0`) | 10000 | 1000 | 587,500.9 | 1.702 |
| FULL_FULLFSYNC (`1`) | 1 | 50 | 294.1 | 3.4 |
| FULL_FULLFSYNC (`1`) | 100 | 1000 | 27,062.3 | 3.695 |
| FULL_FULLFSYNC (`1`) | 1000 | 1000 | 196,871.4 | 5.079 |
| FULL_FULLFSYNC (`1`) | 10000 | 1000 | 196,840.7 | 5.08 |

### Methodological Disclosures
- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).
- `FULL` (`fullfsync=0`) syncs the WAL via POSIX `fsync()`; `FULL_FULLFSYNC` (`fullfsync=1`) invokes macOS `fcntl(F_FULLFSYNC)` physical write-cache flush.
- Python `json.loads` + loop overhead is part of the SQLite timings above; Gate G3 requires native SQLite C/CLI comparison as well as BloodDB CLI end-to-end open-time benchmarks.
