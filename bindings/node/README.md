# BloodDB for Node.js

A checkout-local ES module with TypeScript declarations. Requires Node 22+ and the BloodDB build for your chosen backend. The module uses Node built-ins and the [shared WASM host](../wasm/volume.mjs). No npm install is needed. The package is private and no registry release is implied.

From the repository root, run `make build` for the file-backed CLI, `make wasm` for the in-memory volume or `make test-node` for both builds and their shared tests. With TypeScript installed, run `make test-node-types` to check the declarations without DOM types. See [embedding](../../docs/embedding.md) for the WASM compiler requirements.

```js
import assert from "node:assert/strict";
import {openCli, openWasm} from "./bindings/node/blooddb.mjs";

const db = await openWasm();
// For a new local file use const db = openCli("agent.bdb") instead.
db.init({memory: true});
db.batchAtomic([
  {op: "put", id: "guide", doc: {status: "draft", owner: "Jo"}},
  {op: "vector", id: "guide", vector: [1, 0]},
  {op: "edge", from: "guide", relation: "links", to: "api"}
], {ifHead: 0});
const base = db.snapshot("before");
db.branch("agent", {snapshot: "before"});
db.put("guide", {status: "draft", owner: "Sam"}, {branch: "agent", ifHead: base.commit});
db.put("guide", {status: "ready", owner: "Jo"}, {branch: "main", ifHead: base.commit});

const delta = db.diff("main", "agent", {values: true});
const review = db.previewMerge("agent", {branch: "main", jsonFields: true});
assert(delta.from === review.ours && delta.to === review.theirs, "Heads changed. Repeat the review.");
console.log(delta, review);
if (!review.conflicts.length) {
  // Review the diff before approving real edits.
  db.merge("agent", {branch: "main", jsonFields: true, ifHead: review.ours, ifSource: review.theirs});
}
console.log(db.get("guide").doc, db.search("guide").hits, db.edges("guide"), db.verify());
```

