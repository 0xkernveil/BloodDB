const el = id => document.getElementById(id);
const show = (id, value) => { el(id).textContent = value; };
// A UTF-8 BOM is a valid part of a text value, even at byte zero.
const text = data => new TextDecoder("utf-8", {ignoreBOM: true}).decode(data);

// The editor always uses raw bytes. Preserve decimal lexemes in the pretty
// console too when the browser exposes source text to the JSON reviver.
function parseForDisplay(value) {
  return JSON.parse(value, (key, v, context) =>
    typeof v === "number" && context?.source && JSON.rawJSON && String(v) !== context.source
      ? JSON.rawJSON(context.source) : v);
}
const src = el("content");
let engine, db, current, snapshot, selected, original, originalKind, exactText;
let historical, timeline, records, memoryEnabled;
const pinned = () => !!(snapshot || historical);
const getSelector = () => historical ? ["--commit", String(historical.commit)] : snapshot ? ["--snapshot", snapshot] : [];
const dirty = () => current && !pinned() && (src.value !== original || el("type").value !== originalKind);

function syntax(node, value, json = true) {
  // Never interpret stored values as HTML. Limit visual tokenization to
  // modest payloads while retaining the exact raw editor contents.
  if (!json || value.length > 200000) {
    node.textContent = value;
    return;
  }
  const re = /"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|\b(?:true|false|null)\b/g;
  const fragment = document.createDocumentFragment();
  let start = 0;
  for (const token of value.matchAll(re)) {
    fragment.append(value.slice(start, token.index));
    const span = document.createElement("span");
    span.textContent = token[0];
    start = token.index + token[0].length;
    const field = token[0][0] === '"' && /^\s*:/.test(value.slice(start, start + 64));
    span.className = field ? "field" : "literal";
    fragment.append(span);
  }
  fragment.append(value.slice(start));
  node.replaceChildren(fragment);
}

function syncScroll() {
  el("highlight").scrollTop = el("numbers").scrollTop = src.scrollTop;
  el("highlight").scrollLeft = src.scrollLeft;
}

function updateEditor() {
  syntax(el("highlight"), src.value + "\n", el("type").value === "json");
  let count = 1;
  const value = src.value;
  for (let i = 0; i < value.length && count <= 10000; i++) {
    if (value[i] === "\n") count++;
  }
  show("numbers", count > 10000 ? "" : Array.from({length: count}, (_, i) => i + 1).join("\n"));
  show("state", dirty() ? "Unsaved changes" : "In memory");
  syncScroll();
}

function report(context, value, failure = false) {
  el("restores").replaceChildren();
  el("output").classList.toggle("error", failure);
  show("context", context);
  if (typeof value === "string") show("result", value);
  else syntax(el("result"), JSON.stringify(value, null, 2));
  el("output").scrollTop = 0;
}

function complain(error) {
  show("notice", [error.code, error.message].filter(Boolean).join(" · "));
  el("notice").hidden = false;
  report(error.code || "Unable to complete command", error.conflicts ? {
    message: error.message, conflicts: error.conflicts
  } : error.message, true);
}

function on(id, event, fn) {
  el(id).addEventListener(event, async e => {
    el("notice").hidden = true;
    try { await fn(e); } catch (error) { complain(error); }
  });
}

function ask(title, ok, wantsName = false, choices = []) {
  const box = el("dialog");
  show("question", title);
  show("ok", ok || "");
  el("ok").hidden = !ok;
  el("name").hidden = !wantsName;
  el("name").required = wantsName;
  el("name").value = "";
  el("choices").replaceChildren(...choices.map(value => {
    const button = document.createElement("button");
    button.textContent = value;
    button.type = "button";
    button.onclick = () => box.close(value);
    return button;
  }));
  box.returnValue = "";
  box.showModal();
  (wantsName ? el("name") : el("cancel")).focus();
  return new Promise(resolve => box.addEventListener("close", () => {
    const choice = box.returnValue;
    if (choice === "ok") resolve(wantsName ? el("name").value : true);
    else resolve(choice === "cancel" ? false : choice);
  }, {once: true}));
}

