# ADR-005: Empirical Reassessment of CAS Deduplication, Named Snapshots, and Branching

**Status:** Accepted (Updated Post-Audit 2026-12-13 after empirical falsification of naive CAS assumption)  
**Date:** 2026-12-13  

## Context
Pre-release research proposed four Git-inspired features: (1) content-addressable storage (CAS) whole-document dedup, (2) lightweight read-only snapshots, (3) writable database branches ("worktrees"), and (4) three-way semantic JSON merging.

During Stage A auditing, we empirically tested the whole-document CAS hypothesis on `repetitive_100k` (`100,000` documents):
- When payload bytes are stored **with** the document's `"id"` field (as required by `import` storing user JSON intact), `99,560 / 100,000` documents were byte-unique, yielding only **`0.44%`** raw dedup savings (`0.42%` after a 40-byte reference header) — **not** 30–70%!
- Whole-document dedup only achieves high savings when identical full JSON payloads repeat **for the same document ID** (e.g., repeated `restore` cycles or identical snapshots) or when `"id"` is stored separately from identical payloads across IDs.

## Decisions

### 1. Universal Content-Addressable Deduplication → Deferred to P2
- **P0 default:** Full inline validated UTF-8 JSON payloads (`record_type = 1: PUT`) with **zero** dedup hash table RAM (~64–80 MiB saved per 1M unique keys) and **zero** mandatory crypto-hash CPU overhead.
- **P1 Narrow Optimization (`PUT_REF` for `restore` only, optional):** Reserve `record_type = 3: PUT_REF` pointing directly to the frame start of an earlier full `PUT` record (strictly forbidding `PUT_REF → PUT_REF` chains so target header, type, CRC, and revision can always be re-verified in 1 hop). Note honestly: `PUT_REF` is **not** "free" — it adds reference validation, read indirection, and migration/compaction complexity, so implement only after P0 benchmarks prove value.
- **P2 Universal CAS:** Only pursue if real representative workloads (not synthetic `id`-stripped hashes) prove meaningful net savings after CPU/RAM costs.

### 2. Read-Only Named Snapshots → P1 (With Honest Complexity Scope)
- Because ADR-002 establishes global monotonic 1-based revisions, a named snapshot (`SNAPSHOT(name, rev)`) appends one small metadata record in **O(1) time on an already-open handle** (with bounded name length).
- **Honest scope caveat:** Before P1 persisted checkpoints land, a standalone CLI invocation `blooddb snapshot create` still pays `O(S)` open scan cost, and `get id --snapshot <name>` still pays `O(k)` backward chain walk.
- Before implementing in P1, explicitly lock: whether `SNAPSHOT` consumes a global rev or sits out-of-band, duplicate-name overwrite policy, empty-DB snapshot (`rev=0`), namespace separation from `doc_id`, and `dump`/`load` serialization.

### 3. Writable Branches & 3-Way Semantic JSON Merge → Strictly P2
- Writable branches turn linear revisions into a DAG and directly compete with Dolt (`v2.8.3`) and TerminusDB (`v12.0.9`). Both remain strictly post-MVP research.
