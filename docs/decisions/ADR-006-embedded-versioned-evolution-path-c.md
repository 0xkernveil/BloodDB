# ADR-006: Long-Term Embedded & Versioned Evolution (`Path C`: Immutable Value Log + Evolvable Index)

**Status:** Accepted (Locked by owner 2026-12-13; quality & product clarity prioritized over Day-1 launch rush)  
**Date:** 2026-12-13  

## Context
Following an independent architectural debate between Neon and Astra 6.3 High (`c823452`), we evaluated pivoting BloodDB from a flat append-only JSON log toward a full **Embedded & Versioned Database** (native snapshots, writable branches, diff, explicit 3-way merge, compiler-enforced page/transaction invariants).

Modeling a naive per-commit append-only 4 KiB CoW B+tree on our synthetic corpora showed **10.2×–26.9× disk write amplification** (`781–1,141 MiB` of index pages for `44–85 MiB` of values), and writable branches invalidate linear `rev <= R` semantics unless backed by a proper Commit DAG. At the same time, keeping a permanent flat-log-only architecture leaves BloodDB vulnerable to `O(S)` CLI open latency and weak differentiation against thin SQLite JSONB wrappers.

## Decision: `Path C` — Separate Immutable Values from an Evolvable Index Layer

1. **Internal Layering (Inside = Versioned KV, Outside = JSON-First):**
   ```text
   CLI / future embedded library (JSON-first UX)
               │
      JSON Document Layer (validation, limits, restore UX)
               │
       Versioned KV Core (key -> rev, offset, len, crc, tombstone)
               │
       ┌───────┴───────┐
       │               │
   Append-Only      Evolvable Primary Index
   Value Log        v0.1: Derived RAM index
   (up to 16 MiB)   v0.2: Immutable 4 KiB sorted paged index + bounded tail
                    v0.3: Batched CoW persistent index + dual superblock + Commit DAG
       │               │
       └───────┬───────┘
               │
       Pure Codec + Fs / Sync / Clock Boundary (SystemFs / FaultFs)
   ```
2. **Staged Evolution (Quality Over Day-1 Speed):**
   - **Stage B (`G1`):** Run two independent compiler verdicts — (a) `Append-Only Core` and (b) `Page/CoW + Ownership/Linearity`.
   - **`v0.1`:** Hardened append-only value log + pure CRC32C codec + RAM index + `FaultFs` DST + full CLI (`put --stdin`, `get`, `history`, `restore`, `batch`, `recover --output`).
   - **`v0.2`:** Immutable 4 KiB sorted on-disk paged index (solves single-invocation CLI `O(S)` open cliff AND validates Blood page-bounds refinements without CoW splits/freelist) + O(1) read-only `snapshot` + `verify` + lossless `dump`/`load`.
   - **`v0.3`:** Batched CoW index over the same value log + dual superblock + `CommitId`/`ParentCommit` DAG → writable branches (`branch`, `use`, `diff`).
   - **`v0.4+`:** Explicit 3-way `merge` with conflict surfacing, retention/compaction, and embedded library bindings.
3. **Owner Quality Mandate:** Do not rush an unconvincing Day-1 prototype purely to match compiler release day; ship publicly only when BloodDB delivers clear, reproducible user value and honest benchmarks.

## Consequences
- **Positive:** Zero throwaway work across `v0.1 → v0.3` (value log, codec, JSON validator, `FaultFs`, CLI, and linear oracle remain intact); large 16 MiB values never require B-tree overflow page chains; Blood's strongest advertised features (page refinements, ownership/linear txns, typed-effect DST) are adopted cleanly as soon as verified.
- **Negative:** Writable branches and 3-way merge arrive in `v0.3–v0.4` rather than `v0.1`, and introducing a Commit DAG will require a clean versioned format bump (`format_version = 2`) with explicit `dump`/`load` migration.
