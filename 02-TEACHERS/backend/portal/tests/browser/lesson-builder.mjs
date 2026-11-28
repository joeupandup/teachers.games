import assert from 'node:assert/strict';

// Used only by the isolated synthetic player gate. Original games and real
// accounts are never read or edited; no sharing service is contacted.
export async function verifyLessonBuilder({browser,context,page,base,results}) {
  const errors=[];
  const error=event=>errors.push(event.message);
  page.on('pageerror',error);
  const anonymous=await browser.newContext({viewport:{width:1366,height:768}});
  await anonymous.route('**/*',route=>new URL(route.request().url()).origin===base?route.continue():route.abort());
  const visitor=await anonymous.newPage();
  visitor.on('pageerror',error);
  try {
    await context.addInitScript(()=>{
      Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.__lessonLink=value;}}});
    });
    await page.goto(`${base}/lessons?lang=en`);
    const search=page.locator('[data-l-form="criteria"] [name="q"]');
    await search.fill('Browser containment');
    const first=page.locator('.lesson-tab[data-l-game="browser-containment-fixture"]');
    await first.waitFor();
    assert.equal(await first.locator('img').count(),0,'compact search does not fetch pictures');
    await first.locator('[data-l-action="toggle"]').click();
    await search.fill('Browser revival ZIP');
    const second=page.locator('.lesson-tab[data-l-game="browser-revival-zip"]');
    await second.waitFor();await second.locator('[data-l-action="toggle"]').click();
    await page.locator('#lesson-title').fill('Browser ordered lesson');
    await page.locator('#lesson-steps [data-l-action="up"][data-step="1"]').click();
    assert.deepEqual(await page.locator('.lesson-step-title').allTextContents(),['Browser revival ZIP','Browser containment fixture']);
    await page.reload();await page.locator('.lesson-step-title').first().waitFor();
    assert.deepEqual(await page.locator('.lesson-step-title').allTextContents(),['Browser revival ZIP','Browser containment fixture']);
    assert.equal(await page.locator('#lesson-title').inputValue(),'Browser ordered lesson');
    await page.setViewportSize({width:390,height:844});
    await page.locator('#footer [data-language="ru"]').click();
    assert.equal(await page.locator('html').getAttribute('lang'),'ru');
    await page.locator('#footer [data-theme-choice="dark"]').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
    await page.locator('#footer [data-language="en"]').click();
    assert.equal(await page.locator('html').getAttribute('lang'),'en');
    await page.setViewportSize({width:1280,height:800});
    await page.locator('[data-l-action="copy"]').click();
    const lessonLink=await page.evaluate(()=>window.__lessonLink);
    assert.equal(new URL(lessonLink).pathname,'/lessons/play');
    assert.equal(new URL(lessonLink).searchParams.get('games'),'browser-revival-zip,browser-containment-fixture');
    await page.locator('[data-l-action="save"]').click();
    const saved=page.locator('#lesson-status a');await saved.waitFor();
    const folderURL=new URL(await saved.getAttribute('href'),base);
    const key=folderURL.pathname.split('/').at(-1);
    const detail=await (await context.request.get(`${base}/api/studio/collections/${key}`)).json();
    assert.equal(detail.visibility,'private');
    assert.deepEqual(detail.sequence.map(row=>row.game.slug),['browser-revival-zip','browser-containment-fixture']);
    assert.equal((await anonymous.request.get(folderURL.href)).status(),404);

    await visitor.goto(lessonLink);await visitor.locator('.lesson-start').waitFor();
    assert.equal(await visitor.locator('#lesson-stage iframe').count(),0,'a lesson does not start a game until Play');
    assert.equal(await visitor.locator('#lesson-stage h2').innerText(),'Browser revival ZIP');
    await visitor.locator('.lesson-start').click();
    const iframe=visitor.locator('#lesson-stage iframe');await iframe.waitFor();
    assert.equal(await iframe.getAttribute('sandbox'),'allow-scripts allow-pointer-lock allow-forms');
    assert.equal(await iframe.getAttribute('referrerpolicy'),'no-referrer');
    const frame=await (await iframe.elementHandle()).contentFrame();
    await frame.waitForFunction(()=>window.moduleReady===true);
    await frame.locator('#zip-counter').click();
    assert.equal(await frame.locator('#zip-counter').textContent(),'2');
    for(const size of [{width:1366,height:768},{width:1920,height:1080}]){
      await visitor.setViewportSize(size);
      const shape=await visitor.locator('#lesson-stage-shell').evaluate(shell=>{
        const box=shell.getBoundingClientRect();return {top:box.top,bottom:box.bottom,overflow:document.documentElement.scrollWidth>innerWidth};
      });
      assert.equal(shape.overflow,false);assert.ok(shape.top>=0&&shape.bottom<=size.height,JSON.stringify({size,shape}));
    }
    await visitor.locator('[data-l-action="next"]').click();
    assert.equal(await visitor.locator('#lesson-stage iframe').count(),0,'changing steps unloads the old game');
    assert.equal(await visitor.locator('#lesson-stage h2').innerText(),'Browser containment fixture');
    await visitor.locator('[data-l-action="next"]').click();
    assert.equal(await visitor.locator('#lesson-stage h2').innerText(),'Playlist complete!');
    assert.ok(!(await visitor.locator('#lesson-stage').innerText()).includes('games played'),'skipping a game does not claim a play');
    assert.equal((await (await anonymous.request.get(`${base}/api/studio/state`)).json()).user,null);

    await visitor.locator('[data-l-action="again"]').click();
    let release;
    const held=new Promise(resolve=>{release=resolve;});
    await visitor.route('**/games/browser-revival-zip/play?*',async route=>{await held;await route.continue();});
    await visitor.locator('.lesson-start').click();
    await visitor.locator('.lesson-player-tools a').first().click();
    await visitor.locator('#lesson-bag').waitFor();release();
    await visitor.waitForLoadState('networkidle');
    assert.equal(await visitor.locator('#lesson-stage iframe').count(),0,'late player response cannot replace a different page');
    await visitor.locator('[data-l-action="save"]').click();
    await visitor.locator('#lesson-status').getByText('Sign in to save playlists in your folders. Your bag stays here.').waitFor();
    assert.deepEqual(await visitor.locator('.lesson-step-title').allTextContents(),['Browser revival ZIP','Browser containment fixture']);
    assert.deepEqual(errors,[]);
    results.checks.lesson_bag_search_order_reload_private_save_and_clean_share=true;
    results.checks.lesson_anonymous_play_sandbox_step_teardown_and_board_fit=true;
    results.checks.lesson_skipped_games_not_counted_and_late_response_ignored=true;
  } finally {
    page.off('pageerror',error);
    await anonymous.close();
  }
}
