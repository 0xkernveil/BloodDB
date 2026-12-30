// No browser or server needed. Run the exact engine bundled into the Pages artifact.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {readdirSync, readFileSync} from "node:fs";
import test from "node:test";
import {createBloodDB} from "../bindings/wasm/volume.mjs";
import {startScenario} from "../examples/playground/scenarios.mjs";

const html = readFileSync("site/index.html", "utf8");
const inline = html.split('<script type="module">')[1].split("</script>")[0];
const encoded = html.match(/const encoded = "([a-zA-Z0-9+/=]+)";/)[1];
const bytes = Buffer.from(encoded, "base64");
const engine = await WebAssembly.compile(bytes);

test("offline and Pages artifacts contain the same local code, CSS and WASM", () => {
  assert.ok(html === readFileSync("build/playground.html", "utf8"));
  assert.ok(html === readFileSync("docs/playground/index.html", "utf8"));
  assert.ok(bytes.equals(readFileSync("build/blooddb.wasm")));
  assert.ok(html.includes("connect-src 'none'"));
  assert.ok(!/<(?:script|link|img)[^>]+(?:src|href)=/i.test(html));
  for (const file of ["bindings/wasm/volume.mjs", "examples/playground/scenarios.mjs",
    "examples/playground/guide.mjs", "examples/playground/studio.mjs", "examples/playground/app.mjs", "examples/playground/style.css",
    "examples/playground/guide.css"]) {
    assert.ok(html.includes(readFileSync(file, "utf8")), file);
  }
  const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const [, id] of inline.matchAll(/\b(?:el|on|show)\("([^"]+)"/g)) {
    assert.ok(ids.includes(id), "Missing control " + id);
  }
  const parsed = spawnSync(process.execPath, ["--input-type=module", "--check"], {input: inline});
  assert.equal(parsed.status, 0, parsed.stderr.toString().slice(-300));
});

// Exercise the published module and its event handlers with small stand-ins for
// the controls. This does not test browser rendering, focus order or CSP enforcement.
async function mount(t) {
  class Control {
    children = [];
    dataset = {};
    attrs = {};
    listeners = {};
    classList = {add() {}, toggle() {}};
    constructor(tag) { this.tag = tag; }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; }
    setAttribute(key, value) { this.attrs[key] = value; }
    querySelectorAll() { return []; }
    querySelector(selector) {
      return this.children.find(item => selector === "button" ? item.tag === "button" :
        selector === ".choices" ? item.className === "choices" : item.attrs["aria-pressed"] === "true");
    }
    child(tag) { const node = new Control(tag); this.append(node); return node; }
    createTHead() { return this.child("thead"); }
    createTBody() { return this.child("tbody"); }
    insertRow() { return this.child("tr"); }
    addEventListener(event, callback) { this.listeners[event] = callback; }
    click() { assert.ok(!this.disabled); return (this.onclick ?? this.listeners.click)({}); }
    focus() {}
    showModal() { this.open = true; }
    close(value) { assert.ok(this.open); this.open = false; this.returnValue = value; this.listeners.close(); }
  }
  const controls = Object.fromEntries([...html.matchAll(/<(\w+)[^>]*? id="([^"]+)"/g)]
    .map(([, tag, id]) => [id, new Control(tag)]));
  const demos = [...html.matchAll(/<button data-demo="([^"]+)"/g)]
    .map(([, demo]) => Object.assign(new Control("button"), {dataset: {demo}}));
  const document = {
    documentElement: new Control("html"),
    getElementById: id => controls[id],
    createElement: tag => new Control(tag),
    createElementNS: (_, tag) => new Control(tag),
    createDocumentFragment: () => new Control("fragment"),
    querySelectorAll: selector => selector === "[data-demo]" ? demos : []
  };
  for (const [key, value] of Object.entries({document, Option: Control, matchMedia: () => ({matches: false})})) {
    const old = Object.getOwnPropertyDescriptor(globalThis, key);
    t.after(() => old ? Object.defineProperty(globalThis, key, old) : delete globalThis[key]);
    Object.defineProperty(globalThis, key, {configurable: true, value});
  }
  await import("data:text/javascript;base64," + Buffer.from(inline).toString("base64") + "#" + encodeURIComponent(t.name));
  return {controls, demos, root: document.documentElement};
}

