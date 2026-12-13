# ADR-005: Content-Addressable Deduplication, O(1) Named Snapshots, and Deferral of Writable Branches & Semantic Merge

**Status:** Accepted (P0 stays simple; P1 adds O(1) snapshots & optional `PUT_REF`; P2 evaluates branches/merge)  
**Date:** 2026-12-13  

## Context
The expanded BloodDB architecture research proposed four advanced Git-inspired capabilities:
1. Content-addressable document storage (CAS) and deduplication (whole-document, chunk-level, or structural Merkle-DAG).
2. Lightweight read-only snapshots.
3. Lightweight writable database branches ("worktrees": `branch`, `use`, `diff`, `merge`).
4. Three-way semantic JSON merging.

As a senior storage design review, we explicitly challenge each proposal against Day-1 Blood feasibility, CPU/RAM overhead, and competitive reality (`Dolt`, `SirixDB`, `TerminusDB`, `sled` cautionary tale).

## Critical Evaluation & Decisions

### 1. Content-Addressable Storage (CAS) & Deduplication
- **Challenge:** Mandatory whole-document hashing on every `put` incurs two hidden taxes on unique-document workloads:
  1. **CPU tax:** Cryptographic hashing (BLAKE3/SHA-256) every payload during bulk ingest (especially risky before verifying SIMD in early Blood).
  2. **RAM tax:** Maintaining an in-memory `content_hash (32B) -> payload_offset (8B)` table adds ~64–80 MiB per 1M unique payloads — contradicting low-memory goals.
  3. **Read indirection:** Out-of-line blobs require two random seeks per `get`.
- **Decision:**
  - **P0 default:** Keep full inline JSON payloads (`record_type = 1: PUT`) with **zero** mandatory dedup index RAM or hash CPU overhead.
  - **Format v0 extensibility (P1):** Reserve `record_type = 3: PUT_REF` storing `(content_hash, target_payload_offset)` instead of repeating payload bytes.
    - Gives **`restore(id, rev)` zero-copy deduplication for FREE** (no hash table required because `target_payload_offset` is already known!).
    - Enables opt-in `--dedup` mode in P1 whose real savings (target 30–70% on repetitive workloads) vs CPU/RAM overhead on unique workloads will be measured honestly via `benchmarks/generate.py --profile repetitive_100k`.
  - **Rejected for MVP:** Chunk-level dedup and structural JSON Merkle-DAGs (SirixDB/TerminusDB spent years on this; premature complexity risks `sled`-style stall).

### 2. Read-Only Named Snapshots vs. Writable Branches ("Worktrees")
- **Challenge:** Writable branches transform the linear total order (`latest_rev`) into a DAG, requiring parent pointers, per-branch index overlays, multi-branch recovery/export semantics, and direct competition with Dolt and TerminusDB.
- **Decision:**
  - **Promote Read-Only Named Snapshots to P1 (stretch P0):** Because ADR-002 already establishes global monotonic 1-based revisions, a named snapshot (`blooddb snapshot create <name>`) is simply a tiny ~64-byte metadata record `SNAPSHOT(name, rev)` — genuinely **O(1) creation time and O(1) space, independent of total DB size**! Reading a snapshot (`get id --snapshot prod-v1`) is identical to `get id --rev <snap.rev>`.
  - **Defer Writable Branches (`branch` / `use` / `merge`) to P2:** Only pursue after P0+P1 prove solid storage durability, index scaling, and adoption. Never advertise "zero-cost branching" literally; measure overlay index and metadata overhead first.

### 3. Three-Way Semantic JSON Merging
- **Decision:** **Defer to P2 (Post-MVP Research).** Semantic JSON merging is an application/CRDT layer orthogonal to core storage reliability and speed, and only becomes meaningful once writable branches exist.

## Consequences
- **Positive:** P0 stays razor-focused and shippable immediately after Blood lands; P1 gains an authentic O(1) snapshot demo and measurable opt-in dedup without penalizing unique-document ingestion or blowing RAM budgets.
- **Negative:** BloodDB alpha will not support `git branch`/`git merge` workflows on day one; `README.md` and launch messaging must state this honestly (*named snapshots & document history*, not full Git branching yet).
