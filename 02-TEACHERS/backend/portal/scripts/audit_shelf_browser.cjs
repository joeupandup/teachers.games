/* A loopback-only Playwright check of exact player document and resource loads. */
const {chromium} = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const fs = require("node:fs");
const [base, input, output] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch({channel: process.env.CBG_BROWSER_CHANNEL || "chrome"});
  const context = await browser.newContext({serviceWorkers: "block"});
  const page = await context.newPage();
  let current, external = [], errors = [];
  await context.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== base) {
      external.push(url.origin + url.pathname);
      return route.abort();
    }
    const path = decodeURI(url.pathname);
    if (current && request.frame().parentFrame() &&
        path !== "/play-frame/" + current && !path.startsWith("/game-asset/" + current + "/")) {
      external.push(path);
      return route.abort();
    }
    return route.continue();
  });
  page.on("response", response => {
    const url = new URL(response.url());
    if (response.status() >= 400 && url.pathname.startsWith("/game-asset/")) errors.push(url.pathname);
  });
  const results = {};
  try {
    for (const slug of JSON.parse(fs.readFileSync(input))) {
      current = slug;
      external = [];
      errors = [];
      try {
        await page.goto(base + "/games/" + slug + "/play", {waitUntil: "domcontentloaded"});
        const entry = page.waitForResponse(response => new URL(response.url()).pathname === "/play-frame/" + slug);
        await page.locator("[data-start-hosted]").click();
        if ((await entry).status() !== 200) throw Error("Entry refused");
        const frame = await (await page.locator("#player-wrap iframe").elementHandle()).contentFrame();
        await frame.waitForLoadState("load");
        await frame.locator("body").waitFor({state: "attached"});
        await frame.waitForFunction(() => document.body.innerText.trim() || [...document.querySelectorAll("canvas, svg, img, button, input")]
          .some(element => element.getClientRects().length && getComputedStyle(element).visibility === "visible"), undefined, {timeout: 10000});
        results[slug] = external.length || errors.length ?
          "Request refused or missing: " + [...new Set([...external, ...errors])].join(", ") : "Opened";
      } catch (error) {
        results[slug] = String(error.message).split("\n")[0];
      }
      fs.writeFileSync(output, JSON.stringify(results));
    }
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
