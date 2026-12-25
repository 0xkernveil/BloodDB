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
const getSelector = () => snapshot ? ["--snapshot", snapshot] : [];
const dirty = () => current && !snapshot && (src.value !== original || el("type").value !== originalKind);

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
  el("output").classList.toggle("error", failure);
  show("context", context);
  if (typeof value === "string") show("result", value);
  else syntax(el("result"), JSON.stringify(value, null, 2));
  el("output").scrollTop = 0;
}

function complain(error) {
  report(error.code || "Unable to complete command", error.conflicts ? {
    message: error.message, conflicts: error.conflicts
  } : error.message, true);
}

function on(id, event, fn) {
  el(id).addEventListener(event, async e => {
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
  src.readOnly = !row || !!snapshot;
  el("type").disabled = src.readOnly;
  el("save").disabled = !row && !snapshot;
  show("save", snapshot ? "Back to branch" : "Save revision");
  el("history").disabled = !row;
  el("delete").disabled = src.readOnly;
  for (const b of el("keys").querySelectorAll("[aria-current]")) b.setAttribute("aria-current", String(b.title === key));
  updateEditor();
  if (preview) {
    el("query").value = key ? "get " + quoted(key) + (snapshot ? " --snapshot " + quoted(snapshot) : "") :
      `put task/1 '{"title":"First task"}'`;
    if (row) showRow(row);
    else report("", "Run a put command to create a key.");
  }
}

function refresh(prefer, preview = true) {
  const branches = db.json(["branch", "list"]).branches;
  selected = branches.find(x => x.active).name;
  const options = document.createDocumentFragment();
  for (const b of branches) options.append(new Option(b.name, b.name, false, !!b.active));
  el("branch").replaceChildren(options);
  const snaps = db.json(["snapshot", "list"]).snapshots.map(x => x.name);
  if (!snaps.includes(snapshot)) snapshot = null;
  const keys = db.rows(["scan", "--keys", ...getSelector()]).map(x => x.id);
  nav("keys", keys, prefer, key => selectDoc(key));
  nav("snapshots", snaps, snapshot, name => {
    snapshot = snapshot === name ? null : name;
    refresh(current);
  });
  selectDoc(keys.includes(prefer) ? prefer : keys[0], preview);
}

async function reset() {
  const fresh = await createBloodDB(engine);
  fresh.json(["init", "--memory"]);
  fresh.json(["put", "config/api", '{\n  "timeout": 30,\n  "retries": 3\n}']);
  fresh.json(["put", "notes/launch", "--type", "text", "Keep a local copy of the demo.\nCheck the offline workflow."]);
  fresh.json(["put", "task/42", '{\n  "title": "Ship offline demo",\n  "status": "queued"\n}']);
  fresh.json(["snapshot", "create", "baseline"]);
  fresh.json(["put", "task/42", '{\n  "title": "Ship offline demo",\n  "status": "in progress",\n  "priority": 2\n}']);
  db = fresh;
  snapshot = null;
  refresh("task/42");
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

async function run(e) {
  e.preventDefault();
  const args = parseCommand(el("query").value.trim());
  const op = args[0];
  const readMemory = op === "search" || op === "vector" && ["get", "search"].includes(args[1]) || op === "edge" && args[1] === "list";
  const readonly = ["get", "get-many", "status", "history", "scan", "export", "log", "find", "diff", "verify"].includes(op)
    || (["snapshot", "branch"].includes(op) && args[1] === "list") || readMemory
    || op === "merge" && args[2] === "--dry-run";
  if (snapshot && !readonly) throw new Error("Return to the branch before editing");
  if (snapshot && (readMemory || ["get", "history", "scan", "export", "find", "log"].includes(op)) &&
      !(op === "search" ? args.filter((_, i) => i % 2 === 1) : args)
        .some(x => ["--commit", "--branch", "--snapshot", "--at"].includes(x))) {
    args.push(...getSelector());
  }
  if (!readonly && !(await canLeave())) return;
  const result = db.execute(args);
  if (!readonly) {
    snapshot = null;
    refresh(op === "put" ? args[1] : current, false);
  }
  if (args.includes("--raw") || !result.length) report("", result.length ? text(result) : "No results");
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
  snapshot = null;
  refresh(current);
});
on("fork", "click", async () => {
  if (!await canLeave()) return;
  const name = await ask("New branch", "Create", true);
  if (!name) return;
  db.json(["branch", "create", name, ...getSelector()]);
  db.json(["use", name]);
  snapshot = null;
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
on("history", "click", () => {
  const args = ["history", current, ...getSelector()];
  el("query").value = args.map(quoted).join(" ");
  report("", parseForDisplay(text(db.execute(args))));
});
on("delete", "click", async () => {
  if (await ask("Delete “" + current + "” from this branch?", "Delete")) {
    const result = db.json(["delete", current]);
    refresh(null, false);
    report("", result);
  }
});
on("save", "click", () => {
  if (snapshot) { snapshot = null; refresh(current); return; }
  const kind = el("type").value;
  const data = kind === "bytes" ? Uint8Array.from(atob(src.value), c => c.charCodeAt(0)) : dirty() ? src.value : exactText;
  db.json(["put", current, "--type", kind, "--stdin"], data);
  selectDoc(current);
});
on("open", "click", () => el("file").click());
on("file", "change", async () => {
  const [file] = el("file").files;
  el("file").value = "";
  if (!file || !await ask("Replace the in-memory database with “" + file.name + "”?", "Open")) return;
  if (file.size < 64 || file.size > 64 * 1024 * 1024) throw new Error("Use a format 2 file up to 64 MiB");
  const opened = await createBloodDB(engine, new Uint8Array(await file.arrayBuffer()));
  if (opened.json(["verify"]).format !== 2) throw new Error("Migrate format 1 using dump and load first");
  db = opened;
  snapshot = null;
  refresh(current);
});
on("download", "click", () => {
  if (dirty()) throw new Error("Save the revision before downloading the file");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([db.image()], {type: "application/octet-stream"}));
  link.download = "playground.bdb";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
});
on("reset", "click", async () => {
  if (await ask("Replace all in-memory data with the original example?", "Reset")) await reset();
});

setTheme(matchMedia("(prefers-color-scheme: dark)").matches);
on("theme", "click", () => setTheme(document.documentElement.dataset.theme !== "dark"));
on("guide-tab", "click", () => setMode(true));
on("workbench-tab", "click", () => setMode(false));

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
