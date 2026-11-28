const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const fixture = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const browser = await chromium.launch({channel: process.env.CBG_BROWSER_CHANNEL || "chrome"});
  try {
    for (const [kind, address, secret] of [
      ["Portal public", "/games/" + fixture.public.slug + "/play", null],
      ["Portal draft", "/games/" + fixture.draft.slug + "/play", fixture.owner],
      ["Staff preview", "/admin/listings/" + fixture.public.id, fixture.admin],
      ["Play origin", "/wrapper", null],
    ]) {
      const base = kind === "Play origin" ? fixture.play : fixture.origin;
      const context = await browser.newContext({serviceWorkers: "block"});
      if (secret) await context.addCookies([{name: fixture.cookie, value: secret, url: base}]);
      const outside = [];
      await context.route("**/*", route => {
        const url = new URL(route.request().url());
        if (url.origin !== base || url.pathname === "/outside-package.json") {
          outside.push(url.origin + url.pathname);
          return route.abort();
        }
        return route.continue();
      });
      const page = await context.newPage();
      let observed;
      page.on("response", response => {
        const path = new URL(response.url()).pathname;
        if (path.includes("/play-frame/") || path.endsWith("/index.html")) {
          observed = response.headers()["content-security-policy"]?.match(/connect-src [^;]+/)?.[0];
        }
      });
      await page.goto(base + address);
      if (kind.startsWith("Portal")) await page.locator("[data-start-hosted]").click();
      const iframe = page.locator(kind.startsWith("Portal") ? "#player-wrap iframe" : "iframe").first();
      await iframe.scrollIntoViewIfNeeded();
      const frame = iframe.contentFrame();
      await frame.locator("body[data-outcomes]").waitFor();
      assert.deepEqual(JSON.parse(await frame.locator("body").getAttribute("data-outcomes")),
        ['{"package":true}', "object URL", "blocked", "blocked"], kind);
      assert.deepEqual(outside, [], kind);
      assert.match(observed, /^connect-src http:\/\/127\.0\.0\.1:/);
      console.log(kind + " — " + observed.replace(/(_preview_session\/)[^/]+/, "$1<capability>") +
                  " — package and blob read, zero outside requests");
      await context.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
