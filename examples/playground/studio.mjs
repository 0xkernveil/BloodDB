// Shared by the inline module. Keep DOM construction separate from the engine's
// structured results, even for names and keys that look like markup.
function workspace(name) {
  for (const id of ["workbench", "review", "search", "graph", "guide"]) {
    el(id).hidden = id !== name;
    el(id + "-tab").setAttribute("aria-pressed", String(id === name));
  }
  if (name === "graph") graph();
  if (name === "review" && el("proposal").hidden) reviewBranches();
}

function control(label, callback) {
  const button = element("button", label);
  button.onclick = async () => {
    el("notice").hidden = true;
    try { await callback(); } catch (error) { complain(error); }
  };
  return button;
}

function table(columns, rows) {
  const grid = element("table");
  const head = grid.createTHead().insertRow();
  for (const name of columns) head.append(element("th", name));
  const body = grid.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) tr.append(element("td", value ?? "—"));
  }
  return grid;
}

function options(id, values, active) {
  const choices = document.createDocumentFragment();
  for (const value of values) choices.append(new Option(value, value));
  el(id).replaceChildren(choices);
  el(id).value = active;
}

const badge = (value, style = "") => element("span", value, "badge " + style);
const rank = n => n ? "#" + n : "—";
const shift = (a, b) => rank(a) + " → " + rank(b);

function updateViews(branches, snaps, log) {
  const names = branches.map(b => b.name);
  // Keep the proposal direction stable after jumping into the agent's log.
  const target = names.includes("main") ? "main" : selected;
  const source = selected !== target ? selected : names.find(name => name !== target) || target;
  options("target", names, target);
  options("source", names, source);
  options("track", names, source);
  const views = [...names.map(n => "branch:" + n), ...snaps.map(n => "snapshot:" + n),
    ...log.slice(-100).filter(c => c.rev).map(c => "rev:" + c.rev)];
  options("views", views, "");
  el("from").value = snaps.length ? "snapshot:" + snaps[0] : "branch:" + target;
  el("to").value = "branch:" + source;
  show("scope", "Choose branch:name, snapshot:name or rev:N. Revision ceilings apply to " + selected + ".");
  clearAnalysis();
  clearReview();
}

function clearAnalysis() {
  for (const id of ["ranks", "neighborhood", "transitions", "metrics"]) el(id).replaceChildren();
}

let proposal;
function clearReview() {
  proposal = null;
  el("proposal").hidden = true;
  el("summary").replaceChildren();
  el("gate-results").replaceChildren();
  el("merge").disabled = true;
  el("changes").replaceChildren();
}

function fields(before, after) {
  const object = row => row && row.doc !== null && typeof row.doc === "object" && !Array.isArray(row.doc);
  const value = row => row ? JSON.stringify(row.type ? row.text ?? row.base64 : row.doc) : "—";
  if ((before && !object(before)) || (after && !object(after))) {
    return [["Value", value(before), value(after)]];
  }
  const left = before?.doc ?? {}, right = after?.doc ?? {};
  const field = (obj, key) => Object.hasOwn(obj, key) ? JSON.stringify(obj[key]) : "—";
  const rows = [...new Set([...Object.keys(left), ...Object.keys(right)])]
    .map(key => [key, field(left, key), field(right, key)]).filter(([, a, b]) => a !== b);
  return rows.length ? rows : [["Value", value(before), value(after)]];
}

const gateInputs = {"assertions": "--assert", "unique-relations": "--unique-relation",
  "disjoint-relations": "--disjoint-relations", "atomic-prefixes": "--atomic-prefix"};

function gateOptions() {
  const args = [];
  for (const [id, flag] of Object.entries(gateInputs)) {
    // Spaces and tabs can be part of a prefix, relation or literal.
    for (const line of el(id).value.split(/\r?\n/)) {
      if (line.length) args.push(flag + "=" + line);
    }
  }
  if (el("no-dangling-edges").checked) args.push("--no-dangling-edges");
  return args;
}