- `openCli(path, {binary, timeoutMs, maxBuffer, lockTimeoutMs})` invokes a trusted local executable once per call, without a shell. Defaults are the checkout's `build/blooddb`, 60 seconds, a 64 MiB stdout limit (with additional stderr headroom for engine diagnostics) and lock timeout 0. `lockTimeoutMs` may be 0 to 60000 and is passed as `--lock-timeout-ms`. Existing files open on use. Only call `init` for a new file.
- `await openWasm({module, image})` accepts a compiled module or bytes and a copied database image. Both arguments are optional. The default module is `build/blooddb.wasm`. Save `db.image()` explicitly or reopen it with `await openWasm({image: db.image()})`. `fromVolume(volume)` shares an existing [volume](../wasm/volume.mjs). WASM has no persistence or cross-instance locking. Its image, input and aggregate output each have a 64 MiB limit.
- Operations are **synchronous** after opening. Use a worker for latency-sensitive applications. A batch groups writes under one transaction. `put` accepts a JSON object, string or `Uint8Array`. `get` returns the engine envelope. `getRaw` preserves the stored bytes, including JSON number spellings. Ordinary JavaScript JSON decoding can round large numbers.
- Use `db.blame("guide", {branch: "agent", rev: 3})` to [trace current top-level JSON fields](../../docs/branches.md#field-provenance). Check each field’s `truncated` flag and nullable `commit` when history has been pruned.
- Call `history(id)` and `restore(id, rev, {branch, ifHead})` to append an earlier value. Reads accept one of `branch`, `snapshot` or `commit`. Use `branches()` for non-active heads. A commit is distinct from a revision.
- Use [`getMany`](../../docs/branches.md#reading-keys-across-branches) to read multiple branch heads in one CLI process or WASM call. Pass `db.getMany(["guide", "api"], {branches: ["main", "agent"]})` for list order or `db.getMany(["guide"], {branchesPrefix: "ag", limit: 10})` for UTF-8 byte order. Lists take up to 256 distinct strings without commas. The limit counts rows, including misses. Check `row.found` before using `row.kind` and its `doc`, `text` or `base64` field. Use `db.execute(["get-many", "--branches", "main", "--keys", "guide"])` for NDJSON bytes with exact number spellings.
- With Blood 0.0.28 builds, use `db.search({text: "ERR_CORRUPT"}, {at: 3})` for BM25 or `db.search({text: "guide", vector: [1, 0]}, {snapshot: "base", prefix: "notes/", limit: 5})` for hybrid RRF (k = 60). Both drivers return `{commit, hits}`. [Channel ranks and scores](../../docs/query-engine.md#text-and-hybrid-search) are nullable. Use one of `at`, `rev`, `branch`, `snapshot` or `commit`. Only the hybrid form requires memory.
- Add `where: ["meta.priority>=2", "tags~=guide"]` or one predicate string to `search`, `context`, `searchDiff`, `bisect` or `eval`. Predicates are AND-combined before ranking. To inspect the [per-hit calculation](../../docs/query-engine.md#explaining-a-ranking), pass `explain: true` to any search mode or context. Keep exact decimal operands inside predicate strings.
- `db.context({text: "draft", vectorId: "guide"}, {snapshot: "before", hops: 2, direction: "both", relation: "links", maxNodes: 32, maxEdges: 64})` reads ranked seeds, nodes and edges together. Supply text, an embedding in `vector`, a stored `vectorId` or a combination of text with one vector source. Both backends use the same [graph rules and limits](../../docs/memory.md#graph-context-in-one-call). Check `truncated` and each node’s `found` field before reading payloads.
- Use `db.review("agent", {into: "main", protect: ["policy/"]})` to inspect the branch. Pass `only: ["guide"]` or `exclude: ["guide"]` to both `previewMerge` and `merge`. Supply literal IDs such as `only: ["--preview"]` without CLI escaping. See [selection semantics](../../docs/branches.md#review-and-selective-merge).
- For [retrieval regression](../../docs/query-engine.md#retrieval-regression), use `db.searchDiff("snapshot:before", "branch:agent", {text: "draft"})`, `db.bisect({text: "draft"}, {branch: "agent", expect: "guide", top: 5})` and `db.eval([{id: "q", text: "draft", relevant: ["guide"]}], {compare: ["snapshot:before", "branch:agent"]})`. Both backends take inline queries. With `failOnRegression: true`, a regression throws `BloodDBError` with the report under `details.report`.
- `putVector` and `search` accept arrays, `Float32Array` or packed little-endian f32 bytes. `search` also accepts a vector ID. Use `putEdge(from, relation, to, properties, options)` or include an edge in a batch. In CLI mode edge properties are passed via argv. Prefer batches for long values.
- `BloodDBError` carries `code`, `status` and `details`. Re-review after `ERR_HEAD_CHANGED`. Inspect the file after a timeout, output limit or I/O error. A write may have succeeded. Neither backend automatically retries. Use low-level `execute`, `json` and `rows` only with trusted argument arrays, as CLI commands may access additional files.

See [API types](blooddb.d.ts), [backend parity tests](../../tests/node_sdk.test.mjs) and the [compile-time checks](../../tests/node_sdk.types.mts).

## Change feed and branch bundles

Both drivers return mutation rows followed by one cursor summary. Limit counts commits. Keep the same branch and prefix on resume, including when a page has zero matching events.

```js
const page = db.changes({branch: "main", since: 0, prefix: "note/", limit: 10});
const summary = page.at(-1);
if (summary && "cursor" in summary) console.log(summary.cursor, summary.more);

const bytes = db.bundleCreate("draft", {base: "main"});
const info = peer.bundleInspect(bytes);
const options = {branch: "main", createBranch: "proposal", ifHead: info.base.commit};
console.log(peer.bundleApply(bytes, {...options, dryRun: true}));
```

Here `peer` is a second database at the [matching base](../../docs/branches.md#branch-delta-bundles). Keep the bundle as a `Uint8Array`. After approval call `peer.bundleApply(bytes, options)` and review the proposal before merging. For continuous reads use `blooddb changes DB --follow`. For an agent use the [standalone MCP server](../../mcp/README.md), which accepts inline bundles.

## Merge gates

The CLI and WASM drivers share [merge gates](../../docs/branches.md#merge-gates). Each repeatable option accepts a string or an array of 1–16 strings.

```js
const gates = {jsonFields: true, assertions: ["booking/:arrival<@departure"],
  uniqueRelations: "tier", disjointRelations: "approved,rejected",
  noDanglingEdges: true, atomicPrefixes: ["policy/"]};
const report = db.review("agent-travel", {into: "main", ...gates, overlapThreshold: 0.95});
const plan = db.previewMerge("agent-travel", {branch: "main", ...gates});
console.log(report.semantic_overlaps, plan.invariant_violations, plan.ontology_violations);
```

After approval, pass the same options to `db.merge` with `ifHead: plan.ours` and `ifSource: plan.theirs`. A refused apply raises `BloodDBError` with code `ERR_INVARIANT` and the violation arrays in `details`. The overlap threshold belongs only to review.

### Retrieval gates

```js
const options = {evalSuite: [{id: "q", text: "setup", relevant: ["guide"], k: 3}]};
const review = db.review("draft", options);
const plan = db.previewMerge("draft", options);
console.log(plan.verdict, plan.retrieval.aggregate, plan.retrieval.query_drops);
```

Both CLI and WASM drivers pass the inline suite to the [candidate evaluation](../../docs/branches.md#retrieval-gates). After approval, repeat `...options` on `db.merge` with `ifHead: plan.ours` and `ifSource: plan.theirs`. A regression throws `BloodDBError` with code `ERR_INVARIANT` and the report in `details.retrieval`.
