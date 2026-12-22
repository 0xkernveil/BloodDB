# ADR-003: MVP P0 vs. P1 Scope, Safe P0 Recovery, Batch Mode, and Durability Separation

**Accepted.** Default Stable sync and advisory locks verified on macOS arm64. See [durability](../durability.md).
**Date:** 2026-12-13  

## Context
Two critical operational traps emerged during our Stage A audit:
1. Refusing writes onto a `TORN_TAIL` database while deferring all recovery commands to P1 would permanently leave a P0 user with a read-only database after a single crashed import.
2. Re-scanning the full append-only log (`O(S)`) on every individual CLI invocation creates a severe UX cliff for scripted workflows, and macOS `ARG_MAX` (1 MiB) prevents passing 16 MiB documents via `argv`.

## Decision
1. **Tight, Operationally Complete P0 Vertical Slice:**
   - Single `.bdb` file, single writer process.
   - Core operations: `init`, `put` (inline JSON, `--stdin`, or `--file`), `get`, `get --rev`, `history`, `delete`, `restore`, JSONL `import`/`export`.
   - **`recover <source.bdb> --output <new.bdb>` in P0:** Non-destructive prefix recovery so a crashed import never bricks a database (in-place atomic `repair` stays P1).
   - **`batch <db>` in P0:** Single-open stdin/stdout JSONL operation stream (no daemon/sockets) to eliminate repeated `O(S)` opens in multi-command workflows.
   - Header-protected CRC32C framing, conservative `TORN_TAIL` vs `ERR_CORRUPT` classification, and `FaultFs` boundary testing.
2. **Defer to P1:**
   - Persisted index checkpoint (bound to `database_uuid`), separate fast-open vs full `verify` modes.
   - O(1) read-only named snapshots (`snapshot create/list`).
   - Lossless history migration commands (`dump` / `load`), distinct from `export` / `import`.
   - Multi-record atomic batch commits (commit markers), in-place `repair`, secondary scalar index (`find`), and clock-based queries.
3. **Explicit Durability Separation:**
   - `buffered` vs `durable` (enabled **only** if Stage B confirms verified OS sync `C05`, with exact macOS `fsync` vs `F_FULLFSYNC` behavior documented and matched fairly against SQLite `synchronous=FULL` vs `fullfsync=ON`).

## Consequences
- **Positive:** P0 is genuinely usable end-to-end without risking bricked files, `ARG_MAX` failures, or quadratic CLI open overhead, while staying lean enough to ship immediately after Blood releases.
- **Negative:** Slightly larger CLI surface in P0 (`recover --output`, `put --stdin`, `batch`), but each adds minimal code directly over the same Document API.
