import assert from "node:assert/strict";
import {mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import test from "node:test";
import {BloodDBError, fromVolume, openCli, openWasm} from "../bindings/node/blooddb.mjs";
import {createBloodDB} from "../bindings/wasm/volume.mjs";

const module = await WebAssembly.compile(readFileSync(new URL("../build/blooddb.wasm", import.meta.url)));
const decode = bytes => new TextDecoder().decode(bytes);

function tempFile(t) {
  const dir = mkdtempSync(join(tmpdir(), "blooddb-sdk-"));
  t.after(() => rmSync(dir, {recursive: true, force: true}));
  return join(dir, "agent's notes ; test.bdb");
}

function error(code, status) {
  return e => e instanceof BloodDBError && e.code === code && e.details.code === code && e.status === status;
}

for (const backend of ["cli", "wasm"]) {
  async function fresh(t, memory = false) {
    const db = backend === "cli" ? openCli(tempFile(t)) : await openWasm({module});
    assert.equal(db.backend, backend);
    assert.deepEqual(db.init({memory}), {latest_rev: 0});
    assert.equal(db.status().memory, memory);
    return db;
  }

  test(backend + " / sealed bundle between volumes", async t => {
    const db = await fresh(t, true), target = await fresh(t, true);
    db.branch("dev");
    db.put("blob", new Uint8Array([0,255]), {branch:"dev"});
    const bytes = db.bundleCreate("dev");
    assert.equal(target.bundleInspect(bytes).ops.bytes, 1);
    target.bundleApply(bytes, {ifHead:0, createBranch:"review"});
    assert.deepEqual([...target.getRaw("blob", {branch:"review"})], [0,255]);
    assert.equal(target.verify().ok, true);
    bytes[10] ^= 1;
    assert.throws(() => target.bundleApply(bytes));
  });

  test(backend + " / changes resume on a branch", async t => {
    const db = await fresh(t, true);
    db.branch("dev");
    db.put("hidden", "main");
    db.batchAtomic([{op:"put", id:"a", text:"one"}, {op:"vector", id:"a", vector:[1]}], {branch:"dev"});
    db.delete("a", {branch:"dev"});
    const page = db.changes({branch:"dev", limit:1});
    assert.equal(page.length, 3);
    assert.equal(page[1].kind, "vector");
    assert.equal(db.changes({branch:"dev", since:page[2].cursor, prefix:"a"})[0].deleted, true);
  });

  test(backend + " / reject malformed string input before encoding stdin", async t => {
    const db = await fresh(t);
    const before = db.status();
    const args = ["put", "item", "--type", "text", "--stdin"];
    assert.throws(() => db.execute(args, "\ud800"), TypeError);
    assert.deepEqual(db.status(), before);
    db.execute(args, "a\0\ud83d\ude00");
    assert.equal(db.get("item").text, "a\0\ud83d\ude00");
  });

  test(backend + " / retrieval gate checks the selected candidate", async t => {
    const db = await fresh(t);
    db.put("a", "needle");
    db.branch("agent");
    db.put("a", "changed", {branch: "agent"});
    const options = {evalSuite: [{id: "q", text: "needle", relevant: ["a"]}]};
    assert.equal(db.review("agent", options).verdict, "BLOCKED");
    const plan = db.previewMerge("agent", options);
    assert.equal(plan.retrieval.aggregate.delta_mrr, -1);
    assert.throws(() => db.merge("agent", {...options, ifHead: plan.ours, ifSource: plan.theirs}),
      error("ERR_INVARIANT", 5));
    assert.equal(db.get("a").text, "needle");
  });

  test(backend + " / stale heads preserve diagnostics with a large unread eval suite", async t => {
    const db = await fresh(t, true);
    db.put("a", "needle");
    db.branch("agent");
    db.put("a", "changed", {branch: "agent"});
    const {ours, theirs} = db.previewMerge("agent");
    // Larger than the stdin pipe. Head checks can reject the merge before reading it.
    const vector = Array(16384).fill(1);
    const evalSuite = Array.from({length: 12}, (_, i) => ({id: String(i), text: "needle", vector, relevant: ["a"]}));
    for (const [ifHead, ifSource, actual] of [[0, theirs, ours], [ours, 0, theirs]]) {
      assert.throws(() => db.merge("agent", {ifHead, ifSource, evalSuite}), e =>
        error("ERR_HEAD_CHANGED", 5)(e) && e.details.actual === actual);
    }
    assert.equal(db.status().commit, ours);
  });

  test(backend + " / candidate gates across review, preview and guarded apply", async t => {
    const db = await fresh(t, true);
    db.put("booking/101", {a: 10, b: 20});
    db.branch("agent");
    db.put("booking/101", {a: 18, b: 20});
    db.putVector("main", [1, 0]);
    db.batchAtomic([
      {op: "vector", id: "agent", vector: [1, 0]},
      {op: "put", id: "booking/101", doc: {a: 10, b: 15}},
      {op: "edge", from: "agent", relation: "r", to: "other"}
    ], {branch: "agent"});
    const gates = {jsonFields: true, assertions: ["booking/:a<@b"], atomicPrefixes: "--dry-run",
      uniqueRelations: ["r"], disjointRelations: "r,s", noDanglingEdges: true};
    const review = db.review("agent", {...gates, overlapThreshold: 0.9});
    assert.equal(review.ready, false);
    assert.equal(review.semantic_overlaps[0].ours_id, "main");
    assert.equal(review.ontology_violations[0].missing, "both");
    const plan = db.previewMerge("agent", gates);
    assert.deepEqual(plan.invariant_violations, review.invariant_violations);
    assert.throws(() => db.merge("agent", {...gates, ifHead: plan.ours, ifSource: plan.theirs}), error("ERR_INVARIANT", 5));
    assert.equal(db.status().commit, plan.ours);
    assert.equal(db.review("agent", {...gates, only: ["@vector/agent"]}).ready, true);
    assert.equal(db.previewMerge("agent", {...gates, atomicPrefixes: "booking/"}).conflicts.length, 1);
    for (const opts of [{assertions: "x\0?"}, {uniqueRelations: Array(17).fill("a")}, {overlapThreshold: NaN},
      {overlapThreshold: true}, {noDanglingEdges: "yes"}]) assert.throws(() => db.review("agent", opts));
  });

  test(backend + " / review, retrieval regression and selective merge", async t => {
    const db = await fresh(t, true);
    db.put("d", "hit");
    db.branch("agent");
    db.put("d", "miss", {branch: "agent"});
    const compare = ["branch:main", "branch:agent"];
    const review = db.review("agent", {protect: ["d"]});
    assert.equal(review.verdict, "BLOCKED");
    assert.equal(db.searchDiff(...compare, {text: "hit", vector: [1]}).summary.exited, 1);
    assert.equal(db.bisect({text: "hit"}, {top: 1, expect: "d", branch: "agent"}).culprit_rev, 2);
    const queries = [{id: "q", text: "hit", relevant: ["d"]}];
    assert.equal(db.eval(queries, {compare}).aggregate.delta_recall, -1);
    assert.equal(db.eval([{...queries[0], vector: [1e19]}], {compare}).aggregate.delta_recall, -1);
    assert.equal(db.previewMerge("agent", {only: ["--preview"]}).changes, 0);
    assert.equal(db.previewMerge("agent", {exclude: ["--dry-run"]}).changes, 1);
    assert.throws(() => db.eval(queries, {compare, failOnRegression: true}), error("ERR_REGRESSION", 1));
    if (backend === "wasm") {
      assert.throws(() => db.execute(["eval", "--suite", "file", "--compare", ...compare]), error("ERR_INVALID_ARG", 2));
    }
    assert.throws(() => db.previewMerge("agent", {only: ["d"], exclude: ["z"]}), TypeError);
    const preview = db.previewMerge("agent", {exclude: ["other"]});
    db.merge("agent", {only: ["d"], ifHead: preview.ours, ifSource: preview.theirs});
    assert.equal(db.get("d").text, "miss");
  });

  test(backend + " / getMany pins heads, preserves key order and distinguishes misses", async t => {
    const db = await fresh(t);
    const raw = '{"n":1.2300, "max":9223372036854775807}';
    db.execute(["put", "meta", "--stdin"], raw);
    db.put("doc/1", "line\n\0");
    db.branch("run-b");
    db.branch("run-a");
    db.batchAtomic([{op: "put", id: "meta", base64: "AP8="}, {op: "delete", id: "doc/1"}], {branch: "run-b"});
    const before = db.status();
    const results = db.getMany(["doc/1", "meta"], {branches: ["run-b", "main"]});
    assert.deepEqual(results, [
      {branch: "run-b", commit: 5, key: "doc/1", found: false},
      {branch: "run-b", commit: 5, key: "meta", found: true, rev: 3, kind: "bytes", base64: "AP8="},
      {branch: "main", commit: 2, key: "doc/1", found: true, rev: 2, kind: "text", text: "line\n\0"},
      {branch: "main", commit: 2, key: "meta", found: true, rev: 1, kind: "json", doc: JSON.parse(raw)}
    ]);
    assert.ok(decode(db.execute(["get-many", "--keys", "meta", "--branches", "main"])).includes(raw));
    const limited = db.getMany(["doc/1", "meta"], {branchesPrefix: "run-", limit: 3});
    assert.deepEqual(limited.map(r => [r.branch, r.key]), [["run-a", "doc/1"], ["run-a", "meta"], ["run-b", "doc/1"]]);
    assert.deepEqual(db.getMany(["meta"], {branchesPrefix: "none"}), []);
    assert.throws(() => db.getMany(["meta"], {branches: ["main", "unknown"], limit: 1}), error("ERR_NOT_FOUND", 3));
    assert.throws(() => db.getMany(["meta"], {branchesPrefix: "", limit: 65537}), error("ERR_LIMIT_EXCEEDED", 2));
    assert.deepEqual(db.status(), before);
  });

  test(backend + " / BM25 and hybrid search use one view", async t => {
    const db = await fresh(t, true);
    db.put("a", {title: "ERR_CORRUPT"});
    db.putVector("a", [0, 1]);
    db.snapshot("before");
    db.branch("draft");
    db.put("a", "changed", {branch: "draft"});
    assert.deepEqual(db.search({text: "err_corrupt"}, {branch: "draft"}).hits, []);
    const query = {text: "err_corrupt", vector: [0, 1]};
    const hit = db.search(query, {snapshot: "before"}).hits[0];
    assert.equal(hit.score, 2/61);
    assert.equal(hit.vector_score, 1);
    assert.equal(db.search(query, {at: 1}).hits[0].vector_rank, null);
    assert.throws(() => db.search(query, {at: 1, branch: "draft"}), TypeError);
  });

  test(backend + " / scoped explanations, graph context and retrieval regression", async t => {
    const db = await fresh(t, true);
    db.batchAtomic([
      {op: "vector", id: "a", vector: [1, 0]},
      {op: "put", id: "a", doc: {text: "hit", meta: {n: 2}, tags: ["red"]}},
      {op: "put", id: "b", doc: {text: "next", meta: {n: 3}, tags: ["red"]}},
      {op: "edge", from: "a", relation: "link", to: "b", doc: {active: true}},
      {op: "edge", from: "b", relation: "link", to: "a"}
    ]);
    db.snapshot("base");
    db.put("a", {text: "hit", meta: {n: 0}, tags: ["red"]});
    const before = db.status();
    const where = ["meta.n>=2", "tags~=red"];
    assert.deepEqual(db.blame("a").fields.map(f => [f.field, f.rev]), [["meta", 6], ["tags", 2], ["text", 2]]);
    assert.equal(db.blame("a", {snapshot: "base", rev: 4}).rev, 2);
    const opts = {snapshot: "base", where, explain: true};
    const query = {text: "hit", vector: [1, 0]};
    const {hits} = db.search(query, opts);
    assert.equal(hits[0].explain.bm25.terms[0].tf, 1);
    assert.equal(hits[0].explain.cosine, 1);
    assert.equal(hits[0].explain.rrf.text, 1 / 61);
    assert.equal(db.search("a", {rev: 5, where: "meta.n=2", explain: true}).hits[0].explain.cosine, 1);
    assert.deepEqual(db.search(query, {where}).hits, []);
    const graph = db.context({text: "hit", vectorId: "a"},
      {...opts, relation: "link", direction: "both", maxNodes: 2, maxEdges: 2, hops: 2});
    assert.deepEqual(graph.seeds, hits);
    assert.deepEqual(graph.nodes.map(n => [n.id, n.hop]), [["a", 0], ["b", 1]]);
    assert.equal(graph.nodes[1].doc.text, "next");
    assert.equal(graph.edges.length, 2);
    assert.equal(graph.truncated, false);
    assert.equal(db.context({vector: new Float32Array([1, 0])}, {at: 4, limit: 1}).edges.length, 1);
    const compare = ["snapshot:base", "branch:main"];
    assert.equal(db.searchDiff(...compare, query, {where}).summary.exited, 1);
    assert.equal(db.bisect(query, {where, expect: "a", top: 1}).culprit_rev, 6);
    assert.ok(db.eval([{id: "q", text: "hit", relevant: ["a"]}], {compare, where}).regressed);
    for (const bad of [{where: []}, {where: [1]}, {where: Array(17).fill("a?")}, {where: "x".repeat(4097)},
      {explain: "yes"}, {rev: 4, at: 5}, {rev: 4, branch: "main"}]) {
      assert.throws(() => db.context(query, bad), TypeError);
    }
    assert.throws(() => db.context({}), TypeError);
    assert.throws(() => db.context({...query, vectorId: "a"}), TypeError);
    assert.throws(() => db.context(query, {where: "bad"}), error("ERR_INVALID_ARG", 2));
    assert.deepEqual(db.status(), before);
  });

  test(backend + " / review, guarded field merge and append-only restore", async t => {
    const db = await fresh(t);
    const task = {state: "queued", owner: "Jo"};
    const write = db.put("task", task, {ifHead: 0});
    const base = db.snapshot("base");
    assert.equal(db.snapshots()[0].commit, base.commit);
    const agent = db.branch("agent", {snapshot: "base"});
    db.put("task", {...task, owner: "Sam"}, {branch: "agent", ifHead: agent.commit});
    db.put("task", {...task, state: "done"}, {branch: "main", ifHead: base.commit});
    assert.deepEqual(db.get("task", {snapshot: "base"}).doc, task);
    assert.deepEqual(db.get("task", {commit: base.commit}).doc, task);
    assert.equal(db.diff("snapshot:base", "agent", {values: true}).changes[0].after.doc.owner, "Sam");
    assert.equal(db.diff("main", "agent", {prefix: "other/"}).count, 0);
    const conflict = db.previewMerge("agent");
    assert.equal(conflict.conflicts[0].id, "task");
    const reviewed = db.previewMerge("agent", {branch: "main", jsonFields: true});
    assert.deepEqual(reviewed.conflicts, []);
    const guards = {ifHead: reviewed.ours, ifSource: reviewed.theirs};
    assert.throws(() => db.merge("agent", guards), error("ERR_CONFLICT", 5));
    assert.throws(() => db.merge("agent", {...guards, ifHead: 0}), error("ERR_HEAD_CHANGED", 5));
    assert.throws(() => db.merge("agent", {...guards, ifSource: 0}), e =>
      error("ERR_HEAD_CHANGED", 5)(e) && e.details.actual === reviewed.theirs);
    const merged = db.merge("agent", {...guards, branch: "main", jsonFields: true});
    assert.equal(db.status().commit, merged.commit);
    assert.deepEqual(db.get("task").doc, {state: "done", owner: "Sam"});
    assert.equal(db.branches().length, 2);
    db.dropBranch("agent");
    assert.deepEqual(db.branches().map(b => b.name), ["main"]);
    db.delete("task", {ifHead: merged.commit});
    assert.throws(() => db.get("task"), error("ERR_NOT_FOUND", 3));
    assert.deepEqual(db.get("task", {rev: write.rev}).doc, task);
    assert.equal(db.restore("task", write.rev).restored_from_rev, write.rev);
    assert.deepEqual(db.history("task").map(r => r.op), ["put", "put", "put", "delete", "put"]);
    assert.deepEqual(db.get("task").doc, task);
    assert.ok(db.verify().ok);
  });

  test(backend + " / a source write between diff and preview invalidates review", async t => {
    const db = await fresh(t);
    const fork = db.branch("agent");
    db.put("task", "reviewed", {branch: "agent", ifHead: fork.commit});
    const delta = db.diff("main", "agent", {values: true});
    db.put("task", "unseen", {branch: "agent", ifHead: delta.to});
    const review = db.previewMerge("agent", {branch: "main", jsonFields: true});
    assert.deepEqual(review.conflicts, []);
    assert.equal(delta.from, review.ours);
    assert.notEqual(delta.to, review.theirs);
    assert.throws(() => {
      assert(delta.from === review.ours && delta.to === review.theirs, "Heads changed. Repeat the review.");
      db.merge("agent", {branch: "main", jsonFields: true, ifHead: review.ours, ifSource: review.theirs});
    }, /Heads changed/);
    assert.equal(db.status().commit, delta.from);
  });

  test(backend + " / exact bytes, multiline text, JSONL and command input", async t => {
    const db = await fresh(t);
    const text = "\ufeffHello, World\r\n🧬\0";
    db.put("--file", text);
    assert.equal(db.get("--file").text, text);
    if (backend === "wasm") {
      assert.throws(() => db.execute(["put", "--file", "--file", "/memory.bdb"]), error("ERR_INVALID_ARG", 2));
      assert.equal(db.get("--file").text, text);
    }
    const payload = Uint8Array.from({length: 192000}, (_, i) => (i * 3) & 255);
    db.put("binary", payload);
    assert.deepEqual(db.getRaw("binary"), payload);
    assert.equal(db.get("binary").base64, Buffer.from(payload).toString("base64"));
    db.put("empty", new Uint8Array());
    assert.equal(db.getRaw("empty").length, 0);
    const raw = '{"x":1.2300, "max":9223372036854775807}';
    db.execute(["put", "doc", "--stdin"], raw);
    assert.equal(decode(db.getRaw("doc")), raw);
    assert.equal(db.json(["get", "doc"]).doc.x, 1.23);
    assert.equal(db.rows(["scan"]).length, 4);
    assert.deepEqual(db.rows(["scan", "--prefix", "nothing"]), []);
    assert.throws(() => db.search([1]), error("ERR_MEMORY_DISABLED", 2));
    assert.equal(db.verify().latest_rev, 4);
  });

  test(backend + " / distinguish literal file-like names from file input", async t => {
    const db = await fresh(t);
    db.branch("--file");
    db.put("--file", "literal", {branch: "--file", ifHead: 0});
    assert.equal(db.get("--file", {branch: "--file"}).text, "literal");
    assert.throws(() => db.get("--file"), error("ERR_NOT_FOUND", 3));
    if (backend === "wasm") {
      for (const flags of [
        ["--branch", "--file", "--file", "/memory.bdb"],
        ["--file", "/memory.bdb", "--branch", "--file"]
      ]) {
        assert.throws(() => db.execute(["put", "--file", "--type", "bytes", ...flags]),
          error("ERR_INVALID_ARG", 2));
      }
    }
    assert.equal(db.verify().latest_rev, 1);
  });

  test(backend + " / atomic memory, negative cosine, branch-scoped graph and rollback", async t => {
    const db = await fresh(t, true);
    const input = [
      {op: "put", id: "guide", doc: {title: "Guide"}},
      {op: "vector", id: "guide", vector: [1, 0, 0]},
      {op: "vector", id: "api", vector: [-1, 0, 0]},
      {op: "edge", from: "guide", relation: "links", to: "api"}
    ];
    assert.equal(db.batchAtomic(input, {ifHead: 0}).length, 4);
    assert.equal(db.verify().transactions, 1);
    const base = db.snapshot("base");
    db.branch("draft", {from: "main"});
    assert.deepEqual(db.search("guide").hits.map(h => h.score), [1, -1]);
    const v = db.putVector("api", Float32Array.of(0, 1, 0), {branch: "draft", ifHead: base.commit});
    db.putEdge("guide", "links", "api", {label: "new"}, {branch: "draft", ifHead: v.commit});
    assert.equal(db.edges("api", {branch: "draft", incoming: true, relation: "links"})[0].properties.label, "new");
    assert.deepEqual(db.edges("guide", {snapshot: "base"})[0].properties, {});
    assert.deepEqual(db.edges("api"), []);
    const query = Uint8Array.of(0, 0, 0, 0, 0, 0, 128, 63, 0, 0, 0, 0);
    assert.equal(db.search(query, {branch: "draft", limit: 1}).hits[0].id, "api");
    assert.equal(db.search([0, 1, 0], {snapshot: "base", prefix: "api"}).hits[0].score, 0);
    db.putVector("packed", query);
    assert.equal(db.search("packed").hits[0].score, 1);
    const before = db.status();
    assert.throws(() => db.batchAtomic([
      {op: "delete", id: "guide"}, {op: "vector", id: "invalid", vector: [0, 0]}
    ]), e => error("ERR_INVALID_VECTOR", 2)(e) && e.details.line === 2);
    assert.deepEqual(db.status(), before);
    assert.equal(db.get("guide").doc.title, "Guide");
    assert.ok(db.verify().ok);
  });

  test(backend + " / reject invalid options, types and ambiguous guards before writing", async t => {
    const db = await fresh(t, true);
    const before = db.status();
    for (const fn of [
      () => db.put("a", {value: NaN}),
      () => db.put("a", {value: undefined}),
      () => db.put("a", "\ud800"),
      () => db.put("a", "x", {if_head: 1}),
      () => db.put("a", {}, {ifHead: false}),
      () => db.put("a", {}, {ifHead: Number.MAX_SAFE_INTEGER + 1}),
      () => db.batchAtomic([]),
      () => db.batchAtomic([{op: "put", id: "a", doc: {n: Infinity}}]),
      () => db.branch("x", {from: "main", snapshot: "other"}),
      () => db.merge("x", {ifHead: 0}),
      () => db.merge("x", {ifSource: 0}),
      () => db.previewMerge("x", {dryRun: false}),
      () => db.get("a", {branch: "main", commit: 0}),
      () => db.getMany([], {branches: ["main"]}),
      () => db.getMany("a", {branches: ["main"]}),
      () => db.getMany(["a,b"], {branches: ["main"]}),
      () => db.getMany(["a"], {branches: ["main,run-a"]}),
      () => db.getMany(["a"], {branches: ["main"], branchesPrefix: ""}),
      () => db.getMany(["a"], {branches: ["main"], branch: "main"}),
      () => db.getMany(["a"], {branchesPrefix: "\0"}),
      () => db.getMany(["a"], {branches: ["ma\0in"]}),
      () => db.getMany(["\0"], {branchesPrefix: ""}),
      () => db.getMany(["a"], {limit: 1}),
      () => db.getMany(["a"], {branches: ["main"], limit: 0}),
      () => db.diff("--prefix", "main"),
      () => db.execute(["--durability", "buffered", "anything"]),
      () => db.execute(["get", "invalid\0key"]),
      () => db.search([NaN]),
      () => db.search([1], {limit: -2})
    ]) assert.throws(fn, e => e instanceof TypeError || e instanceof RangeError);
    assert.deepEqual(db.status(), before);
  });
}

test("getMany issues one command to the volume", () => {
  const calls = [];
  const db = fromVolume({execute(args) { calls.push(args); return new Uint8Array(); }});
  assert.deepEqual(db.getMany(["meta", "doc/1"], {branches: ["main", "run-a"], limit: 2}), []);
  assert.deepEqual(calls, [["get-many", "--branches", "main,run-a", "--keys", "meta,doc/1", "--limit", "2"]]);
});

test("WASM volume, native file and reopened image interoperate without sharing mutable bytes", async t => {
  const path = tempFile(t);
  const volume = await createBloodDB(module);
  const db = fromVolume(volume);
  db.init({memory: true});
  db.put("original", "in memory");
  assert.equal(volume.json(["get", "original"]).text, "in memory");
  const saved = db.image();
  writeFileSync(path, saved);
  saved.fill(0);
  assert.ok(db.verify().ok);
  const native = openCli(path);
  native.put("new", {source: "cli"});
  const copy = await openWasm({image: readFileSync(path)});
  assert.equal(copy.get("new").doc.source, "cli");
  assert.deepEqual(copy.verify(), native.verify());
  assert.throws(() => db.get("new"), error("ERR_NOT_FOUND", 3));
});

test("CLI startup and output-limit failures surface without retries", t => {
  const path = tempFile(t);
  const missing = openCli(path, {binary: path + ".missing"});
  assert.throws(() => missing.init(), error("ENOENT", null));
  const db = openCli(path);
  db.init();
  const tiny = openCli(path, {maxBuffer: 1});
  assert.throws(() => tiny.put("once", "written"), {code: "ENOBUFS"});
  assert.equal(db.history("once").length, 1);
});

test("CLI reserves diagnostic headroom at the exact 64 MiB output boundary", t => {
  const path = tempFile(t);
  const db = openCli(path);
  db.init();
  db.put("x", "z".repeat(1048492));
  for (let i = 0; i < 65; i++) {
    db.branch("b" + String(i).padStart(3, "0"));
  }
  assert.throws(() => db.getMany(["x"], {branchesPrefix: "b"}), error("ERR_LIMIT_EXCEEDED", 2));
});
