// Run against a fresh WASM volume. All values, revisions, rankings and guards
// shown in the tours come from BloodDB, including the final verification.
export function startScenario(kind, volume) {
  const commands = [];
  function run(args, edits) {
    const data = typeof edits === "string" ? edits : edits?.map(row => JSON.stringify(row)).join("\n");
    const result = Array.isArray(edits) || args[0] === "edge" ? volume.rows(args, data) : volume.json(args, data);
    const line = args.map(s => /^[\w:/@.-]+$/.test(s) ? s : JSON.stringify(s)).join(" ");
    commands.push(data ? line + "\n" + data : line);
    // Keep an interactive session bounded even if the user explores for hours.
    if (commands.length > 40) commands.shift();
    return result;
  }
  run(["init", "--memory"]);
  const scenario = {agent: agentReview, time: revisionBrowser, memory: memoryComparison, rag: regressionReview, gates: mergeGates}[kind];
  if (!scenario) throw new RangeError("Unknown demo");
  const steps = scenario(run);
  return {kind, commands, ...steps, verify: () => volume.json(["verify"])};
}

function agentReview(run) {
  const key = "order/1042";
  const branch = "agent-1";
  const receipt = "receipt/1042";
  const initial = {refund: "pending", owner: "Sam", priority: "normal"};
  run(["put", key, JSON.stringify(initial)]);
  const base = run(["snapshot", "create", "baseline"]);
  run(["branch", "create", branch, "--snapshot", "baseline"]);
  run(["batch", "--atomic", "--branch", branch, "--if-head", String(base.commit)], [
    {op: "put", id: key, doc: {...initial, refund: "paid", owner: "Jo"}},
    {op: "put", id: receipt, doc: {ref: "FAKE-42"}}
  ]);
  run(["put", key, JSON.stringify({...initial, priority: "urgent"}), "--if-head", String(base.commit)]);
  const baseline = run(["get", key, "--snapshot", "baseline"]);
  let stage = "review";
  let diff = run(["diff", "snapshot:baseline", branch, "--values"]);
  let preview;
  const merge = ["merge", branch, "--branch", "main", "--json-fields"];
  function view() {
    return {stage, key, baseline, diff, preview, main: run(["get", key, "--branch", "main"])};
  }
  function clean() {
    if (stage !== "review") throw new Error("Restart to review the original proposal");
    const proposal = diff.changes.find(row => row.id === key).after.doc;
    run(["batch", "--atomic", "--branch", branch, "--if-head", String(diff.to)], [
      {op: "put", id: key, doc: {...baseline.doc, owner: proposal.owner}},
      {op: "delete", id: receipt}
    ]);
    diff = run(["diff", "snapshot:baseline", branch, "--values"]);
    preview = run([...merge, "--dry-run"]);
    stage = "preview";
  }
  function accept() {
    if (stage !== "preview" || preview.conflicts.length) throw new Error("Review a clean merge first");
    run([...merge, "--if-head", String(preview.ours), "--if-source", String(preview.theirs)]);
    stage = "merged";
  }
  function rollback() {
    if (!["review", "preview"].includes(stage)) throw new Error("Restart before dropping a branch");
    run(["branch", "drop", branch]);
    stage = "dropped";
  }
  return {view, clean, accept, rollback};
}

function revisionBrowser(run) {
  const key = "launch/banner";
  for (const [headline, action] of [
    ["Private beta", "Request access"], ["Open beta", "Try it now"], ["Sold out", "Join waitlist"]
  ]) run(["put", key, JSON.stringify({headline, action})]);
  let selected = run(["history", key]).revisions[0].rev;
  let restored;
  let head;
  function view() {
    const {revisions} = run(["history", key]);
    const current = revisions.at(-1);
    const prior = run(["get", key, "--rev", String(selected)]);
    head = run(["status"]).commit;
    return {key, revisions, current, prior, restored};
  }
  function select(rev) {
    selected = rev;
    restored = undefined;
  }
  function restore() {
    if (head === undefined) throw new Error("Select a previous revision");
    restored = run(["restore", key, "--rev", String(selected), "--if-head", String(head)]);
    head = undefined;
  }
  return {view, select, restore};
}

