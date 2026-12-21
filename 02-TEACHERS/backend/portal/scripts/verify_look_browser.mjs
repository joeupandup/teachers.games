import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.CBG_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.CBG_BROWSER_BASE;
assert.equal(new URL(base).hostname, "127.0.0.1");

const browser = await chromium.launch({chromiumSandbox: true, headless: true, channel: process.env.CBG_BROWSER_CHANNEL || "chrome"});
const game = "/games/browser-containment-fixture?lang=en";
const external = [];
const checks = {};
const views = [
  ["/?lang=en", ".home-band"],
  ["/games?lang=en", ".catalogue-grid"],
  ["/make-a-game?lang=en", ".make-tool"],
  ["/dashboard/games/new?lang=en", '[data-form="publish"]'],
  [game, ".game-info h1"],
  ["/make-a-lesson?lang=en", ".cart-how"],
  ["/dashboard/lessons?lang=en", 'body[data-view="my-lessons"]'],
  ["/library?lang=en", "main h1"],
  ["/library/ready/standard/questions?lang=en", ".library-entry h1"],
  ["/teachers/creator?lang=en", ".corner-page"],
  ["/collections?lang=en", 'body[data-view="collections"]'],
  ["/collections/" + process.env.CBG_BROWSER_NEXT_FOLDER + "?lang=en", ".curriculum-hero h1"],
  ["/lessons?lang=en", 'body[data-view="lessons"]'],
  ["/class-cup?lang=en", ".cup-setup"],
  ["/school-it?lang=en", "main h1"],
];
const adminPages = ["/admin", "/admin/users", "/admin/games", "/admin/categories", "/admin/reports",
  "/admin/ratings", "/admin/feedback", "/admin/audit", "/admin/lesson-reviews", "/admin/listings"];
const capturePages = [views[0], views[2], views[4], views[5], views[7], views[8], views[9], views[11]];