function renderGates(plan, review) {
  const node = el("gate-results");
  node.replaceChildren();
  const problems = [];
  if (plan.retrieval) {
    const r = plan.retrieval;
    node.append(badge(r.regressed ? "Retrieval regression" : "Retrieval passed", r.regressed ? "bad" : "good"));
    if (r.regressed) {
      for (const q of r.query_drops) problems.push([q.id, "Retrieval @" + q.k,
        ["recall", "mrr", "ndcg"].map(m => m + " " + q["delta_" + m].toPrecision(4)).join(" · ")]);
    }
  }
  for (const v of plan.invariant_violations ?? []) {
    problems.push([v.id, v.rule, v.reason === "not_json" ? "Expected JSON" : "Assertion failed"]);
  }
  for (const v of plan.ontology_violations ?? []) {
    if (v.kind === "unique_relation") problems.push([v.from, "Unique " + v.relation, v.targets.join(" · ")]);
    if (v.kind === "disjoint_relations") problems.push([v.from + " → " + v.to, "Disjoint", v.relations.join(" / ")]);
    if (v.kind === "dangling_edge") problems.push([v.from + " → " + v.to, v.relation, "Missing " + v.missing]);
  }
  if (problems.length) node.append(element("h3", "Merge blocked"), table(["Entity", "Rule", "Finding"], problems));
  if (review.semantic_overlaps?.length) {
    node.append(element("h3", "Similar notes · warning only" + (review.overlaps_truncated ? " · top 64" : "")),
      table(["Incoming", "Candidate", "Cosine", "Shared neighbors"], review.semantic_overlaps.map(pair =>
        [pair.theirs_id, pair.ours_id, pair.cosine.toFixed(5), pair.shared_neighbors.join(", ") || "—"])));
  }
  return problems.length;
}

function renderSummary(report, full = report) {
  const {documents: docs, vectors, edges, protected_modifications: locked, verdict, source, target} = report;
  const counts = ["added", "updated", "deleted"].map((kind, i) => {
    const total = docs[kind].length + vectors[kind].length + (edges[kind] ?? edges.removed).length;
    return badge(["+ ", "~ ", "− "][i] + total + " " + kind);
  });
  const summary = el("summary");
  summary.replaceChildren();
  if (report !== full) summary.append(element("strong", "Selection"));
  summary.append(badge(verdict, verdict === "CLEAN" ? "good" : verdict === "BLOCKED" ? "bad" : "warn"),
    ...counts, badge(docs.conflicts.filter(c => !c.auto_mergeable).length + " conflicts"), badge(vectors.stale_embeddings.length + " stale embeddings"),
    badge(locked.length + " protected modifications"), badge(target + " #" + report.ours + " ← " + source + " #" + report.theirs));
  if (full.protected_modifications.length > locked.length) {
    summary.append(element("strong", "Full proposal"), badge(full.verdict, "bad"),
      badge(full.protected_modifications.length + " protected modifications"));
  }
}