function memoryComparison(run) {
  const branch = "experiment";
  const initial = [
    {op: "put", id: "guide", doc: {title: "Quick start"}},
    {op: "vector", id: "guide", vector: [1, 0, 0]},
    {op: "put", id: "faq", doc: {title: "Troubleshooting"}},
    {op: "vector", id: "faq", vector: [0.6, 0.8, 0]},
    {op: "put", id: "api", doc: {title: "API reference"}},
    {op: "vector", id: "api", vector: [0, 1, 0]},
    {op: "edge", from: "guide", relation: "links", to: "api"}
  ];
  const batch = run(["batch", "--atomic"], initial);
  const base = run(["branch", "create", branch]);
  run(["batch", "--atomic", "--branch", branch, "--if-head", String(base.commit)], [
    {op: "put", id: "guide", doc: {title: "Developer guide"}},
    {op: "vector", id: "guide", vector: [0.28, 0.96, 0]},
    {op: "unedge", from: "guide", relation: "links", to: "api"},
    {op: "edge", from: "guide", relation: "links", to: "faq"}
  ]);
  const queries = [[1, 0, 0], [0, 1, 0], [0.6, 0.8, 0]];
  let index = 0;
  function view() {
    const views = ["main", branch].map(name => {
      const flags = ["--branch", name];
      const result = run(["vector", "search", JSON.stringify(queries[index]), "--limit", "3", ...flags]);
      const links = run(["edge", "list", "guide", ...flags]);
      const title = run(["get", "guide", ...flags]).doc.title;
      return {name, result, links, title};
    });
    return {views, queries, index, edits: batch.length, commit: base.commit};
  }
  return {view, select(i) { index = i; }};
}

export const regressionSuite = [
  {id: "deploy", text: "deployment", relevant: ["deployment-guide"]},
  {id: "rollback", text: "rollback", relevant: ["rollback-plan"]}
].map(row => JSON.stringify(row)).join("\n");

function regressionReview(run) {
  const key = "deployment-guide";
  const branch = "agent-rag";
  run(["batch", "--atomic"], [
    {op: "put", id: key, doc: {title: "Deployment", steps: "Deployment checklist"}},
    {op: "vector", id: key, vector: [1, 0]},
    {op: "put", id: "rollback-plan", doc: {title: "Rollback after a failed deployment"}},
    {op: "put", id: "canary", doc: {title: "Monitor a canary deployment"}},
    {op: "put", id: "staging", doc: {title: "Prepare staging before a deployment"}},
    {op: "edge", from: key, relation: "requires", to: "staging"},
    {op: "edge", from: "staging", relation: "precedes", to: "canary"},
    {op: "edge", from: "canary", relation: "fallback", to: "rollback-plan"}
  ]);
  run(["snapshot", "create", "baseline"]);
  run(["branch", "create", branch]);
  const put = (id, doc) => run(["put", id, JSON.stringify(doc), "--branch", branch]);
  put("release-notes", {title: "Release checklist"});
  put(key, {title: "Archive", steps: "See the old runbook"});
  put("release-notes", {title: "Release checklist", owner: "Ops"});
  const views = ["snapshot:baseline", "branch:" + branch];
  const diff = run(["search-diff", "--from", views[0], "--to", views[1], "--text", "deployment", "--limit", "3"]);
  let trace, review, merged, metrics;
  function bisect() {
    trace = run(["bisect", "--branch", branch, "--text", "deployment", "--expect", key, "--top", "3"]);
  }
  function inspect() {
    review = run(["review", branch, "--into", "main"]);
    metrics = run(["eval", "--suite-stdin", "--compare", ...views, "--k", "3"], regressionSuite);
  }
  function accept() {
    merged = run(["merge", branch, "--branch", "main", "--only", "release-notes", "--json-fields",
      "--if-head", String(review.ours), "--if-source-head", String(review.theirs)]);
    metrics = run(["eval", "--suite-stdin", "--compare", views[0], "branch:main", "--k", "3"], regressionSuite);
  }
  return {bisect, inspect, accept, view: () => ({key, diff, trace, review, merged, metrics})};
}

function mergeGates(run) {
  const branch = "agent-travel", key = "booking/101";
  const stay = (arrival, departure) => ({op: "put", id: key,
    doc: {arrival: "2026-06-" + arrival, departure: "2026-06-" + departure}});
  run(["batch", "--atomic"], [stay(10, 20), ...["customer/acme", "free", "enterprise"]
    .map(id => ({op: "put", id, doc: {name: id}}))]);
  run(["snapshot", "create", "baseline"]);
  run(["branch", "create", branch]);
  function propose(target, booking, tier, id, vector) {
    run(["batch", "--atomic", "--branch", target], [
      booking, {op: "edge", from: "customer/acme", relation: "tier", to: tier},
      {op: "put", id, doc: {note: "Acme pricing for the " + tier + " plan"}},
      {op: "vector", id, vector}, {op: "edge", from: id, relation: "about", to: "customer/acme"}
    ]);
  }
  propose("main", stay(18, 20), "enterprise", "fact/pricing-main", [1, 0]);
  propose(branch, stay(10, 15), "free", "fact/pricing-agent", [1, 0.05]);
  const assertion = "booking/:arrival<@departure", unique = "tier", threshold = "0.95";
  const gates = ["--json-fields", "--assert", assertion, "--unique-relation", unique];
  return {assertion, unique, threshold, view: () => ({
    review: run(["review", branch, ...gates, "--overlap-threshold", threshold]),
    preview: run(["merge", branch, ...gates, "--dry-run"])
  })};
}
