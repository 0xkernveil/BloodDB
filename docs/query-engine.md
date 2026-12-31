# BloodDB queries

## v0.9.0 on format 2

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
2. Keep runs of ASCII letters, digits, underscore and non-ASCII UTF-8 bytes. Fold ASCII A-Z, Cyrillic U+0410-U+042F and Latin-1 U+00C0-U+00D6 and U+00D8-U+00DE by adding 32. Map U+0401 to U+0451. Other UTF-8 bytes stay unchanged. There is no Unicode normalization, language segmentation or stemming. `ERR_CORRUPT` stays one token and `CVE-2026-1234` yields `cve`, `2026`, `1234`. A query must have 1–256 distinct tokens. Multiple terms match as OR. Repetitions in the query count once.
3. For each matching term, compute `ln(1 + (N - df + 0.5)/(df + 0.5)) × tf × 2.2 / (tf + 1.2 × (0.25 + 0.75 × dl/avgdl))`. Here N counts documents, df counts documents containing that term, tf counts its occurrences in this document, dl counts all its tokens and avgdl is the corpus mean. BM25 uses k1 = 1.2 and b = 0.75. Sum contributions in ascending order to keep permutations of the query equivalent.
4. With `--vector`, require memory and rank all live embeddings of matching dimension by [exact SIMD cosine](memory.md), including negative scores. Supply a JSON array, or use `--vector --stdin` for JSON or `--vector --f32le` for packed bytes. Fuse the union of both rankings by logical ID. Each present, one-based rank contributes `1/(60 + rank)`. Vectors are independent records, so a deleted document can still have a vector hit.
5. Sort descending by score, breaking every tie by ascending UTF-8 ID. Compare RRF sums as exact fractions, including single-channel hits. For example, ranks (12, 28) and (6, 39) both yield 5/198, so the smaller ID wins even at the cutoff. Only the returned RRF score uses floating point. Apply `--limit` last (1–1,024, default 10). Each entry in `hits` contains `id`, `score` (BM25 alone or fused RRF), `text_score`, `vector_score`, `text_rank` and `vector_rank`. A missing channel has null score and rank.

[Search](../src/search.blood) scans matching rows on demand, retaining key offsets, matching term counts and candidate ranks in memory. For Top K, the [fusion step](../src/corpus.blood) can omit single-channel hits below K from the final sort. A hit with **both** ranks above `60 + 2K` contributes strictly less than `1/(60+K)` and cannot outrank the K leaders of either channel. Equality stays eligible for the ID tie-break. Both channels still rank their entire input, so a small K does not cap scan memory. No tokenizer data, new required features or indexes are written. Use the existing vector-only command when a bounded top-K heap is preferable.

## Native session indexes

A reusable native handle builds [postings](../src/postings.blood) lazily for live JSON and text heads. An offset lookup also checks the row tag, ID, revision and extent. New versions add postings. Each query projects the selected heads and prefix onto those postings to recompute document count, total length, document frequencies and byte-order ties. Old postings cannot make a deleted row visible. The session still enumerates heads and scores requested vectors exactly. Closing the handle or invalidating its file cache drops the indexes.

