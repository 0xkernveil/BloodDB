// make test-node-types uses only the ES2022 standard library.
import {openCli, openWasm, type Database, type Edit, type Row} from "../bindings/node/blooddb.mjs";

function exercise(db: Database) {
  const bundle = db.bundleCreate("agent", {base: "commit:0"});
  db.bundleInspect(bundle).base.sha256.toUpperCase();
  db.bundleApply(bundle, {ifHead: 0, dryRun: true, createBranch: "trial"}).count.toFixed();
  for (const item of db.changes({since: 0, limit: 1})) {
    if ("cursor" in item) item.cursor.toFixed();
    else item.key.toUpperCase();
  }
  const gates = {evalSuite: [{id: "q", text: "guide", relevant: ["a"]}], assertions: ["booking/:arrival<@departure"], uniqueRelations: "tier",
    disjointRelations: ["approved,rejected"], noDanglingEdges: true, atomicPrefixes: "policy/"};
  const gated = db.review("agent", {...gates, overlapThreshold: 0.95, jsonFields: true});
  gated.retrieval?.query_drops[0].delta_mrr.toFixed();
  gated.semantic_overlaps?.[0].cosine.toFixed();
  gated.invariant_violations?.[0].rule.toUpperCase();
  const plan = db.previewMerge("agent", gates);
  for (const issue of plan.ontology_violations ?? []) {
    if (issue.kind === "unique_relation") issue.targets.join(",");
  }
  db.merge("agent", {...gates, ifHead: plan.ours, ifSource: plan.theirs});
  // @ts-expect-error Overlap warnings belong to review.
  db.previewMerge("agent", {overlapThreshold: 1});
  // @ts-expect-error Select only one filter.
  db.review("agent", {only: ["x"], exclude: ["y"]});
  const branch = db.branch("agent", {snapshot: "before"});
  const edits: Edit[] = [
    {op: "put", id: "guide", doc: {tags: ["first"], active: true}},
    {op: "vector", id: "guide", vector: [1, 0]},
    {op: "edge", from: "guide", relation: "links", to: "api"}
  ];
  db.batchAtomic(edits, {branch: "agent", ifHead: branch.commit});
  const result: Row = db.get("guide", {branch: "agent"});
  if (result.type === "bytes") result.base64.toLowerCase();
  if (result.type === "text") result.text.toLowerCase();
  for (const row of db.getMany(["guide", "meta"], {branches: ["main", "release-a"] as const})) {
    row.commit.toFixed();
    if (row.found) {
      row.rev.toFixed();
      if (row.kind === "text") row.text.toLowerCase();
      if (row.kind === "json") Object.keys(row.doc);
      if (row.kind === "bytes") row.base64.toLowerCase();
    } else {
      // @ts-expect-error A miss has no revision or payload.
      row.rev.toFixed();
    }
  }
  db.getMany(["meta"], {branchesPrefix: "run-", limit: 3});
  // @ts-expect-error A branch selector is required.
  db.getMany(["meta"], {limit: 1});
  // @ts-expect-error The branch selectors are mutually exclusive.
  db.getMany(["meta"], {branches: ["main"], branchesPrefix: "m"});
  // @ts-expect-error A list of keys is required.
  db.getMany("meta", {branches: ["main"]});
  db.search({text: "first", vector: [1, 0]}, {at: 1}).hits[0].text_score?.toFixed();
  // @ts-expect-error Revision and snapshot are exclusive.
  db.search({text: "first"}, {at: 1, snapshot: "before"});
  db.blame("guide", {branch: "agent", rev: 1}).fields[0].commit?.toFixed();
  const scoped = {where: ["active=true", "tags~=first"], explain: true, snapshot: "before"} as const;
  db.search("guide", scoped).hits[0].explain?.cosine?.toFixed();
  db.search({text: "first"}, scoped).hits[0].explain?.bm25?.terms[0].contribution.toFixed();
  const context = db.context({text: "first", vectorId: "guide"}, {...scoped, hops: 2, direction: "both"});
  for (const node of context.nodes) {
    if (node.found && node.type === "json") Object.keys(node.doc);
    if (node.found && node.type === "text") node.text.toLowerCase();
    if (node.found && node.type === "bytes") node.base64.toLowerCase();
  }
  db.context({vector: [1, 0]}, {rev: 2, where: "active?", maxNodes: 10, maxEdges: 12});
  db.searchDiff("rev:1", "rev:2", {text: "tag"}, {where: ["tags~=first"]});
  db.bisect({text: "tag"}, {where: "active?", expect: "doc", top: 3});
  db.eval([{text: "tag", id: "q", relevant: ["doc"]}], {compare: ["rev:1", "rev:2"], where: "active?"});
  // @ts-expect-error Context needs at least one retrieval channel.
  db.context({});
  // @ts-expect-error Only one source of vector coordinates is allowed.
  db.context({vector: [1], vectorId: "key"});
  // @ts-expect-error Prefix filters are strings.
  db.search([1], {where: [true]});
  // @ts-expect-error A historical search cannot mix revision and snapshot.
  db.search("guide", {rev: 1, snapshot: "before"});
  // @ts-expect-error Direction is a closed union.
  db.context({text: "first"}, {direction: "any"});
  db.review("agent", {protect: ["a"]}).documents.conflicts[0]?.fields.join(",");
  db.searchDiff("rev:1", "branch:agent", {text: "first"}).results[0]?.rank_delta?.toFixed();
  const trace = db.bisect({text: "a"}, {top: 1, expect: "a"});
  trace.culprit_changes?.edges.deleted.join(",");
  trace.culprit_commit?.toFixed();
  trace.transitions[0]?.from_commit.toFixed();
  trace.transitions[0]?.to_commit.toFixed();
  db.eval([{text: "a", id: "q", relevant: ["a"]}], {compare: ["rev:1", "rev:2"]}).aggregate.delta_ndcg.toFixed();
  db.previewMerge("agent", {only: ["guide"]});
  // @ts-expect-error Selection modes are mutually exclusive.
  db.previewMerge("agent", {only: ["guide"], exclude: ["a"]});
  const delta = db.diff("main", "agent", {values: true});
  const review = db.previewMerge("agent", {branch: "main", jsonFields: true});
  if (delta.from !== review.ours || delta.to !== review.theirs) throw new Error("Repeat review");
  if (!review.conflicts.length) db.merge("agent", {branch: "main", ifHead: review.ours, ifSource: review.theirs, jsonFields: true});
  // @ts-expect-error Cannot combine read views.
  db.get("guide", {branch: "main", snapshot: "before"});
  // @ts-expect-error Both reviewed heads are required.
  db.merge("agent", {ifHead: review.ours});
  // @ts-expect-error Invalid payload combination.
  db.batchAtomic([{op: "put", id: "guide", text: "x", doc: {x: 1}}]);
}

const file = openCli("example.bdb");
const memory = await openWasm();
await openWasm({module: new Uint8Array(8)});
await openWasm({module: new ArrayBuffer(8)});
// @ts-expect-error A path string is neither a compiled module nor bytes.
await openWasm({module: "blooddb.wasm"});
const copy = await openWasm({image: memory.image()});
exercise(file);
exercise(copy);
// @ts-expect-error Only the WASM volume can export an image.
file.image();