async function session(username = null) {
  const context = await browser.newContext();
  // Light is the look unless a teacher chooses otherwise. These sessions choose "System", so the checks that set
  // the computer to dark still see the dark theme; the default itself is checked on its own below.
  await context.addInitScript(() => { try { if (!localStorage.getItem("cbg-theme")) localStorage.setItem("cbg-theme", "system"); } catch {} });
  await context.route("**/*", route => {
    if (new URL(route.request().url()).origin === base) return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  const page = await context.newPage();
  if (!username) return page;
  await page.goto(base + "/login?lang=en");
  await page.locator("#login").fill(username);
  await page.locator("#password").fill("LocalFixture!42Password");
  await Promise.all([page.waitForURL("**/dashboard"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);
  return page;
}

async function phoneMenu(page, locale, signedIn) {
  await page.setViewportSize({width: 390, height: 844});
  await open(page, "/?lang=" + locale, ".home-band");
  const menu = page.locator(".mobile-menu");
  await menu.locator(":scope > summary").click();
  const groups = menu.locator(".mm-group > details");
  assert.equal(await groups.count(), 4, "Games, Create Games, Full Curricula and ClassBoard Games");
  async function checkRows() {
    const problems = await menu.evaluate((menu, english) => {
      const panel = menu.querySelector("nav.dropdown");
      const bounds = panel.getBoundingClientRect();
      const style = getComputedStyle(panel);
      const left = bounds.left + panel.clientLeft + parseFloat(style.paddingLeft);
      const right = bounds.left + panel.clientLeft + panel.clientWidth - parseFloat(style.paddingRight);
      const problems = [];
      const rows = [...panel.querySelectorAll("summary, a")].filter(row => {
        const content = row.matches("summary") ? row.parentElement.parentElement : row;
        return !content.closest("details:not([open])");
      });
      let bottom = bounds.top;
      for (const row of rows) {
        const label = row.textContent.trim();
        const rect = row.getBoundingClientRect();
        if (rect.top < bottom - 1) problems.push(label + " overlaps");
        if (rect.height < 44 || Math.abs(rect.left - left) > 1 || Math.abs(rect.right - right) > 1) {
          problems.push(label + " does not fill its row");
        }
        if (row.matches("summary")) {
          const arrow = row.querySelector("svg").getBoundingClientRect();
          if (Math.abs(rect.right - arrow.right - parseFloat(getComputedStyle(row).paddingRight)) > 1) {
            problems.push(label + " arrow is away from the right edge");
          }
        }
        if (english && !row.closest(".dp-chart")) {
          const range = document.createRange();
          range.selectNodeContents(row.querySelector("[data-t]") || row.firstChild);
          if (range.getClientRects().length !== 1) problems.push(label + " has more than one line");
        }
        bottom = rect.bottom;
      }
      if (bounds.bottom > innerHeight || style.overflowY !== "auto") problems.push("menu cannot scroll in the viewport");
      return problems;
    }, locale === "en");
    assert.deepEqual(problems, [], `${locale} ${signedIn ? "teacher" : "guest"} phone menu`);
    await unclippedText(page, `${locale} ${signedIn ? "teacher" : "guest"} open phone menu`);
  }
  for (const group of await groups.all()) {
    const heading = group.locator(":scope > summary");
    await heading.click();
    await checkRows();
    for (const section of await group.locator(".door-sub").all()) {
      const summary = section.locator(":scope > summary");
      await summary.click();
      if (await section.locator("[data-door-chart]").count()) await section.locator("li").first().waitFor();
      await menu.locator("nav.dropdown").evaluate(panel => { panel.scrollTop = 0; });
      await checkRows();
      await summary.click();
    }
    await heading.click();
  }
}

async function open(page, route, ready) {
  const response = await page.goto(base + route);
  assert.equal(response.status(), 200, route);
  await page.locator(ready).first().waitFor();
  await page.evaluate(() => document.fonts.ready);
}

async function fits(page, label) {
  const dimensions = await page.evaluate(() => ({
    width: innerWidth,
    scroll: document.documentElement.scrollWidth,
    outside: [...document.querySelectorAll("main *")].filter(node => {
      const box = node.getBoundingClientRect();
      return box.width && box.right > innerWidth + 1 && getComputedStyle(node).position !== "fixed";
    }).slice(0, 4).map(node => node.className.toString()),
  }));
  assert.ok(dimensions.scroll <= dimensions.width + 1, label + " " + JSON.stringify(dimensions));
}

async function unclippedText(page, label) {
  const clampedDescriptions = [".gcard .card-desc", ".game-card-summary", ".catalog-card-learning", ".pop-about"];
  const cuts = await page.evaluate(clampedDescriptions => {
    const exempt = clampedDescriptions.join(",");
    const clipped = value => value === "hidden" || value === "clip";
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    const problems = new Set();
    const clips = new Map();
    function clipBox(node) {
      if (clips.has(node)) return clips.get(node);
      const style = getComputedStyle(node);
      let box = null;
      if ((clipped(style.overflowX) || clipped(style.overflowY)) &&
          style.display !== "inline" && style.display !== "contents") {
        const rect = node.getBoundingClientRect();
        const left = rect.left + node.clientLeft;
        const top = rect.top + node.clientTop;
        box = {left, right: left + node.clientWidth, top, bottom: top + node.clientHeight,
          x: clipped(style.overflowX), y: clipped(style.overflowY)};
      }
      clips.set(node, box);
      return box;
    }
    for (let text; (text = walker.nextNode());) {
      const content = text.textContent.trim();
      const parent = text.parentElement;
      if (!content || !parent ||
          parent.closest(`script,style,textarea,select,svg,.sr-only,[hidden],${exempt}`) ||
          !parent.checkVisibility({visibilityProperty: true, opacityProperty: true, contentVisibilityAuto: true})) {
        continue;
      }
      const closed = parent.closest("details:not([open])");
      if (closed && parent.closest("summary")?.parentElement !== closed) continue;
      range.selectNodeContents(text);
      const rects = [...range.getClientRects()].filter(rect => rect.width && rect.height);
      if (!rects.length) continue;
      for (let ancestor = parent; ancestor; ancestor = ancestor.parentElement) {
        // A panel that scrolls (Popular now beside the board) keeps its rows within reach: nothing is cut.
        const flow = getComputedStyle(ancestor);
        if (/auto|scroll/.test(flow.overflowY) && ancestor.scrollHeight > ancestor.clientHeight + 1) break;
        const box = clipBox(ancestor);
        if (box && rects.some(r =>
          (box.x && (r.left < box.left - 1 || r.right > box.right + 1)) ||
          (box.y && (r.top < box.top - 1 || r.bottom > box.bottom + 1)))) {
          problems.add(`${content.slice(0, 72)} inside ${ancestor.tagName.toLowerCase()}.${ancestor.className}`);
          break;
        }
      }
    }
    return [...problems];
  }, clampedDescriptions);
  assert.deepEqual(cuts, [], label + " text clipped by an overflow boundary");
}

async function headerControls(page, label) {
  const controls = await page.locator("#header").evaluate(header => {
    const selector = [
      ".teachers-brand", ".top-doors > details > summary",
      ".top-search input", ".top-search button[type=submit]",
      ".utilities > button", ".utilities > a", ".utilities > details > summary",
      ".utilities > .header-languages summary",
    ].join(", ");
    // The ClassBoard Games button is named by the words under its picture.
    const shown = node => node.checkVisibility({visibilityProperty: true, opacityProperty: true}) &&
      node.getBoundingClientRect().width > 0 && node.getBoundingClientRect().height > 0;
    const painted = value => value !== "none" && value !== "rgba(0, 0, 0, 0)" && value !== "transparent";
    function background(node) {
      for (let ancestor = node; ancestor; ancestor = ancestor.parentElement) {
        const color = getComputedStyle(ancestor).backgroundColor;
        if (painted(color)) return color;
      }
      return "rgb(255, 255, 255)";
    }
    return [...header.querySelectorAll(selector)].filter(shown).map(control => {
      const ink = getComputedStyle(control);
      const bg = background(control);
      const name = control.getAttribute("aria-label") || control.innerText.trim();
      const labelVisible = (control.innerText?.trim() || control.placeholder) &&
        painted(ink.color) && ink.color !== bg;
      const imageVisible = [...control.querySelectorAll("img")].some(img => shown(img) && img.naturalWidth > 0);
      const iconVisible = [...control.querySelectorAll("svg")].filter(shown).some(svg =>
        [...svg.querySelectorAll("path, circle, rect")].some(shape => {
          const style = getComputedStyle(shape);
          return [style.fill, style.stroke].some(color => painted(color) && color !== bg);
        })
      );
      return {name, visible: Boolean(labelVisible || imageVisible || iconVisible)};
    });
  });
  for (const {name, visible} of controls) assert.ok(name && visible, `${label}: blank header control ${name}`);
  return controls.map(({name}) => name);
}

async function contrast(page, samples, mode) {
  const ratios = await page.evaluate(rows => {
    const channels = value => (value.match(/[\d.]+/g) || []).map(Number);
    const luminance = value => channels(value).slice(0, 3).map(channel => {
      const s = channel / 255;
      return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4;
    }).reduce((sum, channel, index) => sum + channel * [.2126, .7152, .0722][index], 0);
    const background = element => {
      while (element) {
        const value = getComputedStyle(element).backgroundColor;
        if (channels(value)[3] !== 0) return value;
        element = element.parentElement;
      }
      return "rgb(255,255,255)";
    };
    return rows.map(([name, foreground, rule, bg, minimum, pseudo]) => {
      const node = document.querySelector(foreground);
      const anchor = document.querySelector(bg);
      if (!node || !anchor) throw new Error(name + " is missing");
      const style = getComputedStyle(node, pseudo || null);
      const ink = style.getPropertyValue(rule);
      const light = [luminance(ink), luminance(background(anchor))].sort((a, b) => b - a);
      return {name, minimum, ratio: (light[0] + .05) / (light[1] + .05)};
    });
  }, samples);
  for (const {name, ratio, minimum} of ratios) {
    assert.ok(ratio >= minimum, `${mode} ${name} contrast ${ratio.toFixed(2)} < ${minimum}`);
  }
  return ratios;
}

try {
  const teacher = await session("creator");
  const guest = await session();
  for (const locale of ["en", "zh-TW"]) {
    await phoneMenu(guest, locale, false);
    await phoneMenu(teacher, locale, true);
  }
  checks.phone_menu_full_rows = 12;
  // Narrow phones and the dark theme (owner, 23 Nov 2026). The bar fits down to 320 px, scrolled or not; on the
  // dark theme the logo is the one with light lettering, and nothing is painted behind it.
  for (const width of [375, 360, 345, 320]) {
    await guest.setViewportSize({width, height: 740});
    for (const theme of ["light", "dark"]) {
      await guest.emulateMedia({colorScheme: theme});
      await open(guest, "/?lang=en", ".home-band");
      for (const scrolled of [false, true]) {
        if (scrolled) {
          await guest.evaluate(() => scrollTo(0, 320));
          await guest.waitForFunction(() => document.querySelector("#header").classList.contains("is-scrolled"));
        }
        const bar = await guest.evaluate(() => {
          const shown = node => getComputedStyle(node).display !== "none" && node.getBoundingClientRect().width > 0;
          const brand = document.querySelector("#header .teachers-brand");
          const last = [...document.querySelectorAll("#header .utilities > *")].filter(shown).pop().getBoundingClientRect();
          return {
            fits: document.documentElement.scrollWidth <= innerWidth,
            room: Math.round(innerWidth - last.right),
            logo: [...brand.querySelectorAll("img")].filter(shown).map(image =>
              image.getAttribute("src").split("/").pop() + (image.naturalWidth ? "" : " (not loaded)")),
            plate: getComputedStyle(brand).backgroundColor,
          };
        });
        const where = `${width} ${theme}${scrolled ? " scrolled" : ""}`;
        assert.equal(bar.fits, true, where + ": the page does not scroll sideways");
        assert.ok(bar.room >= 6, `${where}: the menu button is ${bar.room} px from the edge`);
        assert.deepEqual(bar.logo, [theme === "dark" ? "teachers-games-logo-side-dark.svg" : "teachers-games-logo-side.svg"], where);
        assert.equal(bar.plate, "rgba(0, 0, 0, 0)", where + ": nothing behind the logo");
      }
    }
  }
  await guest.setViewportSize({width: 1366, height: 768});
  await guest.emulateMedia({colorScheme: "dark"});
  await open(guest, "/about?lang=en", "main h1");
  assert.deepEqual(await guest.evaluate(() => [...document.querySelectorAll("#header img.teachers-logo, img.hero-logo")]
    .filter(image => getComputedStyle(image).display !== "none")
    .map(image => image.getAttribute("src").split("/").pop() + (image.naturalWidth ? "" : " (not loaded)"))),
    ["teachers-games-logo-side-dark.svg", "teachers-games-logo-below-dark.svg"], "the About page on the dark theme");
  await guest.emulateMedia({colorScheme: "light"});
  checks.narrow_phone_bar_and_dark_logo = 16;
  for (const width of [1366, 390]) {
    for (const page of [guest, teacher]) await page.setViewportSize({width, height: width === 390 ? 844 : 768});
    await open(teacher, ...capturePages[0]);
    const expected = await headerControls(teacher, "teacher home " + width);
    assert.deepEqual(expected, width === 1366
      ? ["Teachers.games home", "Games", "Create Games", "Full Curricula",
        "Find a game about…", "Find games", "Board view", "Your bag", "Language", "Account", "ClassBoard Games"]
      : ["Teachers.games home", "Find games", "Your bag", "Language", "Account", "Menu"]);
    for (const [path, marker] of [...capturePages.slice(1), ["/about?lang=en", "main h1"]]) {
      await open(teacher, path, marker);
      assert.deepEqual(await headerControls(teacher, path + " " + width), expected, path);
    }
    for (const locale of ["en", "zh-TW"]) {
      await open(guest, "/?lang=" + locale, ".home-band");
      const signedOut = await headerControls(guest, "guest home " + width);
      await open(guest, "/library?lang=" + locale, "main h1");
      assert.deepEqual(await headerControls(guest, "guest library " + width), signedOut);
    }
  }
  await teacher.setViewportSize({width: 1366, height: 768});
  await open(teacher, "/library?lang=en", "main h1");
  await teacher.getByRole("button", {name: "Board view", exact: true}).click();
  await teacher.locator(".teams-menu > summary").click();
  await teacher.getByRole("button", {name: "2", exact: true}).click();
  await teacher.locator(".team-strip .team-chip").first().waitFor();
  await open(teacher, "/?lang=en", ".board-home");
  await teacher.getByRole("button", {name: "Exit board view", exact: true}).click();
  await teacher.locator(".home-band").waitFor();
  checks.header_controls_match_across_capture_pages = true;
  for (const width of [1366, 1024]) {
    await guest.setViewportSize({width, height: 768});
    for (const theme of ["light", "dark"]) {
      await guest.emulateMedia({colorScheme: theme});
      for (const locale of ["en", "zh-TW"]) {
        await open(guest, "/?lang=" + locale, ".home-band");
        assert.equal(await guest.locator("html").getAttribute("data-theme"), theme);
        // Popular now beside the board (owner, 22 Nov 2026): a few games, each whole, with a picture at least
        // twice as wide as the old list's 56 px, its place, its title in full and what it is about.
        const chart = guest.locator(".chart-band");
        const shape = await chart.evaluate(panel => {
          const board = document.querySelector(".today-board .classroom-board"), box = panel.getBoundingClientRect();
          const tiles = [...panel.querySelectorAll(".pop-tile")].filter(tile => !tile.hidden);
          return {
            shown: tiles.length,
            whole: tiles.every(tile => { const r = tile.getBoundingClientRect(); return r.top >= box.top && r.bottom <= box.bottom + 1 && r.left >= box.left && r.right <= box.right + 1; }),
            big: tiles.every(tile => tile.querySelector(".pop-shot").getBoundingClientRect().width >= 120),
            named: tiles.every(tile => { const title = tile.querySelector(".pop-title"); return title.textContent.trim() && title.scrollHeight <= title.clientHeight + 1 && tile.querySelector(".pop-rank").textContent.trim(); }),
            described: tiles.some(tile => { const about = tile.querySelector(".pop-about"); return about && about.getBoundingClientRect().height > 10; }),
            besideBoard: !board || Math.abs(box.top - board.getBoundingClientRect().top) < 12,
            link: Boolean(panel.querySelector(".chart-heading a.kicker")),
          };
        });
        assert.ok(shape.shown >= 3 && shape.shown <= 6, `${width} ${theme} ${locale}: ${shape.shown} popular games shown`);
        assert.deepEqual({...shape, shown: 0}, {shown: 0, whole: true, big: true, named: true, described: true, besideBoard: true, link: true},
          `${width} ${theme} ${locale}: Popular now shows whole games with a picture, a title and a description`);
        if (width === 1366) {
          assert.ok(await guest.locator(".home-games .gcard .thumb").evaluateAll(pictures =>
            pictures.some(picture => picture.getBoundingClientRect().top < innerHeight - 40)),
            `${theme} ${locale}: the wall of games starts on the first screen`);
        }
      }
    }
  }
  await guest.locator(".chart-band .chart-heading a.kicker").click();
  await guest.locator(".catalogue-grid").waitFor();
  assert.ok(await guest.locator(".popular-chart .chart-list li").count() > 4, "the whole ranking is on the Games page");
  await guest.locator(".chart-about summary").waitFor();
  // With no choice saved, the look is light even on a computer set to dark.
  const plain = await browser.newContext({colorScheme: "dark"});
  const plainPage = await plain.newPage();
  await plainPage.goto(base + "/?lang=en");
  await plainPage.locator(".home-band").waitFor();
  assert.equal(await plainPage.locator("html").getAttribute("data-theme"), "light");
  await plain.close();
  checks.light_is_the_default_look = true;
  checks.popular_now_whole_rows = 8;
  await guest.emulateMedia({colorScheme: "light"});

  await open(teacher, "/library/ready/standard/questions?lang=en", ".library-entry-lines li");
  const standard = JSON.parse(readFileSync(new URL(
    "../app/services/lesson_library/data/standard-lesson.readyMadeLesson.json", import.meta.url)));
  const questionAndStarter = standard.prompts.flatMap(section => section.items.map(item => [item.text, item.starter]));
  assert.deepEqual(await teacher.locator(".library-entry-lines li").evaluateAll(items =>
    items.map(item => [...item.children].filter(child => !child.hidden).slice(0, 2)
      .map(line => line.textContent.trim()))), questionAndStarter);
  checks.lesson_questions_begin_every_item = questionAndStarter.length;

  let clipChecks = 0;
  for (const width of [1366, 1024, 390]) {
    await teacher.setViewportSize({width, height: width === 390 ? 844 : 768});
    for (const [path, marker] of views) {
      await open(teacher, path, marker);
      await fits(teacher, path);
      const inspectText = capturePages.some(([route]) => route === path);
      if (inspectText) await unclippedText(teacher, path + " " + width);
      if (path === "/library?lang=en" && width === 390) {
        const hintFits = await teacher.locator("#lesson-library-query").evaluate(input => {
          const style = getComputedStyle(input);
          const hint = getComputedStyle(input, "::placeholder");
          const context = document.createElement("canvas").getContext("2d");
          context.font = `${hint.fontWeight} ${hint.fontSize} ${hint.fontFamily}`;
          return context.measureText(input.placeholder).width <=
            input.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        });
        assert.ok(hintFits, "the phone lesson search displays the entire example query");
        checks.lesson_library_phone_search_hint_fits = true;
      }
      await teacher.evaluate(() => { document.documentElement.dataset.theme = "dark"; });
      await fits(teacher, path + " dark");
      if (inspectText) {
        await unclippedText(teacher, path + " dark " + width);
        clipChecks += 2;
      }
      await teacher.evaluate(() => { document.documentElement.dataset.theme = "light"; });
      if (path.includes("/collections/" + process.env.CBG_BROWSER_NEXT_FOLDER)) {
        assert.equal(await teacher.locator("main").getByRole("button", {name: "Play on the board", exact: true}).count(), 0);
        assert.equal(await teacher.locator("main").getByRole("link", {name: "Play on the board", exact: true}).count(), 0);
        await teacher.getByRole("button", {name: "Use for a class", exact: true}).waitFor();
      }
      if (path === game) {
        await teacher.locator(".comments-panel").scrollIntoViewIfNeeded();
        await unclippedText(teacher, "game comments and shelves " + width);
        clipChecks++;
      }
    }
    await open(teacher, ...capturePages[0]);
    if (width === 390) await teacher.locator(".mobile-menu > summary").click();
    const headings = teacher.locator(width === 390 ? ".mm-group > details > summary" : ".top-doors > details > summary");
    for (const heading of await headings.all()) {
      await heading.click();
      await unclippedText(teacher, (await heading.innerText()).trim() + " open menu " + width);
      await heading.click();
      clipChecks++;
    }
    await guest.setViewportSize({width, height: width === 390 ? 844 : 768});
    for (const locale of ["en", "zh-TW"]) {
      await open(guest, "/?lang=" + locale, ".home-band");
      await unclippedText(guest, `signed-out home ${locale} ${width}`);
      if (locale === "en") {
        await guest.evaluate(() => { document.documentElement.dataset.theme = "dark"; });
        await unclippedText(guest, `signed-out home dark ${width}`);
        clipChecks++;
      }
      clipChecks++;
    }
  }
  checks.capture_pages_without_clipped_text = clipChecks;
  checks.portal_views_fit_and_curriculum_has_live_class_action = 6 * views.length;

  await open(teacher, game, ".bag-add-page");
  await teacher.locator(".bag-add-page").click();
  await open(teacher, "/library?lang=en", "main h1");
  const libraryBag = teacher.locator("#header .native-bag");
  assert.match(await libraryBag.getAttribute("aria-label"), /1 game/);
  await Promise.all([teacher.waitForURL(/\/lessons\?/), libraryBag.click()]);
  await teacher.locator('body[data-view="lessons"]').waitFor();
  await teacher.getByRole("button", {name: "Open bag", exact: true}).click();
  await Promise.all([
    teacher.waitForURL(/\/lessons\/play\?/),
    teacher.getByRole("button", {name: "Play the playlist", exact: true}).click(),
  ]);
  assert.equal(new URL(teacher.url()).searchParams.get("games"), "browser-containment-fixture");
  checks.bag_from_game_to_library_and_playlist = true;

  for (const width of [1366, 820, 390]) {
    await teacher.setViewportSize({width, height: width === 390 ? 844 : 768});
    await open(teacher, game, ".chosen-game-layout");
    await teacher.locator(".game-shelf").nth(1).waitFor();
    const boxes = await teacher.evaluate(() => {
      const pick = selector => document.querySelector(selector).getBoundingClientRect();
      const dims = selector => {const r = pick(selector); return [r.left, r.top, r.right, r.bottom];};
      const card = document.querySelector(".game-shelf .gcard");
      return {
        player: dims(".game-main"),
        share: dims(".game-share"),
        comments: dims(".comments-panel"),
        shelves: [...document.querySelectorAll(".game-shelf")].map(el => {
          const r = el.getBoundingClientRect();
          return [r.left, r.top, r.right, r.bottom];
        }),
        columns: getComputedStyle(document.querySelector(".compact-grid")).gridTemplateColumns.split(" ").length,
        pictureShare: card.querySelector(".thumb").getBoundingClientRect().height / card.getBoundingClientRect().height,
        maker: Boolean(card.querySelector(".card-foot .creator-line") && card.querySelector(".card-foot .card-stars")),
        descriptionClamp: getComputedStyle(document.querySelector(".related-shelf .card-desc, .game-shelf .card-desc") || card).webkitLineClamp,
      };
    });
    const [more, related] = boxes.shelves;
    assert.ok(related[1] >= more[3], "Related games follows More from this creator");
    assert.ok(boxes.pictureShare > .4, `compact card retains a substantial image at ${width}: ${boxes.pictureShare.toFixed(2)}`);
    assert.equal(boxes.descriptionClamp, "2");
    assert.equal(boxes.maker, true);
    assert.equal(boxes.columns, width === 390 ? 2 : 4);
    assert.equal(await teacher.locator("main").getByRole("heading", {name: "Popular now", exact: true}).count(), 0);
    if (width === 390) {
      assert.ok(boxes.comments[1] >= boxes.player[3] && boxes.comments[3] <= boxes.share[1]);
    } else {
      assert.ok(boxes.share[0] >= boxes.player[2] && boxes.share[1] < boxes.player[3], "share sits beside the game");
      for (const shelf of boxes.shelves) {
        assert.ok(shelf[2] <= boxes.comments[0] && shelf[1] < boxes.comments[3] && shelf[3] > boxes.comments[1]);
      }
    }
  }
  checks.game_share_shelves_comments_and_compact_card_geometry = true;

  const samples = [
    ["heading", ".home-band h1", "color", ".home-band", 4.5],
    ["body text", ".home-games .card-desc", "color", ".home-games .gcard", 4.5],
    ["card caption", ".home-games .card-stars", "color", ".home-games .gcard", 4.5],
    ["primary action", ".today-caption > .btn-primary", "color", ".today-caption > .btn-primary", 4.5],
    ["ClassBoard Games button", "#header .door-classboard > summary", "color", "#header .door-classboard > summary", 4.5],
    ["subject chip", ".band-chips .chip", "color", ".band-chips .chip", 4.5],
    ["popular title", ".chart-band .pop-title", "color", ".chart-band", 4.5],
    ["popular count", ".chart-band .pop-starts", "color", ".chart-band", 4.5],
    ["focus", ".band-chips .chip", "outline-color", ".home-band", 3],
    ["field text", ".top-search input", "color", ".top-search", 4.5],
    ["field placeholder", ".top-search input", "color", ".top-search", 4.5, "::placeholder"],
    ["field outline", ".top-search", "border-top-color", "#header", 3],
    ["navigation", ".top-doors > details > summary", "color", "#header", 4.5],
    ["account edge", ".account-menu > summary", "border-top-color", "#header", 3],
    ["account control", ".account-menu > summary", "color", "#header", 4.5],
  ];
  checks.contrast = {};
  await teacher.setViewportSize({width: 1366, height: 768});
  for (const theme of ["light", "dark"]) {
    await teacher.emulateMedia({colorScheme: theme});
    await open(teacher, "/?lang=en", ".home-band");
    assert.equal(await teacher.locator("html").getAttribute("data-theme"), theme);
    await teacher.locator(".band-chips .chip").first().focus();
    checks.contrast[theme] = await contrast(teacher, samples, theme);
    await open(teacher, "/make-a-lesson?lang=en", ".cart-how");
    checks.contrast[theme].push(...await contrast(teacher, [
      ["maker strip", ".cart-how h2", "color", ".cart-how", 4.5],
      ["maker step", ".cart-how li", "color", ".cart-how", 4.5],
    ], theme));
    await open(teacher, "/games?lang=en", "#catalogue-count");
    checks.contrast[theme].push(...await contrast(teacher, [
      ["game results count", "#catalogue-count", "color", "body", 4.5],
    ], theme));
    await open(teacher, "/teachers/creator?lang=en", ".corner-sharing .btn-blue");
    checks.contrast[theme].push(...await contrast(teacher, [
      ["portfolio share action", ".corner-sharing .btn-blue", "color", ".corner-sharing .btn-blue", 4.5],
    ], theme));
  }

  // Laurels follow the portrait's circle (owner, 24 Nov 2026). A leaf stands just outside the portrait, the same
  // share of the portrait's width from its centre whatever the portrait's size: on a portfolio at desk and phone
  // widths, in the "How laurels grow" chart at all five levels, on the game cards and on Today's game.
  const wreaths = (page, holder, face) => page.evaluate(([holder, face]) =>
    [...document.querySelectorAll(holder)].filter(node => node.getBoundingClientRect().width > 0).map(node => {
      const box = (face ? node.querySelector(face) : node).getBoundingClientRect();
      const centre = [box.left + box.width / 2, box.top + box.height / 2];
      const side = name => [...node.querySelectorAll(`.laurel-${name} .laurel-leaf`)].map(leaf => {
        const leafBox = leaf.getBoundingClientRect();
        const across = leafBox.left + leafBox.width / 2 - centre[0], down = leafBox.top + leafBox.height / 2 - centre[1];
        return {reach: Math.hypot(across, down) / box.width, across: across / box.width};
      });
      return {size: Math.round(box.width), round: Math.abs(box.width - box.height) < 1, left: side("left"), right: side("right")};
    }), [holder, face]);
  const wreathed = (found, where, sizes = null) => {
    assert.ok(found.length, where + ": no laurels to measure");
    for (const wreath of found) {
      assert.ok(wreath.round && (!sizes || sizes.includes(wreath.size)), `${where}: a portrait ${wreath.size} px wide`);
      assert.ok(wreath.left.length >= 1 && wreath.left.length === wreath.right.length, where + ": the same leaves on both sides");
      for (const leaf of [...wreath.left, ...wreath.right]) {
        assert.ok(leaf.reach > .55 && leaf.reach < .67,
          `${where}: a leaf stands ${leaf.reach.toFixed(2)} of the portrait's width from its centre`);
      }
      assert.ok(wreath.left.every(leaf => leaf.across < -.1) && wreath.right.every(leaf => leaf.across > .1),
        where + ": left leaves on the left, right leaves on the right");
    }
    return found.length;
  };
  await teacher.emulateMedia({colorScheme: "light"});
  checks.laurels_follow_the_portrait = 0;
  for (const width of [1366, 390, 340]) {
    await teacher.setViewportSize({width, height: width === 1366 ? 768 : 844});
    await open(teacher, "/teachers/creator?lang=en", ".laurel-portrait .laurel-leaf");
    const where = "portfolio at " + width;
    checks.laurels_follow_the_portrait += wreathed(await wreaths(teacher, ".laurel-portrait", ".corner-avatar"), where, [width > 720 ? 120 : 98]);
    const chart = await wreaths(teacher, ".laurel-level-art", null);
    assert.deepEqual(chart.map(level => level.left.length), [1, 2, 3, 4, 5], where + ": the chart shows every level");
    checks.laurels_follow_the_portrait += wreathed(chart, where + ", the chart", [50]);
    await fits(teacher, where);
  }
  await teacher.setViewportSize({width: 1366, height: 768});
  await open(teacher, "/?lang=en", ".home-games .gcard .card-laurels .laurel-leaf");
  checks.laurels_follow_the_portrait += wreathed(await wreaths(teacher, ".gcard .card-laurels", ".avatar"), "game cards");
  checks.laurels_follow_the_portrait += wreathed(await wreaths(teacher, ".today-caption .card-laurels", ".avatar"), "Today's game");
  // A maker with no picture wears their initials: inside the laurels they stay in the middle of the circle.
  for (const holder of [".gcard .card-laurels", ".today-caption .card-laurels"]) {
    const initials = await teacher.evaluate(selector => {
      const letters = document.createElement("span");
      letters.className = "avatar";
      letters.textContent = "MC";
      document.querySelector(selector).querySelector(".avatar").replaceWith(letters);
      const box = letters.getBoundingClientRect(), range = document.createRange();
      range.selectNodeContents(letters);
      const text = range.getBoundingClientRect();
      return {round: Math.abs(box.width - box.height) < 1,
        across: Math.abs(text.left + text.width / 2 - box.left - box.width / 2),
        down: Math.abs(text.top + text.height / 2 - box.top - box.height / 2)};
    }, holder);
    assert.ok(initials.round && initials.across < 1.5 && initials.down < 1.5,
      `${holder}: initials stand ${initials.across.toFixed(1)} px across and ${initials.down.toFixed(1)} px down from the middle of the portrait`);
    checks.laurels_follow_the_portrait += wreathed(await wreaths(teacher, holder, ".avatar"), holder + " with initials");
  }

  const admin = await session("operator");
  for (const width of [1366, 1024, 390]) {
    await admin.setViewportSize({width, height: width === 390 ? 844 : 768});
    for (const path of adminPages) {
      await open(admin, path + "?lang=en", "main h1");
      await fits(admin, path);
      assert.equal(await admin.locator("header .top-search input").count(), 1);
    }
  }
  await open(admin, "/admin/listings?lang=zh-TW", "main h1");
  assert.equal(await admin.locator("main h1").innerText(), "ClassBoardGames.com 上架審核");
  await admin.locator("main a[href^='/admin/listings/']").first().click();
  await admin.locator("main iframe").waitFor();
  assert.equal(await admin.locator("main iframe").getAttribute("sandbox"), "allow-scripts allow-forms");
  assert.equal(await admin.locator("main iframe").getAttribute("referrerpolicy"), "no-referrer");
  await fits(admin, "listing review");
  checks.listing_review_preview = true;
  await admin.setViewportSize({width: 1366, height: 768});
  for (const theme of ["light", "dark"]) {
    await admin.emulateMedia({colorScheme: theme});
    for (const [path, selector] of [
      ["/admin", ".mod-btn"], ["/admin/games", ".mod-primary"],
      ["/admin/users", ".mod-delete"], ["/admin/users", ".mod-approve"],
    ]) {
      await open(admin, path + "?lang=en", selector);
      const control = admin.locator(selector).first();
      await control.focus();
      assert.ok((await control.innerText()).trim());
      assert.equal(await control.evaluate(node => getComputedStyle(node).borderTopLeftRadius), "8px");
      checks.contrast[theme].push(...await contrast(admin, [
        [path + " action", selector, "color", selector, 4.5],
        [path + " edge", selector, "border-top-color", "#main", 3],
        [path + " focus", selector, "outline-color", "#main", 3],
      ], theme));
    }
  }
  checks.admin_navigation_and_action_styles = adminPages.length;
  assert.deepEqual(external, []);
  console.log(JSON.stringify({browser: browser.version(), checks, external_requests: external}));
} finally {
  await browser.close();
}