async function canLeave() {
  return !dirty() || await ask("Discard unsaved editor changes?", "Discard");
}

function nav(id, values, active, pick) {
  const size = 100;
  const first = Math.floor(Math.max(0, values.indexOf(active)) / size) * size;
  const list = el(id);
  function page(start, focus = false) {
    const fragment = document.createDocumentFragment();
    const jump = (label, offset) => {
      const button = document.createElement("button");
      button.textContent = label;
      button.className = "jump";
      button.onclick = () => page(offset, true);
      fragment.append(button);
    };
    if (start > 0) jump("← Previous " + size, start - size);
    for (const value of values.slice(start, start + size)) {
      const button = document.createElement("button");
      button.textContent = button.title = value;
      button.setAttribute("aria-current", String((id === "keys" ? current : snapshot) === value));
      button.onclick = async () => {
        try { if (await canLeave()) pick(value); } catch (error) { complain(error); }
      };
      fragment.append(button);
    }
    const remaining = values.length - start - size;
    if (remaining > 0) jump("Next " + Math.min(size, remaining) + " →", start + size);
    list.replaceChildren(fragment);
    if (focus) list.querySelector("[aria-current]")?.focus();
  }
  page(first);
}

function quoted(id) {
  return /^[\w./-]+$/.test(id) ? id : JSON.stringify(id);
}

function showRow(row) {
  const value = row.type === "bytes" ? row.base64 : row.type === "text" ? row.text : row.doc;
  report(row.id + " rev " + row.rev, value);
}

function selectDoc(key, preview = true) {
  current = key;
  const row = key && parseForDisplay(text(db.execute(["get", key, ...getSelector()])));
  show("key", key || "Empty branch");
  el("key").title = key || "";
  show("rev", row ? "rev " + row.rev : "");
  el("type").value = originalKind = row?.type || "json";
  const contents = !row ? "" : row.type === "bytes" ? row.base64 :
    text(db.execute(["get", key, "--raw", ...getSelector()]));
  exactText = contents;
  src.value = contents;
  original = src.value;
  src.scrollTop = src.scrollLeft = 0;
  src.readOnly = !row || pinned();
  el("type").disabled = src.readOnly;
  el("save").disabled = !row && !pinned();
  show("save", pinned() ? "Back to branch" : "Save revision");
  el("history").disabled = !row;
  el("blame").disabled = !row || originalKind !== "json";
  el("delete").disabled = src.readOnly;
  for (const b of el("keys").querySelectorAll("[aria-current]")) b.setAttribute("aria-current", String(b.title === key));
  updateEditor();
  if (preview) {
    el("query").value = key ? ["get", key, ...getSelector()].map(quoted).join(" ") :
      `put task/1 '{"title":"First task"}'`;
    if (row) showRow(row);
    else report("", "Run a put command to create a key.");
  }
}

function filterKeys() {
  const match = el("filter").value?.toLowerCase() || "";
  const keys = records.map(row => row.id).filter(id => id.toLowerCase().includes(match));
  nav("keys", keys, current, key => selectDoc(key));
  if (!keys.length) show("keys", "No matching keys");
}

