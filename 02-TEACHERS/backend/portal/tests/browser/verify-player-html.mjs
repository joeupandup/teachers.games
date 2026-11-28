// Synthetic parser evidence only: every resource is intercepted or aborted.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
let input = "";
for await (const chunk of process.stdin) input += chunk;
const {pinned, cases} = JSON.parse(input);
assert.equal(new URL(pinned).hostname, "classboard-player-test.invalid");
const browser = await chromium.launch({
  headless: true,
  // The mandatory external OS guard isolates this synthetic check. Enabling
  // Chromium's additional native sandbox crashes its renderer in the nested
  // macOS profile; keep the same Playwright setting as the full browser gate.
  channel: process.env.CBG_BROWSER_CHANNEL || undefined,
  args: ["--disable-background-networking", "--disable-quic"],
});
const results = {browser: browser.version(), checks: {}};
try {
  const context = await browser.newContext({serviceWorkers: "block", acceptDownloads: false});
  let document = "";
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.hostname === "classboard-player-test.invalid" && url.pathname === "/fixture") {
      return route.fulfill({status: 200, contentType: "text/html; charset=utf-8", body: document,
        headers: {"content-security-policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'self'"}});
    }
    return route.abort();
  });
  const page = await context.newPage();
  async function snapshot(source) {
    document = source;
    await page.goto("https://classboard-player-test.invalid/fixture", {waitUntil: "domcontentloaded"});
    return page.evaluate(() => {
      const comments = [];
      const walker = document.createTreeWalker(document, NodeFilter.SHOW_COMMENT);
      while (walker.nextNode()) comments.push(walker.currentNode.data);
      return {base: document.baseURI, mode: document.compatMode,
        scripts: Array.from(document.querySelectorAll("script"), element => element.textContent),
        preserved: Array.from(document.querySelectorAll("[data-preserve]"), element => element.textContent),
        // Template descendants live in a separate DocumentFragment and are
        // absent from the document's script selectors/comment TreeWalker.
        templates: Array.from(document.querySelectorAll("template"), element => element.innerHTML),
        comments};
    });
  }
  for (const fixture of cases) {
    const original = await snapshot(fixture.original);
    const transformed = await snapshot(fixture.transformed);
    assert.equal(transformed.base, pinned, `${fixture.label}: document.baseURI`);
    assert.equal(transformed.mode, original.mode, `${fixture.label}: document.compatMode`);
    assert.deepEqual(transformed.scripts, original.scripts, `${fixture.label}: authored script text`);
    assert.deepEqual(transformed.preserved, original.preserved, `${fixture.label}: authored raw/template text`);
    assert.deepEqual(transformed.templates, original.templates, `${fixture.label}: inert template contents`);
    assert.deepEqual(transformed.comments, original.comments, `${fixture.label}: authored comments`);
    results.checks[fixture.label] = true;
  }
  await context.close();
  process.stdout.write(JSON.stringify(results, null, 2) + "\n");
} finally {
  await browser.close();
}
