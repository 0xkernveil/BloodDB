// Compile with tsc --strict --noEmit --module NodeNext --target ES2022 tests/node_sdk.types.mts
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
  const review = db.previewMerge("agent", {jsonFields: true});
  if (!review.conflicts.length) db.merge("agent", {ifHead: review.ours, ifSource: review.theirs, jsonFields: true});
  // @ts-expect-error Cannot combine read views.
  db.get("guide", {branch: "main", snapshot: "before"});
  // @ts-expect-error Both reviewed heads are required.
  db.merge("agent", {ifHead: review.ours});
  // @ts-expect-error Invalid payload combination.
  db.batchAtomic([{op: "put", id: "guide", text: "x", doc: {x: 1}}]);
}

const file = openCli("example.bdb");
const memory = await openWasm();
const copy = await openWasm({image: memory.image()});
exercise(file);
exercise(copy);
// @ts-expect-error Only the WASM volume can export an image.
file.image();
