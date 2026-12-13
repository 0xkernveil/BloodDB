# ADR-002: Global Monotonic 1-Based Revision Model & Explicit Tombstone/Restore Semantics

**Status:** Accepted  
**Date:** 2026-12-13  

## Context
Versioned document stores must choose between per-document revision counters, wall-clock timestamps, or a global logical revision sequence. They also need unambiguous rules for `delete` on missing IDs, `history` on deleted IDs, and `restore`.

## Decision
1. **Global Monotonic 1-Based Revisions (`u64`):** Every mutating operation (`put`, `delete`, `restore`) increments a single database-wide `latest_rev` by `1`.
   - Allows consistent point-in-time queries `get(id, rev)` across documents using one database revision coordinate, without depending on OS clock monotonicity or NTP jumps.
2. **Tombstone `delete`:** Deleting a live document appends a `TOMBSTONE` record (`payload_len = 0`). Deleting a missing or already-tombstoned ID fails with `ERR_NOT_FOUND` rather than silently succeeding or emitting duplicate tombstones.
3. **History Preserves Tombstones:** `history(id)` succeeds for any ID that has ever existed (even if currently tombstoned) and returns all `put` and `delete` entries in ascending revision order.
4. **Non-Destructive `restore`:** `restore(id, rev)` resolves the live value of `id` at global revision `rev` (rejecting absent/tombstoned target states with `ERR_NOT_FOUND`) and appends a **new `PUT` record** at `latest_rev + 1`. Prior revisions remain immutable.
5. **Strict Duplicate-Key Rejection:** JSON objects containing duplicate keys are rejected on write (`ERR_DUPLICATE_KEY`) so BloodDB, Python oracle, SQLite, and `jq` never disagree on key precedence.

## Consequences
- **Positive:** Total logical ordering without clock dependencies; zero ambiguity for differential testing (`reference/model.py` vs Blood CLI); accidental deletes and restores never destroy audit history.
- **Negative:** No built-in timestamp queries in P0 (deferred to P1 if Blood exposes a verified clock API; revision remains authoritative). Deleting a document does not reclaim disk space or physically erase prior secrets.
