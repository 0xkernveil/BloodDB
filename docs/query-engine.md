# BloodDB Query Engine Design & Compile-Time Specialization Research

**Design notes** · v0.1 implements the P0 operations below. The projection scanner and specialized queries are research proposals. B2 measures a full CLI export with Python projection. [C13](../research/blood-capabilities.md) verified derived decoding only.

---

## 1. Two Distinct Query Worlds (Never Conflate Them)

| Query Mode | When Queries Are Known | Primary Consumer | Execution Strategy |
|---|---|---|---|
| **Dynamic Runtime Queries** | Supplied at runtime via CLI `argv` or dynamic API (`get`, `history`, `find --field status --eq completed`, `export`) | BloodDB CLI (P0/P1), generic tools, AI agents | Conventional interpreter / index lookup + **zero-DOM raw byte-scanner fast path** (no JIT!). |
| **Compile-Time Specialized Queries** | Known statically when compiling a host Blood program against a BloodDB library | Future Blood-native apps embedding BloodDB (P2) | Research Blood metaprogramming (`C13`) to generate typed decoders, field extractors, and predicate filters without runtime type dispatch. |

---

## 2. Proposed field projection without metaprogramming

Even before evaluating Blood metaprogramming, `bjq` demonstrates a proven optimization that works for **dynamic runtime CLI queries**:

- **Zero-DOM Raw Byte-Scanner Fast Path (for B2 Scan/Projection & P1 Secondary Index Build):**
  - When projecting simple top-level or dot-path scalar fields (e.g., `status`, `score`) over validated UTF-8 JSON objects stored in `.bdb`, scan raw record payload bytes directly for target keys and extract scalar slices **without allocating a full `std.json.Value` DOM tree**.
  - Fall back to the general JSON evaluator only for complex nested predicates or full-document reformatting.
- Measure any prototype against the existing validated export and the same SQLite projection, with output hashes checked.

---

## 3. P0 / P1 / P2 Query Capability Progression

1. **P0 (Minimal Vertical Slice):**
   - Primary-key point lookup: `get(id)` (expected O(1) hash lookup followed by offset reads and checksum validation).
   - Point-in-time lookup: `get(id, rev)` (O(1) hash lookup + backward `prev_offset` walk).
   - Document timeline: `history(id)` (backward `prev_offset` walk reversed chronologically).
   - Deterministic scan: `export [--all-revisions]`.
2. **P1 (Basic Indexing & Snapshots):**
   - O(1) read-only named snapshots (`snapshot create/list`, `get id --snapshot <name>`).
   - Single secondary scalar index: `index create --field <field>` + exact-match `find --field <field> --eq <val>` (current live state first; historical secondary queries remain separate).
   - Optional range queries on numeric/string scalar index (`--gt`, `--lt`) if ordered B-tree/sorted index is implemented.
3. **P2 (Post-MVP Research — Contingent on Stage B `C13`):**
   - Evaluate Blood metaprogramming for compile-time specialized struct codecs, field extractors, and filters in an embedded Blood library API.
   - **Rule:** Benchmark compile-time specialized extractors against a well-written dynamic zero-DOM scanner on identical datasets; adopt metaprogramming only where it delivers a verified speedup or stronger static type guarantee.
   - **Explicitly rejected for MVP:** JIT compilation, SQL query planner/optimizer, joins, full-text search, vector search.
