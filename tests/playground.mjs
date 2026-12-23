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
  await page.waitForFunction(() => document.getElementById("state").innerText !== "Starting…");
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
  assert.deepEqual(error, []);
  console.log("PASS offline Chrome, desktop and mobile, write, snapshot, fork, history, diff, file round trip");
} finally {
  await browser.close();
}