function refresh(prefer, preview = true) {
  const info = db.json(["status"]);
  memoryEnabled = info.memory;
  selected = info.branch;
  const branches = db.json(["branch", "list"]).branches;
  options("branch", branches.map(b => b.name), selected);
  const snaps = db.json(["snapshot", "list"]).snapshots.map(x => x.name);
  if (!snaps.includes(snapshot)) snapshot = null;
  timeline = db.rows(["log"]).reverse();
  const index = historical ? timeline.findIndex(c => c.commit === historical.commit) : timeline.length - 1;
  el("timeline").max = Math.max(0, timeline.length - 1);
  el("timeline").value = Math.max(0, index);
  el("timeline").disabled = timeline.length < 2;
  el("latest").disabled = !pinned();
  el("new").disabled = el("snap").disabled = pinned();
  el("fork").disabled = !!historical;
  show("position", snapshot ? "Snapshot · " + snapshot : selected + " · rev " +
    (historical?.rev ?? info.head_rev) + " · commit #" + (historical?.commit ?? info.commit));
  show("status", "format " + info.format + " · rev " + info.head_rev + " · " + selected +
    " · " + (db.size / 1024).toFixed(1) + " KiB");
  records = db.rows(["scan", "--keys", ...getSelector()]);
  nav("snapshots", snaps, snapshot, name => {
    historical = null;
    snapshot = snapshot === name ? null : name;
    refresh(current);
  });
  const first = records.find(r => !memoryEnabled || !/^@(edge|vector)\//.test(r.id));
  selectDoc(records.some(r => r.id === prefer) ? prefer : (first ?? records[0])?.id, preview);
  filterKeys();
  updateViews(branches, snaps, timeline);
}

const demoKeys = {agent: "order/1042", time: "launch/banner", memory: "guide", rag: "deployment-guide", gates: "booking/101"};

function loadVolume(volume, key) {
  db = volume;
  snapshot = historical = null;
  el("filter").value = el("protect").value = el("vector").value = "";
  for (const id of Object.keys(gateInputs)) el(id).value = "";
  el("overlap-threshold").value = "";
  el("eval-gate").checked = el("no-dangling-edges").checked = el("gate-panel").open = false;
  el("terms").value = "deployment";
  el("id-prefix").value = el("predicates").value = el("relation").value = "";
  el("explain").checked = false;
  el("direction").value = "out";
  el("hops").value = "1";
  el("max-nodes").value = "64";
  el("max-edges").value = "128";
  el("expected").value = "deployment-guide";
  el("top").value = "3";
  el("suite").value = regressionSuite;
  refresh(key);
  workspace("workbench");
}

async function reset() {
  const fresh = await createBloodDB(engine);
  fresh.json(["init", "--memory"]);
  fresh.json(["put", "config/api", '{\n  "timeout": 30,\n  "retries": 3\n}']);
  fresh.json(["put", "notes/launch", "--type", "text", "Keep a local copy of the demo.\nCheck the offline workflow."]);
  fresh.json(["put", "task/42", '{\n  "title": "Ship offline demo",\n  "status": "queued"\n}']);
  fresh.json(["snapshot", "create", "baseline"]);
  fresh.json(["put", "task/42", '{\n  "title": "Ship offline demo",\n  "status": "in progress",\n  "priority": 2\n}']);
  loadVolume(fresh, "task/42");
}

function parseCommand(line) {
  const args = [];
  let i = 0;
  while (i < line.length) {
    if (/\s/.test(line[i])) { i++; continue; }
    const start = i;
    const quote = ['"', "'"].includes(line[i]) ? line[i++] : "";
    if (!quote) {
      while (i < line.length && !/\s/.test(line[i])) i++;
      args.push(line.slice(start, i));
    } else {
      while (i < line.length && line[i] !== quote) {
        i += quote === '"' && line[i] === "\\" ? 2 : 1;
      }
      if (line[i] !== quote) throw new Error("Unclosed quotation mark");
      i++;
      args.push(quote === '"' ? JSON.parse(line.slice(start, i)) : line.slice(start + 1, i - 1));
    }
  }
  if (!args.length) throw new Error("Enter a command");
  return args;
}

// Skip the source and option operands, which can themselves be named
// "--preview". Inline filters always occupy a single argument.
function mergePreview(args) {
  for (let i = 2; i < args.length; i++) {
    const flag = args[i];
    if (flag === "--preview" || flag === "--dry-run") return true;
    if (flag === "--resolve") i += 2;
    else if (["--branch", "--if-head", "--if-source", "--if-source-head", "--base", "--only", "--exclude", "--eval-suite", ...Object.values(gateInputs)].includes(flag)) i++;
  }
  return false;
}

// A query, ID, prefix or predicate can itself look like an option. Scan
// option positions, allowing switches such as --explain without an operand.
function hasReadOption(args, match) {
  const op = args[0];
  const vectorSearch = op === "vector" && args[1] === "search";
  let i = vectorSearch && args[2] === "--id" ? 4 :
    ["vector", "edge"].includes(op) ? 3 : ["get", "history", "blame"].includes(op) ? 2 : 1;
  while (i < args.length) {
    const option = args[i];
    if (match.includes(option)) return true;
    i += ["--explain", "--incoming", "--raw", "--all-revisions", "--keys"].includes(option) ? 1 : 2;
  }
  return false;
}

function explicitView(args) {
  const retrieval = ["search", "context"].includes(args[0]) || args[0] === "vector" && args[1] === "search";
  const views = ["--branch", "--snapshot", "--commit"];
  if (retrieval) views.push("--at", "--rev");
  return hasReadOption(args, views);
}

async function run(e) {
  e.preventDefault();
  const args = parseCommand(el("query").value.trim());
  const op = args[0];
  const readMemory = ["search", "context"].includes(op) || op === "vector" && ["get", "search"].includes(args[1]) || op === "edge" && args[1] === "list";
  const readonly = ["get", "get-many", "status", "history", "blame", "scan", "export", "log", "find", "diff", "verify", "review", "search-diff", "bisect", "eval"].includes(op)
    || (["snapshot", "branch"].includes(op) && args[1] === "list") || readMemory
    || op === "merge" && mergePreview(args);
  if (pinned() && !readonly) throw new Error("Return to the branch before editing");
  if (pinned() && !(historical && op === "log") &&
      (readMemory || ["get", "history", "blame", "scan", "export", "find", "log"].includes(op)) &&
      !explicitView(args)) {
    args.push(...getSelector());
  }
  if (!readonly && !(await canLeave())) return;
  const result = db.execute(args);
  if (!readonly) {
    snapshot = null;
    refresh(op === "put" ? args[1] : current, false);
  }
  if (op === "export" && text(result.subarray(0, 4)) === "PAR1") {
    report("Binary export", `Parquet · ${result.byteLength} bytes. Download studio.bdb and run this command in a terminal. ` +
      "Include any view or prefix options you used in Studio.\n" +
      "blooddb export studio.bdb --format parquet > export.parquet");
    return;
  }
  const rawOutput = (op === "get" || op === "vector" && args[1] === "get") && hasReadOption(args, ["--raw"]);
  if (rawOutput || !result.length) report("", result.length ? text(result) : "No results");
  else {
    const raw = text(result);
    let parsed;
    try { parsed = parseForDisplay(raw); } catch { parsed = raw.trim().split("\n").map(parseForDisplay); }
    if (op === "get") showRow(parsed);
    else report("", parsed);
  }
}

const examples = [
  "get task/42 --snapshot baseline", "diff snapshot:baseline @ --values",
  "history task/42", "log", "verify", "scan --prefix task/",
  `put task/43 '{"title":"Review offline demo"}'`,
  "branch create agent", `put notes/launch --type text 'Ready to ship' --branch agent`,
  "diff main agent", "merge agent --dry-run", "merge agent",
  "vector put task/42 [1,0,0]", "vector put notes/launch [0.6,0.8,0]",
  "search --text offline", "search --text offline --vector [1,0,0]",
  "search --text ship --where priority>=2 --explain", "blame task/42",
  "context --text offline --limit 1 --direction both --hops 2",
  "vector search [1,0,0]", "edge add task/42 mentions notes/launch", "edge list task/42"
];

on("name", "keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); el("ok").click(); }
});
on("command", "submit", run);
on("content", "input", updateEditor);
on("content", "scroll", syncScroll);
on("type", "change", updateEditor);
on("examples", "click", async () => {
  const choice = await ask("Examples", null, false, examples);
  if (choice) { el("query").value = choice; el("query").focus(); }
});
on("branch", "change", async () => {
  const target = el("branch").value;
  el("branch").value = selected;
  if (!await canLeave()) return;
  db.json(["use", target]);
  snapshot = historical = null;
  refresh(current);
});
on("fork", "click", async () => {
  if (!await canLeave()) return;
  const name = await ask("New branch", "Create", true);
  if (!name) return;
  db.json(["branch", "create", name, ...getSelector()]);
  db.json(["use", name]);
  snapshot = historical = null;
  refresh(current);
});
on("snap", "click", async () => {
  if (snapshot) throw new Error("Return to the branch before creating a snapshot");
  if (dirty()) throw new Error("Save or discard your edits first");
  const name = await ask("New snapshot", "Create", true);
  if (!name) return;
  const result = db.json(["snapshot", "create", name]);
  refresh(current, false);
  report("", result);
});
on("blame", "click", () => {
  const args = ["blame", current, ...getSelector()];
  el("query").value = args.map(quoted).join(" ");
  const result = db.json(args);
  report("Saved field history · rev " + result.rev + " · commit #" + result.commit, result.fields);
});
on("history", "click", () => {
  const args = ["history", current, ...getSelector()];
  el("query").value = args.map(quoted).join(" ");
  const history = parseForDisplay(text(db.execute(args)));
  report("", history);
  const head = db.json(["status"]).commit;
  const branchHistory = pinned() ? db.json(["history", current]).revisions : history.revisions;
  // A sibling or second parent may have a different value at the same
  // revision ceiling. Offer only exact revisions reachable on this branch.
  const restorable = new Set(branchHistory.slice(0, -1).filter(r => r.op !== "delete").map(r => r.rev));
  for (const {rev} of history.revisions.slice().reverse()) {
    if (!restorable.has(rev)) continue;
    el("restores").append(control("Restore rev " + rev + " on " + selected, async () => {
      if (!await canLeave()) return;
      const result = db.json(["restore", current, "--rev", String(rev), "--if-head", String(head)]);
      historical = snapshot = null;
      refresh(current, false);
      report("Restored as rev " + result.rev, result);
    }));
  }
});
on("delete", "click", async () => {
  if (await ask("Delete “" + current + "” from this branch?", "Delete")) {
    const result = db.json(["delete", current]);
    refresh(null, false);
    report("", result);
  }
});
on("save", "click", () => {
  if (pinned()) { snapshot = historical = null; refresh(current); return; }
  const kind = el("type").value;
  const data = kind === "bytes" ? Uint8Array.from(atob(src.value), c => c.charCodeAt(0)) : dirty() ? src.value : exactText;
  db.json(["put", current, "--type", kind, "--stdin"], data);
  refresh(current);
});
on("open", "click", () => el("file").click());
on("file", "change", async () => {
  const [file] = el("file").files;
  el("file").value = "";
  if (file) await openImage(file);
});

