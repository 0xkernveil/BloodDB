# BloodDB queries

## v0.6.0 on format 2

- `get DB ID` resolves the current key through a bounded overlay and the primary tree. `--rev N` and `history DB ID` additionally follow decreasing offsets in the selected history.
- [`get-many`](branches.md#reading-keys-across-branches) resolves an ordered set of keys at multiple branch heads under the same lock. Explicit names use catalog point lookups. A prefix uses a bounded catalog scan merged with the active and latest branch-specific heads. The engine loads one view at a time and shares page and record buffers across lookups.
- `scan DB [--prefix X] [--keys]` descends to the matching key range and merges pending heads. Deleted values are omitted. `--keys` returns ID, revision and type. Row data is still read and checked. Prefixes and sort order use UTF-8 bytes with no case folding or Unicode normalization.
- `index DB create --field state` builds one optional secondary tree. Only top-level JSON scalar values contribute entries. Strings compare after escape decoding, including escaped field names. Number spellings compare exactly. Booleans, null, strings and numbers occupy distinct key spaces. A missing property, object, array, byte value or text value has no entry.
- `find DB --field state --eq '"done"'` narrows candidates by hash, reads the stored rows and checks [the actual scalar](../src/scalar.blood). There is no implicit fallback scan when an index is missing. Expect `ERR_NO_INDEX` for an undeclared field and `ERR_ALREADY_EXISTS` for an additional declaration. A declared index forces pending edits into pages on each data publication in that view.
- Branches inherit index declarations from their starting commits. Older snapshots keep their own roots. Merge retains the destination declaration. [Tests](../tests/test_v2.py) cover typed comparisons, escaped strings, overwrites and deletions. See [memory queries](memory.md) for vectors and directed relations.

## Text and hybrid search

```sh
blooddb search DB --text 'ERR_CORRUPT blooddb_exec' --prefix notes/ --limit 5
blooddb search DB --text 'CVE-2026-1234' --vector '[1,0,0,0]' --snapshot baseline
```

Select at most one of `--branch B`, `--snapshot S`, `--commit N` or `--at R`. The default is the active branch. A positive `--at` sets the same first-parent revision ceiling as `get --rev` for every document and vector. This can select part of a multi-row commit. A revision below the retention floor fails with `ERR_HISTORY_PRUNED`, one beyond the global latest with `ERR_REV_OUT_OF_RANGE`. The response's `commit` is the selected tip even when a revision ceiling applies.

1. Restrict both streams by logical ID prefix (case-sensitive UTF-8 bytes) and resolve live values. The BM25 corpus includes every text and JSON document in scope, including zero-token documents. It excludes byte rows and, on memory files, reserved vector and edge records. Recursively tokenize decoded JSON string values separately, skipping keys, numbers, booleans and null.
2. Keep runs of ASCII letters, digits, underscore and non-ASCII UTF-8 bytes. Fold ASCII A–Z only. There is no Unicode normalization, language segmentation or stemming. `ERR_CORRUPT` stays one token and `CVE-2026-1234` yields `cve`, `2026`, `1234`. A query must have 1–256 distinct tokens. Multiple terms match as OR. Repetitions in the query count once.
3. For each matching term, compute `ln(1 + (N - df + 0.5)/(df + 0.5)) × tf × 2.2 / (tf + 1.2 × (0.25 + 0.75 × dl/avgdl))`. Here N counts documents, df counts documents containing that term, tf counts its occurrences in this document, dl counts all its tokens and avgdl is the corpus mean. BM25 uses k1 = 1.2 and b = 0.75. Sum contributions in ascending order to keep permutations of the query equivalent.
4. With `--vector`, require memory and rank all live embeddings of matching dimension by [exact SIMD cosine](memory.md), including negative scores. Supply a JSON array, or use `--vector --stdin` for JSON or `--vector --f32le` for packed bytes. Fuse the union of both rankings by logical ID. Each present, one-based rank contributes `1/(60 + rank)`. Vectors are independent records, so a deleted document can still have a vector hit.
5. Sort descending by score, breaking every tie by ascending UTF-8 ID. Compare RRF sums as exact fractions, including single-channel hits. For example, ranks (12, 28) and (6, 39) both yield 5/198, so the smaller ID wins even at the cutoff. Only the returned RRF score uses floating point. Apply `--limit` last (1–1,024, default 10). Each entry in `hits` contains `id`, `score` (BM25 alone or fused RRF), `text_score`, `vector_score`, `text_rank` and `vector_rank`. A missing channel has null score and rank.

[Search](../src/search.blood) scans matching rows on demand, retaining key offsets, matching term counts and candidate ranks in memory. A small limit bounds output only. No tokenizer data, new required features or indexes are written. Use the existing vector-only command when a bounded top-K heap is preferable.

There is no SQL evaluator or projection command. [The original research](../research/blood-capabilities.md) verified derived decoding only.

---

## Historical query design notes

**Design notes** · v0.1 implements the P0 operations below. The projection scanner and specialized queries are research proposals. B2 measures a full CLI export with Python projection. [C13](../research/blood-capabilities.md) verified derived decoding only.

---

## 1. Two Distinct Query Worlds (Never Conflate Them)

| Query Mode | When Queries Are Known | Primary Consumer | Execution Strategy |
|---|---|---|---|
| **Dynamic Runtime Queries** | Supplied at runtime via CLI `argv` or dynamic API (`get`, `history`, `find DB --field status --eq '"completed"'`, `export`) | BloodDB CLI (P0/P1), generic tools, AI agents | Conventional interpreter / index lookup + **zero-DOM raw byte-scanner fast path** (no JIT!). |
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
