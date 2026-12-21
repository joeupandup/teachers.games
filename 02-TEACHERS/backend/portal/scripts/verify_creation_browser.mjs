import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.CBG_PLAYWRIGHT_MODULE || "../tests/browser/node_modules/playwright");
const base = process.env.CBG_BROWSER_BASE;
assert.equal(new URL(base).hostname, "127.0.0.1");
const browser = await chromium.launch({ chromiumSandbox: true, headless: true, channel: process.env.CBG_BROWSER_CHANNEL || (process.platform === "darwin" ? "chrome" : undefined) });
const checks = {};
const screenshots = process.env.CBG_CREATION_SCREENSHOTS;
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const unexpected = [];
  const errors = [];
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.origin === base) return route.continue();
    if (url.origin === "https://example.com") {
      const blocked = url.pathname === "/blocked";
      return route.fulfill({ status: 200, contentType: "text/html",
        headers: blocked ? { "Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY" } : {},
        body: '<!doctype html><title>Original creation</title><button id="counter">0</button><p id="isolation"></p><script>document.querySelector("#counter").onclick=e=>e.target.textContent=Number(e.target.textContent)+1;try{parent.document.body;document.querySelector("#isolation").textContent="shared"}catch{document.querySelector("#isolation").textContent="isolated"}</script>' });
    }
    unexpected.push(url.href);
    return route.abort();
  });
  const page = await context.newPage();
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(base + "/login");
  await page.locator("#login").fill("creator");
  await page.locator("#password").fill("LocalFixture!42Password");
  await Promise.all([page.waitForURL("**/dashboard"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);
  await page.goto(base + "/dashboard/games/new?classic=1");
  assert.deepEqual(await page.locator('[name="ingest_path"]').evaluateAll(inputs => inputs.map(input => input.value).sort()),
    ["external", "folder", "paste", "static_zip"]);
  await page.locator(".ingest-tab").filter({ has: page.locator('[value="external"]') }).click();
  assert.equal(await page.locator('[name="html"]').isDisabled(), true);
  assert.equal(await page.locator('[name="package"]').isDisabled(), true);
  await page.locator("#external-url").fill("https://example.com/creation");
  await page.locator("#title").fill("Story garden");
  await page.locator("#summary").fill("An interactive story for practising reading together.");
  await page.locator(".creation-extra > summary").click();
  await page.locator("#creation-type").selectOption("storybook");
  await page.locator("#learning-objective").fill("Retell a story in sequence.");
  await page.locator('[name="ownership_attested"]').check();
  await Promise.all([page.waitForURL("**/edit"), page.locator('[name="action"][value="publish"]').click()]);
  const edit = page.url();
  const classic = path => path + (path.includes("?") ? "&" : "?") + "classic=1";
  const play = base + "/games/story-garden/play";
  await page.goto(classic(base + "/games/story-garden"));
  assert.equal(await page.getByText("Retell a story in sequence.").count(), 1);
  assert.equal(await page.locator('a[href$=".zip"]').count(), 0);
  await page.goto(play);
  assert.equal(await page.locator("iframe").count(), 0);
  const popupWait = page.waitForEvent("popup");
  await page.getByRole("link", { name: "Play on original site" }).click();
  const popup = await popupWait;
  await popup.waitForLoadState();
  assert.equal(popup.url(), "https://example.com/creation");
  assert.equal(await popup.evaluate(() => window.opener), null);
  await popup.close();
  checks.external_publish_and_launch = true;
  for (const endpoint of ["blocked", "interactive"]) {
    await page.goto(classic(edit));
    await page.locator("#external-url").fill("https://example.com/" + endpoint);
    await page.locator("#runtime-type").selectOption("external_embed");
    await page.locator('[data-ingest-form] [name="ownership_attested"]').check();
    await Promise.all([page.waitForURL(edit), page.getByRole("button", { name: "Save as new version" }).click()]);
    await page.goto(play);
    assert.equal(await page.getByRole("link", { name: "Open original" }).isVisible(), true);
    assert.equal(await page.locator("iframe").getAttribute("sandbox"), "allow-scripts allow-pointer-lock");
    assert.equal(await page.locator("iframe").getAttribute("src"), null);
    await page.locator("[data-start-hosted]").click();
    if (endpoint === "interactive") {
      const frame = page.frameLocator("iframe");
      await frame.locator("#counter").click();
      assert.equal(await frame.locator("#counter").textContent(), "1");
      assert.equal(await frame.locator("#isolation").textContent(), "isolated");
    } else {
      const popupWait = page.waitForEvent("popup");
      await page.getByRole("link", { name: "Open original" }).click();
      const original = await popupWait;
      await original.waitForLoadState();
      assert.equal(await original.title(), "Original creation");
      await original.close();
    }
  }
  checks.embedded_interaction_isolation_and_blocked_fallback = true;
  await page.goto(classic(base + "/settings/profile"));
  await page.locator('[name="theme_background"]').fill("#efe9dc");
  await page.locator('[name="theme_card"]').fill("#ffffff");
  await page.locator('[name="theme_accent"]').fill("#13665e");
  await page.locator('[name="theme_text"]').fill("#ffffff");
  assert.match(await page.locator("[data-theme-contrast]").textContent(), /Low text contrast/);
  await page.locator("[data-theme-suggest]").click();
  assert.equal(await page.locator('[name="theme_text"]').inputValue(), "#000000");
  assert.match(await page.locator("[data-theme-contrast]").textContent(), /looks good/);
  const bg = await page.locator("[data-theme-preview]").evaluate(el => getComputedStyle(el).backgroundColor);
  assert.equal(bg, "rgb(239, 233, 220)");
  assert.equal(await page.locator('[type="color"]').count(), 4);
  if (screenshots) {
    await mkdir(screenshots, { recursive: true });
    await page.locator("[data-theme-editor]").screenshot({ path: screenshots + "/theme-editor-desktop.png" });
  }
  await page.getByRole("button", { name: "Save my portfolio", exact: true }).click();
  await page.waitForLoadState();
  await page.goto(classic(base + "/settings/profile"));
  assert.equal(await page.locator('[name="theme_background"]').inputValue(), "#efe9dc");
  await page.goto(classic(base + "/teachers/creator"));
  assert.equal(await page.locator("body.creator-page").evaluate(el => getComputedStyle(el).backgroundColor), bg);
  assert.equal(await page.locator("#creations-storybook").count(), 1);
  assert.equal(await page.locator("#creations-game").count(), 1);
  if (screenshots) await page.screenshot({ path: screenshots + "/creator-desktop.png", fullPage: true });
  checks.theme_preview_contrast_save_and_creator_sections = true;
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    for (const path of ["/settings/profile", "/teachers/creator", "/dashboard/games/new", "/games/story-garden", "/games"]) {
      await page.goto(classic(base + path));
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
      assert.equal(overflow, false, `${path} overflows at ${width}px`);
      if (screenshots && width === 390 && path === "/settings/profile") await page.locator("[data-theme-editor]").screenshot({ path: screenshots + "/theme-editor-mobile.png" });
    }
  }
  checks.responsive_390_768_1280 = true;
  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  console.log(JSON.stringify({ browser: browser.version(), checks, pageErrors: errors, unexpectedExternalRequests: unexpected, externalPages: "mocked; provider compatibility not claimed" }));
} finally {
  await browser.close();
}
