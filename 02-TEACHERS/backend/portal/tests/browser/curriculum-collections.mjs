import assert from 'node:assert/strict';

// Invoked only by the existing isolated, synthetic player-browser gate.
export async function verifyCurriculumCollections({browser, context, page, base, results}) {
  const anonymous = await browser.newContext();
  const dialog = page.locator('#curriculum-dialog[open]');
  const lessons = page.locator('.curriculum-lesson');
  const content = Buffer.from('Synthetic previously saved file.\nOriginal bytes stay unchanged.\n');
  const detail = async key => (await context.request.get(`${base}/api/studio/collections/${key}`)).json();
  const screenshot = async suffix => {
    if (process.env.CBG_BROWSER_SCREENSHOT) await page.screenshot({
      path: process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/, `-curriculum-${suffix}.png`), fullPage: true,
    });
  };
  const add = async title => {
    await page.locator('[data-c-action="add"]').first().click();
    await dialog.getByRole('heading', {name:'Add game',exact:true}).waitFor();
    assert.equal(await dialog.locator('[data-c-action="choose-kind"],input[type="file"]').count(),0);
    await dialog.locator('.curriculum-pick').filter({hasText:title}).click();
  };
  const submitItem = async count => {
    await dialog.getByRole('button', {name:'Add to folder',exact:true}).click();
    await dialog.waitFor({state:'hidden'});
    await page.waitForFunction(count => document.querySelectorAll('.curriculum-lesson').length === count, count);
  };
  try {
    await page.goto(`${base}/dashboard/folders?lang=en`);
    await page.locator('[data-c-action="new-root"]').first().click();
    await dialog.locator('[name="title"]').fill('Browser curriculum');
    await dialog.locator('[name="kind"]').selectOption('curriculum');
    await dialog.locator('[name="subject"]').fill('Phonics');
    await Promise.all([page.waitForURL('**/collections/*?*'), dialog.getByRole('button', {name:'Create folder',exact:true}).click()]);
    await page.getByRole('heading', {name:'Browser curriculum',exact:true}).waitFor();
    const key = new URL(page.url()).pathname.split('/').at(-1);
    assert.equal((await detail(key)).visibility,'private');
    assert.equal((await anonymous.request.get(`${base}/collections/${key}`)).status(),404);
    await add('Browser containment fixture');
    await dialog.locator('[name="body"]').fill('Exact teacher wording.\nKeep this second line.');
    await submitItem(1);

    // Seed legacy records through the compatibility API. Reordering games must
    // retain the older records, their positions and their original file bytes.
    const csrf = (await (await context.request.get(`${base}/api/studio/state`)).json()).csrf;
    let saved = await detail(key);
    assert.equal((await context.request.post(`${base}/api/community/collections/${key}/items`, {
      form:{csrf_token:csrf,revision:saved.revision,kind:'note',title:'Previously saved note',body:'Keep this original note.'},
    })).status(),200);
    saved = await detail(key);
    assert.equal((await context.request.post(`${base}/api/community/collections/${key}/items`, {
      multipart:{csrf_token:csrf,revision:saved.revision,kind:'file',title:'Previously saved worksheet',
        file:{name:'worksheet.txt',mimeType:'text/plain',buffer:content}},
    })).status(),200);
    saved = await detail(key);
    const originalMaterial = saved.items.filter(item=>item.kind!=='game');
    const fileHref = originalMaterial.find(item=>item.kind==='file').download;
    await page.reload();
    await lessons.first().waitFor();
    assert.equal(await lessons.count(),1);
    assert.equal(await page.locator('.curriculum-saved').getAttribute('open'),null);
    assert.equal((await anonymous.request.get(new URL(fileHref,base).href)).status(),404);
    assert.deepEqual(await (await context.request.get(new URL(fileHref,base).href)).body(),content);
    await add('Browser private fixture');
    await submitItem(2);
    assert.equal(await lessons.locator('.curriculum-item-tools:visible').count(),0);
    await page.getByRole('button', {name:'Arrange games',exact:true}).click();
    assert.equal(await lessons.locator('.curriculum-item-tools:visible').count(),2);
    await lessons.filter({hasText:'Browser private fixture'}).getByRole('button', {name:'Move up',exact:true}).click();
    await page.waitForFunction(() => document.querySelector('.curriculum-lesson h3')?.textContent === 'Browser private fixture');
    saved = await detail(key);
    assert.deepEqual(saved.items.filter(item=>item.kind!=='game'),originalMaterial);
    assert.deepEqual(saved.sequence.map(item=>item.game.slug),['browser-private-fixture','browser-containment-fixture']);
    assert.equal(saved.sequence[1].body,'Exact teacher wording.\r\nKeep this second line.');
    assert.deepEqual(await page.locator('.curriculum-step').allTextContents(),['1','2']);
    await lessons.filter({hasText:'Browser containment fixture'}).getByRole('button', {name:'Remove from folder',exact:true}).click();
    await page.waitForFunction(() => document.querySelectorAll('.curriculum-lesson').length === 1);
    await page.locator('summary').filter({hasText:'Removed resources'}).click();
    await page.locator('.curriculum-order-row').filter({hasText:'Browser containment fixture'}).getByRole('button', {name:'Restore',exact:true}).click();
    await page.waitForFunction(() => document.querySelectorAll('.curriculum-lesson').length === 2);
    await page.reload();
    await lessons.filter({hasText:'Browser containment fixture'}).waitFor();
    assert.deepEqual((await detail(key)).items.filter(item=>item.kind!=='game'),originalMaterial);

    await page.locator('[data-c-action="new-child"]').click();
    await dialog.locator('[name="title"]').fill('Unit 1 · Sounds');
    await dialog.locator('[name="kind"]').selectOption('unit');
    await Promise.all([page.waitForURL(url=>new URL(url).pathname!==`/collections/${key}`), dialog.getByRole('button', {name:'Create folder',exact:true}).click()]);
    await page.getByRole('heading', {name:'Unit 1 · Sounds',exact:true}).waitFor();
    const unit = new URL(page.url()).pathname.split('/').at(-1);
    assert.deepEqual((await detail(unit)).breadcrumbs.map(row=>row.title),['Browser curriculum','Unit 1 · Sounds']);
    await page.goto(`${base}/games/browser-revival-zip?lang=en`);
    await page.locator('[data-action="save-folder"]').click();
    await dialog.locator('[name="destination"]').selectOption(key);
    await Promise.all([page.waitForURL(`**/collections/${key}?*`), dialog.getByRole('button', {name:'Add to folder',exact:true}).click()]);
    await lessons.filter({hasText:'Browser revival ZIP'}).waitFor();
    assert.equal((await detail(key)).sequence.at(-1).game.slug,'browser-revival-zip');
    await page.locator('[data-c-action="manage"]').click();
    await dialog.locator('[name="visibility"]').selectOption('public');
    await dialog.locator('[name="share_confirm"]').check();
    await dialog.getByRole('button', {name:'Save changes',exact:true}).click();
    await dialog.waitFor({state:'hidden'});
    await page.locator('[data-c-action="copy-link"]').waitFor();
    const publicFolder = await anonymous.request.get(`${base}/api/library/collections/${key}`);
    assert.equal(publicFolder.status(),200);
    assert.equal((await publicFolder.json()).sequence.length,2);
    assert.equal((await anonymous.request.get(`${base}/collections/${unit}`)).status(),200);
    // Existing direct file links retain their permission behavior. The public
    // curriculum no longer displays them as classroom steps.
    assert.deepEqual(await (await anonymous.request.get(new URL(fileHref,base).href)).body(),content);
    const visitor = await anonymous.newPage();
    await visitor.goto(`${base}/collections/${key}?lang=en`);
    await visitor.locator('.curriculum-lesson').first().waitFor();
    assert.equal(await visitor.locator('.curriculum-lesson').count(),2);
    assert.equal(await visitor.locator('.curriculum-saved,a[href*="/collection-files/"]').count(),0);
    assert.deepEqual(await visitor.locator('.curriculum-step').allTextContents(),['1','2']);
    await visitor.locator('.curriculum-lesson').filter({hasText:'Browser revival ZIP'}).locator('a.curriculum-item-link').click();
    await visitor.locator('[data-action="play"]').click();
    await visitor.locator('#player-screen iframe').waitFor();
    const visitorGame = await (await visitor.locator('#player-screen iframe').elementHandle()).contentFrame();
    await visitorGame.waitForFunction(() => window.moduleReady === true);
    await visitorGame.locator('#zip-counter').click();
    await visitorGame.waitForFunction(() => document.querySelector('#zip-counter').textContent === '2');
    assert.equal(await visitorGame.locator('#zip-counter').textContent(),'2');
    assert.equal((await (await anonymous.request.get(`${base}/api/studio/state`)).json()).user,null);
    await screenshot('desktop');
    await page.setViewportSize({width:390,height:844});
    await page.goto(`${base}/collections/${key}?lang=ru`);
    await page.getByRole('heading', {name:'Browser curriculum',exact:true}).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
    await screenshot('390-ru');
    await page.setViewportSize({width:1280,height:800});
    await page.goto(`${base}/collections/${key}?lang=en`);
    await page.locator('[data-c-action="manage"]').click();
    await dialog.locator('[name="visibility"]').selectOption('private');
    await dialog.getByRole('button', {name:'Save changes',exact:true}).click();
    await dialog.waitFor({state:'hidden'});
    await page.waitForFunction(() => !document.querySelector('[data-c-action="copy-link"]'));
    for (const path of [`/collections/${key}`,`/collections/${unit}`,fileHref]) {
      assert.equal((await anonymous.request.get(new URL(path,base).href)).status(),404);
    }
    results.checks.curriculum_games_only_sequence_reorder_restore = true;
    results.checks.curriculum_legacy_material_and_file_bytes_preserved = true;
    results.checks.curriculum_anonymous_board_play_and_390px_russian = true;
  } finally {
    await anonymous.close();
  }
}