The cache allows 8,192 selected entries, 8,192 retained document versions, 131,072 word/document pairs, 65,536 distinct tokens and 4 MiB of token bytes. On overflow the scan supplies the answer. One-shot commands, filtered searches, earlier revision ceilings and hybrid explanations also use the scan. Native context queries separately cache [reverse adjacency](memory.md#graph-context-in-one-call). Neither cache changes the file format.

## Explaining a ranking

Add `--explain` to `search` or `vector search` to attach an `explain` object to each returned hit. The ordinary response and order stay unchanged without the flag. The engine reuses the ranking pass. It retains lengths for nonmatching documents during a hybrid explanation so a zero-length document is distinguishable from a missing one.

- `bm25` includes `documents`, `doc_len`, `avg_doc_len` and one entry per distinct folded query term in first-occurrence order. Each entry contains `term`, `tf`, `df`, `idf` and `contribution`. Zero-frequency terms contribute zero. Sum contributions in ascending order to reproduce `text_score` when present. A missing lexical document has `doc_len: null`.
- `cosine` is the computed cosine or null for a missing vector channel. Vector-only results have null `bm25` and `rrf`.
- `rrf` is null for a single-channel search. In a hybrid search it includes `k` (60) and the `text` and `vector` rank contributions. A missing rank contributes zero. The sum of the displayed floating-point shares can differ from the exact-fraction score by a final rounding bit.

The serialized hit list is capped at 16 MiB. Use a smaller limit or fewer query terms for large explanations. Client response buffers may be smaller.

## Filtering by metadata

Any number from 1 to 16 of the following `--where` predicates can be combined with `--prefix` on `scan`, `export`, `search`, `vector search`, `context`, `search-diff`, `bisect` and `eval`. Every predicate must match the **same live JSON document** in the selected view. No index or format change is required.

```sh
blooddb search notes.bdb --text install --where 'meta.priority>=3' --where 'tags~="guide"'
blooddb vector notes.bdb search '[1,0]' --prefix docs/ --where 'team=red' --where 'owner?'
blooddb eval notes.bdb --compare snapshot:base branch:draft --suite cases.jsonl --where 'published=true'
blooddb scan notes.bdb --keys --prefix docs/ --where 'status=open'
```

| Expression | Match |
|---|---|
| `a.b?` | The property exists, including JSON null, an object or an array |
| `a.b=value`, `a.b!=value` | A present scalar equals or differs from the typed value. Different scalar types are unequal |
| `a.b<value`, `<=`, `>`, `>=` | Two numbers in decimal order or two strings in UTF-8 byte order |
| `tags~=value` | An array contains the typed scalar as a direct element |
| `a.b<@c.d`, `spent<=@limit`, `start!=@end` | Compare two scalar fields on the same JSON document |

The right side of `=`, `!=`, `<`, `<=`, `>` or `>=` can be a path prefixed with `@`. This works for `--where` and [merge assertions](branches.md#merge-gates). Both fields must exist and have the same scalar type, even for `!=`. Numbers use exact decimal comparison and decoded strings use UTF-8 byte order. Fixed-width ISO dates sort chronologically in that order. Booleans and null support equality and inequality only. Write `name="@owner"` for a literal string starting with `@`. Array membership accepts only a literal.

Paths are case-sensitive object keys separated by dots. Each component starts with an ASCII letter, underscore or non-ASCII character. Following characters may also include ASCII digits and hyphens. Literal dots inside a key and array indexing are unsupported. Each predicate is limited to 4,096 UTF-8 bytes and 16 path components. Use a JSON scalar for a value. Surrounding JSON whitespace (space, tab, CR and LF) is ignored for scalar literals and bare identifiers. A bare identifier following the same character rules is string shorthand, except for `true`, `false` and `null`. Quote strings such as `"true"`, `"123"`, `"NaN"` and `"two words"` explicitly. Escapes in strings and keys are decoded. JSON numbers must pass document validation. Predicates compare the original decimal digits, so `1e0` equals `1.0` and `9007199254740993` differs from `9007199254740992`. The independent `find --eq` index keeps its existing spelling-based semantics.

Missing paths fail every predicate, including `!=`. A filter excludes text and byte rows, deleted documents, orphan embeddings and reserved memory rows. BM25 statistics and both ranks are computed **after** filtering. For vector-only search, `scanned` counts eligible vectors of matching dimension and `skipped_dimensions` counts eligible vectors of other dimensions. A query vector supplied by `--id` is read at the requested view even when that ID is outside the result filter. Select at most one of `--branch`, `--snapshot`, `--commit` or `--rev` (`--at`). `scan`, including `--keys`, and `export` list matching documents in key order without ranking. `export --all-revisions` rejects `--where`. Unfiltered searches retain their v0.7.0 semantics. Eval applies the same filters to every query and keeps the supplied relevance denominators.

## Retrieval regression

Each command runs under one read lock. Both views use the exact same ranking code as `search`. A view is `branch:NAME`, `snapshot:NAME` or `rev:N`. The last applies the active branch's `--at` ceiling, including partial atomic batches. The reported `commit` is the selected tip and `rev` is the ceiling or the tip's latest revision. Bare names, missing references, extra colons, zero and future revisions are invalid arguments. Retention still applies. Eval scans the corpus once per distinct view, sharing term counts and the rankings of byte-identical f32 queries. Memory scales with matching document-term pairs and with the number of matching vectors per distinct embedding. Search diff and eval reuse rankings when both the commit and revision ceiling agree. Bisect retains the selected commit records for the duration of the read lock, up to the step limit. When the verified parent, root and pending counts agree, each following step reads only its new pending block. A checkpoint starts a fresh view. Unchanged rows share the aggregate reuse budget described below.

```sh
blooddb search-diff notes.bdb --from snapshot:base --to branch:draft --text guide --limit 5
blooddb bisect notes.bdb --text guide --expect docs/intro --top 5 --branch draft --max-steps 64
blooddb eval notes.bdb --suite-stdin --compare snapshot:base branch:draft --k 5 <<'JSONL'
{"id":"intro","text":"guide","relevant":["docs/intro","docs/setup"]}
{"id":"setup","text":"install","vector":[1,0],"relevant":["docs/setup"],"k":3}
JSONL
```

All three accept `--prefix P` and repeated [`--where` predicates](#filtering-by-metadata). For `search-diff` and `bisect` add `--vector ARRAY` or `--vector-f32le-stdin` for hybrid ranking. The latter reads packed little-endian f32 components. K is 1-1024, default 10 except for the required `--top`.

- **Search diff** returns the union of both top-K lists in destination order followed by exits in original order. Ranks start at one. `rank_delta = from_rank - to_rank`, so positive means up. Missing ranks, scores and inapplicable deltas are null. Unchanged means same rank even when scores or contributing channels differ.
- **Bisect** inspects actual first-parent commits on the requested branch (default active), newest first, then evaluates the selected window oldest first. Optional `--from REV` and `--to REV` are inclusive bounds on commit-end row revisions. `--max-steps` limits visited commits, including those newer than the upper bound (default 256, range 1-1024). An empty window is invalid. `truncated` means older commits remain in range. `monotonic` means at most one pass/fail transition in the observed window. Missing the cutoff gives a null rank. Each transition includes `from_commit` and `to_commit` alongside the revision bounds. Only a final failure with an observed regression has a `culprit_commit` and `culprit_rev`. Both are null otherwise. Use the commit generation to inspect the exact write because later metadata commits can share its revision. Its `culprit_changes` lists the actual writes of that commit, including same-value rewrites, with logical vector IDs and encoded edge keys. Those writes are candidates for investigation. The scan does not establish causality.
- **Eval** takes `--suite PATH` on native hosts or `--suite-stdin` everywhere. Supply 1-256 UTF-8 JSON objects, one per line, up to 1 MiB total. Use unique query IDs, nonempty tokenizable text and 1-1024 distinct relevant IDs. Optional `k` overrides the command default. Optional numeric `vector` follows the same finite f32 contract as search, including integer spellings such as `10000000000000000000` outside the signed 64-bit document range. Unknown or repeated fields, malformed JSON, unsupported numbers, blank lines, NUL in strings and invalid IDs fail the request.
- **Scoring** uses binary relevance. Recall divides relevant hits by the full relevant set size. Reciprocal rank is one over the first relevant rank or zero. NDCG divides the sum of `1/log2(rank + 1)` for relevant hits by the ideal sum over the first `min(K, relevant count)` positions. Each aggregate is the arithmetic mean across queries. Deltas are destination minus baseline and retain floating-point rounding. Aggregate and per-query flags use an absolute tolerance of `1e-12` on each metric. A decrease greater than this counts as a regression and an increase greater than this counts as an improvement. A query may both improve and regress on different metrics.
- **CI gate** with `--fail-on-regression` fails when any aggregate decreases by more than `1e-12`. Success writes the report to stdout with exit 0. A regression writes only a structured `ERR_REGRESSION` diagnostic to stderr with exit 1 and the full report under `error.report`. Native bindings and WASM return the same diagnostic. Without the gate, inspect `regressed` and the per-query flags.

## Shared retrieval work

`eval` tokenizes the union of the suite's query words once per document in a view. Repeated terms count once per query, and each query keeps its own K, relevance set and term membership. Equal packed f32 queries of the same dimension share a vector ranking. Each distinct embedding still needs scores for the matching vectors. The suite holds those scores and relevant term frequencies in memory. A small K limits output. Peak memory still depends on the corpus and suite.

Two identical view selections with the same revision ceiling share results. For two different full views under one lock, a row is reusable only when its key, offset and tag match. A partial revision can expose an older row behind the same head, so those comparisons resolve the historical rows again. `bisect` checks full first-parent views and recomputes the ranks after changes. A cached cosine remains subject to each view's metadata filter.

The optional cross-view cache retains up to 8,192 documents and 131,072 term counts, plus up to 8,192 single-channel vector scores. For multiple unfiltered embeddings it can transfer complete rankings only when the ordered vector-key range and every link agree, including tombstones and dimension misses. The transfer is limited to 8,192 keys and a potential 131,072 score pairs. A cache miss or a larger range falls back to normal scoring.

See [reproduction instructions](../benchmarks/retrieval.md) for separate controls with stable and refreshed vectors, dense matches and shuffled point reads.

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