function reviewBranches() {
  clearReview();
  const source = el("source").value, target = el("target").value;
  if (source === target) {
    show("summary", "Choose two different branches. Fork in Explorer or load the RAG demo to try a review.");
    return;
  }
  const prefixes = el("protect").value.split(",").map(x => x.trim()).filter(Boolean);
  const gates = gateOptions();
  const suite = el("eval-gate").checked ? el("suite").value : "";
  if (el("eval-gate").checked) gates.push("--eval-suite", "-");
  const threshold = el("overlap-threshold").value;
  const reviewArgs = ["review", source, "--into", target, ...prefixes.flatMap(p => ["--protect", p])];
  reviewArgs.push("--json-fields", ...gates);
  if (threshold) reviewArgs.push("--overlap-threshold", threshold);
  const report = db.json(reviewArgs, suite);
  const {documents: docs, vectors, edges, protected_modifications: locked} = report;
  // The target may have unrelated edits that are absent from this proposal.
  const keys = new Set();
  for (const kind of ["added", "updated", "deleted"]) {
    for (const id of docs[kind]) keys.add(id);
    for (const id of vectors[kind]) keys.add("@vector/" + id);
    for (const id of edges[kind] ?? edges.removed) keys.add(id);
  }
  if (!keys.size) {
    renderSummary(report);
    renderGates(report, report);
    return;
  }
  const diff = parseForDisplay(text(db.execute(["diff", "branch:" + target, "branch:" + source, "--values"])));
  const entries = [];
  const conflicts = new Map(docs.conflicts.map(c => [c.id, c]));
  const staleIds = new Set(vectors.stale_embeddings);
  const protectedIds = new Set(locked);
  for (const {id, change, before, after} of diff.changes) {
    if (!keys.has(id)) continue;
    const conflict = conflicts.get(id);
    const stale = staleIds.has(id);
    const box = element("input");
    box.type = "checkbox";
    box.checked = !protectedIds.has(id) && !stale && (!conflict || conflict.auto_mergeable);
    box.disabled = protectedIds.has(id);
    box.onchange = previewMerge;
    const label = element("label", undefined, "change");
    const effective = badge("");
    label.append(box, element("strong", id), badge(change), effective);
    if (box.disabled) label.append(badge("Protected", "bad"));
    if (stale) label.append(badge("Stale embedding", "warn"));
    if (conflict) label.append(badge(conflict.auto_mergeable ? "Auto-mergeable" :
      conflict.reason === "atomic_prefix" ? "Atomic conflict" :
      conflict.reason === "field_limit_exceeded" ? "Field merge limit exceeded" : "Conflict " + conflict.fields.join(", "), "bad"));
    entries.push({box, id, effective});
    el("changes").append(label, table(["Field", target, source], fields(before, after)));
  }
  if (entries.length !== keys.size) throw new Error("Incomplete comparison. Merge disabled.");
  proposal = {report, entries, gates, reviewArgs, suite};
  el("proposal").hidden = false;
  previewMerge();
}

function edgeParts(key) {
  return key.slice(6).split("/").map(s => s.replaceAll("%2F", "/").replaceAll("%25", "%"));
}

// Mirror the engine's endpoint matching for display. Always ask WASM for
// the guarded dry run as well, including conflicts and the actual write count.
function previewMerge() {
  el("merge").disabled = true;
  if (!proposal) return;
  const {report, entries, gates, reviewArgs, suite} = proposal;
  proposal.args = null;
  el("gate-results").replaceChildren();
  const only = el("selection").value !== "exclude";
  const ids = new Set(entries.filter(e => e.box.checked === only).map(e => e.id));
  let blocked = false;
  for (const {id, effective, box} of entries) {
    const related = memoryEnabled && (id.startsWith("@vector/") && ids.has(id.slice(8)) ||
      id.startsWith("@edge/") && edgeParts(id).some((part, i) => i !== 1 && ids.has(part)));
    const included = (ids.has(id) || related) === only;
    effective.textContent = included ? "Included" : "Skipped";
    if (included !== box.checked) blocked = true;
  }
  if (blocked || !entries.some(e => e.box.checked)) {
    renderSummary(report);
    return show("preview", blocked ? "Resolve linked selections. Match the Included / Skipped labels or switch mode."
      : "Select at least one change.");
  }
  const selection = [...ids].map(id => (only ? "--only=" : "--exclude=") + id);
  const args = ["merge", report.source, "--branch", report.target, "--json-fields", ...gates,
    "--if-head", String(report.ours), "--if-source-head", String(report.theirs),
    ...selection];
  try {
    const plan = db.json([...args, "--preview"], suite);
    show("preview", plan.changes + (plan.changes === 1 ? " write · " : " writes · ") + plan.resolved + " resolved · " + plan.conflicts.length + " conflicts");
    // Equal-target vectors can contribute overlaps without a visible checkbox.
    const selected = selection.length ? db.json([...reviewArgs, ...selection], suite) : report;
    renderSummary(selected, report);
    const problems = renderGates(plan, selected);
    el("merge").disabled = plan.verdict === "BLOCKED" || !plan.changes || !!plan.conflicts.length || !!problems;
    if (!el("merge").disabled) proposal.args = args;
  } catch (error) {
    renderSummary(report);
    show("preview", error.message);
  }
}

function mergeProposal() {
  if (dirty()) throw new Error("Save or discard your editor changes first.");
  const {args, report} = proposal;
  const result = db.json(args, proposal.suite);
  refresh(current);
  show("summary", "Merged " + result.changes + " changes into " + report.target + " · commit #" + result.commit);
}

