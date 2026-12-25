// No browser or server needed. Run the exact engine bundled into the Pages artifact.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {readFileSync} from "node:fs";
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
    "examples/playground/guide.mjs", "examples/playground/app.mjs", "examples/playground/style.css",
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
test("the bundled controls switch demos and require confirmation to replace the editor", async t => {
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
    createDocumentFragment: () => new Control("fragment"),
    querySelectorAll: selector => selector === "[data-demo]" ? demos : []
  };
  for (const [key, value] of Object.entries({document, Option: Control, matchMedia: () => ({matches: false})})) {
    const old = Object.getOwnPropertyDescriptor(globalThis, key);
    t.after(() => old ? Object.defineProperty(globalThis, key, old) : delete globalThis[key]);
    Object.defineProperty(globalThis, key, {configurable: true, value});
  }
  await import("data:text/javascript;base64," + Buffer.from(inline).toString("base64"));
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
