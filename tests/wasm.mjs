import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import {createBloodDB} from "../bindings/wasm/volume.mjs";

const module = await WebAssembly.compile(readFileSync("build/blooddb.wasm"));
const db = await createBloodDB(module);
assert.equal(db.json(["init"]).latest_rev, 0);
db.json(["put", "task", '{"n":1.2300}']);
db.json(["snapshot", "create", "base"]);
db.json(["branch", "create", "agent"]);
db.json(["put", "task", "--type", "text", "--stdin", "--branch", "agent"], "Кофе 🌍");
assert.equal(db.json(["merge", "agent"]).changes, 1);
assert.equal(db.json(["get", "task"]).text, "Кофе 🌍");
assert.equal(db.json(["get", "task", "--snapshot", "base"]).doc.n, 1.23);
assert.equal(db.json(["diff", "snapshot:base", "@"]).count, 1);
const binary = Uint8Array.from({length: 190000}, (_, i) => (i * 3) & 255);
db.json(["put", "bin", "--type", "bytes", "--stdin"], binary);
assert.deepEqual(db.execute(["get", "bin", "--raw"]), binary);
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
  assert.equal(JSON.parse(native("verify")).latest_rev, 1204);
  assert.equal(native("get", "task", "--snapshot", "base", "--raw").toString(), '{"n":1.2300}');
  assert.deepEqual(new Uint8Array(native("get", "bin", "--raw")), binary);
  native("put", "native", "--type", "text", "Hello from arm64");
  const second = await createBloodDB(module, readFileSync(path));
  assert.equal(second.json(["verify"]).latest_rev, 1205);
  assert.equal(second.json(["get", "native"]).text, "Hello from arm64");
  assert.throws(() => db.json(["get", "native"]), {code: "ERR_NOT_FOUND"});
  for (let i = 0; i < 500; i++) assert.equal(second.json(["get", "entry-" + i]).doc.i, i);
  console.log("PASS WASM memory volume, native interchange, CoW and 500 lookups");
} finally {
  rmSync(dir, {recursive: true, force: true});
}
