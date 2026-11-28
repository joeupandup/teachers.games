import assert from 'node:assert/strict';

// Runs within the repository's isolated browser gate, with synthetic games.
export async function verifyClassroomDiscovery({browser, base, results}) {
  const embedContext=await browser.newContext();
  const embedRequests=[],unexpected=[];
  await embedContext.route('**/*',route=>{
    const requested=route.request().url();
    if(new URL(requested).origin===base)return route.continue();
    if(requested==='https://example.com/classroom'){
      embedRequests.push(requested);
      return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Synthetic embed</title><p>Local intercepted fixture</p>'});
    }
    unexpected.push(requested);return route.abort();
  });
  try{
    const embedPage=await embedContext.newPage();
    await embedPage.goto(`${base}/games/browser-deferred-embed/play`);
    assert.equal(await embedPage.locator('#player-wrap iframe').getAttribute('src'),null);
    await embedPage.waitForTimeout(350);
    assert.deepEqual(embedRequests,[],'External host is not requested before Play');
    const loaded=embedPage.waitForResponse('https://example.com/classroom');
    await embedPage.locator('[data-start-hosted]').click();
    assert.equal((await loaded).status(),200);
    assert.equal(embedRequests.length,1);
    assert.deepEqual(unexpected,[]);
    results.checks.external_embed_deferred_without_contacting_third_party=true;
  }finally{await embedContext.close();}
  const context = await browser.newContext({viewport:{width:1366,height:900},hasTouch:true});
  const external=[];
  await context.route('**/*',route=>{
    if(new URL(route.request().url()).origin!==base){external.push(route.request().url());return route.abort();}
    return route.continue();
  });
  const page=await context.newPage();
  const capture=async name=>{
    if(process.env.CBG_BROWSER_SCREENSHOT)await page.screenshot({path:process.env.CBG_BROWSER_SCREENSHOT.replace(/\.png$/,`-discovery-${name}.png`),fullPage:true});
  };
  try {
    await page.goto(`${base}/games/browser-revival-zip?lang=en`);
    await page.getByText('Play without signing in',{exact:true}).waitFor();
    assert.equal((await (await context.request.get(`${base}/api/studio/state`)).json()).user,null);
    await page.getByRole('heading',{name:'More from this creator',exact:true}).waitFor();
    const start=page.waitForResponse(r=>r.url().includes('/activity')&&r.request().method()==='POST');
    await page.locator('[data-action="play"]').tap();
    assert.equal((await start).status(),200);
    await page.locator('#player-screen iframe').waitFor();
    assert.equal(await page.locator('#player-screen iframe').getAttribute('sandbox'),'allow-scripts allow-pointer-lock allow-forms');
    await page.locator('[data-action="fullscreen"]').click();
    await page.waitForFunction(()=>document.fullscreenElement?.id==='player-shell');
    assert.equal(await page.evaluate(()=>document.fullscreenElement?.id),'player-shell');
    await page.locator('[data-action="fullscreen"]').click();
    await page.waitForFunction(()=>!document.fullscreenElement);
    await page.locator('[data-action="share"]').click();
    const short=await page.locator('#share-dialog input[readonly]').inputValue();
    assert.match(new URL(short).pathname,/^\/g\/[23456789abcdefghjkmnpqrstuvwxyz]{4,15}$/);
    const resolved=await context.request.get(short);
    assert.equal(resolved.status(),200);
    assert.match(resolved.url(),/\/games\/browser-revival-zip/);
    const share=page.waitForResponse(r=>r.url().includes('/activity')&&r.request().method()==='POST');
    await page.locator('#share-dialog [data-action="copy-game"]').click();
    assert.equal((await share).status(),200);
    await page.keyboard.press('Escape');
    await page.locator('[data-action="report"]').click();
    const form=page.locator('[data-form="game-report"]');
    await form.locator('[name="reason"]').selectOption('incorrect');
    await form.locator('[name="details"]').fill('Synthetic concern: question says 2 + 2 but answer is 5. Expected 4.');
    const report=page.waitForResponse(r=>r.url().includes('/report')&&r.request().method()==='POST');
    await form.getByRole('button',{name:'Send report',exact:true}).click();
    assert.equal((await report).status(),202);
    await page.locator('#report-dialog').waitFor({state:'hidden'});
    results.checks.anonymous_touch_play_fullscreen_short_share_guest_report=true;
    await page.goto(`${base}/games?lang=en`);
    await page.locator('.popular-chart .chart-list li').first().waitFor();
    assert.ok(await page.locator('.chart-list li').count()<=10);
    await capture('desktop');
    await page.setViewportSize({width:390,height:844});
    await page.goto(`${base}/games?lang=ru`);
    await page.locator('.popular-chart .chart-list li').first().waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    await capture('390-ru-chart');
    await page.goto(`${base}/games/browser-revival-zip?lang=ru`);
    await page.locator('[data-action="report"]').click();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.equal(await form.locator('[name="reason"]').isVisible(),true);
    await capture('390-ru-report');
    await page.keyboard.press('Escape');
    await page.goto(`${base}/school-it?lang=en`);
    await page.getByRole('heading',{name:'Five checks on the actual board',exact:true}).waitFor();
    assert.equal(await page.locator('.classroom-checks li').count(),5);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    results.checks.classroom_chart_report_390px_and_public_it_guide=true;
    assert.deepEqual(external,[]);
  } finally { await context.close(); }
}