async function openImage(file) {
  if (file.size > limit) throw new Error("File exceeds the 64 MiB limit. The current database is unchanged.");
  if (!await ask("Replace the in-memory database and unsaved edits with “" + file.name + "”?", "Open")) return;
  let opened;
  try {
    opened = await createBloodDB(engine, new Uint8Array(await file.arrayBuffer()));
    const check = opened.json(["verify"]);
    if (!check.ok || check.format !== 2) throw new Error("Expected format 2. Migrate older files using dump and load.");
  } catch (error) {
    throw Object.assign(new Error("File verification failed. " + error.message), {code: error.code});
  }
  loadVolume(opened);
}

const root = document.documentElement;
let depth = 0;
root.addEventListener("dragenter", e => {
  e.preventDefault();
  if (e.dataTransfer.types.includes("Files")) {
    depth++;
    el("drop").hidden = false;
  }
});
root.addEventListener("dragover", e => e.preventDefault());
root.addEventListener("dragleave", () => {
  depth = Math.max(0, depth - 1);
  if (!depth) el("drop").hidden = true;
});
root.addEventListener("drop", async e => {
  e.preventDefault();
  depth = 0;
  el("drop").hidden = el("notice").hidden = true;
  try {
    if (e.dataTransfer.files.length !== 1) throw new Error("Drop one .bdb file at a time.");
    await openImage(e.dataTransfer.files[0]);
  } catch (error) { complain(error); }
});

