# BloodDB v0.1 · native measurements on Apple Silicon

2026-12-22 UTC · Apple M4 · 16 GiB · macOS 26.6.2 arm64 · APFS · blood 0.0.19 (#54f5e63e, store vintage #c0ae8ad1) · SQLite CLI 3.53.1 · Python 3.14.5 with SQLite 3.53.1.

Reproduce with `make benchmark`. See the [method](../../docs/benchmark-methodology.md) and raw [100k profiles](native_standard.json), [sync matrix](native_scale.json), [open and CLI](native_open.json) and [summary CSV](native_summary.csv). All profiles use one worker with unflushed caches. Each configuration discards one warmup. Ranges give minimum and maximum around the median. Timings are local observations on a fanless machine and may vary with system load and temperature.

## B1 and B4 · 100,000 documents or mutations

Five timed runs. BloodDB opens an empty initialized log. SQLite C creates a WAL database with one indexed history table. Both include process overhead and close. Only the BloodDB mutation run writes a response for every operation. SQLite groups 1,000 writes per transaction. BloodDB commits independently. These counters describe the full workflows with different validation and transaction costs.

| Input and writer | Seconds | Rows/s | Input MiB/s | Peak MiB | Active / closed MiB |
|---|---:|---:|---:|---:|---:|
| Docs · BloodDB import, buffered | 0.226 [0.223–0.262] | 441,801 | 171.62 | 15.12 | 44.09 / 44.09 |
| Docs · SQLite C JSONB, OFF | 0.190 [0.183–0.207] | 524,984 | 203.93 | 4.98 | 47.30 / 43.37 |
| History · BloodDB batch, buffered | 0.436 [0.422–0.521] | 229,219 | 190.85 | 3.22 | 84.80 / 84.80 |
| History · SQLite C JSONB, OFF | 0.433 [0.424–0.456] | 230,999 | 192.33 | 5.05 | 94.27 / 89.25 |

B4 contains 10,000 IDs with ten versions each, including 4,441 tombstones. Normalized full logs matched between the BloodDB CLI and native SQLite for both inputs.

## B2 · scan and project, with Python automation costs

Scan and SHA-256 over 100,000 live rows in ID order. BloodDB performs a full CLI reopen and export, then Python projects three fields. SQLite projects in SQL. JSONL scans and sorts in Python. Python write timings use the existing baseline workers and exclude database setup. Plain JSONL has no versioned history.

| Workflow | B2 projection, seconds | B1 Python import, seconds | B4 Python writes, seconds |
|---|---:|---:|---:|
| BloodDB CLI + Python | 0.425 [0.418–0.431] | — | — |
| Python JSONL | 0.219 [0.217–0.222] | 0.189 [0.183–0.196] | — |
| Python SQLite TEXT, OFF | 0.164 [0.162–0.170] | 0.317 [0.315–0.341] | 1.018 [1.010–1.030] |
| Python SQLite JSONB, OFF | 0.128 [0.127–0.129] | 0.367 [0.363–0.373] | 1.083 [1.079–1.160] |

## B3 and B4 · steady-state reads

Microseconds per query. Each cell is the median of five per-run percentiles, with 1,000 queries per workload per run. BloodDB engine timing ends at a verified frame. SQLite C obtains JSON text in a prepared read transaction. Batch includes the round trip through two pipes. Python SQLite includes execute and fetch. Each handle is already open. The C timer on this Mac returned whole microseconds for the reported percentiles. Treat sub-microsecond comparisons cautiously.

| Operation | p50 | p95 | p99 |
|---|---:|---:|---:|
| Get · BloodDB engine | 0.92 | 1.25 | 1.50 |
| Get · SQLite C JSONB | 2.00 | 4.00 | 5.00 |
| Get · BloodDB batch | 6.17 | 8.42 | 10.83 |
| History · BloodDB batch | 31.33 | 35.12 | 37.62 |
| As of revision · BloodDB batch | 12.38 | 17.12 | 19.67 |
| Get · Python SQLite TEXT | 3.92 | 4.58 | 6.21 |
| History · Python SQLite TEXT | 15.92 | 18.00 | 21.17 |
| As of revision · Python SQLite TEXT | 3.92 | 4.37 | 6.13 |
| Get · Python SQLite JSONB | 4.17 | 5.12 | 6.29 |
| History · Python SQLite JSONB | 20.92 | 23.21 | 26.12 |
| As of revision · Python SQLite JSONB | 4.54 | 5.04 | 7.17 |

The unindexed Python JSONL sample took 27.63 **ms** per full scan at p50 (25 lookups). BloodDB's 100k-file open alone took 66.63 [66.28–67.30] ms. All normalized query digests matched across the comparable profiles.

## B5 · 10,000 documents, ten rounds per setting

Wall time includes import or prepared C insert workload, process costs and close. Stable requests a full sync per record with possible fsync fallback. FULL_FULLFSYNC requests SQLite WAL FULL plus fullfsync. Neither proves physical power-loss safety. Buffered, OFF and NORMAL offer different guarantees. Larger SQLite transactions change both acknowledgement granularity and atomicity.

| Writer / mode / records per commit | Seconds | Rows/s | Amortized ms/commit |
|---|---:|---:|---:|
| blooddb/buffered/1 | 0.026 [0.023–0.046] | 391,463 | 0.0026 |
| blooddb/durable/1 | 40.906 [36.073–43.784] | 244 | 4.0906 |
| sqlite/FULL_FULLFSYNC/1 | 40.940 [39.767–44.593] | 244 | 4.0940 |
| sqlite/FULL_FULLFSYNC/100 | 0.515 [0.457–0.569] | 19,417 | 5.1504 |
| sqlite/FULL_FULLFSYNC/1000 | 0.105 [0.091–0.242] | 94,964 | 10.5303 |
| sqlite/FULL_FULLFSYNC/10000 | 0.070 [0.047–0.079] | 142,244 | 70.3841 |
| sqlite/NORMAL/1 | 0.119 [0.116–0.167] | 83,837 | 0.0119 |
| sqlite/NORMAL/100 | 0.027 [0.026–0.028] | 370,477 | 0.2699 |
| sqlite/NORMAL/1000 | 0.025 [0.024–0.097] | 407,352 | 2.4551 |
| sqlite/NORMAL/10000 | 0.024 [0.024–0.033] | 411,237 | 24.3169 |
| sqlite/OFF/1 | 0.078 [0.075–0.095] | 128,758 | 0.0078 |
| sqlite/OFF/100 | 0.025 [0.024–0.044] | 402,615 | 0.2484 |
| sqlite/OFF/1000 | 0.023 [0.023–0.026] | 429,769 | 2.3268 |
| sqlite/OFF/10000 | 0.024 [0.023–0.029] | 421,962 | 23.6989 |

## B6 · one process per command

Milliseconds, ten rounds at each initial log size. Both systems receive the same documents. Each round adds one small buffered record. BloodDB verifies all frames and JSON on open. SQLite reads the schema in a transaction. The end-to-end columns are separate fresh CLI invocations including startup and output. RSS is measured in isolated open helpers.

| Initial MiB | System | Open | CLI get | CLI put | Open peak MiB | Active / closed MiB |
|---:|---|---:|---:|---:|---:|---:|
| 1 | BloodDB | 0.33 [0.31–0.51] | 2.26 [2.21–2.66] | 2.30 [2.19–2.79] | 2.02 | 1.00 / 1.00 |
| 1 | SQLite | 0.29 [0.28–0.41] | 3.02 [2.89–3.85] | 3.04 [2.90–3.72] | 2.34 | 1.08 / 1.02 |
| 10 | BloodDB | 3.02 [2.98–3.19] | 5.01 [4.90–5.17] | 4.99 [4.91–7.52] | 2.38 | 10.00 / 10.00 |
| 10 | SQLite | 0.30 [0.29–0.37] | 3.23 [3.00–3.32] | 3.38 [3.14–3.77] | 2.34 | 11.91 / 10.09 |
| 100 | BloodDB | 30.66 [30.44–30.85] | 32.97 [32.84–33.15] | 32.96 [32.79–33.30] | 5.41 | 100.00 / 100.00 |
| 100 | SQLite | 0.32 [0.30–0.34] | 3.76 [3.65–3.92] | 3.80 [3.55–4.14] | 2.34 | 102.47 / 100.80 |
| 1000 | BloodDB | 311.23 [308.78–315.76] | 315.12 [313.84–319.29] | 316.38 [314.52–319.12] | 28.45 | 1000.00 / 1000.00 |
| 1000 | SQLite | 0.32 [0.31–0.36] | 4.00 [3.51–4.19] | 3.96 [3.81–5.68] | 2.34 | 1012.67 / 1008.62 |

The 1,000 MiB test took 315.1 ms for a standalone get and 311.2 ms for the separately measured open. The 4 KiB test uses simple padded documents. The 100k corpus has many more keys per MiB and a different JSON shape. Costs per MiB need not transfer between these workloads.

For repeated requests, keep one batch process open. The cost of revalidating the entire log on every command motivates the proposed v0.2 checkpoint. Use the full history and restore workflow to evaluate v0.1. No general speed or durability advantage follows from these results.

## B7 · recovery

Run `make test` separately. See the [fault matrix and limits](../../docs/durability.md). Process termination and simulated disk crashes do not test physical power loss. B8 requires a secondary index and is outside v0.1.
