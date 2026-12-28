import {chromium} from "../build/qa/node_modules/playwright-core/index.mjs";
import {pathToFileURL} from "node:url";
import {resolve} from "node:path";
import {execFileSync} from "node:child_process";
import assert from "node:assert/strict";

const browser = await chromium.launch({channel: "chrome", headless: true});
try {
  const page = await browser.newPage({viewport: {width: 1536, height: 1024}});
  const error = [];
  page.on("pageerror", e => error.push(e.message));
  page.on("console", m => { if (m.type() === "error") error.push(m.text()); });
  page.on("request", r => { if (!["file:", "blob:", "data:"].includes(new URL(r.url()).protocol)) error.push(r.url()); });
  page.setDefaultTimeout(5000);
  await page.goto(pathToFileURL(resolve("build/playground.html")).href);
  const ready = page.locator("#state").filter({hasText: /^In memory$/});
  await ready.waitFor();
  await page.click("#workbench-tab");
  const content = async s => (await page.locator(s).innerText()).trim();
  assert.equal(await content("#state"), "In memory", error.join(","));
  assert.equal(await content("#key"), "task/42");
  for (const [width, height] of [[1536, 1024], [1366, 768], [390, 844]]) {
    await page.setViewportSize({width, height});
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await page.screenshot({path: "build/qa/view-" + width + ".png", fullPage: false});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  await page.locator("#content").fill('{"title":"Updated","status":"ready"}');
  await page.click("#save");
  assert.equal(await content("#rev"), "rev 5");
  await page.click("#snapshots button");
  assert.equal(await content("#rev"), "rev 3");
  assert.ok(await page.locator("#content").evaluate(x => x.readOnly));
  await page.click("#save");
  assert.equal(await content("#rev"), "rev 5");
  await page.click("#fork");
  await page.fill("#name", "agent");
  await page.click("#ok");
  await page.waitForFunction(() => document.getElementById("branch").value === "agent");
  await page.click("#history");
  assert.match(await content("#result"), /revisions/);
  await page.selectOption("#branch", "main");
  await page.click("#examples");
  await page.locator("#choices button").filter({hasText: "diff snapshot"}).click();
  await page.click("#run");
  assert.match(await content("#result"), /changes/);
  await page.fill("#query", "put example --type text '<b>escaped</b>'");
  await page.click("#run");
  assert.equal(await content("#key"), "example");
  assert.equal(await page.locator("#highlight b").count(), 0);
  await page.click("#snap");
  await page.fill("#name", "test");
  await page.click("#ok");
  await page.getByRole("button", {name: "test", exact: true}).waitFor();
  const promise = page.waitForEvent("download");
  await page.click("#download");
  const file = await (await promise).path();
  const report = JSON.parse(execFileSync(resolve("build/blooddb"), ["verify", file]));
  assert.equal(report.latest_rev, 6);
  await page.click("#reset");
  await page.click("#ok");
  await page.waitForFunction(() => document.getElementById("rev").textContent === "rev 4");
  await page.setInputFiles("#file", file);
  await page.click("#ok");
  await page.getByRole("button", {name: "example", exact: true}).click();
  assert.equal(await page.inputValue("#content"), "<b>escaped</b>");
  const run = async line => {
    await page.fill("#query", line);
    await page.click("#run");
    return content("#result");
  };
  await page.setViewportSize({width: 1440, height: 900});
  assert.match(await run("vector put task/42 [1,0,0,0]"), /@vector/);
  assert.match(await run("edge add task/42 mentions notes/launch"), /@edge/);
  assert.equal(JSON.parse(await run("vector search [1,0,0,0]")).hits[0].id, "task/42");
  assert.equal(JSON.parse(await run("edge list task/42")).to, "notes/launch");
  await page.getByRole("button", {name: "test", exact: true}).click();
  assert.equal(JSON.parse(await run("vector search [1,0,0,0]")).hits.length, 0);
  assert.match(await run("vector put task/42 [2,0,0,0]"), /Return to the branch/);
  await page.click("#save");
  await page.getByRole("button", {name: "example", exact: true}).click();
  await page.fill("#content", "Unsaved");
  await page.getByRole("button", {name: "config/api", exact: true}).click();
  await page.click("#cancel");
  assert.equal(await page.inputValue("#content"), "Unsaved");
  await page.click("#delete");
  await page.click("#ok");
  assert.match(await run("get example"), /No live document/);
  // JSON.stringify normally rounds i64s and drops insignificant zeros.
  const numbers = '{"max":9223372036854775807,"small":-0,"weight":1.2300}';
  await run("put numbers '" + numbers + "'");
  const rendered = await run("get numbers");
  assert.match(rendered, /9223372036854775807/);
  assert.match(rendered, /1\.2300/);
  assert.match(rendered, /-0/);
  assert.equal(await page.inputValue("#content"), numbers);
  // Load enough entries to exercise both directions of the bounded list.
  const native = (op, ...args) => execFileSync(resolve("build/blooddb"), [op, file, ...args]);
  const keys = Array.from({length: 340}, (_, i) =>
    JSON.stringify({op:"put", id:"key/" + String(i).padStart(3, "0"), text:String(i)}));
  execFileSync(resolve("build/blooddb"), ["batch", file, "--atomic"], {input:keys.join("\n")});
  const bom = "\ufeffFirst\r\nLast";
  native("put", "bom", "--type", "text", bom);
  await page.setInputFiles("#file", file);
  await page.click("#ok");
  await page.getByRole("button", {name: "bom", exact: true}).click();
  assert.equal(await page.inputValue("#content"), "\ufeffFirst\nLast");
  await page.click("#save");
  const download = page.waitForEvent("download");
  await page.click("#download");
  const saved = await (await download).path();
  assert.equal(execFileSync(resolve("build/blooddb"), ["get", saved, "bom", "--raw"]).toString(), bom);
  assert.ok(await page.locator("#keys button").count() <= 102);
  await page.locator("#keys button.jump").last().click();
  await page.getByRole("button", {name: "key/150", exact: true}).click();
  assert.equal(await page.inputValue("#content"), "150");
  await page.locator("#keys button.jump").first().click();
  await page.locator("#keys button.jump").last().click();
  assert.equal(await page.locator('#keys [aria-current="true"]').innerText(), "key/150");
  await page.setInputFiles("#file", {name: "broken.bdb", mimeType: "application/octet-stream", buffer: Buffer.alloc(12288)});
  await page.click("#ok");
  await page.waitForFunction(() => document.getElementById("context").innerText.startsWith("ERR_"));
  assert.equal(await page.inputValue("#content"), "150");

  // Reload the offline page so each viewport starts with a fresh WASM volume.
  for (const [width, height] of [[1536, 1024], [390, 844], [320, 640]]) {
    await page.setViewportSize({width, height});
    await page.reload();
    await ready.waitFor();
    await page.locator("#scenario").selectOption("rag");
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", {name: "Load demo", exact: true}).click();
    await dialog.waitFor({state: "hidden"});
    const selectedKey = page.locator("#key").filter({hasText: /^deployment-guide$/});
    await selectedKey.waitFor();

    const checkLayout = async id => {
      await page.locator("#" + id).waitFor();
      assert.equal(await page.locator("#" + id + "-tab").getAttribute("aria-pressed"), "true");
      const [w, h, scroll] = await page.evaluate(() => [innerWidth, innerHeight, document.documentElement.scrollWidth]);
      assert.deepEqual([w, h], [width, height]);
      assert.ok(scroll <= w, `${id} at ${width}×${height} overflowed to ${scroll}px`);
    };

    await page.locator("#review-tab").click();
    await page.locator("#protect").fill("deployment");
    await page.locator("#compare").click();
    await page.locator("#summary").getByText("BLOCKED", {exact: true}).waitFor();
    const changes = page.locator("#changes");
    const locked = changes.getByRole("checkbox", {name: /deployment-guide/});
    assert.ok(await locked.isDisabled());
    assert.equal(await locked.isChecked(), false);
    const notes = changes.getByRole("checkbox", {name: /release-notes/});
    const merge = page.locator("#merge");
    await notes.uncheck();
    assert.ok(await merge.isDisabled());
    await notes.check();
    await page.locator("#preview").filter({hasText: /^1 write .* 0 conflicts$/}).waitFor();
    assert.ok(await merge.isEnabled());
    await checkLayout("review");

    await page.locator("#search-tab").click();
    assert.equal(await page.inputValue("#terms"), "deployment");
    assert.equal(await page.inputValue("#to"), "branch:agent-rag");
    await page.locator("#shift").click();
    const lost = page.locator("#ranks").getByRole("row", {name: /deployment-guide/});
    await lost.waitFor();
    const cells = await lost.getByRole("cell").allInnerTexts();
    assert.deepEqual(cells.slice(0, 3), ["deployment-guide", "#1 → —", "EXITED"]);
    await checkLayout("search");

    await page.locator("#graph-tab").click();
    await page.locator("#drawing svg").waitFor();
    assert.equal(await page.locator("#drawing circle").count(), 4);
    await page.locator("#inspector").getByText("requires → staging").waitFor();
    await checkLayout("graph");

    await page.locator("#guide-tab").click();
    await page.locator('[data-demo="rag"]').click();
    await page.locator("#demo-view").getByRole("row", {name: /deployment-guide.*EXITED/}).waitFor();
    await checkLayout("guide");

    await page.locator("#workbench-tab").click();
    await selectedKey.waitFor();
    assert.match(await content("#position"), /main · rev 8/);
    await checkLayout("workbench");
    await page.locator("#scenario").selectOption("gates");
    await dialog.getByRole("button", {name: "Load demo", exact: true}).click();
    await page.locator("#gate-results").getByText("booking/:arrival<@departure", {exact: true}).waitFor();
    assert.match(await content("#gate-results"), /enterprise · free/);
    assert.match(await content("#gate-results"), /fact\/pricing-agent/);
    assert.ok(await merge.isDisabled());
    await checkLayout("review");
    console.log(`PASS Studio ${width}×${height}, five tabs, RAG search diff and guarded preview`);
  }
  assert.deepEqual(error, []);
  console.log("PASS offline Chrome, desktop and mobile, write, snapshot, fork, history, diff, file round trip");
} finally {
  await browser.close();
}