test("the bundled controls switch demos and require confirmation to replace the editor", async t => {
  const {controls, demos} = await mount(t);
  const view = controls["demo-view"], actions = controls["demo-actions"];
  assert.match(controls.proof.textContent, /Verified/);
  assert.equal(view.children[0].tag, "table");
  actions.children[0].click();
  assert.equal(actions.children[0].textContent, "Merge with guards");
  actions.children[0].click();
  assert.match(controls["demo-title"].textContent, /Merged/);
  await controls.restart.click();
  actions.children[1].click();
  assert.match(controls["demo-title"].textContent, /dropped/);
  await demos[1].click();
  view.children[0].children[1].click();
  actions.children[0].click();
  assert.match(controls["demo-kicker"].textContent, /4 revisions/);
  await Promise.all([demos[0].click(), demos[2].click()]);
  view.children[0].children[1].click();
  assert.match(controls.trace.textContent, /vector search/);
  assert.equal(document.documentElement.dataset.theme, "dark");
  await controls.theme.click();
  assert.equal(document.documentElement.dataset.theme, "light");
  await controls.theme.click();
  assert.equal(document.documentElement.dataset.theme, "dark");
  const original = controls.key.textContent;
  for (const answer of ["cancel", "ok"]) {
    const done = controls.inspect.click();
    controls.dialog.close(answer);
    await done;
    assert.equal(controls.key.textContent, answer === "ok" ? "guide" : original);
    assert.ok(controls["demo-error"].hidden);
  }
  assert.equal(controls.guide.hidden, true);
  await controls["guide-tab"].click();
  await demos[1].click();
  await controls["workbench-tab"].click();
  assert.equal(controls.key.textContent, "guide");
  controls.content.value = '{"unsaved":true}';
  controls.query.value = "get-many --branches main --keys guide";
  await controls.command.listeners.submit({preventDefault() {}});
  assert.ok(!controls.dialog.open);
  assert.equal(controls.content.value, '{"unsaved":true}');
  const render = node => typeof node === "string" ? node : (node.textContent || "") + node.children.map(render).join("");
  assert.match(render(controls.result), /"key": "guide"/);
  assert.equal(controls.context.textContent, "");
});

test("drop the rogue branch, retaining main and the baseline", async () => {
  const volume = await createBloodDB(engine);
  const tour = startScenario("agent", volume);
  const start = tour.view();
  assert.equal(start.diff.count, 2);
  assert.equal(start.diff.changes.find(row => row.id === start.key).after.doc.refund, "paid");
  assert.equal(start.main.doc.refund, "pending");
  assert.equal(start.main.doc.priority, "urgent");
  assert.throws(() => tour.accept(), /Review/);
  tour.rollback();
  assert.equal(tour.view().stage, "dropped");
  assert.deepEqual(tour.view().main, start.main);
  assert.deepEqual(volume.json(["branch", "list"]).branches.map(b => b.name), ["main"]);
  assert.deepEqual(volume.json(["get", start.key, "--snapshot", "baseline"]), start.baseline);
  assert.throws(() => volume.json(["get", "receipt/1042"]), {code: "ERR_NOT_FOUND"});
  assert.ok(tour.verify().ok);
});

test("clean up invented values before a guarded, two-parent JSON merge", async () => {
  const volume = await createBloodDB(engine);
  const tour = startScenario("agent", volume);
  tour.clean();
  const {diff, preview} = tour.view();
  assert.equal(diff.changes.length, 1);
  assert.equal(preview.dry_run, true);
  assert.deepEqual(preview.conflicts, []);
  assert.equal(preview.resolved, 1);
  assert.throws(() => volume.json(["get", "receipt/1042", "--branch", "agent-1"]), {code: "ERR_NOT_FOUND"});
  tour.accept();
  assert.equal(tour.view().stage, "merged");
  assert.deepEqual(tour.view().main.doc, {owner: "Jo", priority: "urgent", refund: "pending"});
  assert.deepEqual(volume.rows(["log"])[0].parents, [preview.ours, preview.theirs]);
  assert.ok(tour.verify().ok);
  for (const branch of ["main", "agent-1"]) {
    const changed = await createBloodDB(engine);
    const stale = startScenario("agent", changed);
    stale.clean();
    changed.json(["put", "other", "{}", "--branch", branch]);
    const before = changed.image();
    assert.throws(() => stale.accept(), {code: "ERR_HEAD_CHANGED"});
    assert.deepEqual(changed.image(), before);
  }
});

