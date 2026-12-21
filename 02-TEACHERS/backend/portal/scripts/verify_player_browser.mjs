import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { verifyCurriculumCollections } from "../tests/browser/curriculum-collections.mjs";
import { verifyClassroomDiscovery } from "../tests/browser/classroom-discovery.mjs";
import { verifySiteSharePopup } from "../tests/browser/site-share-popup.mjs";
import { verifyLessonBuilder } from "../tests/browser/lesson-builder.mjs";
import { verifyLessonTransfer } from "../tests/browser/lesson-transfer.mjs";
import { verifyLessonLibrary, verifyPrivateLessonSearch } from "../tests/browser/lesson-library.mjs";
import { verifyLessonModeration } from "../tests/browser/lesson-moderation.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.CBG_BROWSER_BASE;
assert.equal(new URL(base).hostname, "127.0.0.1");
const browser = await chromium.launch({
  chromiumSandbox: true,
  headless: true,
  channel: process.env.CBG_BROWSER_CHANNEL || undefined,
  args: ["--autoplay-policy=user-gesture-required"],
});
const results = { browser: browser.version(), checks: {} };

async function auditLessonPage(page, label, selector = ".cart-page") {
  if (!process.env.CBG_AXE_SOURCE) {
    (results.skipped ??= []).push(label);
    return;
  }
  await page.evaluate(readFileSync(process.env.CBG_AXE_SOURCE, "utf8"));
  const failures = await page.evaluate(async scope => {
    const report = await window.axe.run(scope);
    return report.violations.filter(item => ["critical", "serious"].includes(item.impact))
      .map(item => ({id: item.id, elements: item.nodes.map(node => node.target)}));
  }, selector);
  assert.deepEqual(failures, [], `${label} has serious accessibility findings`);
  results.checks[label] = true;
}

async function verifyChosenHome(page) {
  const viewport = page.viewportSize();
  for (const lang of ["en", "zh-TW"]) {
    for (const width of [1366, 1024, 390]) {
      await page.setViewportSize({width, height: width === 390 ? 844 : 768});
      await page.goto(`${base}/?lang=${lang}`);
      await page.locator(".home-games .gcard").first().waitFor();
      await page.locator(".home-today .board-screen > img").waitFor();
      for (const theme of ["light", "dark"]) {
        const metrics = await page.evaluate(mode => {
          document.documentElement.dataset.theme = mode;
          const inView = node => {
            const box = node.getBoundingClientRect();
            return box.top >= 0 && box.bottom <= innerHeight + 1 && box.width > 0;
          };
          const cards = [...document.querySelectorAll(".home-games .gcard")];
          return {
            fit: document.documentElement.scrollWidth <= innerWidth + 1,
            classboard: inView(document.querySelector("#header .door-classboard > summary")),
            popular: [...document.querySelectorAll(".chart-band .pop-tile")].filter(tile => !tile.hidden && inView(tile.querySelector(".pop-shot"))).length,
            featured: inView(document.querySelector(".home-today .today-caption > .btn")),
            wallStarts: cards.some(card => card.querySelector(".thumb img") && card.querySelector(".thumb").getBoundingClientRect().top < innerHeight - 40),
            layout: [...document.querySelectorAll("main .home-band, main .home-today, main .quick-starts, main .home-games, main .home-resources")].map(node => node.className),
          };
        }, theme);
        assert.equal(metrics.fit, true, `home fits at ${width} in ${lang} ${theme}`);
        // The v2.2.2.0 home, which the owner asked to keep (22 Nov 2026): one welcome line, today's game beside
        // Popular now, the quick starts and the wall of games. The ClassBoard Games button sits on the very right
        // of the bar on desk screens, and Popular now shows a few big pictures.
        assert.equal(metrics.classboard, width >= 1024, `the ClassBoard Games button at ${width} in ${lang} ${theme}`);
        if (width >= 1024) assert.ok(metrics.popular >= 2, `big Popular now pictures at ${width} in ${lang} ${theme}`);
        if (width === 1366) {
          assert.equal(metrics.featured, true, `featured Play at ${lang} ${theme}`);
          assert.equal(metrics.wallStarts, true, `the wall of games starts on the first screen at ${lang} ${theme}`);
        }
        assert.deepEqual(metrics.layout, ["home-band", "home-today", "quick-starts", "section home-games", "home-resources"]);
      }
    }
  }
  await page.setViewportSize(viewport);
}

