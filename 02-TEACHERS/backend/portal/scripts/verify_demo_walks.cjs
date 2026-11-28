/* Three owner walks. Credentials enter on stdin and stay in this process. */
const fs = require("node:fs");
const assert = require("node:assert/strict");
const {chromium} = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const {base, passwords, receipt} = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const browser = await chromium.launch({channel: process.env.CBG_BROWSER_CHANNEL || "chrome"});
  async function session() {
    const context = await browser.newContext({serviceWorkers: "block"});
    await context.route("**/*", route => new URL(route.request().url()).origin === base ?
      route.continue() : route.abort());
    return context.newPage();
  }
  async function images(page) {
    // Load lazy images too. The test follows the URLs the visitor actually sees.
    const broken = await page.locator("img[src]").evaluateAll(async entries => {
      return (await Promise.all(entries.map(async element => {
        element.loading = "eager";
        try { await element.decode(); } catch {}
        return element.naturalWidth ? "" : new URL(element.src).pathname;
      }))).filter(Boolean);
    });
    assert.deepEqual(broken, [], "Images on " + new URL(page.url()).pathname);
  }
  async function visit(page, path) {
    const response = await page.goto(base + path);
    assert.equal(response.status(), 200);
    await images(page);
  }
  async function signIn(page, account) {
    await visit(page, "/login");
    await page.locator("#login").fill(account);
    await page.locator("#password").fill(passwords[account]);
    await Promise.all([page.waitForURL("**/dashboard"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);
    await images(page);
  }
  try {
    const visitor = await session();
    await visit(visitor, "/");
    const cardLink = visitor.locator(".home-games .gcard a.thumb:has(img)").first();
    await cardLink.waitFor();
    await images(visitor);
    const href = new URL(await cardLink.getAttribute("href"), base);
    await cardLink.locator("img").click();
    await visitor.waitForURL(href.href);
    await images(visitor);
    await visit(visitor, href.pathname + "/play");
    await visitor.locator("[data-start-hosted]").click();
    await visitor.locator("#player-wrap iframe").contentFrame().locator("body").waitFor();
    await visit(visitor, "/games/dice-game/play");
    await visitor.locator("[data-start-hosted]").click();
    const game = visitor.locator("#player-wrap iframe").contentFrame();
    const card = game.locator(".game-card").first();
    await card.waitFor();
    const target = await card.evaluate(element => element.href);
    const next = visitor.waitForResponse(response => response.url() === target);
    await card.click();
    assert.equal((await next).status(), 200);
    console.log("Visitor — pictures loaded. Opened a game by its picture and navigated to the next Dice Game page.");

    const teacher = await session();
    await signIn(teacher, "mei_teacher");
    await visit(teacher, "/make-a-lesson?lang=en");
    const draft = "LESSON\nTitle: A windy walk\nTaught in: English\nWORDS\nsunny\nwindy\napple@example.test\nEND LESSON";
    const text = teacher.locator("#cart-reply");
    await teacher.locator("#lesson-source").selectOption("teacher-notes");
    await text.fill(draft);
    await teacher.locator('[data-cart="check"]').click();
    await teacher.locator(".cart-flag.is-red").first().waitFor();
    await text.fill(draft.replace("apple@example.test", "cloudy"));
    await teacher.locator('[data-cart="check"]').click();
    await teacher.locator(".cart-flag.is-red").first().waitFor({state:"detached"});
    await teacher.locator('[data-cart="save"]').click();
    await teacher.locator('[data-cart-saved] [data-cart="insert"]').waitFor();
    await images(teacher);
    await visit(teacher, "/dashboard/lessons?lang=en");
    const row = teacher.locator(".cart-row").filter({hasText:"A windy walk"});
    await row.locator("[data-lesson-share]").click();
    let dialog = teacher.locator("dialog.lesson-share");
    await dialog.locator('[name="written"]').check();
    await dialog.locator('[name="no_names"]').check();
    await dialog.locator("[data-share-new]").click();
    await dialog.locator("[data-share-active]").waitFor();
    assert.ok(await dialog.locator("[data-share-code]").inputValue());
    await visit(teacher, "/collections/" + receipt.curriculum + "?lang=en");
    for (const label of ["Week 1", "Week 2"]) {
      const link = teacher.getByRole("link", {name:new RegExp(label)});
      const path = await link.getAttribute("href");
      assert.ok(path);
      const child = await session();
      await visit(child, new URL(path, base).pathname);
      await child.getByRole("heading", {name:new RegExp(label)}).first().waitFor();
      await child.context().close();
    }
    await visit(teacher, "/dashboard/lesson-organize?lang=en");
    await teacher.getByText("A quick class review", {exact:true}).first().waitFor();
    console.log("Teacher — pasted a Lesson, saw the red, fixed and shared it by code, opened both curriculum weeks and the Playlist.");

    const editor = await session();
    await signIn(editor, "lin_editor");
    await visit(editor, "/admin/listings");
    const waiting = receipt.games.find(game => game.slug === receipt.queued[0]);
    await visit(editor, "/admin/listings/" + waiting.id);
    await editor.locator('input[name="start"]').fill("Open the title screen.");
    await editor.locator('input[name="move"]').fill("Pick a class answer.");
    await editor.locator('input[name="play_step"]').fill("Play the first turn.");
    for (const box of await editor.locator('input[name="contact_file"]').all()) await box.check();
    await Promise.all([editor.waitForURL("**/admin/listings"), editor.locator('button[value="approve"]').click()]);
    await images(editor);
    console.log("Local test editor — exercised the file checkbox and approval for the exact revision.");
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