test("restore any earlier revision repeatedly without trimming history", async () => {
  const volume = await createBloodDB(engine);
  const tour = startScenario("time", volume);
  const {revisions} = tour.view();
  assert.equal(revisions.length, 3);
  for (const {rev, doc} of revisions) {
    tour.select(rev);
    const before = tour.view();
    assert.deepEqual(before.prior.doc, doc);
    tour.restore();
    const after = tour.view();
    assert.equal(after.restored.restored_from_rev, rev);
    assert.deepEqual(after.current.doc, doc);
    assert.equal(after.current.rev, before.current.rev + 1);
    assert.deepEqual(after.revisions.slice(0, -1), before.revisions);
  }
  assert.equal(tour.verify().latest_rev, 6);
});

test("atomic document, vector and graph edits stay isolated across queries", async () => {
  const volume = await createBloodDB(engine);
  const tour = startScenario("memory", volume);
  const [main, experiment] = tour.view().views;
  assert.equal(main.result.hits[0].id, "guide");
  assert.equal(experiment.result.hits[0].id, "faq");
  assert.equal(main.links[0].to, "api");
  assert.equal(experiment.links[0].to, "faq");
  assert.equal(main.title, "Quick start");
  assert.equal(experiment.title, "Developer guide");
  assert.deepEqual(volume.rows(["log", "--branch", "experiment"]).map(r => r.changes), [4, 7]);
  const before = volume.image();
  tour.select(1);
  const second = tour.view().views;
  assert.equal(second[0].result.hits[0].id, "api");
  assert.ok(Math.abs(second[1].result.hits[1].score - 0.96) < 1e-6);
  tour.select(2);
  assert.equal(tour.view().views[0].result.hits[0].id, "faq");
  assert.deepEqual(volume.image(), before);
  const copy = await createBloodDB(engine, volume.image());
  copy.json(["delete", "guide"]);
  assert.equal(tour.view().views[0].title, main.title);
  assert.equal(tour.verify().transactions, 3);
});

test("RAG regression, review and selective merge operate on actual WASM history", async () => {
  const volume = await createBloodDB(engine);
  const tour = startScenario("rag", volume);
  const before = volume.image();
  tour.bisect();
  tour.inspect();
  const {key, diff, review, trace, metrics} = tour.view();
  const lost = diff.results.find(r => r.id === key);
  assert.deepEqual([lost.from_rank, lost.to_rank, lost.status], [1, null, "exited"]);
  assert.equal(trace.monotonic, true);
  assert.deepEqual(trace.transitions.map(t => [t.from_rev, t.to_rev]), [[9, 10]]);
  assert.equal(trace.culprit_rev, 10);
  assert.equal(volume.json(["get", key, "--branch", "agent-rag"]).rev, trace.culprit_rev);
  assert.deepEqual(trace.culprit_changes.documents.updated, [key]);
  assert.equal(review.verdict, "REVIEW_REQUIRED");
  assert.deepEqual(review.vectors.stale_embeddings, [key]);
  assert.equal(volume.json(["review", "agent-rag", "--protect", "deployment"]).verdict, "BLOCKED");
  for (const metric of ["recall", "mrr", "ndcg"]) {
    assert.equal(metrics.aggregate["delta_" + metric], -0.5);
    assert.equal(metrics.queries[0]["delta_" + metric], -1);
  }
  assert.deepEqual(volume.image(), before);
  tour.accept();
  assert.equal(tour.view().merged.changes, 1);
  assert.deepEqual(tour.view().metrics.aggregate.to, {recall: 1, mrr: 1, ndcg: 1});
  assert.equal(volume.json(["get", "release-notes"]).doc.owner, "Ops");
  assert.equal(volume.json(["get", key]).doc.title, "Deployment");
  assert.deepEqual(volume.json(["review", "agent-rag"]).documents.updated, [key]);
  assert.ok(tour.verify().ok);
});

test("exported .bdb images reload byte for byte and remain independent", async () => {
  const volume = await createBloodDB(engine);
  startScenario("rag", volume);
  const image = volume.image();
  const reopened = await createBloodDB(engine, image);
  assert.deepEqual(reopened.json(["verify"]), volume.json(["verify"]));
  assert.deepEqual(reopened.image(), image);
  assert.deepEqual(reopened.json(["review", "agent-rag"]), volume.json(["review", "agent-rag"]));
  reopened.json(["delete", "deployment-guide"]);
  assert.deepEqual(volume.image(), image);
  assert.notDeepEqual(reopened.image(), image);
});

