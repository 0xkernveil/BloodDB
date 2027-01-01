import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import {createBloodDB} from "../bindings/wasm/volume.mjs";

const module = await WebAssembly.compile(readFileSync("build/blooddb.wasm"));
assert.deepEqual(WebAssembly.Module.imports(module).map(x => x.module + "." + x.name).sort(),
  ["input", "output", "random", "read", "size", "write"].map(s => "env.bdb_" + s));
const db = await createBloodDB(module);
assert.equal(db.json(["init"]).latest_rev, 0);
db.json(["put", "task", '{"n":1.2300}']);
db.json(["snapshot", "create", "base"]);
db.json(["branch", "create", "agent"]);
db.json(["put", "task", "--type", "text", "--stdin", "--branch", "agent"], "Coffee 🌍");
const patch = db.execute(["bundle-create", "agent"]);
assert.equal(db.json(["bundle-inspect"], patch).ops.text, 1);
const copy = await createBloodDB(module, db.image());
copy.json(["bundle-apply", "--create-branch", "trial"], patch);
assert.equal(copy.json(["get", "task", "--branch", "trial"]).text, "Coffee 🌍");
assert.equal(copy.rows(["changes", "--branch", "trial", "--since", "1"])[0].kind, "text");
assert.throws(() => copy.json(["bundle-apply", "--create-branch", "trial"], patch));
assert.equal(copy.json(["verify"]).ok, true);
const many = ["get-many", "--branches", "main,agent", "--keys", "task,missing"];
assert.equal(db.rows(many).length, 4);
assert.match(new TextDecoder().decode(db.execute(many)), /"doc":\{"n":1\.2300\}/);
for (const args of [
  ["--branches", "ma\0in", "--keys", "task"],
  ["--branches-prefix", "a\0", "--keys", "task"],
  ["--branches", "main", "--keys", "a\0b"]
]) assert.throws(() => db.execute(["get-many", ...args]), {code: "ERR_INVALID_ARG", status: 2});
assert.equal(db.json(["merge", "agent"]).changes, 1);
assert.equal(db.json(["get", "task"]).text, "Coffee 🌍");
assert.equal(db.json(["get", "task", "--snapshot", "base"]).doc.n, 1.23);
assert.equal(db.json(["diff", "snapshot:base", "@"]).count, 1);
const binary = Uint8Array.from({length: 190000}, (_, i) => (i * 3) & 255);
db.json(["put", "bin", "--type", "bytes", "--stdin"], binary);
assert.deepEqual(db.execute(["get", "bin", "--raw"]), binary);
assert.throws(() => db.execute(["put", "item", "--type", "text", "--stdin"], "\udfff"), TypeError);
const before = db.image();
assert.throws(() => db.json(["batch", "--atomic"], '{"op":"delete","id":"task"}\n!'), {code:"ERR_INVALID_JSON"});
assert.deepEqual(db.image(), before);
const batch = Array.from({length: 1200}, (_, i) => JSON.stringify({op:"put",id:"entry-" + i,doc:{i}}));
assert.equal(db.rows(["batch", "--atomic"], batch.join("\n")).length, 1200);
assert.equal(db.rows(["scan", "--prefix", "entry-11"]).length, 111);
assert.equal(db.json(["verify"]).latest_rev, 1204);
const dir = mkdtempSync(join(tmpdir(), "blooddb-"));
try {
  const path = join(dir, "memory.bdb");
  writeFileSync(path, db.image());
  const native = (op, ...args) => execFileSync(resolve("build/blooddb"), [op, path, ...args]);
  assert.deepEqual(new Uint8Array(native(...many)), db.execute(many));
  assert.equal(JSON.parse(native("verify")).latest_rev, 1204);
  assert.equal(native("get", "task", "--snapshot", "base", "--raw").toString(), '{"n":1.2300}');
  assert.deepEqual(new Uint8Array(native("get", "bin", "--raw")), binary);
  native("put", "native", "--type", "text", "Hello from arm64");
  const second = await createBloodDB(module, readFileSync(path));
  assert.equal(second.json(["verify"]).latest_rev, 1205);
  assert.equal(second.json(["get", "native"]).text, "Hello from arm64");
  assert.throws(() => db.json(["get", "native"]), {code: "ERR_NOT_FOUND"});
  for (let i = 0; i < 500; i++) assert.equal(second.json(["get", "entry-" + i]).doc.i, i);
  // Cover two full SIMD groups and a three-component tail. Rejected
  // packed inputs must leave the image unchanged even when a prior lane
  // holds a valid subnormal component.
  const bits = await createBloodDB(module);
  bits.json(["init", "--memory"]);
  const untouched = bits.image();
  const packed = new Uint8Array(35 * 4);
  const words = new DataView(packed.buffer);
  for (let i = 0; i < packed.length; i += 4) words.setUint32(i, 0x80000000, true);
  const writeVector = () => bits.json(["vector", "put", "probe", "--f32le"], packed);
  assert.throws(writeVector, {code: "ERR_INVALID_VECTOR"});
  words.setUint32(0, 1, true);
  for (const pos of [1, 4, 9, 15, 16, 29, 31, 32, 34]) {
    for (const bad of [0x7f800000, 0xff800000, 0x7f800001, 0xffc00001]) {
      words.setUint32(4 * pos, bad, true);
      assert.throws(writeVector, {code: "ERR_INVALID_VECTOR"});
    }
    words.setUint32(4 * pos, 0, true);
  }
  assert.deepEqual(bits.image(), untouched);
  writeVector();
  assert.equal(bits.json(["vector", "search", "--f32le"], packed).hits[0].score, 1);
  assert.equal(bits.json(["verify"]).latest_rev, 1);

  const mem = await createBloodDB(module);
  mem.json(["init", "--memory"]);
  const rows = [
    {op:"put", id:"a", doc:{value:1, title:"blooddb_exec"}},
    {op:"vector", id:"a", vector:[1, 2, 3, 4, 5]},
    {op:"vector", id:"b", vector:[-2, -4, -6, -8, -10]},
    {op:"edge", from:"a", relation:"refers", to:"b", doc:{count:1}}
  ];
  assert.equal(mem.rows(["batch", "--atomic"], rows.map(r => JSON.stringify(r)).join("\n")).length, 4);
  mem.json(["snapshot", "create", "vectors"]);
  const search = ["search", "--id", "a"];
  const hits = mem.json(["vector", ...search]);
  assert.deepEqual(hits.hits.map(h => h.score), [1, -1]);
  assert.equal(mem.rows(["scan", "--keys", "--prefix", "@vector/"]).length, 2);
  assert.throws(() => mem.json(["vector", "put", "bad", "[0,0]"]), {code:"ERR_INVALID_VECTOR"});
  writeFileSync(path, mem.image());
  assert.deepEqual(JSON.parse(native("vector", ...search)), hits);
  const hybrid = ["search", "--text", "BLOODDB_EXEC", "--vector", "[1,2,3,4,5]", "--snapshot", "vectors"];
  const ranked = mem.json(hybrid);
  const suite = JSON.stringify({id: "q", text: "missing", vector: [1e19, 0, 0, 0, 0], relevant: ["a"], k: 1});
  const metrics = mem.json(["eval", "--suite-stdin", "--compare", "snapshot:vectors", "branch:main"], suite);
  assert.equal(metrics.aggregate.to.recall, 1);
  assert.equal(ranked.hits[0].score, 2 / 61);
  assert.deepEqual(JSON.parse(native(...hybrid)), ranked);
  assert.equal(JSON.parse(native("edge", "list", "b", "--incoming")).from, "a");
  const pristine = mem.image();
  const commands = [
    ["blame", "a", "--snapshot", "vectors"],
    [...hybrid, "--where", "value>=1", "--where", "title?", "--explain"],
    ["vector", ...search, "--rev", "3", "--where", "value=1", "--explain"],
    ["context", "--id", "a", "--text", "blooddb_exec", "--hops", "2", "--direction", "both", "--explain"],
    ["context", "--text", "blooddb_exec", "--where", "value=1", "--snapshot", "vectors"],
    ["search-diff", "--text", "blooddb_exec", "--from", "rev:1", "--to", "rev:4", "--where", "value?"],
    ["bisect", "--text", "blooddb_exec", "--expect", "a", "--top", "1", "--where", "value<2"]
  ];
  for (const argv of commands) assert.deepEqual(JSON.parse(native(...argv)), mem.json(argv));
  const graph = mem.json(commands.find(args => args[0] === "context"));
  assert.equal(graph.edges[0].properties.count, 1);
  assert.equal(graph.nodes[1].found, false);
  assert.equal(mem.json(commands.find(args => args[0] === "context" && args.includes("--where"))).edges.length, 0);
  assert.equal(mem.json([...hybrid, "--where", "value=1.00"]).hits.length, 1);
  assert.throws(() => mem.json([...hybrid, "--where", "value==1"]), {code: "ERR_INVALID_ARG"});
  assert.deepEqual(mem.image(), pristine);
  native("vector", "delete", "b");
  const fresh = await createBloodDB(module, readFileSync(path));
  assert.equal(fresh.json(["vector", ...search]).hits.length, 1);
  assert.deepEqual(fresh.json(["vector", ...search, "--snapshot", "vectors"]), hits);
  assert.equal(fresh.json(["verify"]).latest_rev, 5);
  console.log("PASS WASM memory volume, native interchange, CoW, 500 lookups, vectors and edges");
} finally {
  rmSync(dir, {recursive: true, force: true});
}

const guarded = await createBloodDB(module);
guarded.json(["init", "--memory"]);
guarded.json(["branch", "create", "proposed"]);
guarded.json(["put", "booking/101", '{"start":18,"end":15}', "--branch", "proposed"]);
guarded.json(["edge", "add", "x", "tier", "free", "--branch", "proposed"]);
guarded.json(["edge", "add", "x", "tier", "enterprise"]);
const image = guarded.image();
const gates = ["proposed", "--assert", "booking/:start<@end", "--unique-relation", "tier"];
assert.equal(guarded.json(["review", ...gates]).ready, false);
assert.equal(guarded.json(["merge", ...gates, "--dry-run"]).ontology_violations.length, 1);
assert.throws(() => guarded.json(["merge", ...gates]), {code: "ERR_INVARIANT", status: 5});
assert.throws(() => guarded.json(["merge", "proposed", "--assert", "x?\0"]), {code: "ERR_INVALID_ARG"});
assert.deepEqual(guarded.image(), image);