try {
  const context = await browser.newContext();
  const external = [];
  await context.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) {
      external.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  const page = await context.newPage();
  await page.goto(`${base}/login`);
  await page.locator("#login").fill("creator");
  await page.locator("#password").fill("LocalFixture!42Password");
  await Promise.all([page.waitForURL("**/dashboard"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);
  results.checks.login = true;

  // The third is one of the owner's carousel games: members only, played through the teacher's own pass.
  for (const slug of ["browser-containment-fixture", "browser-private-fixture", "browser-cup-fixture"]) {
    const playerRequests=[];
    const observePlayer=request=>{if(new URL(request.url()).pathname.startsWith('/play-frame/'))playerRequests.push(request.url());};
    page.on('request',observePlayer);
    await page.goto(`${base}/games/${slug}/play`);
    const deferred=page.locator('#player-wrap iframe');
    assert.equal(await deferred.getAttribute('src'),null);
    assert.ok(await deferred.getAttribute('data-src'));
    await page.waitForTimeout(350);
    assert.deepEqual(playerRequests,[],`${slug}: no game request before Play`);
    await page.locator('[data-start-hosted]').click();
    const iframe = page.locator("#player-wrap iframe");
    const frame = await (await iframe.elementHandle()).contentFrame();
    await frame.waitForFunction(() => window.results?.serviceWorker === true && window.results?.fetch === true);
    assert.equal(playerRequests.length,1,`${slug}: one game request after Play`);
    page.off('request',observePlayer);
    results.checks[slug+'-deferred-load']=true;
    const isolation = await frame.evaluate(() => window.results);
    for (const name of ["parent", "cookie", "localStorage", "sessionStorage", "fetch", "serviceWorker"]) {
      assert.equal(isolation[name], true, `${slug}: ${name} must be blocked`);
    }
    // Leaving trusted fullscreen can release focus before the next fixture.
    // Activate the page before testing a real click; keep the counter assertion.
    await page.bringToFront();
    await page.waitForFunction(() => document.hasFocus());
    await frame.locator("#counter").click();
    try {
      await frame.waitForFunction(() => document.querySelector("#counter").textContent === "1");
    } catch (error) {
      const state = await frame.evaluate(() => ({ counter: document.querySelector("#counter").textContent,
        score: window.score, focus: document.hasFocus(), pointerLock: !!document.pointerLockElement }));
      throw new Error(`${slug}: counter click did not register: ${JSON.stringify(state)}`, { cause: error });
    }
    assert.equal(await frame.locator("#counter").textContent(), "1");
    await frame.locator("#top").click();
    assert.equal(await frame.evaluate(() => results.top), "SecurityError");
    await frame.locator("#popup").click();
    assert.equal(await frame.evaluate(() => results.popup), true);
    await frame.locator("#fullscreen").click();
    await frame.waitForFunction(() => results.fullscreen === true);
    await frame.locator("#submit").click();
    assert.equal(page.url(), `${base}/games/${slug}/play`);
    assert.equal(context.pages().length, 1);
    results.checks[slug] = { ...isolation, top: true, popup: true, fullscreen: true, form: true, game_counter: true };
    // Real pointer-lock API and Escape, followed by a trusted parent control.
    await frame.locator("#pointer").click();
    await frame.waitForFunction(() => typeof results.pointer === "boolean");
    results.checks[slug].pointer_lock_granted = await frame.evaluate(() => results.pointer);
    await page.keyboard.press("Escape");
    await page.locator("#btn-fullscreen").click();
    await page.waitForFunction(() => document.fullscreenElement?.id === "player-wrap");
    await page.evaluate(() => document.exitFullscreen());
    results.checks[slug].trusted_parent_fullscreen = true;
    if (slug === "browser-cup-fixture") {
      // The game can reload itself (that request starts in its sandboxed, opaque origin, so the frame
      // cookie cannot be SameSite=Strict), files it asks for later still load, and the frame address
      // copied into a browser without the teacher's sign-in opens nothing.
      assert.match(await deferred.getAttribute("data-src"), /^\/player-preview\/browser-cup-fixture\//);
      const memberUrl = frame.url();
      assert.match(new URL(memberUrl).pathname, /^\/play-frame\/browser-cup-fixture\/_preview_session\/[^/]+$/);
      const reloaded = page.waitForEvent("framenavigated", candidate => candidate === frame);
      await frame.evaluate(() => { setTimeout(() => location.reload(), 0); });
      await reloaded;
      try {
        await frame.waitForFunction(() => window.results?.serviceWorker === true && window.results?.fetch === true, null, {timeout: 10000});
      } catch (error) {
        throw new Error(`members-only reload: the game did not load again: ${(await frame.content()).slice(0, 200)}`, {cause: error});
      }
      assert.equal(await frame.locator("#counter").textContent(), "0", "the reloaded game starts again");
      assert.equal(await frame.evaluate(() => new Promise(resolve => {
        const script = document.createElement("script");
        script.src = "late.js";
        script.onload = () => resolve(window.lateLoaded === true);
        script.onerror = () => resolve(false);
        document.head.append(script);
      })), true, "a file the game asks for later still loads");
      const stranger = await browser.newContext();
      const copied = await stranger.request.get(memberUrl);
      assert.equal(copied.status(), 404);
      assert.equal(await copied.text(), "Player resource unavailable.");
      assert.equal((await stranger.request.get(`${base}/play-frame/browser-cup-fixture`)).status(), 404);
      await stranger.close();
      results.checks.members_only_reload_late_file_copied_address = true;
    }
  }

  // D101 follow-up (27 Nov 2026): a game may send its own frame to any page of the site. A page that names no framer
  // refuses every frame (frame-ancestors 'none'), so none of these shows inside the game's box. Chromium sends no
  // session into a game's frame, so the box meets the signed-out pages (the dashboard sends it to the sign-in page);
  // the teacher's own, signed-in answers are checked by request below. (In WebKit the teacher's session went with such
  // a frame, so the page was signed in and its forms worked.)
  for (const target of ["/login", "/dashboard", "/games/browser-containment-fixture",
                        "/games/browser-containment-fixture/play", "/no-such-page"]) {
    await page.goto(`${base}/games/browser-containment-fixture/play`);
    await page.locator("[data-start-hosted]").click();
    const box = page.locator("#player-wrap iframe");
    const game = await (await box.elementHandle()).contentFrame();
    await game.waitForFunction(() => window.results?.fetch === true);
    const left = page.waitForEvent("framenavigated", {predicate: frame => frame.parentFrame() === page.mainFrame(), timeout: 10000});
    await game.evaluate(address => { setTimeout(() => { location.href = address; }, 0); }, target);
    await left;
    await page.waitForTimeout(400);
    const shown = (await (await box.elementHandle()).contentFrame()).url();
    assert.ok(!shown.startsWith(base), `${target}: a page of the site opened inside the game's frame (${shown})`);
    const signedIn = await context.request.get(`${base}${target}`);
    if (target === "/dashboard") assert.equal(new URL(signedIn.url()).pathname, "/dashboard", "the request carries the teacher's session");
    const rules = signedIn.headers()["content-security-policy"] || "";
    assert.ok(/(^|;\s*)frame-ancestors 'none'(;|$)/.test(rules) && signedIn.headers()["x-frame-options"] === "DENY",
              `${target}: the teacher's own answer (${new URL(signedIn.url()).pathname}) must refuse every frame`);
    results.checks[`site_page_refuses_the_game_frame ${target}`] = {
      box: shown, signed_in_answer: new URL(signedIn.url()).pathname};
  }
  assert.equal(page.url(), `${base}/games/browser-containment-fixture/play`);

  // A real multipart ZIP publish, module import, stylesheet, click, and source download.
  await page.goto(`${base}/dashboard/games/new?classic=1`);
  await page.locator('[name="title"]').fill("Browser regression game");
  await page.locator('label.ingest-tab').filter({ has: page.locator('input[value="static_zip"]') }).click();
  assert.equal(await page.locator('input[value="static_zip"]').isChecked(), true);
  await page.locator('input[name="package"]').setInputFiles(process.env.CBG_BROWSER_ZIP);
  await page.locator('input[name="ownership_attested"]').check();
  await Promise.all([page.waitForURL("**/edit"), page.locator('button[name="action"][value="publish"]').click()]);
  await page.goto(`${base}/games/browser-regression-game/play`);
  await page.locator('[data-start-hosted]').click();
  const zipFrame = await (await page.locator("#player-wrap iframe").elementHandle()).contentFrame();
  await zipFrame.waitForFunction(() => window.moduleReady === true);
  // As in the containment loop: make sure the page has focus before a real click.
  await page.bringToFront();
  await page.waitForFunction(() => document.hasFocus());
  await zipFrame.locator("#zip-counter").click();
  await zipFrame.waitForFunction(() => document.querySelector("#zip-counter").textContent === "2");
  assert.equal(await zipFrame.locator("#zip-counter").textContent(), "2");
  assert.equal(await zipFrame.locator("#zip-counter").evaluate(el => getComputedStyle(el).color), "rgb(10, 20, 30)");
  const download = await context.request.get(`${base}/download/browser-regression-game.zip`);
  assert.equal(download.status(), 200);
  assert.match(download.headers()["content-disposition"], /attachment/);
  results.checks.zip_publish_modules_css_download = true;
  async function verifyAudio(frame, label) {
    await page.bringToFront();
    await frame.waitForFunction(() => window.audioReady === true);
    const sound = {};
    for (const format of ["wav", "mp3", "ogg", "oscillator"]) {
      await frame.locator(`#audio-${format}`).click();
      try {
        await frame.waitForFunction(format => window.audioResults[format]?.done, format);
      } catch (error) {
        const state = await frame.evaluate(() => ({focus: document.hasFocus(), active: document.activeElement?.id, results: window.audioResults}));
        throw new Error(`${label}: ${format} playback did not finish: ${JSON.stringify(state)}`, {cause: error});
      }
      const result = await frame.evaluate(format => window.audioResults[format], format);
      assert.equal(result.error, undefined, `${label}: ${format} playback error`);
      assert.equal(result.activated, true, `${label}: ${format} needs a real user gesture`);
      assert.equal(result.state, "running", `${label}: ${format} audio context resumes`);
      assert.ok(result.elapsed > 0.15, `${label}: ${format} audio clock advances: ${JSON.stringify(result)}`);
      assert.ok(result.peak > 0.01, `${label}: ${format} renders a nonzero signal`);
      if (format !== "oscillator") {
        assert.ok(result.currentTime > 0.15, `${label}: ${format} media plays`);
        assert.equal(result.muted, false);
        assert.equal(result.mediaError, null);
      }
      sound[format] = result;
    }
    return sound;
  }
  results.checks.published_game_audio = await verifyAudio(zipFrame, "published");
  // A members-only package: modules and sounds load through the teacher's own pass.
  await page.goto(`${base}/games/browser-cup-audio-fixture/play`);
  assert.match(await page.locator("#player-wrap iframe").getAttribute("data-src"), /^\/player-preview\//);
  await page.locator('[data-start-hosted]').click();
  const memberFrame = await (await page.locator("#player-wrap iframe").elementHandle()).contentFrame();
  await memberFrame.waitForFunction(() => window.moduleReady === true);
  results.checks.members_only_package_audio = await verifyAudio(memberFrame, "members only");
  if (process.env.CBG_BROWSER_SCREENSHOT) await page.screenshot({ path: process.env.CBG_BROWSER_SCREENSHOT, fullPage: true });

  // The same package must have sound during private owner preview too.
  await page.goto(`${base}/dashboard/games/new?classic=1`);
  await page.locator('[name="title"]').fill("Browser audio draft");
  await page.locator('label.ingest-tab').filter({ has: page.locator('input[value="static_zip"]') }).click();
  await page.locator('input[name="package"]').setInputFiles(process.env.CBG_BROWSER_ZIP);
  await Promise.all([page.waitForURL("**/edit"), page.locator('button[name="action"][value="draft"]').click()]);
  await page.goto(`${base}/games/browser-audio-draft/play`);
  await page.locator('[data-start-hosted]').click();
  const audioDraftFrame = await (await page.locator("#player-wrap iframe").elementHandle()).contentFrame();
  results.checks.private_preview_audio = await verifyAudio(audioDraftFrame, "private preview");

  // Also exercise the current revival UI. The explicit classic requests above
  // retain coverage of its supported older upload form and the player itself.
  await page.goto(`${base}/dashboard/games/new`);
  const publish = page.locator('[data-form="publish"]');
  await publish.locator('[name="title"]').fill("Browser revival ZIP");
  await publish.locator('[data-method="static_zip"]').click();
  await publish.locator('[name="package"]').setInputFiles(process.env.CBG_BROWSER_ZIP);
  await publish.locator('[name="ownership_attested"]').check();
  const uploadTransports = [];
  const observeUpload = request => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/dashboard/games/new") uploadTransports.push(request.resourceType());
  };
  page.on("request", observeUpload);
  await Promise.all([page.waitForURL("**/published/browser-revival-zip?*"), publish.locator('button[name="action"][value="publish"]').click()]);
  page.off("request", observeUpload);
  assert.deepEqual(uploadTransports, ["xhr"]);
  const originalZIP = await context.request.get(`${base}/download/browser-revival-zip.zip`);
  assert.equal(originalZIP.status(), 200);
  results.checks.revival_zip_upload_uses_progress_transport = true;

  // Since 6 Nov 2026 the top bar holds the one search box on wide screens, the Games page included.
  await page.goto(`${base}/games`);
  await page.getByRole("combobox", {name: "Find a game about…"}).fill("revivla");
  await Promise.all([
    page.waitForURL(url => url.pathname === "/games" && url.searchParams.get("q") === "revivla"),
    page.getByRole("button", {name: "Find games", exact: true}).click(),
  ]);
  await page.locator('.gcard h3').filter({hasText: "Browser revival ZIP"}).waitFor();
  await page.waitForFunction(() => document.querySelector(".top-search input")?.value === "revivla");
  assert.equal(await page.getByRole("combobox", {name: "Find a game about…"}).inputValue(), "revivla");
  results.checks.revival_typo_search = true;

  // The top bar suggests published games while the teacher types (never a draft, even to its owner);
  // the arrow key walks into the list and Escape closes it and returns to the box.
  await page.goto(`${base}/`);
  const topSearch = page.getByRole("combobox", {name: "Find a game about…"});
  await topSearch.fill("fixture");
  const suggestions = page.locator("#top-suggest");
  await suggestions.locator('a[href*="browser-containment-fixture"]').waitFor();
  assert.equal(await suggestions.locator('a[href*="browser-private-fixture"]').count(), 0);
  assert.equal(await topSearch.getAttribute("aria-expanded"), "true");
  await topSearch.press("ArrowDown");
  assert.equal(await page.evaluate(() => Boolean(document.activeElement?.closest("#top-suggest"))), true);
  await page.keyboard.press("Escape");
  await suggestions.waitFor({state: "hidden"});
  assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("role")), "combobox");
  assert.equal(await topSearch.getAttribute("aria-expanded"), "false");
  // Escape straight from the box closes the list too, and a late answer never reopens it.
  await topSearch.fill("fixtur");
  await suggestions.locator('a[href*="browser-containment-fixture"]').waitFor();
  await topSearch.press("Escape");
  await suggestions.waitFor({state: "hidden"});
  await page.waitForTimeout(400);
  assert.equal(await suggestions.isHidden(), true);
  results.checks.top_bar_instant_suggestions = true;

  const originalViewport = page.viewportSize();
  for (const [language, expected] of [
    ["en", ["Games", "Create Games", "Full Curricula"]],
    ["zh-TW", ["所有遊戲", "製作遊戲", "完整課程"]],
  ]) {
    for (const width of [1366, 1024, 390]) {
      await page.setViewportSize({width, height: width === 390 ? 844 : 768});
      await page.goto(`${base}/?lang=${language}`);
      await page.locator('body[data-view="home"]').waitFor();
      const desktop = page.locator("#header .top-doors > details > summary");
      const phone = page.locator("#header .mobile-menu");
      if (width === 390) {
        await phone.locator(":scope > summary").click();
        const groups = phone.locator(".mm-group > details");
        assert.deepEqual(await groups.locator(":scope > summary").allTextContents(), [...expected, "ClassBoard Games"]);
        await groups.nth(2).locator(":scope > summary").click();
        assert.deepEqual(await groups.nth(2).locator("a").evaluateAll(links => links.map(link => new URL(link.href).pathname)),
          ["/collections", "/library", "/make-a-lesson"]);
        await phone.locator(":scope > summary").click();
        await page.locator("#header .top-search-open").click();
        await page.locator("#top-suggest").waitFor();
        assert.equal(await page.locator(".top-search").evaluate(form => Math.abs(form.getBoundingClientRect().height - visualViewport.height) < 2), true);
        await page.keyboard.press("Escape");
        assert.equal(await page.evaluate(() => document.activeElement?.classList.contains("top-search-open")), true);
      } else {
        // The first menu is the arrow beside the logo: it is named for readers, and shows no words.
        assert.deepEqual(await desktop.evaluateAll(menus => menus.map(menu => menu.getAttribute("aria-label") || menu.textContent.trim())), expected);
        for (const scrolled of [false, true]) {
          const fit = await page.locator("#header").evaluate(header => {
            const search = header.querySelector(".top-search").getBoundingClientRect();
            const labels = [...header.querySelectorAll(".top-doors > details > summary")];
            return labels.every(label => {
              const box = label.getBoundingClientRect();
              return box.width > 0 && box.right <= search.left && label.scrollWidth <= label.clientWidth + 1;
            }) && search.width > 140 && document.documentElement.scrollWidth <= innerWidth + 1;
          });
          assert.equal(fit, true, `${language} header fits ${width}px (scrolled=${scrolled})`);
          if (!scrolled) {
            assert.equal(await page.locator("#header .header-inner").evaluate(bar => Math.round(bar.getBoundingClientRect().height)), 72);
            await page.evaluate(() => window.scrollTo(0, 280));
            await page.waitForFunction(() => Math.round(document.querySelector("#header .header-inner").getBoundingClientRect().height) === 56);
          }
        }
      }
    }
  }
  await page.setViewportSize(originalViewport);
  await page.goto(`${base}/settings/security?lang=en`);
  assert.deepEqual(await page.locator("#header .top-doors > details > summary").evaluateAll(menus =>
    menus.map(menu => menu.getAttribute("aria-label") || menu.textContent.trim())), ["Games", "Create Games", "Full Curricula"]);
  await page.locator("#header .top-search input").fill("containment");
  await page.locator('#top-suggest a[href*="browser-containment-fixture"]').waitFor();
  results.checks.chosen_navigation_and_native_search = true;
  await verifyChosenHome(page);
  // The visitor's language stays chosen. The check above ends on the 國語 home page, whose script asks the
  // server in English in the background; that used to put the next page back in English (12 Dec 2026).
  await page.goto(`${base}/`);
  assert.match(await page.evaluate(() => document.documentElement.lang), /^zh/, "a page without ?lang keeps 國語");
  results.checks.chosen_home_signed_in_viewports = true;


  // One tap to play: the ▶ on a home-page card opens the game over the page in full screen, the game
  // answers taps inside its sandbox, and Back to games closes it and returns focus to that ▶. The home page
  // shows two rows of the newest games, so the check uses the newest public game (a package).
  await page.goto(`${base}/?lang=en`);
  const cardPlay = page.locator('.gcard button[data-action="quickplay"][data-slug="browser-revival-zip"]');
  await cardPlay.click();
  const sheet = page.locator(".quickplay");
  await sheet.waitFor();
  const quickFrame = page.locator(".quickplay .qp-screen iframe");
  await quickFrame.waitFor();
  assert.equal(await quickFrame.getAttribute("sandbox"), "allow-scripts allow-pointer-lock allow-forms");
  assert.match(await quickFrame.getAttribute("src"), /\/play-frame\/browser-revival-zip(?:[?#]|$)/);
  assert.doesNotMatch(await quickFrame.getAttribute("src"), /classboard=/, "an ordinary ▶ keeps the game's own address (no cartridge key)");
  assert.equal(await page.locator(".qp-title").textContent(), "Browser revival ZIP");
  await page.waitForFunction(() => document.fullscreenElement?.classList.contains("quickplay"));
  const inner = await (await quickFrame.elementHandle()).contentFrame();
  await inner.waitForFunction(() => window.moduleReady === true);
  await inner.locator("#zip-counter").click();
  await inner.waitForFunction(() => document.querySelector("#zip-counter").textContent === "2");
  await page.getByRole("button", {name: "Back to games", exact: true}).click();
  await sheet.waitFor({state: "detached"});
  await page.waitForFunction(() => !document.fullscreenElement);
  assert.equal(await page.evaluate(() => document.activeElement?.dataset.slug), "browser-revival-zip");
  results.checks.one_tap_play_full_screen = true;

  const playRequests = [];
  const observePlay = request => {
    const path = new URL(request.url()).pathname;
    if (/^\/play-frame\//.test(path) || (request.method() === "POST" && path.endsWith("/activity"))) playRequests.push(path);
  };
  page.on("request", observePlay);
  await page.goto(`${base}/?lang=en`);
  const feature = page.locator('.home-today .today-caption button[data-action="quickplay"]');
  await feature.waitFor();
  assert.deepEqual(playRequests, [], "the featured game makes no player or play-start request before Play");
  const featuredSlug = await feature.getAttribute("data-slug");
  await Promise.all([
    page.waitForRequest(req => new URL(req.url()).pathname === `/api/community/game/${featuredSlug}/activity` && req.method() === "POST"),
    page.waitForRequest(req => new URL(req.url()).pathname === `/play-frame/${featuredSlug}`),
    feature.click(),
  ]);
  await page.locator(".quickplay iframe").waitFor();
  await page.getByRole("button", {name: "Back to games", exact: true}).click();
  await page.waitForFunction(() => !document.fullscreenElement);
  assert.equal(await feature.evaluate(button => document.activeElement === button), true);
  assert.deepEqual(playRequests.slice().sort(), [`/api/community/game/${featuredSlug}/activity`, `/play-frame/${featuredSlug}`]);
  page.off("request", observePlay);

  for (const part of ["h3 a", "a.thumb"]) {
    await page.goto(`${base}/?lang=en`);
    const link = page.locator('.home-games .gcard:has([data-slug="browser-revival-zip"])').locator(part);
    await Promise.all([page.waitForURL(/\/games\/browser-revival-zip/), link.click()]);
    await page.locator(".game-info h1").waitFor();
    assert.equal(await page.locator(".quickplay, .player-screen iframe").count(), 0, "a picture or title opens its game page");
  }

  await page.goto(`${base}/games?q=deferred+embed&lang=en`);
  const externalPlay = page.locator('.gcard a.card-play[href*="browser-deferred-embed"]');
  await Promise.all([page.waitForURL(/\/games\/browser-deferred-embed/), externalPlay.click()]);
  await page.locator(".game-info h1").waitFor();
  assert.equal(await page.locator(".quickplay").count(), 0, "an outside game goes to its detail page directly");

  await page.setViewportSize({width: 390, height: 844});
  await page.goto(`${base}/?lang=en`);
  await page.locator(".home-games .gcard").first().waitFor();
  await page.evaluate(() => {
    window.fullscreenAsks = 0;
    Element.prototype.requestFullscreen = () => {
      window.fullscreenAsks++;
      return Promise.reject(new DOMException("Fullscreen unavailable in this fixture", "NotAllowedError"));
    };
  });
  const searchOpener = page.locator("#header .top-search-open");
  await searchOpener.click();
  await page.locator(".top-search input").fill("containment");
  await page.locator('#top-suggest button[data-slug="browser-containment-fixture"]').click();
  await page.locator(".quickplay iframe").waitFor();
  assert.equal(await page.evaluate(() => window.fullscreenAsks), 1);
  assert.equal(await page.evaluate(() => document.fullscreenElement), null);
  assert.equal(await page.locator(".quickplay").evaluate(element => {
    const box = element.getBoundingClientRect();
    return box.width === innerWidth && box.height === innerHeight;
  }), true, "the game fills the phone viewport when the browser declines fullscreen");
  await page.locator(".quickplay .qp-back").focus();
  await page.keyboard.press("Escape");
  await page.locator(".quickplay").waitFor({state: "detached"});
  assert.equal(await searchOpener.evaluate(button => document.activeElement === button), true);
  await page.setViewportSize(originalViewport);
  results.checks.one_tap_feature_search_titles_and_fullscreen_fallback = true;


  // The Class Cup plays the owner's carousel selection as one team match: set-up, spin, play, points,
  // towers between rounds and a final round worth double, ending with the cup. The game that opens on
  // its creator's site is left out with a note, and the scores never leave this board.
  const cupPosts = [];
  // The only thing a Cup may send is the usual play-start record for each game it opens.
  const watchCup = request => { if (request.method() !== "GET" && !/\/api\/community\/game\/[a-z0-9-]+\/activity$/.test(new URL(request.url()).pathname)) cupPosts.push(request.url()); };
  page.on("request", watchCup);
  await page.goto(`${base}/class-cup`);
  await page.locator(".cup-setup").waitFor();
  assert.equal(await page.locator(".cup-game").count(), 3);
  // The cartridge test game (also in the carousel) sits this Cup out: two rounds, the second worth double.
  await page.locator('.cup-game:has(input[value="browser-cartridge-fixture"]) input').uncheck();
  assert.match(await page.locator(".cup-note-line").textContent(), /left out/);
  await page.locator('.cup-pick:has(input[name="teams"][value="2"])').click();
  await page.locator(".cup-start").click();
  await page.locator('[data-cup="spin"]').click();
  await page.locator('[data-cup="go"]').click();
  const cupFrame = page.locator("#cup-frame iframe");
  await cupFrame.waitFor();
  assert.equal(await cupFrame.getAttribute("sandbox"), "allow-scripts allow-pointer-lock allow-forms");
  for (const team of [0, 0, 1]) await page.locator(`[data-cup="point"][data-team="${team}"]`).click();
  assert.equal(await page.locator('[data-cup="point"][data-team="0"] .cup-chip-score').textContent(), "2");
  await page.locator('[data-cup="end-round"]').click();
  await page.locator(".cup-plus").first().waitFor();
  assert.match(await page.locator(".cup-final-flag").textContent(), /×2/);
  await page.locator('[data-cup="go"]').click();
  await page.locator("#cup-frame iframe").waitFor();
  await page.locator('[data-cup="point"][data-team="1"]').click();
  assert.equal(await page.locator('[data-cup="point"][data-team="1"] .cup-chip-score').textContent(), "3");
  await page.locator('[data-cup="end-round"]').click();
  await page.locator(".cup-finale").waitFor();
  assert.equal(await page.locator(".cup-winner h2").textContent(), "Blue team wins!");
  assert.equal(await page.evaluate(() => localStorage.getItem("cbg-class-cup")), null);
  page.off("request", watchCup);
  assert.deepEqual(cupPosts, []);
  results.checks.class_cup_whole_match = true;

  await page.goto(`${base}/settings/profile`);
  const profile = page.locator('[data-form="profile-editor"]');
  await profile.waitFor();
  const photo = Buffer.from(await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1800; canvas.height = 1000;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#25668a"; ctx.fillRect(0,0,1800,1000);
    ctx.fillStyle = "#ffd65b"; ctx.fillRect(0,0,600,1000);
    return canvas.toDataURL("image/png").split(",")[1];
  }), "base64");
  for (const kind of ["avatar", "cover"]) {
    await profile.locator(`[name="${kind}"][type="file"]`).setInputFiles({name: "first.png", mimeType: "image/png", buffer: photo});
    const crop = page.locator('dialog.crop-dialog[open]');
    await crop.waitFor();
    if (kind === "avatar") assert.equal(await crop.locator(".laurel-leaf").count(), 2);
    await crop.locator('[data-crop-save]').waitFor({state: "visible"});
    await crop.locator('[data-crop-file]').setInputFiles({name: "second.png", mimeType: "image/png", buffer: photo});
    await page.waitForFunction(() => !document.querySelector('[data-crop-save]').disabled);
    await crop.locator('[data-crop-rotate]').click();
    await crop.locator('[data-crop-stage]').focus();
    await page.keyboard.press("+");
    await page.keyboard.press("ArrowRight");
    if (process.env.CBG_BROWSER_SCREENSHOT) await page.screenshot({path: process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/, `-${kind}-crop.png`), fullPage: true});
    await crop.locator('[data-crop-save]').click();
    await crop.waitFor({state: "hidden"});
    assert.equal(await profile.evaluate((form, key) => form._pictureCrops[key].source.name, kind), "second.png");
    assert.equal(await profile.locator(`[name="${kind}"][type="file"]`).evaluate(input => input.files.length), 0);
    await profile.locator(`[data-crop-adjust="${kind}"]`).click();
    await crop.waitFor();
    await crop.getByRole("button", {name: "Cancel", exact: true}).click();
    await crop.waitFor({state: "hidden"});
    assert.equal(await profile.evaluate((form, key) => form._pictureCrops[key].source.name, kind), "second.png");
  }
  await Promise.all([page.waitForURL("**/teachers/creator?*"), profile.getByRole("button", {name: "Save my portfolio", exact: true}).click()]);
  results.checks.revival_avatar_and_cover_crop_save_adjust_cancel = true;

  await verifyCurriculumCollections({browser, context, page, base, results});
  await verifyLessonBuilder({browser, context, page, base, results});

  // The separate synthetic reviewer can star only after a real play: a tap before playing shows the
  // "play first" message and changes nothing. After playing, one tap adds the star in place, the
  // public game data carries only stars, and a new comment stays off the public API until approved.
  const reviewerContext = await browser.newContext();
  await reviewerContext.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const reviewer = await reviewerContext.newPage();
  await reviewer.goto(`${base}/login`);
  await reviewer.locator("#login").fill("browserteacher");
  await reviewer.locator("#password").fill("LocalFixture!42Password");
  await Promise.all([reviewer.waitForURL("**/dashboard"), reviewer.getByRole("button", {name: "Sign in", exact: true}).click()]);
  await reviewer.goto(`${base}/games/browser-revival-zip`);
  const star = reviewer.locator("#star-slot .star-toggle");
  await star.waitFor();
  assert.equal(await reviewer.locator('[data-action="open-rating"]').count(), 0);
  assert.equal(await star.getAttribute("aria-label"), "Give this game a merit");
  const starsBefore = Number(await star.locator(".star-count").textContent());
  await star.click();
  await reviewer.getByText("Play the game first, then give it a merit.", {exact: true}).waitFor();
  assert.equal(Number(await star.locator(".star-count").textContent()), starsBefore);
  await Promise.all([
    reviewer.waitForResponse(response => response.url().includes("/game/browser-revival-zip/ratings")),
    reviewer.locator('[data-action="play"]').click(),
  ]);
  // A game played here is offered again in the top bar's empty search, on this browser only.
  const played = await reviewer.evaluate(() => JSON.parse(localStorage.getItem("cbg-played-here") || "[]"));
  assert.deepEqual(played, ["browser-revival-zip"], "recent play stores only the slug");
  await reviewer.getByRole("combobox", {name: "Find a game about…"}).click();
  await reviewer.locator("#top-suggest .sg-list a").filter({hasText: "Browser revival ZIP"}).waitFor();
  await reviewer.keyboard.press("Escape");
  results.checks.top_bar_played_on_this_board = true;
  await star.click();
  await reviewer.waitForFunction(() => document.querySelector("#star-slot .star-toggle")?.getAttribute("aria-label") === "Take back your merit");
  assert.equal(Number(await star.locator(".star-count").textContent()), starsBefore + 1);
  const commentForm = reviewer.locator('[data-form="comment"]');
  await commentForm.locator('[name="body"]').fill("Synthetic browser comment awaiting moderation.");
  await commentForm.locator('[type="submit"]').click();
  await reviewer.locator(".comment-wait").first().waitFor();
  const publicGame = await (await reviewerContext.request.get(`${base}/api/library/game/browser-revival-zip/ratings`)).json();
  assert.deepEqual(Object.keys(publicGame), ["stars"]);
  assert.equal(publicGame.stars.count, starsBefore + 1);
  assert.equal("viewer" in publicGame.stars, false);
  const publicComments = await (await reviewerContext.request.get(`${base}/api/library/game/browser-revival-zip/comments`)).text();
  assert.equal(publicComments.includes("Synthetic browser comment awaiting moderation."), false);
  results.checks.revival_first_play_star_and_pending_comment = true;
  await reviewerContext.close();
  await verifyClassroomDiscovery({browser,base,results});
  await verifySiteSharePopup({browser,base,results});

  // Hostile SVG direct navigation receives its own sandbox; parent iframe is absent.
  await page.goto(`${base}/game-asset/browser-containment-fixture/hostile.svg`);
  assert.equal(await page.evaluate(() => window.svgExecuted), undefined);
  assert.equal(await page.evaluate(() => { try { return document.cookie; } catch { return "blocked"; } }), "blocked");
  results.checks.svg_direct_navigation = true;

  // Visitors (6 Nov 2026): the owner's carousel games stay listed and are marked free for teachers, but
  // open the sign-in card instead of the game, and no player address ever reaches the visitor's browser.
  // Ordinary games still play without an account; downloading them needs one.
  const visitorContext = await browser.newContext({viewport: {width: 1366, height: 860}});
  await visitorContext.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const visitor = await visitorContext.newPage();
  await verifyChosenHome(visitor);
  await visitor.route("**/api/studio/catalogue?**", route => route.fulfill({json: {games: []}}));
  await visitor.route("**/api/studio/popular?**", route => route.fulfill({status: 503}));
  await visitor.goto(`${base}/?lang=en`);
  await visitor.getByRole("heading", {name: "No games yet"}).waitFor();
  await visitor.getByText("The chart is temporarily unavailable.").waitFor();
  assert.equal(await visitor.locator(".today-board").count(), 0);
  await visitor.unroute("**/api/studio/catalogue?**");
  await visitor.unroute("**/api/studio/popular?**");
  results.checks.chosen_home_guest_viewports_and_fallbacks = true;
  const playerAsked = [];
  visitor.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (/^\/(?:play-frame|player-preview|game-asset)\//.test(path)) playerAsked.push(path);
  });
  const shot = async name => {
    if (process.env.CBG_BROWSER_SCREENSHOT) await visitor.screenshot({path: process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/, `-visitor-${name}.png`)});
  };
  await visitor.goto(`${base}/games/browser-cup-fixture?lang=en`);
  const gate = visitor.getByRole("group", {name: "Sign in to play"});
  await gate.waitFor();
  assert.equal(await gate.evaluate(node => node.closest("#player-screen") !== null), true);
  assert.equal(await gate.getByRole("heading").count(), 0, "over the picture the card has no heading: the page's h1 comes later");
  // Back to the same page after signing in; the language is the sign-in link's own.
  assert.match(await gate.getByRole("link", {name: "Sign in", exact: true}).getAttribute("href"),
               /\/login\?next=%2Fgames%2Fbrowser-cup-fixture&lang=en$/);
  assert.match(await gate.getByRole("link", {name: "New here? Create a free account", exact: true}).getAttribute("href"), /\/register\?lang=en$/);
  assert.equal(await visitor.locator("#player-screen iframe").count(), 0);
  assert.equal(await visitor.locator('[data-action="play"]').count(), 0);
  assert.equal(await visitor.locator('a[href*="/download/browser-cup-fixture"]').count(), 0);
  await shot("game-page");
  await visitor.goto(`${base}/games?q=cup&lang=en`);
  const cupCard = visitor.locator('.gcard:has(button[data-slug="browser-cup-fixture"])');
  await cupCard.waitFor();
  assert.equal((await cupCard.locator(".card-free").textContent()).trim(), "Free for teachers");
  await shot("cards");
  await cupCard.locator('button[data-action="quickplay"]').click();
  const sheetGate = visitor.locator(".quickplay.is-gate .play-gate");
  await sheetGate.waitFor();
  assert.equal(await visitor.evaluate(() => document.fullscreenElement), null, "the card never opens full screen");
  assert.equal(await visitor.locator(".quickplay iframe").count(), 0);
  await shot("sheet");
  await visitor.getByRole("button", {name: "Back to games", exact: true}).click();
  await visitor.locator(".quickplay").waitFor({state: "detached"});
  // A ▶ that does not know the game is locked (here "Played on this board", saved before the flag
  // existed) asks for full screen in the tap; the card still ends up out of full screen, with focus on
  // its Sign in button.
  await visitor.evaluate(() => localStorage.setItem("cbg-played-here", JSON.stringify([
    {slug: "browser-cup-fixture", title: "Browser cup fixture", thumbnail: "", who: ""}])));
  await visitor.goto(`${base}/?lang=en`);
  await visitor.getByRole("combobox", {name: "Find a game about…"}).click();
  const playedPlay = visitor.locator('#top-suggest .sg-list button[data-action="quickplay"][data-slug="browser-cup-fixture"]');
  await playedPlay.waitFor();
  assert.equal(await playedPlay.getAttribute("data-locked"), "1", "old entries resolve current game access");
  await playedPlay.evaluate(button => button.removeAttribute("data-locked"));
  await playedPlay.click();
  await visitor.locator(".quickplay.is-gate .play-gate").waitFor();
  await visitor.waitForTimeout(800);
  assert.equal(await visitor.evaluate(() => document.fullscreenElement), null, "the card leaves full screen");
  assert.equal((await visitor.evaluate(() => document.activeElement?.textContent || "")).trim(), "Sign in");
  await visitor.getByRole("button", {name: "Back to games", exact: true}).click();
  await visitor.locator(".quickplay").waitFor({state: "detached"});
  // A lesson link on a short, wide board: the card fits or scrolls, never cuts off its buttons.
  await visitor.setViewportSize({width: 1280, height: 640});
  await visitor.goto(`${base}/lessons/play?games=browser-cup-fixture,browser-containment-fixture&lang=en`);
  const lessonGate = visitor.locator("#lesson-stage .play-gate.is-compact");
  await lessonGate.waitFor();
  for (const name of ["Sign in", "New here? Create a free account"]) {
    const link = lessonGate.getByRole("link", {name, exact: true});
    await link.scrollIntoViewIfNeeded();
    const [box, stage] = await Promise.all([link.boundingBox(), visitor.locator("#lesson-stage").boundingBox()]);
    assert.ok(box && box.width > 40 && box.y >= stage.y - 1 && box.y + box.height <= stage.y + stage.height + 1,
              `${name} is reachable inside the lesson stage: ${JSON.stringify({box, stage})}`);
  }
  await shot("lesson-1280x640");
  await visitor.setViewportSize({width: 1366, height: 860});
  const classic = await visitorContext.request.get(`${base}/games/browser-cup-fixture/play`);
  assert.equal(classic.status(), 401);
  assert.match(await classic.text(), /data-sign-in-to-play/);
  // The classic page's own card keeps the page's colours: readable, not white on white.
  await visitor.goto(`${base}/games/browser-cup-fixture/play?lang=en`);
  const classicCard = visitor.locator("[data-sign-in-to-play]");
  const colours = await classicCard.evaluate(node => [getComputedStyle(node).backgroundColor,
    getComputedStyle(node.querySelector("h2")).color, getComputedStyle(node.querySelector("p")).color]);
  assert.notEqual(colours[1], colours[0], `heading readable: ${colours}`);
  assert.notEqual(colours[2], colours[0], `text readable: ${colours}`);
  await shot("classic-play-page");
  assert.equal((await visitorContext.request.get(`${base}/play-frame/browser-cup-fixture`)).status(), 404);
  await visitor.goto(`${base}/games/browser-containment-fixture?lang=en`);
  await visitor.getByText("Play without signing in", {exact: true}).waitFor();
  assert.equal(await visitor.locator('[data-action="play"]').count(), 1, "ordinary games still play without an account");
  assert.match(await visitor.getByRole("link", {name: "Sign in to download", exact: true}).getAttribute("href"), /\/login\?next=/);
  assert.equal(await visitor.locator('a[href*="/download/"]').count(), 0);
  const visitorDownload = await visitorContext.request.get(`${base}/download/browser-containment-fixture.html`, {maxRedirects: 0});
  assert.equal(visitorDownload.status(), 302);
  // Spin (7 Nov 2026): the board flicks through game pictures and stops on another game. A visitor's reel
  // never holds a game they could not play, the reel stops on the game the board then shows, the pick is
  // announced, focus stays on Spin, a double tap starts one reel, nothing is sent, and with reduced motion
  // there is no reel at all. A board with a lesson or played games opens on Ready for class, so this
  // visitor starts with neither.
  await visitor.evaluate(() => { localStorage.removeItem("cbg-played-here"); localStorage.removeItem("cbg-lesson-bag"); });
  await visitor.setViewportSize({width: 1366, height: 860});
  await visitor.goto(`${base}/?lang=en`);
  const board = visitor.locator(".today-board");
  const spinButton = board.locator(".board-spin");
  await spinButton.waitFor();
  const firstGame = await board.getAttribute("data-slug");
  const spinSent = [];
  const watchSpin = request => {
    if (!["image", "font"].includes(request.resourceType())) spinSent.push(`${request.method()} ${request.url()}`);
  };
  visitor.on("request", watchSpin);
  await spinButton.click();
  await visitor.locator(".today-board .board-reel").waitFor();
  await spinButton.click({force: true});
  assert.equal(await board.locator(".board-reel").count(), 1, "a double tap starts one reel");
  const reel = await board.evaluate(node => {
    const tiles = [...node.querySelectorAll(".board-reel-strip>.reel-blank")], last = tiles.at(-1);
    return {titles: tiles.map(tile => tile.querySelector("b")?.textContent || ""),
      lastTitle: last?.querySelector("b")?.textContent || "", lastPicture: last?.querySelector("img")?.getAttribute("src") || ""};
  });
  assert.ok(reel.titles.length >= 2 && reel.titles.every(Boolean), "every reel tile names its game");
  assert.deepEqual(reel.titles.filter(title => title.startsWith("Browser cup")), [], "a visitor's reel never holds a carousel game");
  await shot("spin-reel");
  await visitor.locator(".today-board.is-picked").waitFor();
  visitor.off("request", watchSpin);
  const pickedGame = await board.getAttribute("data-slug");
  assert.notEqual(pickedGame, firstGame, "Spin lands on another game");
  assert.ok(!pickedGame.startsWith("browser-cup-"), `a visitor's spin lands on a game they can play: ${pickedGame}`);
  assert.equal((await board.locator(".today-label").textContent()).trim(), "Picked by the class");
  const pickedTitle = (await board.locator(".tc-text>a").textContent()).trim();
  assert.ok((await board.locator(".tc-text>a").getAttribute("href")).includes(pickedGame));
  assert.equal(pickedTitle, reel.lastTitle.trim(), "the reel stops on the game the board then shows");
  assert.equal(await board.evaluate(node => node.querySelector(".board-screen>img")?.getAttribute("src") || ""), reel.lastPicture,
               "the board shows the picture the reel stopped on");
  for (const part of [".today-label", ".today-caption"]) {
    assert.equal(await board.locator(part).evaluate(node => `${getComputedStyle(node).opacity} ${getComputedStyle(node).visibility}`),
                 "1 visible", `${part} is back after the stop`);
  }
  assert.equal(await board.locator("[data-spin-said]").textContent(), `Picked by the class: ${pickedTitle}`);
  assert.equal(await spinButton.getAttribute("aria-disabled"), null, "Spin is ready for another turn");
  assert.equal(await visitor.evaluate(() => document.activeElement?.classList.contains("board-spin")), true);
  assert.equal(await board.locator(".board-reel").count(), 0, "the reel is gone after the stop");
  assert.deepEqual(spinSent, [], "Spin sends nothing");
  await shot("spin-picked");
  // Skip to content (a # link) keeps the page as it is, with the class's pick.
  await visitor.evaluate(() => { location.hash = "main"; });
  await visitor.waitForTimeout(400);
  assert.equal(await board.getAttribute("data-slug"), pickedGame, "a # link never draws the page again");
  const calm = await browser.newContext({reducedMotion: "reduce", viewport: {width: 1366, height: 860}});
  await calm.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const calmPage = await calm.newPage();
  await calmPage.goto(`${base}/?lang=en`);
  await calmPage.locator(".today-board .board-spin").waitFor();
  await calmPage.evaluate(() => {
    window.reelSeen = false;
    new MutationObserver(records => {
      if (records.some(record => [...record.addedNodes].some(node => node.classList?.contains("board-reel")))) window.reelSeen = true;
    }).observe(document.body, {childList: true, subtree: true});
  });
  await calmPage.locator(".today-board .board-spin").click();
  await calmPage.locator(".today-board.is-picked").waitFor({timeout: 2000});
  assert.equal(await calmPage.evaluate(() => window.reelSeen), false, "reduced motion: the pick at once, no reel");
  await calm.close();
  results.checks.home_spin_lands_on_another_playable_game = true;
  // The lesson bag in the top bar (7 Nov 2026): ＋ on any card adds the game to one bag, which the top bar
  // counts, lists and plays as a lesson, and the server-drawn pages count too. Ready for class: the home
  // page's board then shows the lesson, inside the board on short, wide screens; one tap brings today's game
  // back, and the board follows the bag when the game leaves it.
  await visitor.goto(`${base}/games?lang=en`);
  const plus = visitor.locator('#catalogue-games .gcard .card-add[data-slug="browser-containment-fixture"]');
  await plus.waitFor();
  assert.equal(await plus.getAttribute("aria-pressed"), "false");
  await plus.click();
  assert.equal(await plus.getAttribute("aria-pressed"), "true", "＋ shows the game is in the lesson");
  assert.equal(await plus.getAttribute("aria-label"), "Add Browser containment fixture to your playlist", "one name; aria-pressed says it is in");
  const bagCount = visitor.locator(".bag-menu [data-bag-count]");
  assert.equal((await bagCount.textContent()).trim(), "1");
  assert.equal(await visitor.locator("[data-bag-said]").textContent(), "Added “Browser containment fixture”. 1 game in your playlist.");
  assert.deepEqual(await visitor.evaluate(() => JSON.parse(localStorage.getItem("cbg-lesson-bag")).games.map(game => game.slug)),
                   ["browser-containment-fixture"]);
  await visitor.locator(".bag-menu>summary").click();
  const bagPanel = visitor.locator(".bag-menu [data-bag-panel]");
  assert.equal(await bagPanel.locator(".bag-list li").count(), 1);
  const lessonHref = /\/lessons\/play\?games=browser-containment-fixture(&|$)/;
  assert.match(await bagPanel.getByRole("link", {name: "Play the playlist", exact: true}).getAttribute("href"), lessonHref);
  await shot("bag-open");
  await visitor.goto(`${base}/login?lang=en`);
  assert.equal((await visitor.locator("[data-native-bag-count]").first().textContent()).trim(), "1", "server-drawn pages count the same bag");
  assert.equal(await visitor.locator(".native-bag").getAttribute("aria-label"), "Your bag · 1 game");
  const nativeBag = await visitor.locator(".native-bag").boundingBox(), nativeCount = await visitor.locator("[data-native-bag-count]").boundingBox();
  assert.ok(nativeCount.x >= nativeBag.x && nativeCount.x <= nativeBag.x + nativeBag.width + 8 && nativeCount.y >= 0, "the count sits on the bag");
  for (const [width, height] of [[1280, 640], [1920, 860], [390, 844]]) {
    await visitor.setViewportSize({width, height});
    await visitor.goto(`${base}/?lang=en`);
    await visitor.locator(".today-board .today-caption").waitFor();
    await visitor.locator('.today-board .board-screen > .board-buttons [data-view="ready"]').click();
    const readyBoard = visitor.locator(".today-board.show-ready");
    await readyBoard.waitFor();
    const heading = readyBoard.locator(".ready-block h3").first();
    assert.equal((await heading.textContent()).trim(), "Your playlist · 1 game");
    const playInOrder = readyBoard.getByRole("link", {name: "Play in order", exact: true});
    assert.match(await playInOrder.getAttribute("href"), lessonHref);
    const screen = await readyBoard.locator(".board-screen").boundingBox();
    for (const part of [heading, playInOrder, readyBoard.locator(".ready-thumb").first(), readyBoard.locator('.ready-view [data-view="today"]')]) {
      const box = await part.boundingBox();
      assert.ok(box && box.x >= screen.x - 1 && box.y >= screen.y - 1 && box.x + box.width <= screen.x + screen.width + 1
        && box.y + box.height <= screen.y + screen.height + 1, `the ready view stays inside the board at ${width}x${height}`);
    }
    await shot(`ready-${width}x${height}`);
  }
  await visitor.setViewportSize({width: 1366, height: 860});
  await visitor.locator('.today-board .ready-view [data-view="today"]').click();
  assert.equal(await visitor.locator(".today-board.show-ready").count(), 0, "one tap brings today's game back");
  assert.equal(await visitor.evaluate(() => document.activeElement?.dataset.view), "ready", "focus moves to the way back");
  await visitor.locator(".today-board .board-spin").waitFor();
  await visitor.locator('.today-board .board-screen>.board-buttons [data-view="ready"]').click();
  await visitor.locator(".today-board.show-ready").waitFor();
  await visitor.locator(".bag-menu>summary").click();
  await visitor.locator('.bag-menu [data-action="bag-remove"]').click();
  assert.equal(await visitor.locator(".bag-menu[open]").count(), 1, "✕ keeps the bag open");
  assert.equal(await visitor.evaluate(() => document.activeElement?.matches(".bag-menu>summary")), true, "focus stays in the bag");
  await visitor.keyboard.press("Escape");
  assert.equal(await bagCount.isHidden(), true, "an empty bag shows no count");
  assert.equal(await visitor.locator("[data-bag-said]").textContent(), "Removed “Browser containment fixture”.");
  assert.equal(await visitor.locator(".today-board .ready-view").count(), 0, "the board follows the bag");
  assert.equal(await visitor.locator('.today-board [data-view="ready"]').count(), 0);
  assert.equal(await visitor.locator(".today-board.show-ready").count(), 0);
  results.checks.home_lesson_bag_and_ready_board = true;
  // Quick starts by lesson moment (7 Nov 2026): one tap per moment that has published games, straight to
  // those games, where one chip takes the moment off again. A moment without games stays hidden, a draft
  // never counts, and a carousel game is listed with its badge like everywhere else.
  await visitor.goto(`${base}/?lang=en`);
  const teamStart = visitor.locator(".quick-starts .qs-team");
  await teamStart.waitFor();
  assert.equal((await teamStart.locator("small").textContent()).trim(), "3 games");
  assert.equal((await visitor.locator(".quick-starts .qs-warmup small").textContent()).trim(), "1 game");
  assert.equal(await visitor.locator(".quick-starts .qs-review, .quick-starts .qs-moving").count(), 0, "a moment without games stays hidden");
  await shot("quick-starts");
  await teamStart.click();
  await visitor.waitForURL(/[?&]moment=team(&|$)/);
  const momentChip = visitor.locator(".moment-chip");
  await momentChip.waitFor();
  assert.deepEqual((await visitor.locator("#catalogue-games .gcard h3").allTextContents()).map(title => title.trim()).sort(),
                   ["Browser containment fixture", "Browser cup fixture", "Browser deferred embed"]);
  assert.equal(await visitor.locator('.gcard:has(button[data-slug="browser-cup-fixture"]) .card-free').count(), 1);
  assert.equal(await momentChip.getAttribute("aria-label"), "Remove the filter Team game");
  await shot("quick-start-games");
  // Phones hide the subject chips that are not chosen, never the moment chip.
  await visitor.setViewportSize({width: 390, height: 844});
  await visitor.reload();
  await momentChip.waitFor();
  assert.equal(await momentChip.isVisible(), true, "a phone shows which moment is chosen");
  await visitor.setViewportSize({width: 1366, height: 860});
  await momentChip.click();
  await visitor.waitForURL(url => !url.searchParams.has("moment"));
  await visitor.waitForFunction(() => !document.querySelector(".moment-chip") && document.querySelectorAll("#catalogue-games .gcard").length > 3,
                                null, {timeout: 10000});
  results.checks.home_quick_start_filters_games = true;
  // Board view (7 Nov 2026): one switch turns the site into a classroom display. It is never on by itself
  // (only offered, once, on a large touch screen), the grown-up links leave the board, the home page is
  // subject tabs and big tiles, a tile plays at once, keys and clickers walk the tiles, this device
  // remembers it, and the way back is always in the bar.
  const boardContext = await browser.newContext({viewport: {width: 1920, height: 1080}});
  await boardContext.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const boardPage = await boardContext.newPage();
  const boardShot = async name => {
    if (process.env.CBG_BROWSER_SCREENSHOT) await boardPage.screenshot({path: process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/, `-${name}.png`)});
  };
  await boardPage.goto(`${base}/?lang=en`);
  await boardPage.locator(".home-band").waitFor();
  assert.equal(await boardPage.locator(".board-offer").count(), 0, "no question on a screen without touch");
  assert.equal(await boardPage.evaluate(() => document.documentElement.hasAttribute("data-board-view")), false);
  await boardPage.locator(".board-view-switch").click();
  await boardPage.locator(".board-home .board-grid .gcard").first().waitFor();
  for (const part of ["#header .door-classboard", "#header .account-menu", "#footer", ".creator-band"]) {
    assert.equal(await boardPage.locator(part).first().isVisible().catch(() => false), false, `${part} leaves the board`);
  }
  assert.equal(await boardPage.evaluate(() => document.activeElement?.classList.contains("board-view-exit")), true, "focus goes to the way back");
  const tileBox = await boardPage.locator(".board-home .gcard").first().boundingBox();
  assert.ok(tileBox.width >= 360 && tileBox.height >= 200, `big tiles: ${tileBox.width}x${tileBox.height}`);
  const focusedTile = () => boardPage.evaluate(() => document.activeElement?.closest(".gcard")?.querySelector("a.thumb")?.getAttribute("href") || "");
  await boardPage.keyboard.press("ArrowRight");
  assert.equal(await boardPage.evaluate(() => Boolean(document.activeElement?.closest(".board-grid>.today-board .today-caption"))), true,
    "today's game is the first stop");
  await boardPage.keyboard.press("ArrowRight");
  const firstTile = await focusedTile();
  await boardPage.keyboard.press("ArrowRight");
  const secondTile = await focusedTile();
  assert.ok(firstTile && secondTile && firstTile !== secondTile, "the arrow keys walk the tiles");
  await boardPage.keyboard.press("PageUp");
  assert.equal(await focusedTile(), firstTile, "a clicker's Page Up goes back");
  await boardShot("board-view-1920x1080");
  // Today's game keeps to its two columns at every board size (it used to push past them at about 1200 px
  // and above 2000 px), and nothing covers the end of its Play button.
  for (const [width, height] of [[1200, 800], [1280, 640], [2048, 1152], [2560, 1440]]) {
    await boardPage.setViewportSize({width, height});
    await boardPage.waitForTimeout(250);
    const fit = await boardPage.evaluate(() => {
      const board = document.querySelector(".board-grid>.today-board"), grid = document.querySelector(".board-grid");
      const frame = board?.querySelector(".classroom-board")?.getBoundingClientRect(), play = board?.querySelector(".today-caption>.btn-primary")?.getBoundingClientRect();
      if (!frame || !play) return {board: false};
      const hit = document.elementFromPoint(Math.min(play.right - 4, innerWidth - 1), play.top + play.height / 2);
      return {board: true, inside: frame.right <= grid.getBoundingClientRect().right + 1 && play.right <= frame.right + 1,
        own: Boolean(hit && board.contains(hit)), scroll: document.documentElement.scrollWidth > innerWidth};
    });
    assert.deepEqual(fit, {board: true, inside: true, own: true, scroll: false}, `today's game keeps to its columns at ${width}x${height}`);
  }
  await boardPage.setViewportSize({width: 1920, height: 1080});
  await boardPage.reload();
  await boardPage.locator(".board-home .gcard").first().waitFor();
  await boardPage.locator('.board-tab[data-board-subject="Phonics"]').click();
  await boardPage.locator(".board-home .board-empty").waitFor();
  assert.equal(await boardPage.locator('.board-tab[data-board-subject="Phonics"]').getAttribute("aria-pressed"), "true");
  await boardPage.locator('.board-tab[data-board-subject=""]').click();
  const boardTile = boardPage.locator('.board-home .gcard:has(button[data-slug="browser-containment-fixture"]) a.thumb');
  await boardTile.waitFor();
  await boardTile.click();
  await boardPage.locator(".quickplay iframe").waitFor();
  assert.equal(new URL(boardPage.url()).pathname, "/", "a tile plays in the sheet, never leaving the board");
  await boardPage.getByRole("button", {name: "Back to games", exact: true}).click();
  await boardPage.locator(".quickplay").waitFor({state: "detached"});
  const backTile = await focusedTile();
  assert.equal(backTile, await boardTile.getAttribute("href"), "after a game, focus is back on its tile");
  const walk = await boardPage.evaluate(() => [...document.querySelectorAll("#main .gcard a.thumb")].filter(link => link.offsetParent).map(link => link.getAttribute("href")));
  await boardPage.keyboard.press(walk.indexOf(backTile) === walk.length - 1 ? "PageUp" : "PageDown");
  const movedTo = await focusedTile();
  assert.ok(movedTo && movedTo !== backTile, "the clicker moves on from there");
  await boardPage.setViewportSize({width: 1280, height: 640});
  await boardPage.waitForTimeout(300);
  // A title of 110 characters on the first tile: it wraps on the picture, never cut after two lines.
  const longTitle = "The great big multiplication and division treasure hunt for the whole class, with twenty rounds and a bonus";
  const realTitle = await boardPage.evaluate(title => {
    const link = document.querySelector(".board-home .gcard h3 a"), real = link.textContent;
    link.textContent = title;
    return real;
  }, longTitle);
  const clipped = await boardPage.evaluate(() => [...document.querySelectorAll(".board-home .gcard h3, .board-home .gcard h3 a")].filter(title => {
    // Cut means a line clamp, a box that hides what overflows it, or text outside its tile (the tile hides it).
    const style = getComputedStyle(title), tile = title.closest(".gcard").getBoundingClientRect(), box = title.getBoundingClientRect();
    const hides = style.overflowX !== "visible" || style.overflowY !== "visible";
    const cut = hides && (title.scrollWidth > title.clientWidth + 1 || title.scrollHeight > title.clientHeight + 1);
    const clamped = style.webkitLineClamp !== "none" && style.display.includes("box");
    return cut || clamped || box.top < tile.top - 1 || box.bottom > tile.bottom + 1 || box.right > tile.right + 1;
  }).map(title => title.textContent.slice(0, 40)));
  assert.deepEqual(clipped, [], "titles wrap on a short, wide board, a long one too");
  await boardPage.evaluate(title => { document.querySelector(".board-home .gcard h3 a").textContent = title; }, realTitle);
  // Ready for class on a short board (1280 x 640): a game without a picture keeps its whole name, the tiles
  // keep a size the class can see, and nothing runs past the board's edge, in board view and the desk layout.
  const readyTitle = "Wonderfully wordy vocabulary builders: twenty rounds of words for the whole class";
  const readyCards = /\/api\/studio\/(?:catalogue|lesson|popular)(?:\?|$)/;
  await boardPage.route(readyCards, async route => {
    const response = await route.fetch();
    const data = await response.json();
    const game = data.games?.find(game => game.slug === "browser-containment-fixture");
    if (game) Object.assign(game, {title: readyTitle, thumbnail: ""});
    await route.fulfill({response, json: data});
  });
  await boardPage.evaluate(() => localStorage.setItem("cbg-played-here", JSON.stringify(["browser-containment-fixture"])));
  const readyFits = async layout => {
    await boardPage.reload();
    if (layout === "desk") await boardPage.locator('.today-board .board-screen > .board-buttons [data-view="ready"]').click();
    await boardPage.locator(".today-board.show-ready .ready-thumb").first().waitFor();
    await boardPage.locator(".today-board.show-ready .ready-thumb .reel-blank").filter({hasText: readyTitle}).waitFor();
    await boardPage.waitForTimeout(200);
    const fit = await boardPage.evaluate(() => {
      const screen = document.querySelector(".today-board.show-ready .board-screen").getBoundingClientRect();
      const thumbs = [...document.querySelectorAll(".today-board.show-ready .ready-thumb")].map(thumb => thumb.getBoundingClientRect());
      return {inside: thumbs.every(box => box.top >= screen.top - 1 && box.bottom <= screen.bottom + 1 && box.right <= screen.right + 1),
        narrowest: Math.round(Math.min(...thumbs.map(box => box.width)))};
    });
    assert.equal(fit.inside, true, `Ready for class stays on its board (${layout})`);
    assert.ok(fit.narrowest >= 80, `its tiles stay big enough to see (${layout}): ${fit.narrowest} px`);
    await boardShot(`ready-${layout}-1280x640`);
  };
  await readyFits("board-view");
  await boardPage.evaluate(() => localStorage.removeItem("cbg-board-view"));
  await readyFits("desk");
  await boardPage.unroute(readyCards);
  await boardPage.evaluate(() => { localStorage.setItem("cbg-board-view", "1"); localStorage.setItem("cbg-played-here", "[]"); });
  await boardPage.reload();
  await boardPage.locator(".board-home .gcard").first().waitFor();
  assert.equal(await boardPage.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await boardShot("board-view-1280x640");
  // Team scores (7 Nov 2026): on the board, 2 to 4 teams keep their points through every game of the lesson:
  // off by default, a point given in the full-screen sheet counts, the lesson player shows them, a new round
  // needs two taps, and one tap hides them. Nothing about them is sent anywhere.
  await boardPage.setViewportSize({width: 1920, height: 1080});
  const teamSent = [];
  const watchTeams = request => { if (!["image", "font"].includes(request.resourceType())) teamSent.push(request.url()); };
  assert.equal(await boardPage.locator(".team-strip .team-chip").count(), 0, "team scores are off by default");
  await boardPage.locator(".teams-menu>summary").click();
  await boardPage.locator('[data-action="teams-count"][data-count="2"]').click();
  assert.equal(await boardPage.locator('[data-action="teams-count"][data-count="2"]').getAttribute("aria-pressed"), "true");
  await boardPage.keyboard.press("Escape");
  const teamScores = sel => boardPage.locator(`${sel} .team-chip b`).allTextContents();
  boardPage.on("request", watchTeams);
  for (let n = 0; n < 3; n++) await boardPage.locator('.team-strip .team-chip[data-team="0"]').click();
  await boardPage.locator('.team-strip .team-minus[data-team="0"]').click();
  await boardPage.locator('.team-strip .team-chip[data-team="1"]').click();
  boardPage.off("request", watchTeams);
  assert.deepEqual(teamSent, [], "points never leave the board");
  assert.deepEqual(await teamScores(".team-strip"), ["2", "1"]);
  assert.equal(await boardPage.locator(".team-strip .team-score.is-leading .team-chip").getAttribute("data-team"), "0", "the leader has the ring");
  assert.match(await boardPage.locator("[data-team-said]").textContent(), /^Blue team: 1 point/);
  assert.equal(await boardPage.evaluate(() => document.activeElement?.dataset.team), "1", "focus stays on the pressed chip");
  await boardPage.locator('.board-home .gcard:has(button[data-slug="browser-containment-fixture"]) a.thumb').click();
  await boardPage.locator('.quickplay .qp-teams .team-chip[data-team="1"]').click();
  assert.deepEqual(await teamScores(".quickplay .qp-teams"), ["2", "2"]);
  // Beside a game the chips keep their shape: colour, points and − side by side, never squeezed to a letter a line.
  // A browser window in full screen cannot be given a new size (Playwright 1.62 with Chrome 158 refuses it):
  // leave full screen first. The game stays open and fills the page.
  await boardPage.evaluate(() => document.fullscreenElement && document.exitFullscreen());
  await boardPage.waitForFunction(() => !document.fullscreenElement);
  await boardPage.locator(".quickplay").waitFor();
  for (const [width, height] of [[1280, 640], [1024, 768]]) {
    await boardPage.setViewportSize({width, height});
    await boardPage.waitForTimeout(150);
    const bar = await boardPage.evaluate(() => {
      const box = document.querySelector(".qp-bar");
      const chips = [...box.querySelectorAll(".team-score")].map(score => {
        const chip = score.querySelector(".team-chip").getBoundingClientRect(), points = score.querySelector(".team-chip b").getBoundingClientRect();
        const minus = score.querySelector(".team-minus").getBoundingClientRect(), shape = score.querySelector(".team-shape").getBoundingClientRect();
        return shape.width >= 20 && points.right <= chip.right + 1 && points.right <= minus.left + 1 && chip.height <= 60;
      });
      return {chips, height: Math.round(box.getBoundingClientRect().height), overflow: box.scrollWidth > box.clientWidth + 1};
    });
    assert.ok(bar.chips.length === 2 && bar.chips.every(Boolean) && bar.height <= 72 && !bar.overflow,
      `the play sheet's chips at ${width}x${height}: ${JSON.stringify(bar)}`);
  }
  await boardPage.setViewportSize({width: 1920, height: 1080});
  await boardPage.getByRole("button", {name: "Back to games", exact: true}).click();
  await boardPage.locator(".quickplay").waitFor({state: "detached"});
  assert.deepEqual(await teamScores(".team-strip"), ["2", "2"], "a point given in the full-screen sheet counts");
  await boardPage.goto(`${base}/lessons/play?games=browser-containment-fixture,browser-deferred-embed&lang=en`);
  await boardPage.locator(".lesson-teams .team-chip").first().waitFor({state: "attached"});
  assert.deepEqual(await teamScores(".lesson-teams"), ["2", "2"], "the lesson player keeps counting");
  assert.deepEqual(await teamScores(".team-strip"), ["2", "2"]);
  assert.equal(await boardPage.locator(".lesson-teams").isVisible(), false, "one scoreboard on screen: the strip, until the lesson is full screen");
  await boardPage.locator('[data-l-action="fullscreen"]').click();
  await boardPage.waitForFunction(() => document.fullscreenElement?.id === "lesson-stage-shell");
  assert.equal(await boardPage.locator(".lesson-teams").isVisible(), true, "in full screen the lesson's own bar shows the points");
  await boardShot("team-scores-lesson-1920x1080");
  await boardPage.evaluate(() => document.exitFullscreen());
  await boardPage.waitForFunction(() => !document.fullscreenElement);
  // The Class Cup keeps its own scores: the strip steps aside there, also with teams on. (The Cup needs a
  // signed-in teacher and this board is not signed in, so the page rule is checked on this page.)
  const stripShown = await boardPage.evaluate(() => {
    const strip = document.querySelector(".team-strip"), view = document.body.dataset.view;
    const here = getComputedStyle(strip).display !== "none";
    document.body.dataset.view = "class-cup";
    const onCup = getComputedStyle(strip).display !== "none";
    document.body.dataset.view = view;
    return {here, onCup};
  });
  assert.deepEqual(stripShown, {here: true, onCup: false}, "no second scoreboard over the Class Cup");
  await boardPage.goto(`${base}/?lang=en`);
  await boardPage.locator(".team-strip .team-chip").first().waitFor();
  await boardPage.locator(".teams-menu>summary").click();
  await boardPage.locator('[data-action="teams-round"]').click();
  assert.deepEqual(await teamScores(".team-strip"), ["2", "2"], "one tap never wipes the points");
  await boardPage.locator('[data-action="teams-round"]').click();
  assert.deepEqual(await teamScores(".team-strip"), ["0", "0"]);
  await boardPage.keyboard.press("Escape");
  await boardPage.locator(".team-hide").click();
  assert.equal(await boardPage.locator(".team-strip .team-chip").count(), 0, "one tap hides the chips");
  assert.equal(await boardPage.evaluate(() => Boolean(document.activeElement?.closest(".teams-menu"))), true);
  results.checks.board_view_team_scores = true;
  await boardPage.locator(".board-view-exit").click();
  await boardPage.locator(".home-band").waitFor();
  assert.equal(await boardPage.evaluate(() => document.documentElement.hasAttribute("data-board-view")), false);
  assert.equal(await boardPage.evaluate(() => document.activeElement?.classList.contains("board-view-switch")), true);
  // Board codes (7 Nov 2026): a game's four characters, read on a phone, typed into the board's search. The
  // coded game comes first, as its own row, and never opens on its own; ▶ plays it.
  await boardPage.goto(`${base}/games/browser-containment-fixture?lang=en`);
  const codeBox = boardPage.locator(".player-actions .board-code b");
  await codeBox.waitFor();
  const boardCode = (await codeBox.textContent()).trim();
  assert.match(boardCode, /^[2-9A-HJKMNP-Z]{4}$/, `four characters without 0, 1, I, L or O: ${boardCode}`);
  await boardPage.goto(`${base}/?lang=en`);
  // This step is about the code, not about typing while the page opens (the top-bar step above covers that):
  // wait for the page's own bar, so the automated typing cannot land on the bar the server drew a moment
  // before it is replaced (seen once in four runs on 22 Nov 2026; 30 of 30 in a repeat of this step alone).
  await boardPage.locator(".home-band").waitFor();
  await boardPage.getByRole("combobox", {name: "Find a game about…"}).fill(boardCode.toLowerCase());
  const codeRow = boardPage.locator("#top-suggest .sg-code");
  await codeRow.waitFor();
  assert.equal((await codeRow.locator(".sg-code-chip").textContent()).trim(), boardCode);
  assert.equal((await codeRow.locator("b").textContent()).trim(), "Browser containment fixture");
  assert.equal(await boardPage.locator("#top-suggest .sg-results li").first().getAttribute("class"), "sg-code", "the coded game comes first");
  assert.equal(new URL(boardPage.url()).pathname, "/", "a code never jumps on its own");
  await boardShot("board-code-suggestion");
  await codeRow.locator('button[data-action="quickplay"]').click();
  await boardPage.locator(".quickplay iframe").waitFor();
  await boardPage.getByRole("button", {name: "Back to games", exact: true}).click();
  await boardPage.locator(".quickplay").waitFor({state: "detached"});
  // Enter on a code (or Find games) names the coded game above the Games page's results, never "No games
  // found"; a code typed with a Japanese or Chinese input method (full-width characters) counts too.
  const wideCode = [...boardCode].map(ch => String.fromCharCode(ch.charCodeAt(0) + 0xFEE0)).join("");
  const codeSearch = boardPage.getByRole("combobox", {name: "Find a game about…"});
  await codeSearch.fill(wideCode);
  await codeSearch.press("Enter");
  const codeResult = boardPage.locator(".catalogue-code");
  await codeResult.waitFor();
  assert.equal((await codeResult.locator(".sg-code-chip").textContent()).trim(), boardCode);
  assert.equal((await codeResult.locator("b").textContent()).trim(), "Browser containment fixture");
  assert.equal(await boardPage.locator(".catalogue-section .empty").count(), 0, "a code is never 'No games found'");
  await boardShot("board-code-games-page");
  results.checks.board_codes_in_the_search = true;
  // Game cartridges (7 Nov 2026): a teacher copies the prompt, checks the sample, saves it as a cartridge and
  // inserts it into the owner's cartridge-ready carousel game, which plays the cartridge's words full screen.
  // Plain ▶ on the same game plays its own words at once. Nothing reaches another site.
  const cartContext = await browser.newContext({viewport: {width: 1366, height: 860}, permissions: ["clipboard-read", "clipboard-write"]});
  await cartContext.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const cart = await cartContext.newPage();
  const cartShot = async name => {
    if (process.env.CBG_BROWSER_SCREENSHOT) await cart.screenshot({path: process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/, `-${name}.png`)});
  };
  await cart.goto(`${base}/login`);
  await cart.locator("#login").fill("browserteacher");
  await cart.locator("#password").fill("LocalFixture!42Password");
  await Promise.all([cart.waitForURL("**/dashboard"), cart.getByRole("button", {name: "Sign in", exact: true}).click()]);
  const keptReply = "GAME CARTRIDGE\nTitle: Saved reply\nWORDS\ncat | 貓\nEND CARTRIDGE";
  await cart.evaluate(text => sessionStorage.setItem("cbg-cartridge-reply", JSON.stringify({
    text, by: "", at: Date.now(),
  })), keptReply);
  await cart.goto(`${base}/make-a-cartridge?lang=en`);
  assert.equal(new URL(cart.url()).pathname, "/make-a-lesson");
  await cart.waitForFunction(() => document.querySelector("#cart-reply")?.value === "GAME CARTRIDGE\nTitle: Saved reply\nWORDS\ncat | 貓\nEND CARTRIDGE");
  assert.deepEqual(await cart.evaluate(() => ({
    old: sessionStorage.getItem("cbg-cartridge-reply"),
    newText: JSON.parse(sessionStorage.getItem("cbg-lesson-reply"))?.text,
  })), {old: null, newText: keptReply});
  await cart.locator("#cart-reply").fill("");
  results.checks.lesson_reply_migrates = true;

  for (const [device, width, height] of [["laptop", 1366, 768], ["phone", 390, 844]]) {
    await cart.setViewportSize({width, height});
    // The maker is reached from the Full Curricula menu, under "Build your own lesson" (owner, 22 Nov 2026).
    for (const [lang, heading, myLessons, menuLink] of [["en", "Make a lesson", "My lessons", "Build your own lesson"],
      ["zh-TW", "製作教案", "我的教案", "製作自己的教案"]]) {
      await cart.goto(`${base}/make-a-lesson?lang=${lang}`);
      await cart.getByRole("heading", {name: heading, exact: true}).waitFor();
      const strip = cart.locator(".cart-how");
      await strip.getByRole("heading", {name: lang === "en" ? "No typing needed." : "不用自己打字。", exact: true, level: 2}).waitFor();
      const steps = strip.locator("ol > li");
      assert.equal(await steps.count(), 3);
      for (const step of await steps.all()) assert.equal(await step.locator("svg").count(), 1);
      assert.equal(await strip.evaluate(element => element.scrollWidth <= element.clientWidth + 1
        && document.documentElement.scrollWidth <= window.innerWidth + 1), true, "the maker strip fits the viewport");
      const menu = cart.locator(device === "phone" ? "#header .mobile-menu" : '#header .top-doors details:has(a[href^="/make-a-lesson?"])');
      await menu.locator(":scope > summary").click();
      if (device === "phone") await menu.locator(".mm-group:nth-child(3) > details > summary").click();
      await menu.getByRole("link", {name: menuLink, exact: true}).waitFor();
      await cartShot(`lesson-maker-${lang}-${device}`);
      await menu.locator(":scope > summary").click();
      const account = cart.locator("#header .account-menu");
      await account.locator("summary").click();
      await account.getByRole("link", {name: myLessons, exact: true}).waitFor();
    }
  }
  results.checks.lesson_maker_words_at_laptop_and_phone = true;
  await cart.setViewportSize({width: 1366, height: 860});
  await cart.goto(`${base}/make-a-lesson?lang=en`);
  await cart.locator(".cart-page").waitFor();
  await auditLessonPage(cart, "lesson_maker_accessibility");
  await cart.locator('[data-cart="copy-prompt"]').click();
  assert.match(await cart.evaluate(() => navigator.clipboard.readText()), /\nLESSON\n[\s\S]+END LESSON$/);
  await cart.locator('[data-cart="sample"]').click();
  await cart.locator('[data-cart="check"]').click();
  await cart.locator(".cart-summary").waitFor();
  assert.equal(await cart.locator(".cart-flag.is-red").count(), 1, "the sample has one red");
  assert.equal(await cart.locator('[data-cart="save"]').getAttribute("aria-disabled"), "false");
  const replyBox = cart.locator("#cart-reply");
  const markedText = await replyBox.inputValue();
  for (const [width, height] of [[1366, 768], [390, 844]]) {
    await cart.setViewportSize({width, height});
    await cart.evaluate(() => window.scrollTo(0, 0));
    const bounds = await cart.locator('[data-cart="save"]').boundingBox();
    assert.ok(bounds && bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= width && bounds.y + bounds.height <= height);
  }
  await cart.setViewportSize({width: 1366, height: 860});
  await cart.locator('[data-cart="save"]').click();
  await cart.getByText("Saved as a private draft.", {exact: true}).waitFor();
  await cart.goto(`${base}/dashboard/lessons?lang=en`);
  const drafts = cart.locator('details').filter({has: cart.getByText('Drafts', {exact:true})});
  const draft = drafts.locator('.cart-row').filter({hasText: 'My body'});
  await draft.getByRole('button', {name: 'Edit', exact:true}).click();
  await cart.waitForURL("**/dashboard/lessons/edit?lang=en");
  await cart.waitForFunction(value => document.querySelector("#cart-reply")?.value === value, markedText);
  await cart.locator(".cart-flag.is-red").waitFor();
  results.checks.lesson_maker_remembers_marked_draft = true;
  await replyBox.fill(markedText.replace("nine | nine | ten", "nine | six | ten"));
  await cart.locator('[data-cart="check"]').click();
  await cart.locator(".cart-flag.is-red").waitFor({state: "detached"});
  assert.match(await cart.locator(".cart-summary").innerText(), /19 words.*6 sentences.*8 questions/s);
  assert.match(await cart.locator(".cart-summary").innerText(), /\d+ things to ask/);
  // A new edit remains savable; the server checks and stores the exact text.
  await cart.locator("#cart-reply").press("End");
  await cart.locator("#cart-reply").type(" ");
  assert.equal(await cart.locator('[data-cart="save"]').getAttribute("aria-disabled"), "false");
  await cart.locator('[data-cart="check"]').click();
  await cart.waitForFunction(() => document.querySelector('[data-cart="save"]')?.getAttribute("aria-disabled") === "false");
  await cart.locator('[data-cart="save"]').click();
  const insertButton = cart.locator('[data-cart-saved] [data-cart="insert"]');
  await insertButton.waitFor();
  assert.equal(new URL(cart.url()).pathname, "/dashboard/lessons/edit", "the address contains no lesson id");
  await cartShot("cartridge-saved");
  await insertButton.click();
  const cartTile = cart.locator('.cart-insert .cart-game button[data-action="quickplay"]');
  await cartTile.waitFor();
  assert.equal(await cartTile.count(), 1, "only the cartridge-ready carousel game takes it");
  assert.equal(await cartTile.getAttribute("aria-label"), "Play Browser cartridge fixture with “My body”");
  await cartShot("cartridge-insert-into");
  await cartTile.click();
  await cart.locator(".quickplay iframe").waitFor();
  assert.match(await cart.locator(".quickplay iframe").getAttribute("src"), /#classboard=[0-9a-f]{32}$/,
    "only the page the board opened, carrying its key, gets the cartridge");
  const cartGame = cart.frameLocator(".quickplay iframe");
  await cartGame.locator("#from", {hasText: "from the board"}).waitFor();
  assert.equal(await cartGame.locator("#title").textContent(), "My body", "the game plays the teacher's cartridge");
  assert.match(await cartGame.locator("#first").textContent(), /^\s*head$/);
  assert.equal((await cart.locator(".quickplay .qp-cartridge .sr-only").textContent()).trim(), "Lesson: My body");
  await cartShot("cartridge-playing");
  await cart.getByRole("button", {name: "Back to games", exact: true}).click();
  await cart.locator(".quickplay").waitFor({state: "detached"});
  assert.equal(await cart.evaluate(() => document.activeElement?.dataset?.cart), "insert", "focus returns to Insert into");
  await cart.reload();
  await cart.waitForFunction(() => document.querySelector("#cart-reply")?.value?.startsWith("LESSON\nTitle: My body"));
  assert.equal(await cart.locator(".cart-how").count(), 0, "a saved lesson omits the introduction");
  results.checks.lesson_maker_intro_strip = true;
  assert.match(await cart.locator("#cart-reply").inputValue(), /nine \| six \| ten/);
  await cart.goto(`${base}/dashboard/lessons?lang=en`);
  const makerRow = cart.locator(".cart-row").filter({hasText: "My body"});
  await makerRow.waitFor();
  await auditLessonPage(cart, "my_lessons_accessibility");
  assert.match(await makerRow.innerText(), /19 words.*6 sentences.*8 questions/s);
  await verifyLessonTransfer({browser, context: cartContext, page: cart, base, results, lessonTitle: "My body",
    markedLessonTitle: "Browser private contact fixture", audit: auditLessonPage});
  await verifyPrivateLessonSearch({page: cart, results, lessonTitle: "My body"});
  await verifyLessonLibrary({browser, base, results, audit: auditLessonPage});
  await makerRow.getByRole("button", {name: "Edit", exact: true}).focus();
  await cart.keyboard.press("Enter");
  await cart.waitForURL("**/dashboard/lessons/edit?lang=en");
  await cart.locator("#cart-reply").waitFor();
  const words = Array.from({length: 200}, (_, index) => `extra ${index}`);
  const sentences = Array.from({length: 100}, (_, index) => `We can count to ${index + 10}.`);
  const longLesson = ["LESSON", "Title: Counting", "Taught in: en", "WORDS", ...words,
    "SENTENCES", ...sentences, "END LESSON"].join("\n");
  await cart.locator("#cart-reply").fill(longLesson);
  await cart.locator('[data-cart="check"]').click();
  await cart.waitForFunction(() => document.querySelector(".cart-summary")?.textContent.includes("300 things to ask"));
  for (const [width, height] of [[1366, 768], [390, 844]]) {
    await cart.setViewportSize({width, height});
    await cart.evaluate(() => window.scrollTo(0, 0));
    const bounds = await cart.locator('[data-cart="save"]').boundingBox();
    assert.ok(bounds && bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= width && bounds.y + bounds.height <= height);
  }
  results.checks.lesson_maker_reopens_saved_text = true;
  results.checks.lesson_maker_save_stays_visible = true;
  await cart.goto(`${base}/games/browser-cartridge-fixture?lang=en`);
  await cart.locator('[data-action="play"]').first().click();
  await cart.frameLocator("#player-screen iframe").locator("#title", {hasText: "Fruit"}).waitFor({timeout: 5000});
  results.checks.game_cartridges_make_save_insert = true;
  const {testLessonPreview} = await import("../tests/browser/lesson-preview.mjs");
  await testLessonPreview(browser, cart, base, external);
  results.checks.lesson_preview_two_hop_trust = true;
  const {testLessonVoiceOff} = await import("../tests/browser/lesson-voice-off.mjs");
  await testLessonVoiceOff(cart, base);
  results.checks.teacher_reads_and_no_teacher_audio_in_preview = true;
  const {testLessonTextIntake} = await import("../tests/browser/lesson-text-intake.mjs");
  await testLessonTextIntake(browser, base, external);
  results.checks.lesson_text_handover_file_download_and_name_hold = true;
  const {verifyLessonSharedReader} = await import("../tests/browser/lesson-shared-reader.mjs");
  await verifyLessonSharedReader({browser, page: cart, base, external, results});
  await verifyLessonModeration({browser, teacher: cart, base, results, lessonTitle: "Browser weather lesson fixture"});
  await cartContext.close();
  // Next class (7 Nov 2026): a folder linked to a class on this board shows that class's week first; › steps on,
  // Play in order opens the week as a lesson and the tile says it was played today. Linking happens on the
  // folder's own page; nothing about it is sent.
  const nextFolder = process.env.CBG_BROWSER_NEXT_FOLDER;
  await boardPage.goto(`${base}/collections/${nextFolder}?lang=en`);
  await boardPage.getByRole("button", {name: "Use for a class", exact: true}).click();
  const classDialog = boardPage.locator("#class-dialog");
  await classDialog.locator('input[name="name"]').fill("E1");
  await classDialog.locator(`input[name="days"][value="${new Date().getDay()}"]`).check({force: true});
  await classDialog.getByRole("button", {name: "Save class", exact: true}).click();
  await classDialog.waitFor({state: "hidden"});
  assert.deepEqual(await boardPage.evaluate(() => JSON.parse(localStorage.getItem("cbg-next-classes")).map(c => [c.name, c.week])), [["E1", 0]]);
  await boardPage.goto(`${base}/?lang=en`);
  const nextTile = boardPage.locator(".today-board .next-class");
  await nextTile.waitFor();
  assert.match((await nextTile.locator(".nc-week").textContent()).trim(), /^Week 1 · 1 game$/);
  await nextTile.locator('[data-action="class-week"][data-step="1"]').click();
  assert.match((await boardPage.locator(".today-board .next-class .nc-week").textContent()).trim(), /^Week 2 · 1 game$/);
  await boardShot("next-class-1920x1080");
  await boardPage.locator(".today-board .next-class a[data-class-play]").click();
  await boardPage.waitForURL(/\/lessons\/play\?/);
  assert.equal(new URL(boardPage.url()).searchParams.get("games"), "browser-deferred-embed");
  await boardPage.goto(`${base}/?lang=en`);
  assert.match((await boardPage.locator(".today-board .next-class .nc-week").textContent()).trim(), /Played today$/);
  results.checks.next_class_tile_week_and_play = true;
  await boardContext.close();
  const touch = await browser.newContext({viewport: {width: 1366, height: 768}, hasTouch: true});
  await touch.route("**/*", async route => {
    if (new URL(route.request().url()).origin !== base) { external.push(route.request().url()); return route.abort(); }
    return route.continue();
  });
  const touchPage = await touch.newPage();
  await touchPage.goto(`${base}/?lang=en`);
  await touchPage.locator(".board-offer").waitFor();
  assert.equal(await touchPage.evaluate(() => document.documentElement.hasAttribute("data-board-view")), false, "only ever offered");
  await touchPage.getByRole("button", {name: "Not now", exact: true}).click();
  await touchPage.reload();
  await touchPage.locator(".home-band").waitFor();
  assert.equal(await touchPage.locator(".board-offer").count(), 0, "asked once");
  await touch.close();
  results.checks.board_view_tiles_keys_and_exit = true;
  assert.deepEqual(playerAsked, [], "no player address reached the visitor's browser");
  if (process.env.CBG_BROWSER_SCREENSHOT) {
    // Pictures only: the owner reads 國語, and board text must wrap, never clip, on short wide boards and phones.
    for (const [lang, width, height] of [["zh-TW", 1366, 860], ["zh-TW", 1280, 640], ["en", 1920, 860], ["zh-TW", 390, 844]]) {
      await visitor.setViewportSize({width, height});
      await visitor.goto(`${base}/games/browser-cup-fixture?lang=${lang}`);
      await visitor.locator("#player-screen .play-gate").waitFor();
      await shot(`game-page-${lang}-${width}x${height}`);
    }
    await visitor.setViewportSize({width: 1366, height: 860});
    await visitor.goto(`${base}/games?q=cup&lang=zh-TW`);
    await visitor.locator(".gcard .card-free").first().waitFor();
    await shot("cards-zh-TW");
    await visitor.locator('.gcard:has(button[data-slug="browser-cup-fixture"]) button[data-action="quickplay"]').click();
    await visitor.locator(".quickplay.is-gate .play-gate").waitFor();
    await shot("sheet-zh-TW");
  }
  await visitorContext.close();
  results.checks.members_only_visitor_card_badge_and_no_game = true;

  const anonymous = await browser.newContext();
  const privateResponse = await anonymous.request.get(`${base}/play-frame/browser-private-fixture`);
  assert.equal(privateResponse.status(), 404);
  results.checks.anonymous_draft_denied = true;
  assert.deepEqual(external, []);
  results.external_requests = external;
  console.log(JSON.stringify(results));
} finally {
  await browser.close();
}