test("all three Studio pages are byte-identical and the UI has no HTML injection sinks", () => {
  const page = readFileSync("build/playground.html");
  for (const path of ["site/index.html", "docs/playground/index.html"]) assert.ok(page.equals(readFileSync(path)));
  for (const file of readdirSync("examples/playground").filter(f => f.endsWith(".mjs"))) {
    assert.doesNotMatch(readFileSync("examples/playground/" + file, "utf8"),
      /innerHTML|outerHTML|insertAdjacentHTML|document\.write\b/i, file);
  }
});

const renderText = node => typeof node === "string" ? node :
  (node.textContent || "") + node.children.map(renderText).join("");

test("Studio drives the walkthrough, hybrid search, bisect jump, timeline, graph and protected merge", async t => {
  const {controls: ui, demos} = await mount(t);
  await demos[3].click();
  for (let i = 0; i < 3; i++) ui["demo-actions"].children[0].click();
  assert.match(ui["demo-title"].textContent, /Release notes merged/);
  ui.scenario.value = "rag";
  const loading = ui.scenario.listeners.change();
  ui.dialog.close("ok");
  await loading;
  assert.equal(ui.key.textContent, "deployment-guide");
  await ui["search-tab"].click();
  ui.vector.value = "[1,0]";
  await ui.find.click();
  assert.match(renderText(ui.ranks), /deployment-guide/);
  ui.vector.value = "";
  await ui.shift.click();
  assert.match(renderText(ui.ranks), /EXITED/);
  await ui.evaluate.click();
  assert.match(renderText(ui.metrics), /-0.500/);
  await ui.bisect.click();
  assert.match(renderText(ui.transitions), /Monotonic.*rev 10/);
  await ui.transitions.children.find(c => c.tag === "button").click();
  assert.match(ui.position.textContent, /agent-rag · rev 10/);
  assert.ok(ui.content.readOnly);
  ui.timeline.value = "1";
  await ui.timeline.listeners.input();
  assert.match(ui.content.value, /Deployment/);
  await ui["graph-tab"].click();
  assert.equal(ui.drawing.children[0].tag, "svg");
  assert.match(renderText(ui.inspector), /requires → staging/);
  ui.drawing.children[0].children.filter(c => c.tag === "g")[1].click();
  assert.match(renderText(ui.inspector), /requires ← deployment-guide/);
  await ui["review-tab"].click();
  assert.equal(ui.source.value, "agent-rag");
  assert.equal(ui.target.value, "main");
  ui.protect.value = "deployment";
  await ui.compare.click();
  assert.match(renderText(ui.summary), /BLOCKED/);
  assert.ok(ui.changes.children[0].children[0].disabled);
  ui.selection.value = "exclude";
  await ui.selection.listeners.change();
  assert.match(ui.preview.textContent, /1 write/);
  await ui.merge.click();
  assert.match(ui.summary.textContent, /Merged 1 changes into main/);
  assert.ok(ui.notice.hidden);
});

test("Inspect culprit opens merge #5 even when index #6 shares revision 4", async t => {
  const {controls: ui, root} = await mount(t);
  const volume = await createBloodDB(engine);
  volume.json(["init", "--memory"]);
  volume.json(["put", "a", "hit", "--type", "text"]);
  volume.json(["branch", "create", "test"]);
  volume.json(["put", "a", "miss", "--type", "text", "--branch", "test"]);
  volume.json(["put", "k", "{}"]);
  volume.json(["merge", "test"]);
  volume.json(["index", "create", "--field", "n"]);
  const file = new File([volume.image()], "repeated.bdb");
  const loading = root.listeners.drop({preventDefault() {}, dataTransfer: {files: [file]}});
  ui.dialog.close("ok");
  await loading;
  assert.equal(ui.position.textContent, "main · rev 4 · commit #6");
  ui.track.value = "main";
  ui.terms.value = "hit";
  ui.expected.value = "a";
  ui.top.value = "1";
  ui.vector.value = "";
  await ui.bisect.click();
  await ui.transitions.querySelector("button").click();
  assert.equal(ui.position.textContent, "main · rev 4 · commit #5");
  assert.ok(ui.content.readOnly);
});

