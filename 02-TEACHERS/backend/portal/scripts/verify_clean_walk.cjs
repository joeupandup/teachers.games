/* One real browser. Source files are read in place and test secrets enter on stdin. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {performance} = require("node:perf_hooks");
const {chromium} = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const {base, links, sources, passwords} = JSON.parse(fs.readFileSync(0, "utf8"));

(async () => {
  const browser = await chromium.launch({channel: process.env.CBG_BROWSER_CHANNEL || "chrome"});
  async function session() {
    const context = await browser.newContext({serviceWorkers: "block", viewport: {width: 1280, height: 950}});
    await context.route("**/*", route => new URL(route.request().url()).origin === base ?
      route.continue() : route.abort());
    return context.newPage();
  }
  async function images(page) {
    const broken = await page.locator("img[src]").evaluateAll(async entries => (
      await Promise.all(entries.map(async image => {
        image.loading = "eager";
        try { await image.decode(); } catch {}
        return image.naturalWidth || !image.isConnected ? null : new URL(image.src).pathname;
      }))).filter(Boolean));
    assert.deepEqual(broken, [], new URL(page.url()).pathname);
  }
  async function visit(page, path) {
    const url = new URL(path, base);
    const response = await page.goto(url.href);
    assert.equal(response.status(), 200, url.pathname);
    await images(page);
  }
  async function openOwnerLink(page, index, username) {
    await visit(page, links[index]);
    await page.waitForFunction(() => !location.hash && document.querySelector('[name="token"]').value.length === 43);
    await page.locator("#password").fill(passwords[index]);
    await page.locator("#password2").fill(passwords[index]);
    await Promise.all([page.waitForURL("**/login"), page.locator('form:has(#password2) button[type="submit"]').click()]);
    await images(page);
    await page.locator("#login").fill(username);
    await page.locator("#password").fill(passwords[index]);
    await Promise.all([page.waitForURL("**/dashboard"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);
    await images(page);
  }
  const fixture = {
    title: "Clouds in the Classroom", slug: "clouds-in-the-classroom",
    summary: "Read five weather words and point to the clouds.",
    html: "<!doctype html><html><head><title>Weather words</title></head><body><h1>Weather words</h1><button>Show clouds</button></body></html>",
    image: sources[0].image
  };
  async function publish(page, game, method) {
    await visit(page, "/dashboard/games/new?lang=en");
    const form = page.locator('[data-form="publish"]');
    await form.waitFor();
    await images(page);
    const began = performance.now();
    await form.locator('button[data-method="' + method + '"]').click();
    if (method === "paste") await form.locator('[name="html"]').fill(game.html);
    if (method === "html") await form.locator('[name="html_upload"]').setInputFiles(game.path);
    if (method === "static_zip") {
      const folderInput = form.locator('[name="project_files"]');
      await folderInput.setInputFiles(game.path);
      const count = await folderInput.evaluate(input => {
        // The review checkout has two report sidecars. The game folder has 87 files.
        const members = new DataTransfer();
        for (const file of input.files) {
          if (!["MANIFEST.sha256", "DEBRAND-REPORT.md"].includes(file.name) &&
              !file.webkitRelativePath.split("/").some(part => part.startsWith("."))) members.items.add(file);
        }
        input.files = members.files;
        input.dispatchEvent(new Event("change", {bubbles: true}));
        return input.files.length;
      });
      assert.equal(count, game.folder_files);
    }
    await form.locator("#title").fill(game.title);
    await form.locator("#summary").fill(game.summary);
    await form.locator("#language_focus").fill("English / ESL");
    await form.locator("#age_min").fill("7");
    await form.locator("#age_max").fill("11");
    await form.locator("#classroom_mode").selectOption("Teams");
    await form.locator('[name="categories"]').first().check();
    await form.locator('[name="thumbnail"]').setInputFiles(game.image);
    await images(page);
    await form.locator('[name="ownership_attested"]').check();
    const submitted = performance.now();
    const primary = form.locator('button[name="action"][value="publish"]');
    const refusal = page.locator("#form-error");
    const result = page.waitForURL("**/published/**", {timeout: 70000}).then(() => "published");
    const rejected = refusal.waitFor({timeout: 70000}).then(() => "refused");
    await primary.click();
    if (await Promise.race([result, rejected]) !== "published") {
      throw new Error("Upload refused: " + await refusal.textContent());
    }
    const ended = performance.now();
    const slug = new URL(page.url()).pathname.split("/").at(-1);
    await images(page);
    console.log("Published " + game.title + ", form " + ((ended-began)/1000).toFixed(3) +
                " s, submit to success " + ((ended-submitted)/1000).toFixed(3) + " s");
    return slug;
  }
  async function folder(page, title, type, child = false) {
    await page.locator('[data-c-action="' + (child ? "new-child" : "new-root") + '"]').first().click();
    const form = page.locator('[data-c-form="folder"]');
    await form.locator('[name="title"]').fill(title);
    await form.locator('[name="kind"]').selectOption(type);
    const old = page.url();
    await Promise.all([page.waitForURL(url => url.pathname.includes("/collections/") && url.href !== old),
      form.getByRole("button", {name: "Create folder", exact: true}).click()]);
    await page.getByRole("heading", {name: title, exact: true}).first().waitFor();
    await images(page);
    return page.url();
  }

  try {
    const visitor = await session();
    for (const [path, sentence] of [
      ["/", "No games yet"], ["/games?sort=newest", "No games found"],
      ["/collections", "No shared collections yet."], ["/lessons", "Empty for now: press ＋ on any game."],
      ["/teachers/creator", "Local Creator"], ["/games?q=sentinel-winter&sort=newest", "No games found"]
    ]) {
      await visit(visitor, path);
      await visitor.getByText(sentence).filter({visible: true}).first().waitFor({timeout: 12000});
      await images(visitor);
      // Decision D90 (owner, 22 Nov 2026): the ClassBoard Games button on the very right of the bar opens that
      // site and the schools that take part; the phone's menu holds the same and the footer names the site.
      // Nothing else on an empty page leads to ClassBoardGames.com or to a school.
      const away = await visitor.locator('a[href*="classboardgames.com"]').evaluateAll(links => links.map(link =>
        [link.closest("#header .door-classboard, #header .mm-classboard, #footer .footer-group-links") ? "placed" : "stray", new URL(link.href).origin]));
      assert.deepEqual(away.map(([place]) => place), Array(5).fill("placed"), path);
      assert.deepEqual(away.map(([, origin]) => origin).sort(), [
        "https://classboardgames.com", "https://classboardgames.com", "https://classboardgames.com",
        "https://wellesley.classboardgames.com", "https://wellesley.classboardgames.com"], path);
      if (path === "/") {
        // A classroom board is 1,366 px wide: the whole bar fits it, the button on the very right included.
        await visitor.setViewportSize({width: 1366, height: 950});
        assert.equal(await visitor.locator("#header .door-classboard > summary").isVisible(), true, "the ClassBoard Games button shows on the right of the bar");
        assert.equal(await visitor.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true, "the bar fits a classroom board");
        assert.equal(await visitor.locator("html").getAttribute("data-theme"), "light", "light is the look unless a teacher chooses otherwise");
        await visitor.setViewportSize({width: 1280, height: 950});
      }
    }
    console.log("Six empty pages and their images passed.");
    // Decision D87: the Game Party belongs to ClassboardGames.com. Decision D90: a teacher can build a lesson here
    // with the same maker; the library of ready-made and listed lessons stays closed, so the site holds nothing
    // its owner did not post.
    for (const path of ["/library", "/library/ready/standard/questions", "/dashboard/lesson-organize", "/dashboard/lesson-listing", "/class-cup"]) {
      const answer = await visitor.goto(new URL(path, base).href);
      assert.equal(answer.status(), 404, path);
    }
    const maker = await visitor.goto(new URL("/make-a-lesson?lang=en", base).href);
    assert.equal(maker.status(), 200, "the lesson maker");
    await visitor.getByRole("heading", {name: "Make a lesson", exact: true}).waitFor();
    await visit(visitor, "/");
    for (const gone of ['a[href*="/class-cup"]', 'a[href*="/library"]', 'a[href*="lesson-organize"]', 'a[href*="lesson-listing"]']) {
      assert.equal(await visitor.locator(gone).count(), 0, gone);
    }
    assert.deepEqual(await visitor.locator("#header .top-doors > details > summary").evaluateAll(menus =>
      menus.map(menu => menu.getAttribute("aria-label") || menu.textContent.trim())), ["Games", "Create Games", "Full Curricula"]);
    assert.deepEqual(await visitor.locator("#header .top-doors > details:nth-child(3) .door-panel a").allTextContents(),
      ["Find a full curriculum", "Build your own lesson"]);
    assert.equal(await visitor.locator('#header .top-doors a[href*="/make-a-lesson"]').count(), 1);
    console.log("The Game Party and the lesson library are closed; Build your own lesson opens the maker.");

    const admin = await session();
    await openOwnerLink(admin, 0, "site_admin");
    await visit(admin, "/admin");
    assert.equal(await admin.locator('a[href*="/admin/listings"]').count(), 0);
    const owner = await session();
    await openOwnerLink(owner, 1, "creator");
    console.log("One-time setup and sign-in worked for both accounts.");

    async function homeShows(slug) {
      await visit(visitor, "/");
      const picture = visitor.locator('.home-games .gcard a.thumb[href*="/games/' + slug + '"] img');
      await picture.waitFor();
      assert.ok(await picture.evaluate(async image => {
        await image.decode();
        return image.naturalWidth > 0;
      }));
    }
    const paste = await publish(owner, fixture, "paste");
    await homeShows(paste);
    const home = visitor.locator('.home-games .gcard a.thumb[href*="/games/' + paste + '"]');
    await home.locator("img").waitFor();
    await images(visitor);
    await Promise.all([visitor.waitForURL("**/games/" + paste + "**"), home.locator("img").click()]);
    await images(visitor);
    assert.equal(await visitor.locator(".board-code").count(), 0);
    await visitor.locator('[data-action="play"]').click();
    await visitor.locator("#player-screen iframe").contentFrame().getByText("Weather words").waitFor();

    await visitor.evaluate(slug => localStorage.setItem("cbg-played-here",
      JSON.stringify([{slug, title: "Old game", thumbnail: "http://127.0.0.1:1/bad.jpg"}])), paste);
    await visit(visitor, "/");
    await visitor.getByText("Played on this board", {exact: true}).first().waitFor();
    const recent = visitor.locator('.ready-thumb[data-slug="' + paste + '"] img');
    assert.equal(new URL(await recent.getAttribute("src")).origin, base);
    assert.deepEqual(await visitor.evaluate(() => JSON.parse(localStorage.getItem("cbg-played-here"))), [paste]);
    await visitor.route("**/game-thumb/" + paste, route => route.abort());
    assert.equal((await visitor.goto(base + "/")).status(), 200);
    await visitor.locator('.home-games .thumb[href*="/games/' + paste + '"] .empty-cover').waitFor();
    await visitor.locator('.ready-thumb[data-slug="' + paste + '"] .reel-blank').waitFor({state: "attached"});
    await images(visitor);
    await visitor.unroute("**/game-thumb/" + paste);

    const dolch = await publish(owner, sources[0], "html");
    await homeShows(dolch);
    const dice = await publish(owner, sources[1], "static_zip");
    await homeShows(dice);
    const delve = await publish(owner, sources[2], "html");
    await homeShows(delve);
    const windfall = await publish(owner, sources[3], "static_zip");
    await homeShows(windfall);

    await visit(visitor, "/games/" + dice + "/play");
    await visitor.locator("[data-start-hosted]").click();
    const game = visitor.locator("#player-wrap iframe").contentFrame();
    const firstChoice = game.locator(".game-card").first();
    await firstChoice.waitFor();
    const nextPage = await firstChoice.evaluate(element => element.href);
    const next = visitor.waitForResponse(response => response.url() === nextPage);
    await firstChoice.click();
    assert.equal((await next).status(), 200);
    await images(visitor);
    console.log("Home picture, local play, moved-origin pictures, fallback and Dice Game's second page passed.");

    await visit(owner, "/edit/" + paste);
    const version = owner.getByRole("link", {name: "Version history"});
    await Promise.all([owner.waitForURL("**/dashboard/games/**"), version.click()]);
    const replace = owner.locator('form:has(input[value="replace_code"])');
    await replace.locator("#new-html").fill(fixture.html.replace("Show clouds", "Show the sky"));
    await replace.locator('[name="ownership_attested"]').check();
    await replace.locator("#changelog").fill("Update the first prompt.");
    await Promise.all([owner.waitForNavigation(), replace.locator('button[type="submit"]').click()]);
    await images(owner);
    await visit(visitor, "/games/" + paste + "/play");
    await visitor.locator("[data-start-hosted]").click();
    await visitor.locator("#player-wrap iframe").contentFrame().getByText("Show the sky").waitFor();
    console.log("Second revision replaced the first in the player.");


    await visit(owner, "/dashboard/folders?lang=en");
    const curriculum = await folder(owner, "Weather and words", "curriculum");
    for (const title of ["Week 1", "Week 2"]) {
      await visit(owner, curriculum);
      await folder(owner, title, "unit", true);
      await owner.locator('[data-c-action="add"]').first().click();
      const chosen = owner.locator('[data-c-action="pick"]').filter({hasText: title === "Week 1" ? fixture.title : sources[0].title});
      await chosen.click();
      await owner.locator('[data-c-form="item"] button[type="submit"], [data-c-form="item"] button.btn-primary').click();
      await owner.locator("#curriculum-sequence li").first().waitFor();
      await images(owner);
    }
    await visit(owner, curriculum);
    for (const title of ["Week 1", "Week 2"]) await owner.getByRole("link", {name: title, exact: true}).waitFor();
    console.log("Curriculum and both weeks each opened with a saved game.");

    await visit(owner, "/lessons");
    for (const slug of [paste, dolch]) {
      await owner.locator('.lesson-tab[data-l-game="' + slug + '"] .lesson-tab-add').click();
    }
    await owner.locator("#lesson-title").fill("Weather review");
    await owner.locator("#lesson-bag [data-l-action=save]").click();
    await owner.locator("#lesson-status a").waitFor();
    await owner.locator("#lesson-bag [data-l-action=play]").click();
    await owner.getByRole("heading", {name: "Weather review"}).waitFor();
    await owner.locator('[data-l-action="start"]').click();
    await owner.locator("#lesson-stage iframe").contentFrame().getByText("Show the sky").waitFor();
    await images(owner);
    await owner.locator('[data-l-action="next"]').click();
    await owner.locator('[data-l-action="start"]').click();
    const dolchFrame = await (await owner.locator("#lesson-stage iframe").elementHandle()).contentFrame();
    await dolchFrame.waitForLoadState("load");
    await dolchFrame.waitForFunction(() => document.body.innerText.trim() ||
      [...document.querySelectorAll("canvas, svg, img, button, input")]
        .some(element => element.getClientRects().length && getComputedStyle(element).visibility === "visible"));
    await images(dolchFrame);
    console.log("A saved two-game Playlist played the pasted game and opened Dolch's first screen.");

    // Decision D90: the owner builds a lesson with the same maker as ClassBoardGames.com. The maker's sample
    // text carries one line its checker marks (a right answer listed twice): checked as it is, it can only be
    // kept as a private draft. The owner mends that line, as a teacher would, checks again and saves; the
    // lesson is then kept in My lessons. Nothing there points at the closed library or at a board.
    await visit(owner, "/make-a-lesson");
    await owner.getByRole("button", {name: "Try the sample", exact: true}).click();
    const reply = owner.locator("#cart-reply");
    assert.match(await reply.inputValue(), /\| nine \| nine \| ten/);
    await owner.getByRole("button", {name: "Check it", exact: true}).click();
    await owner.getByText("You can save this privately. Fix the marked lines before playing or sharing.").waitFor();
    await reply.fill((await reply.inputValue()).replace("| nine | nine | ten", "| nine | seven | ten"));
    await owner.getByRole("button", {name: "Check it", exact: true}).click();
    await owner.getByText("You can save this privately. Fix the marked lines before playing or sharing.").waitFor({state: "detached"});
    await owner.getByRole("button", {name: "Save lesson", exact: true}).click();
    await owner.locator("[data-cart-saved]").getByText("Saved in My lessons.").waitFor();
    await visit(owner, "/dashboard/lessons");
    await owner.locator('[data-lesson-owner-rows="active"] .cart-row').filter({hasText: "My body"}).first().waitFor();
    assert.equal(await owner.locator('[data-lesson-owner-rows="drafts"] .cart-row').count(), 0, "saved as a lesson, not a draft");
    for (const gone of ['a[href*="lesson-organize"]', 'a[href*="lesson-listing"]', 'a[href*="/library"]', 'a[href$="/send"]']) {
      assert.equal(await owner.locator(gone).count(), 0, gone);
    }
    assert.equal(await owner.getByText("Send to a board").count(), 0);
    console.log("A lesson built from the sample text was saved in My lessons.");


    await visit(owner, "/edit/" + paste);
    await owner.locator('[data-action="delete"]').click();
    const deletion = owner.locator('[data-form="delete"]');
    await deletion.locator('[name="confirm_title"]').fill(fixture.title);
    await Promise.all([owner.waitForURL(url => url.pathname === "/dashboard/games"), deletion.locator('button[type="submit"]').click()]);
    await visit(visitor, "/");
    assert.equal(await visitor.request.get(base + "/games/" + paste).then(response => response.status()), 404);
    assert.equal(await visitor.locator('.home-games .thumb[href*="/games/' + paste + '"]').count(), 0);
    await images(visitor);
    console.log("Delete removed the game from the home and its public URL.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
