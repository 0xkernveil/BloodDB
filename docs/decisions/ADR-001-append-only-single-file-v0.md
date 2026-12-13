# ADR-001: Single-File Append-Only Log with Full-JSON Revisions for v0

**Status:** Accepted (Format wire bytes remain `DRAFT` pending Stage B Gate `G1`)  
**Date:** 2026-12-13  

## Context
BloodDB needs a local storage format for versioned JSON documents that can be implemented quickly, verified thoroughly, and audited cleanly in a brand-new systems language (Blood) immediately after compiler release. Alternatives include:
1. Copy-on-write B+trees (like `redb` / SirixDB page-level structural sharing).
2. Multi-file directory log + periodic JSONL snapshots (like `opslog`).
3. Single-file append-only binary log storing full validated JSON per revision, with backward `prev_offset` links and a derived in-memory primary index.

## Decision
Adopt **Option 3 (single-file append-only binary log, full JSON per revision)** for P0 / format `v0`:
- One `.bdb` file simplifies local copy/backup/sharing ("SQLite meets Git for JSON" mental model).
- Appending self-framed, checksummed records with `prev_offset` makes recovery deterministic, avoids in-place page overwrite bugs, and keeps the core codec small enough to verify rigorously with Blood's refinement types and typed effects.
- Storing full JSON per revision avoids premature delta/compression complexity before real write-amplification is measured.

## Consequences
- **Positive:** Simple, auditable codec; fast sequential appends; O(1) lookup to latest version via derived index; O(k) backward chain traversal for a single document's history; clean torn-tail detection.
- **Negative / Known Trade-offs:**
  - Storage size grows linearly with revision count × full document size (no delta deduplication in v0).
  - Reopening a database scans the log to rebuild the derived primary index (O(log size) open time; O(unique IDs) RAM).
- **Mitigation Path (P1):** Measure open time, RSS, and disk amplification first; introduce persisted index checkpoints (P1) or optional delta/compressed framing (`format_version = 2`) only when benchmarks prove necessity.