function retrievalFilters() {
  const prefix = el("id-prefix").value;
  // Non-ASCII whitespace can be part of a predicate identifier or literal.
  const predicates = el("predicates").value.split("\n")
    .map(line => line.replace(/^[ \t\r]+|[ \t\r]+$/g, "")).filter(Boolean);
  return [...(prefix ? ["--prefix", prefix] : []), ...predicates.flatMap(line => ["--where", line])];
}

function searchArgs(allowVector = false) {
  const text = el("terms").value, vector = el("vector").value.trim();
  if (!text.trim() && !allowVector) throw new Error("Provide a text query for search diff or bisect.");
  if (!text.trim() && !vector) throw new Error("Enter a text query, a vector or both.");
  return [...(text.trim() ? ["--text", text] : []), ...(vector ? ["--vector", vector] : []),
    ...retrievalFilters()];
}

function retrievalView() {
  const view = /^(branch|snapshot|rev):(.+)$/.exec(el("to").value);
  if (!view) throw new Error("Use branch:name, snapshot:name or rev:N.");
  return ["--" + view[1], view[2], "--limit", el("top").value, ...(el("explain").checked ? ["--explain"] : [])];
}

const countLabel = (n, name) => n + " " + name + (n === 1 ? "" : "s");

function hitTable(output, hits) {
  if (!hits.length) return output.append(element("p", "No hits in this view."));
  output.append(table(["Rank", "Document", "Score", "Text", "Vector"], hits.map((h, i) =>
    [rank(i + 1), h.id, h.score.toFixed(5), rank(h.text_rank), rank(h.vector_rank ?? (h.rev ? i + 1 : null))])));
  for (const hit of hits) {
    if (!hit.explain) continue;
    const {bm25, cosine, rrf} = hit.explain;
    const details = element("details");
    details.append(element("summary", hit.id + " · score details"));
    if (rrf) details.append(element("p", "RRF · k = " + rrf.k + " · text " + rrf.text + " + vector " + rrf.vector));
    if (cosine !== null) details.append(element("p", "Cosine " + cosine));
    if (bm25) {
      details.append(element("p", "BM25 · " + countLabel(bm25.documents, "document") + " · length " + (bm25.doc_len ?? "—") +
        " · average " + bm25.avg_doc_len.toFixed(3)), table(["Term", "TF", "DF", "IDF", "Contribution"],
        bm25.terms.map(t => [t.term, t.tf, t.df, t.idf.toFixed(6), t.contribution.toFixed(6)])));
    }
    output.append(details);
  }
}

function rankings(compare) {
  const output = el("ranks");
  output.replaceChildren();
  if (compare) {
    const result = db.json(["search-diff", "--from", el("from").value, "--to", el("to").value,
      ...searchArgs(), "--limit", el("top").value]);
    output.append(table(["Document", "Rank", "Change", "Text", "Vector"], result.results.map(r =>
      [r.id, shift(r.from_rank, r.to_rank), r.rank_delta === null ? r.status.toUpperCase() :
        (r.rank_delta > 0 ? "+" : "") + r.rank_delta, shift(r.from_text_rank, r.to_text_rank),
        shift(r.from_vector_rank, r.to_vector_rank)])));
  } else {
    const args = searchArgs(true);
    const command = args[0] === "--vector" ? ["vector", "search", ...args.slice(1)] : ["search", ...args];
    hitTable(output, db.json([...command, ...retrievalView()]).hits);
  }
}

