// Keep tour data separate from any file opened in the editor. All dynamic
// content is inserted as text, including the command transcript.
function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  el("theme").setAttribute("aria-pressed", String(dark));
}

function element(tag, value, style) {
  const part = document.createElement(tag);
  if (value !== undefined) part.textContent = value;
  if (style) part.className = style;
  return part;
}

function guideError(error) {
  show("demo-error", [error.code, error.message].filter(Boolean).join(" · "));
  el("demo-error").hidden = false;
}

function mountGuide(module) {
  let tour, volume, sequence = 0;
  let active = "agent";
  const buttons = document.querySelectorAll("[data-demo]");
  const panel = el("demo-view");
  const actions = el("demo-actions");

  async function start(kind) {
    const request = ++sequence;
    active = kind;
    el("inspect").disabled = true;
    el("demo-error").hidden = true;
    panel.replaceChildren();
    actions.replaceChildren();
    show("proof", "");
    show("trace", "");
    for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.demo === kind));
    try {
      const fresh = await createBloodDB(module);
      if (sequence !== request) return;
      const scenario = startScenario(kind, fresh);
      volume = fresh;
      tour = scenario;
      render();
      el("inspect").disabled = false;
    } catch (error) {
      if (sequence === request) guideError(error);
    }
  }

  function action(label, run, primary = false) {
    const button = element("button", label, primary ? "primary" : "");
    button.onclick = () => {
      try {
        run();
        render();
        // Replacing controls must not leave keyboard focus on the document body.
        const selection = panel.querySelector('[aria-pressed="true"]');
        (selection || actions.querySelector("button") || el("restart")).focus({preventScroll: true});
      } catch (error) { guideError(error); }
    };
    return button;
  }

  function choices(entries, selected, label, describe) {
    const list = element("div", undefined, "choices");
    list.setAttribute("role", "group");
    list.setAttribute("aria-label", label);
    entries.forEach((value, i) => {
      const button = action(describe(value, i), () => tour.select(value));
      button.setAttribute("aria-pressed", String(selected === value));
      list.append(button);
    });
    panel.append(list);
  }

  function headline(kicker, title, copy) {
    show("demo-kicker", kicker);
    show("demo-title", title);
    show("demo-copy", copy);
  }

  function review({stage, key, baseline, main, diff, preview}) {
    const finished = stage === "merged" || stage === "dropped";
    const titles = {
      review: ["The agent invented a refund.",
        "It marked a pending refund as paid, invented a receipt and reassigned the order. Meanwhile, main raised its priority. Drop the branch or keep only the new owner."],
      preview: ["One useful edit survives review.",
        "The draft now keeps the refund pending and removes the fake receipt. A three-way merge can combine the new owner with the priority change on main."],
      dropped: ["Branch dropped. Main kept its changes.",
        "The agent’s writes are absent from main. The baseline snapshot remains readable. Dropping a branch does not erase its history."],
      merged: ["Merged with both heads checked.",
        "Main kept the urgent priority and received the new owner. The refund is still pending. The original snapshot remains available."]
    };
    headline(`${key} · ${finished ? "result" : "diff"}`, ...titles[stage]);
    const table = element("table", undefined, "demo-table");
    table.setAttribute("aria-label", "Order fields compared with the baseline");
    const header = table.createTHead().insertRow();
    const columns = finished ? ["Field", "Baseline", "main"] : ["Field", "Baseline", "main", "agent-1"];
    for (const label of columns) {
      const th = element("th", label);
      th.scope = "col";
      header.append(th);
    }
    const body = table.createTBody();
    const proposed = diff.changes.find(row => row.id === key).after.doc;
    const fake = diff.changes.find(row => row.change === "added");
    function row(name, old, ours, theirs) {
      const tr = body.insertRow();
      const label = element("th", name);
      label.scope = "row";
      tr.append(label, element("td", old), element("td", ours, ours !== old ? "own" : ""));
      if (!finished) {
        const color = theirs === old ? "" : name === "owner" ? "keep" : "warn";
        tr.append(element("td", theirs, color));
      }
    }
    for (const field of Object.keys(baseline.doc)) {
      row(field, baseline.doc[field], main.doc[field], proposed[field]);
    }
    if (!finished && fake) row("receipt", "—", "—", fake.after.doc.ref);
    panel.append(table);
    if (stage === "preview") {
      const {ours, theirs, conflicts} = preview;
      panel.append(element("p", `Preview · ${conflicts.length} conflicts · main #${ours} · agent-1 #${theirs}`, "demo-note"));
      const button = action("Merge with guards", tour.accept, true);
      button.disabled = conflicts.length > 0;
      actions.append(button);
    }
    if (stage === "review") actions.append(action("Keep owner only →", tour.clean, true));
    if (!finished) actions.append(action("Drop agent-1", tour.rollback));
    else {
      const retry = element("button", "Try the other outcome", "primary");
      retry.onclick = () => start("agent");
      actions.append(retry);
    }
  }

  function historyView({key, current, prior, restored, revisions}) {
    headline(`${key} · ${revisions.length} revisions`, "Bring back an earlier banner.",
      "Pick an earlier revision to compare it with the current one. Restore adds a new revision, preserving the full history.");
    choices(revisions.slice(0, -1).map(row => row.rev), prior.rev, "Previous revisions", n => "rev " + n);
    const pair = element("div", undefined, "demo-pair");
    for (const [label, row] of [["Selected", prior], ["Current", current]]) {
      const box = element("div", undefined, "demo-pane");
      box.append(element("span", `${label} · rev ${row.rev}`, "demo-label"),
        element("h3", row.doc.headline), element("p", row.doc.action));
      pair.append(box);
    }
    panel.append(pair);
    if (restored) panel.append(element("p",
      `Restored rev ${restored.restored_from_rev} as rev ${restored.rev}. Choose another revision to go back again.`, "demo-note"));
    const restore = action(`Restore rev ${prior.rev}`, tour.restore, true);
    restore.disabled = !!restored;
    actions.append(restore);
  }

  function memoryView({views, queries, index, edits, commit}) {
    headline(`Commit #${commit} · ${edits} atomic edits`, "Same query, different memories.",
      "One batch stored documents, vectors and a link. The experiment branch rewrote the guide, its embedding and its link together. Choose a synthetic query to compare exact cosine scores.");
    choices(queries.map((_, i) => i), index, "Query vector", i => JSON.stringify(queries[i]));
    const pair = element("div", undefined, "demo-pair");
    for (const {name, result, links, title} of views) {
      const box = element("div", undefined, "demo-pane");
      box.append(element("span", `${name} · commit #${result.commit}`, "demo-label"), element("h3", title));
      for (const {id, score} of result.hits) {
        const ranking = element("div", undefined, "ranking");
        const meter = element("meter");
        meter.setAttribute("aria-label", id + " cosine score");
        meter.value = score;
        ranking.append(element("span", id), meter, element("span", score.toFixed(3)));
        box.append(ranking);
      }
      for (const link of links) {
        const edge = element("div", undefined, "edge");
        edge.append(element("span", link.from), element("small", `— ${link.relation} →`), element("span", link.to));
        box.append(edge);
      }
      pair.append(box);
    }
    panel.append(pair);
  }

  function regressionView({key, diff, trace, review, merged, metrics}) {
    const lost = diff.results.find(row => row.id === key);
    if (!trace) {
      headline("01 / Search diff", "The deployment guide vanished.",
        "A deployment query used to return the guide first. Compare the top three hits on the baseline and the agent branch.");
      panel.append(table(["Document", "Rank", "Change"], diff.results.map(r =>
        [r.id, shift(r.from_rank, r.to_rank), r.status.toUpperCase()])));
      actions.append(action("Bisect agent history →", tour.bisect, true));
    } else if (!review) {
      headline("02 / Bisect", "The break starts at rev " + trace.culprit_rev + ".",
        "The guide changed before the final release notes edit. Inspect the proposal and measure both queries.");
      panel.append(element("p", key + " · " + shift(lost.from_rank, lost.to_rank) + " · " + trace.steps + " commits"),
        element("pre", JSON.stringify(trace.culprit_changes, null, 2)));
      actions.append(action("Review agent changes →", tour.inspect, true));
    } else {
      headline(merged ? "04 / Guarded merge" : "03 / " + review.verdict,
        merged ? "Release notes merged. The guide still ranks first." : "The text changed without a new vector.",
        merged ? "Both head guards passed. Compare main against the original baseline below." :
          "Stale embedding: " + review.vectors.stale_embeddings.join(", ") + ". Keep the release notes and leave the guide on the agent branch.");
      panel.append(table(["Query", "Recall@3", "MRR@3", "NDCG@3"], metrics.queries.map(q =>
        [q.id, q.to.recall, q.to.mrr, q.to.ndcg])));
      if (!merged) actions.append(action("Merge release-notes only", tour.accept, true));
    }
  }

  function render() {
    el("demo-error").hidden = true;
    const scroll = panel.querySelector(".choices")?.scrollTop || 0;
    const view = tour.view();
    panel.replaceChildren();
    actions.replaceChildren();
    ({agent: review, time: historyView, memory: memoryView, rag: regressionView})[tour.kind](view);
    const list = panel.querySelector(".choices");
    if (list) list.scrollTop = scroll;
    const check = tour.verify();
    show("proof", `Verified · ${check.transactions} transactions · ${(check.bytes / 1024).toFixed(1)} KiB`);
    show("trace", tour.commands.concat("verify").join("\n"));
  }

  for (const button of buttons) button.onclick = () => start(button.dataset.demo);
  el("restart").onclick = () => start(active);
  el("inspect").onclick = async () => {
    try {
      if (!await ask("Replace the editor’s in-memory file and unsaved edits with a copy of this demo?", "Open copy")) return;
      const copy = await createBloodDB(module, volume.image());
      copy.json(["verify"]);
      loadVolume(copy, demoKeys[tour.kind]);
      el("workbench-tab").focus();
    } catch (error) { guideError(error); }
  };
  return start(active);
}