test("Studio preserves a trailing non-breaking space in a bare --where literal", async t => {
  const {controls: ui, root} = await mount(t);
  const volume = await createBloodDB(engine);
  volume.json(["init", "--memory"]);
  const cases = [["plain", "red"], ["spaced", "red\u00a0"]];
  for (const [id, color] of cases) volume.json(["put", id, JSON.stringify({color, text: "hit"})]);
  const file = new File([volume.image()], "colors.bdb");
  const loading = root.listeners.drop({preventDefault() {}, dataTransfer: {files: [file]}});
  ui.dialog.close("ok");
  await loading;
  await ui["search-tab"].click();
  ui.terms.value = "hit";
  ui.vector.value = "";
  ui.to.value = "branch:main";
  for (const [id, color] of cases) {
    const predicate = "color=" + color;
    const hits = volume.json(["search", "--text", "hit", "--where", predicate]).hits;
    assert.deepEqual(hits.map(hit => hit.id), [id]);
    ui.predicates.value = " \t\r\n  " + predicate;
    await ui.find.click();
    assert.ok(ui.notice.hidden, ui.notice.textContent);
    assert.deepEqual(renderText(ui.ranks).match(/plain|spaced/g), [id]);
  }
});

test("Search Lab filters the ranked corpus, explains both channels and expands the selected graph", async t => {
  const {controls: ui} = await mount(t);
  ui.scenario.value = "rag";
  const loading = ui.scenario.listeners.change();
  ui.dialog.close("ok");
  await loading;
  await ui["search-tab"].click();
  ui.to.value = "snapshot:baseline";
  ui.explain.checked = true;
  ui.vector.value = "[1,0]";
  ui.predicates.value = "title=Deployment\n\nsteps?";
  ui["id-prefix"].value = "deployment-";
  await ui.find.click();
  assert.ok(ui.notice.hidden, ui.notice.textContent);
  assert.match(renderText(ui.ranks), /deployment-guide.*RRF.*Cosine 1.*BM25 · 1 document.*Contribution/);
  assert.doesNotMatch(renderText(ui.ranks), /staging/);
  await ui.expand.click();
  assert.match(renderText(ui.neighborhood), /1 node0 edges.*Seed · deployment-guide.*Deployment checklist/s);
  ui.predicates.value = "title?";
  ui["id-prefix"].value = "";
  ui.hops.value = "2";
  ui.top.value = "1";
  await ui.hops.listeners.input();
  assert.equal(renderText(ui.neighborhood), "");
  await ui.expand.click();
  assert.match(renderText(ui.neighborhood), /3 nodes2 edges.*Hop 1 · staging.*Hop 2 · canary.*requires.*precedes/s);
  ui["max-edges"].value = "1";
  await ui.expand.click();
  assert.match(renderText(ui.neighborhood), /2 nodes1 edgeTruncated/);
  ui.direction.value = "both";
  ui.relation.value = "requires";
  ui.terms.value = "";
  await ui.find.click();
  assert.match(renderText(ui.ranks), /deployment-guide.*Cosine 1/);
  assert.doesNotMatch(renderText(ui.ranks), /BM25|RRF/);
  await ui.expand.click();
  assert.match(renderText(ui.neighborhood), /requires/);
  assert.doesNotMatch(renderText(ui.neighborhood), /precedes|Truncated/);
  ui.terms.value = "deployment";
  ui.vector.value = "";
  ui.to.value = "branch:agent-rag";
  ui.predicates.value = "unknown?";
  await ui.predicates.listeners.input();
  assert.equal(renderText(ui.neighborhood), "");
  await ui.find.click();
  assert.match(renderText(ui.ranks), /No hits/);
  await ui.shift.click();
  assert.doesNotMatch(renderText(ui.ranks), /deployment-guide/);
  await ui.bisect.click();
  assert.match(renderText(ui.transitions), /No final regression/);
  await ui.evaluate.click();
  assert.match(renderText(ui.metrics), /No aggregate regression/);
  ui.predicates.value = "bad===";
  await ui.expand.click();
  assert.ok(!ui.notice.hidden);
  assert.equal(renderText(ui.neighborhood), "");
});

