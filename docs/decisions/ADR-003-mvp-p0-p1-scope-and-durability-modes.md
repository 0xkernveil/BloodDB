# ADR-003: MVP P0 vs. P1 Scope and Explicit Buffered vs. Durable Write Modes

**Status:** Accepted (Exact `durable` implementation gated on Stage B `C4` & `C5`)  
**Date:** 2026-12-13  

## Context
The Blood compiler and standard library are unreleased as of 2026-12-13. We do not yet know whether Blood's initial stdlib ships OS-level disk sync (`fsync` / macOS `F_FULLFSYNC`), directory sync, or cross-process file locking (`flock`/`fcntl`). Over-scoping P0 risks missing the launch window or making false durability promises.

## Decision
1. **Tight P0 Vertical Slice:** Single `.bdb` file, single writer process, CLI + JSONL `import`/`export`, `put`/`get`/`get --rev`/`history`/`delete`/`restore`, per-record checksum, torn-tail detection, and derived index rebuild on open.
2. **Defer to P1:** Multi-record atomic batch commits (commit markers), persisted index checkpoints, secondary scalar index (`find`), explicit `repair` command (unless needed earlier for torn-tail tests), and clock-based queries.
3. **Explicit Durability Separation:**
   - `buffered`: write to OS file layer only; honest disclosure that confirmed writes can be lost on sudden power loss.
   - `durable`: enabled **only** if Stage B confirms genuine OS sync primitives (`C4`), with exact macOS (`F_FULLFSYNC` vs `fsync`) behavior documented.
4. **No Fake Benchmarks:** Benchmarks always tag mode (`buffered` vs `durable` / SQLite `OFF` vs `NORMAL` vs `FULL`) and never equate buffered BloodDB with durable SQLite.

## Consequences
- **Positive:** Fast, realistic path to a working, honest P0 vertical slice within days of compiler release; zero risk of false durability or concurrency claims.
- **Negative:** Early P0 will not support multi-record atomic imports or concurrent multi-process writers; both are stated prominently in `README.md` and `docs/durability.md`.