function graphContext() {
  const output = el("neighborhood");
  output.replaceChildren();
  const args = ["context", ...searchArgs(true), ...retrievalView()];
  for (const name of ["hops", "direction", "max-nodes", "max-edges"]) args.push("--" + name, el(name).value);
  if (el("relation").value) args.push("--relation", el("relation").value);
  // One WASM call pins seeds, documents and edges. Keep arbitrary JSON
  // numbers intact for display without changing how we format scores.
  const raw = text(db.execute(args));
  const {commit, rev, seeds, truncated} = JSON.parse(raw);
  const {nodes, edges} = parseForDisplay(raw);
  output.append(badge("Commit #" + commit + " · rev " + rev), badge(countLabel(nodes.length, "node")),
    badge(countLabel(edges.length, "edge")));
  if (truncated) output.append(badge("Truncated", "warn"));
  output.append(element("h3", "Ranked seeds"));
  hitTable(output, seeds);
  if (nodes.length) output.append(element("h3", "Documents"));
  for (const node of nodes) {
    const detail = element("details");
    detail.append(element("summary", (node.hop ? "Hop " + node.hop : "Seed") + " · " + node.id +
      (node.found ? " · rev " + node.rev + " · " + node.type : " · missing")));
    if (node.found) detail.append(element("pre", node.type === "text" ? node.text :
      node.type === "bytes" ? node.base64 : JSON.stringify(node.doc, null, 2)));
    output.append(detail);
  }
  if (edges.length) output.append(element("h3", "Connections"),
    table(["From", "Relation", "To", "Rev", "Properties"], edges.map(e =>
      [e.from, e.relation, e.to, e.rev, JSON.stringify(e.properties)])));
}

function bisectSearch() {
  const output = el("transitions");
  output.replaceChildren();
  const branch = el("track").value;
  const expected = el("expected").value;
  const result = db.json(["bisect", ...searchArgs(), "--branch", branch, "--expect", expected, "--top", el("top").value]);
  output.append(badge(result.monotonic ? "Monotonic" : "Non-monotonic", result.monotonic ? "good" : "warn"),
    badge(result.steps + " commits" + (result.truncated ? " · truncated" : "")),
    badge(result.passing ? "Passing" : "Outside top K", result.passing ? "good" : "bad"));
  for (const step of result.transitions) {
    output.append(element("p", "rev " + step.from_rev + " → " + step.to_rev + " · " + step.type +
      " · " + shift(step.from_rank, step.to_rank), "transition"));
  }
  const rev = result.culprit_rev;
  if (result.culprit_commit === null) return output.append(element("p", "No final regression located in this window."));
  const changes = result.culprit_changes;
  output.append(control("Inspect culprit · rev " + rev + " · commit #" + result.culprit_commit + " →", async () => {
    if (!await canLeave()) return;
    const commit = db.rows(["log", "--branch", branch]).find(c => c.commit === result.culprit_commit);
    if (!commit) throw new Error("Commit missing from the branch log.");
    if (branch !== selected) db.json(["use", branch]);
    snapshot = null;
    historical = commit;
    refresh(changes.documents.updated[0] ?? changes.documents.added[0] ?? expected, false);
    report("Culprit changes · rev " + rev, changes);
    workspace("workbench");
  }), element("pre", JSON.stringify(changes, null, 2)));
}

function evaluateSuite() {
  const output = el("metrics");
  output.replaceChildren();
  const r = db.json(["eval", "--suite-stdin", "--compare", el("from").value, el("to").value,
    "--k", el("top").value, ...retrievalFilters()], el("suite").value);
  const delta = n => (n > 0 ? "+" : "") + n.toFixed(3);
  const metrics = ["recall", "mrr", "ndcg"];
  output.append(badge(r.regressed ? "Regression" : "No aggregate regression", r.regressed ? "bad" : "good"),
    table(["Metric", "From", "To", "Delta"], metrics.map((m, i) =>
      [["Recall@K", "MRR@K", "NDCG@K"][i], r.aggregate.from[m].toFixed(3), r.aggregate.to[m].toFixed(3),
        delta(r.aggregate["delta_" + m])])),
    table(["Query", "K", "Δ Recall", "Δ MRR", "Δ NDCG", "Result"], r.queries.map(q =>
      [q.id, q.k, ...metrics.map(m => q["delta_" + m].toPrecision(4)), q.regressed ? "Regressed" : q.improved ? "Improved" : "Stable"])));
}

function svgElement(tag, attributes) {
  const part = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attributes)) part.setAttribute(k, String(v));
  return part;
}