test("saved field history and read-only retrieval preserve the pin even with option-like operands", async t => {
  const {controls: ui} = await mount(t);
  const run = async line => {
    ui.query.value = line;
    await ui.command.listeners.submit({preventDefault() {}});
    assert.ok(ui.notice.hidden, ui.notice.textContent);
    return JSON.parse(renderText(ui.result));
  };
  await ui.blame.click();
  assert.match(ui.context.textContent, /Saved field history/);
  assert.match(renderText(ui.result), /priority/);
  await ui.snapshots.children[0].children[0].click();
  assert.ok(ui.content.readOnly);
  await ui.blame.click();
  assert.match(ui.query.value, /--snapshot baseline/);
  assert.doesNotMatch(renderText(ui.result), /priority/);
  const position = ui.position.textContent;
  const pinned = await run("context --text ship --explain");
  assert.equal(pinned.nodes[0].doc.status, "queued");
  const latest = await run("context --text ship --explain --branch main");
  assert.equal(latest.nodes[0].doc.status, "in progress");
  const result = await run("search --explain --text --branch");
  assert.equal(result.commit, pinned.commit);
  assert.equal((await run("search --text ship --explain --rev 4")).commit, latest.commit);
  assert.equal((await run("blame task/42")).commit, pinned.commit);
  assert.equal(ui.position.textContent, position);
});

test("console summarizes binary Parquet exports and still displays JSONL", async t => {
  const {controls: ui} = await mount(t);
  ui.query.value = "export --format parquet";
  await ui.command.listeners.submit({preventDefault() {}});
  assert.ok(ui.notice.hidden, ui.notice.textContent);
  assert.match(ui.result.textContent, /Parquet.*[1-9]\d* bytes/);
  assert.match(ui.result.textContent, /blooddb export studio\.bdb --format parquet/);
  ui.query.value = "export --format jsonl";
  await ui.command.listeners.submit({preventDefault() {}});
  assert.ok(ui.notice.hidden, ui.notice.textContent);
  assert.match(renderText(ui.result), /task\/42/);
});

test("console distinguishes raw output from an ID or branch named --raw", async t => {
  const {controls: ui} = await mount(t);
  const run = async line => {
    ui.query.value = line;
    await ui.command.listeners.submit({preventDefault() {}});
    assert.ok(ui.notice.hidden, ui.notice.textContent);
  };
  await run("put --raw --type text hello");
  await run("branch create --raw");
  await run("get --raw --branch --raw");
  assert.match(ui.context.textContent, /^--raw rev /);
  await run("get --raw --raw --branch --raw");
  assert.equal(ui.result.textContent, "hello");
});

test("pinned console recognizes merge previews only at option boundaries", async t => {
  const {controls: ui} = await mount(t);
  const run = async line => {
    ui.query.value = line;
    await ui.command.listeners.submit({preventDefault() {}});
  };
  await run("branch create test");
  await run("put --preview {} --branch test");
  await run("put k {} --branch test");
  await ui["review-tab"].click();
  assert.match(ui.preview.textContent, /2 writes/);
  ui.timeline.value = "1";
  await ui.timeline.listeners.input();
  const pin = ui.position.textContent;
  assert.ok(ui.content.readOnly);
  for (const [options, count] of [["--dry-run", 2], ["--preview", 2], ["--only k --dry-run", 1],
                                 ["--branch main --exclude=--preview --preview", 1],
                                 ["--only=--preview --preview --json-fields", 1]]) {
    await run("merge test " + options);
    assert.ok(ui.notice.hidden, options);
    const plan = JSON.parse(renderText(ui.result));
    assert.equal(plan.dry_run, true);
    assert.equal(plan.changes, count);
    assert.equal(ui.position.textContent, pin);
  }
  for (const options of ["--only=--preview", "--exclude --dry-run", "--branch --preview", "--resolve --preview ours"]) {
    await run("merge test " + options);
    assert.match(ui.notice.textContent, /Return to the branch/);
  }
});

test("drop validates size before reading and preserves the editor on failed verification", async t => {
  const {controls: ui, root} = await mount(t);
  const drop = file => root.listeners.drop({preventDefault() {}, dataTransfer: {files: [file]}});
  const original = ui.content.value;
  await drop({size: 64 * 1024 * 1024 + 1});
  assert.match(ui.notice.textContent, /64 MiB/);
  assert.ok(!ui.dialog.open);
  const broken = drop(new File([new Uint8Array(12000)], "bad.bdb"));
  ui.dialog.close("ok");
  await broken;
  assert.match(ui.notice.textContent, /verification failed/);
  assert.equal(ui.content.value, original);
  const volume = await createBloodDB(engine);
  volume.json(["init", "--memory"]);
  const key = "<img onerror=alert(1)>";
  volume.json(["put", key, "--type", "text", "<script>1</script>"]);
  const valid = drop(new File([volume.image()], "copy.bdb"));
  ui.dialog.close("ok");
  await valid;
  assert.equal(ui.key.textContent, key);
  assert.equal(ui.content.value, "<script>1</script>");
  assert.ok(ui.notice.hidden);
});