on("download", "click", () => {
  if (dirty()) throw new Error("Save the revision before downloading the file");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([db.image()], {type: "application/octet-stream"}));
  link.download = "studio.bdb";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
});
on("reset", "click", async () => {
  if (await ask("Replace all in-memory data with the original example?", "Reset")) await reset();
});

on("scenario", "change", async () => {
  const kind = el("scenario").value;
  el("scenario").value = "";
  if (!kind || !await ask("Replace all in-memory data and edits with this demo?", "Load demo")) return;
  const volume = await createBloodDB(engine);
  const demo = startScenario(kind, volume);
  loadVolume(volume, demoKeys[kind]);
  if (kind === "gates") {
    el("gate-panel").open = true;
    el("assertions").value = demo.assertion;
    el("unique-relations").value = demo.unique;
    el("overlap-threshold").value = demo.threshold;
    workspace("review");
  }
});
on("filter", "input", filterKeys);
on("new", "click", async () => {
  if (!await canLeave()) return;
  const key = await ask("New JSON document key", "Create", true);
  if (!key) return;
  if (records.some(row => row.id === key)) throw new Error("That key already exists.");
  db.json(["put", key, "{}"]);
  el("filter").value = "";
  refresh(key);
  src.focus();
});
on("timeline", "input", async () => {
  const index = Number(el("timeline").value);
  if (!await canLeave()) {
    el("timeline").value = timeline.length - 1;
    return;
  }
  snapshot = null;
  historical = index === timeline.length - 1 ? null : timeline[index];
  refresh(current);
});
on("latest", "click", () => {
  snapshot = historical = null;
  refresh(current);
});
for (const id of ["workbench", "guide", "search", "review", "graph"]) on(id + "-tab", "click", () => workspace(id));
for (const id of ["source", "target", "protect", ...Object.keys(gateInputs), "overlap-threshold", "no-dangling-edges", "eval-gate"]) on(id, "input", clearReview);
for (const id of ["terms", "vector", "top", "from", "to", "track", "expected", "suite", "id-prefix", "predicates", "explain"]) {
  on(id, "input", () => {
    clearAnalysis();
    if (id === "suite" && el("eval-gate").checked) clearReview();
  });
}
for (const id of ["direction", "relation", "hops", "max-nodes", "max-edges"]) {
  on(id, "input", () => el("neighborhood").replaceChildren());
}
on("compare", "click", reviewBranches);
on("selection", "change", previewMerge);
on("merge", "click", mergeProposal);
on("find", "click", () => rankings(false));
on("expand", "click", graphContext);
on("shift", "click", () => rankings(true));
on("bisect", "click", bisectSearch);
on("evaluate", "click", evaluateSuite);
setTheme(true);
on("theme", "click", () => setTheme(document.documentElement.dataset.theme !== "dark"));

try {
  engine = await WebAssembly.compile(Uint8Array.from(atob(encoded), c => c.charCodeAt(0)));
  await reset();
  await mountGuide(engine);
} catch (error) {
  guideError(error);
  el("state").classList.add("error");
  show("state", "Failed to start");
  complain(error);
}