function graph() {
  const docs = new Set(), nodes = new Set(), links = [];
  for (const {id} of records) {
    if (memoryEnabled && id.startsWith("@edge/")) {
      const [from, relation, to] = edgeParts(id);
      links.push({from, relation, to});
      nodes.add(from).add(to);
    } else if (memoryEnabled && id.startsWith("@vector/")) nodes.add(id.slice(8));
    else { docs.add(id); nodes.add(id); }
  }
  show("graph-view", "Explorer / " + el("position").textContent);
  const ids = [...nodes].sort();
  options("focus-node", ids, nodes.has(current) ? current : links[0]?.from ?? ids[0] ?? "");
  function draw(id) {
    const inspector = el("inspector");
    const drawing = el("drawing");
    inspector.replaceChildren();
    drawing.replaceChildren();
    if (!id) return show("graph-size", "No nodes in this view.");
    el("focus-node").value = id;
    const adjacent = links.filter(e => e.from === id || e.to === id);
    const neighbors = adjacent.map(e => e.from === id ? e.to : e.from);
    const visible = [...new Set([id, ...neighbors, ...ids])].slice(0, 9);
    show("graph-size", visible.length + " of " + ids.length + " nodes · " + links.length + " edges · focus to explore");
    const svg = svgElement("svg", {viewBox: "0 0 760 490", "aria-label": "Directed relationships"});
    const marker = svgElement("marker", {id: "arrow", markerWidth: 7, markerHeight: 7, refX: 6, refY: 3, orient: "auto"});
    marker.append(svgElement("path", {d: "M0 0L6 3L0 6Z", fill: "var(--good)"}));
    svg.append(marker);
    const positions = new Map(visible.map((key, i) => {
      const t = (i - 1) * 2 * Math.PI / (visible.length - 1);
      return [key, i ? [380 + 290 * Math.cos(t), 238 + 188 * Math.sin(t)] : [380, 238]];
    }));
    for (const {from, to, relation} of links) {
      if (!positions.has(from) || !positions.has(to)) continue;
      const [x, y] = positions.get(from), [u, v] = positions.get(to);
      const length = Math.hypot(u - x, v - y);
      const a = (u - x) / length, b = (v - y) / length;
      const d = length ? `M${x} ${y}Q${(x+u)/2-b*22} ${(y+v)/2+a*22} ${u-a*17} ${v-b*17}`
        : `M${x-10} ${y}c-50 -54 70 -54 22 -10`;
      const path = svgElement("path", {d, fill: "none", stroke: "var(--good)", "stroke-width": 2, "marker-end": "url(#arrow)"});
      const title = svgElement("title", {});
      title.textContent = from + " → " + relation + " → " + to;
      path.append(title);
      svg.append(path);
    }
    for (const [key, [x, y]] of positions) {
      const node = svgElement("g", {transform: `translate(${x} ${y})`, tabindex: 0, role: "button", "aria-label": key});
      node.append(svgElement("circle", {r: 12, fill: key === id ? "var(--accent)" : "var(--ink)"}));
      const label = svgElement("text", {y: 36, "text-anchor": "middle"});
      label.textContent = key.length > 18 ? key.slice(0, 16) + "…" : key;
      node.append(label);
      node.onclick = () => draw(key);
      node.onkeydown = e => {
        if (["Enter", " "].includes(e.key)) { e.preventDefault(); draw(key); el("focus-node").focus(); }
      };
      svg.append(node);
    }
    drawing.append(svg);
    inspector.append(element("h2", id));
    if (docs.has(id)) {
      const row = parseForDisplay(text(db.execute(["get", id, ...getSelector()])));
      inspector.append(element("pre", JSON.stringify(row, null, 2)), control("Open in Explorer →", async () => {
        if (!await canLeave()) return;
        el("filter").value = "";
        refresh(id);
        workspace("workbench");
      }));
    } else inspector.append(element("p", "No live document for this endpoint."));
    for (const outgoing of [true, false]) {
      const list = adjacent.filter(e => (outgoing ? e.from : e.to) === id);
      inspector.append(element("h3", (outgoing ? "Outgoing" : "Incoming") + " · " + list.length));
      for (const e of list) {
        const key = outgoing ? e.to : e.from;
        inspector.append(control(e.relation + (outgoing ? " → " : " ← ") + key, () => draw(key)));
      }
    }
  }
  el("focus-node").onchange = () => draw(el("focus-node").value);
  draw(el("focus-node").value);
}