test("Explorer restores a deleted key from the timeline without replacing history", async t => {
  const {controls: ui} = await mount(t);
  const old = ui.content.value;
  const remove = ui.delete.click();
  ui.dialog.close("ok");
  await remove;
  ui.timeline.value = "3";
  await ui.timeline.listeners.input();
  ui.filter.value = "TASK";
  await ui.filter.listeners.input();
  await ui.keys.children[0].children[0].click();
  assert.equal(ui.key.textContent, "task/42");
  await ui.history.click();
  assert.equal(ui.restores.children.length, 2);
  await ui.restores.children[0].click();
  assert.equal(ui.content.value, old);
  assert.equal(ui.rev.textContent, "rev 6");
  assert.equal(ui.content.readOnly, false);
  await ui.history.click();
  assert.match(renderText(ui.result), /delete/);
});

test("linked edges cannot silently bypass a Memory Review exclusion", async t => {
  const {controls: ui} = await mount(t);
  ui.scenario.value = "memory";
  const loading = ui.scenario.listeners.change();
  ui.dialog.close("ok");
  await loading;
  await ui["review-tab"].click();
  assert.equal(ui.merge.disabled, false);
  const labels = ui.changes.children.filter(c => c.tag === "label");
  const edge = labels.find(c => c.children[1].textContent === "@edge/guide/links/faq").children[0];
  edge.checked = false;
  edge.onchange();
  assert.equal(ui.merge.disabled, true);
  assert.match(ui.preview.textContent, /linked selections/);
  ui.selection.value = "exclude";
  await ui.selection.listeners.change();
  assert.equal(ui.merge.disabled, false);
  await ui.merge.click();
  assert.match(ui.summary.textContent, /Merged 3 changes/);
  await ui.compare.click();
  assert.equal(ui.changes.children.length, 2);
  assert.match(renderText(ui.changes), /@edge\/guide\/links\/faq/);
});

test("Merge Gates demonstrates independent writes, blocked preview and similar notes", async t => {
  const volume = await createBloodDB(engine);
  const demo = startScenario("gates", volume);
  const {preview, review} = demo.view();
  assert.equal(preview.conflicts.length, 0);
  assert.equal(review.invariant_violations[0].id, "booking/101");
  assert.deepEqual(review.ontology_violations[0].targets, ["enterprise", "free"]);
  assert.deepEqual(review.semantic_overlaps[0].shared_neighbors, ["customer/acme"]);
  assert.ok(demo.verify().ok);

  const {controls: ui} = await mount(t);
  ui.scenario.value = "gates";
  const loading = ui.scenario.listeners.change();
  ui.dialog.close("ok");
  await loading;
  assert.equal(ui.review.hidden, false);
  assert.equal(ui.merge.disabled, true);
  const results = ui["gate-results"];
  assert.match(renderText(results), /booking\/:arrival<@departure/);
  assert.match(renderText(results), /enterprise · free/);
  assert.match(renderText(results), /fact\/pricing-agent/);
  assert.match(renderText(results), /fact\/pricing-main/);
  const literal = 'booking/:arrival="<img> "';
  ui.assertions.value = literal + "\nbooking/:owner ?";
  await ui.assertions.listeners.input();
  assert.equal(ui.proposal.hidden, true);
  await ui.compare.click();
  assert.ok(renderText(results).includes(literal));
  assert.ok(renderText(results).includes("owner ?"));
  ui.assertions.value = ui["unique-relations"].value = "";
  await ui.compare.click();
  assert.match(renderText(results), /warning only/);
  assert.equal(ui.merge.disabled, false);
  await ui.merge.click();
  assert.match(ui.summary.textContent, /Merged 5 changes/);
});

async function reviewFixture(t, commands) {
  const {controls: ui, root} = await mount(t);
  const volume = await createBloodDB(engine);
  volume.json(["init", "--memory"]);
  for (const command of commands) volume.json(command);
  const file = new File([volume.image()], "review.bdb");
  const loading = root.listeners.drop({preventDefault() {}, dataTransfer: {files: [file]}});
  ui.dialog.close("ok");
  await loading;
  ui.selection.value = "only";
  return ui;
}

