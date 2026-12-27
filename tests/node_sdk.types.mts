// make test-node-types uses only the ES2022 standard library.
import {openCli, openWasm, type Database, type Edit, type Row} from "../bindings/node/blooddb.mjs";

function exercise(db: Database) {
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