test("Studio preserves spaces and tabs in gate operands and skips only empty lines", async t => {
  const ui = await reviewFixture(t, [
    ["branch", "create", "draft"],
    ["put", " booking/1", '{"start":3,"end":2}', "--branch", "draft"],
    ...["tier ", "\t"].flatMap(relation => [
      ["edge", "add", "acme", relation, "free"],
      ["edge", "add", "acme", relation, "paid", "--branch", "draft"]
    ]),
    ["edge", "add", "acme", " approved", "x"],
    ["edge", "add", "acme", "rejected\t", "x", "--branch", "draft"]
  ]);
  const rule = " booking/:start<@end";
  ui.assertions.value = "\r\n" + rule + "\r\n";
  ui["unique-relations"].value = "tier \r\n\r\n\t\n";
  ui["disjoint-relations"].value = " approved,rejected\t";
  await ui["review-tab"].click();
  const results = renderText(ui["gate-results"]);
  assert.ok(results.includes(rule));
  assert.ok(results.includes("Unique tier "));
  assert.ok(results.includes("Unique \t"));
  assert.ok(results.includes(" approved / rejected\t"));
  assert.match(renderText(ui.summary), /BLOCKED/);
  assert.equal(ui.merge.disabled, true);
});

test("Studio reviews only checked IDs even when all visible changes are checked", async t => {
  const ui = await reviewFixture(t, [
    ["branch", "create", "draft"],
    ["vector", "put", "eq", "[1,0]"],
    ["vector", "put", "eq", "[1,0]", "--branch", "draft"],
    ["vector", "put", "peer", "[1,0]"],
    ["put", "book", "{}", "--branch", "draft"]
  ]);
  ui["overlap-threshold"].value = "1";
  await ui["review-tab"].click();
  const labels = ui.changes.children.filter(c => c.tag === "label");
  assert.deepEqual(labels.map(c => [c.children[1].textContent, c.children[0].checked]), [["book", true]]);
  assert.equal(renderText(ui["gate-results"]), "");
  assert.match(renderText(ui.summary), /CLEAN/);
  assert.doesNotMatch(renderText(ui.summary), /REVIEW_REQUIRED/);
  ui.selection.value = "exclude";
  await ui.selection.listeners.change();
  assert.match(renderText(ui["gate-results"]), /eqpeer/);
  assert.match(renderText(ui.summary), /REVIEW_REQUIRED/);
  ui.selection.value = "only";
  await ui.selection.listeners.change();
  assert.equal(renderText(ui["gate-results"]), "");
  assert.match(renderText(ui.summary), /CLEAN/);
});

test("Studio reviews and merges disjoint JSON edits with empty gates", async t => {
  const ui = await reviewFixture(t, [
    ["put", " book", '{"a":1,"b":1}'],
    ["branch", "create", "draft"],
    ["put", " book", '{"a":2,"b":1}'],
    ["put", " book", '{"a":1,"b":2}', "--branch", "draft"]
  ]);
  await ui["review-tab"].click();
  assert.match(renderText(ui.summary), /CLEAN/);
  assert.match(ui.preview.textContent, /^1 write · 1 resolved · 0 conflicts$/);
  assert.equal(ui.merge.disabled, false);
  ui["atomic-prefixes"].value = " ";
  await ui.compare.click();
  assert.match(renderText(ui.changes), /Atomic conflict/);
  assert.equal(ui.merge.disabled, true);
  ui["atomic-prefixes"].value = "";
  await ui.compare.click();
  await ui.merge.click();
  assert.match(ui.summary.textContent, /Merged 1 changes/);
});

test("Studio runs the retrieval suite on selection and guarded apply", async t => {
  const ui = await reviewFixture(t, [
    ["put", "a", '{"body":"needle"}'],
    ["branch", "create", "draft"],
    ["put", "a", '{"body":"new"}', "--branch", "draft"]
  ]);
  ui["eval-gate"].checked = true;
  ui.suite.value = JSON.stringify({id: "q", text: "needle", relevant: ["a"]});
  await ui["review-tab"].click();
  assert.match(renderText(ui["gate-results"]), /Retrieval regression/);
  assert.equal(ui.merge.disabled, true);
  ui.suite.value = JSON.stringify({id: "q", text: "new", relevant: ["a"]});
  await ui.suite.listeners.input();
  assert.equal(ui.proposal.hidden, true);
  await ui.compare.click();
  assert.match(renderText(ui["gate-results"]), /Retrieval passed/);
  await ui.merge.click();
  assert.match(ui.summary.textContent, /Merged 1 changes/);
});
