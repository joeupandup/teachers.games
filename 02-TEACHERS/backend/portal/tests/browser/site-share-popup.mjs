import assert from 'node:assert/strict';

// Real browser regression: exercise the trigger, lifecycle and QR canvases in
// an isolated synthetic server. No share links are followed or sent externally.
export async function verifySiteSharePopup({browser,base,results}) {
  const context=await browser.newContext({viewport:{width:1280,height:800}});
  const requests=[],errors=[];
  await context.route('**/*',route=>{
    if(new URL(route.request().url()).origin!==base){requests.push(route.request().url());return route.abort();}
    return route.continue();
  });
  await context.addInitScript(()=>{
    window.__copiedSiteLink='';
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.__copiedSiteLink=value;}}});
  });
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  const pop=page.locator('#site-share-popup');
  try {
    await page.clock.install();
    await page.goto(`${base}/?lang=en`);
    await page.waitForFunction(()=>document.body.dataset.view==='home'&&!document.querySelector('#main[aria-busy]')&&sessionStorage.getItem('cbg-site-share-start'));
    // install() leaves the clock ticking during page load. Freeze it only once
    // the real trigger is armed, then test the remaining time to its deadline.
    await page.clock.pauseAt(await page.evaluate(()=>Date.now()+1000));
    const elapsed=await page.evaluate(()=>Date.now()-Number(sessionStorage.getItem('cbg-site-share-start')));
    assert.ok(elapsed>=0&&elapsed<45000,'the page must load before the sharing delay expires');
    assert.equal(await pop.count(),0);
    await page.clock.runFor(45000-elapsed-1);
    assert.equal(await pop.count(),0);
    const focusedBefore=await page.evaluate(()=>document.activeElement.tagName);
    await page.clock.runFor(2);
    await pop.waitFor({state:'visible'});
    assert.equal(await page.evaluate(()=>document.activeElement.tagName),focusedBefore,'appearance must not steal focus');
    const box=await pop.boundingBox();assert.equal(Math.round(box.width),320);assert.ok(box.height<120);
    assert.notEqual(await pop.evaluate(el=>getComputedStyle(el).backgroundImage),'none');
    await pop.getByRole('button',{name:'Copy link',exact:true}).click();
    await page.waitForFunction(()=>window.__copiedSiteLink===location.origin+'/');
    assert.equal(await pop.locator('#site-share-status').textContent(),'Link copied.');
    assert.equal(await pop.getByRole('button',{name:'Copied!',exact:true}).count(),1);
    assert.equal(await pop.locator('[data-share-click]').count(),0);
    await pop.getByRole('button',{name:'QR code',exact:true}).click();
    assert.ok(await pop.locator('#site-share-qr').isVisible());
    assert.ok(await pop.locator('#site-share-qr').evaluate(c=>c.width>100&&c.getContext('2d').getImageData(0,0,1,1).data[0]===255));
    await page.keyboard.press('Escape');
    assert.equal(await pop.locator('#site-share-qr-panel').isVisible(),false);
    assert.equal(await pop.locator('[data-site-share="qr"]').getAttribute('aria-expanded'),'false');
    await page.keyboard.press('Escape');
    assert.equal(await pop.count(),0);
    assert.equal(await page.evaluate(()=>document.activeElement.id),'main');
    assert.ok(await page.evaluate(()=>Number(localStorage.getItem('cbg-share-popup-until'))-Date.now()>89*86400000));
    await page.clock.resume();
    await page.reload();await page.clock.runFor(46000);
    assert.equal(await pop.count(),0,'dismissal survives reload');

    // Revisit with storage restricted: the popup must still work and dismiss
    // in memory without uncaught exceptions or repeated appearances.
    await context.addInitScript(()=>{
      Object.defineProperty(window,'localStorage',{get(){throw Error('storage denied');}});
      Object.defineProperty(window,'sessionStorage',{get(){throw Error('storage denied');}});
    });
    await page.goto(`${base}/games/browser-revival-zip?lang=en`);
    await page.locator('[data-action="share"]').click();
    const gameQr=page.locator('#share-dialog #share-qr');
    assert.ok(await gameQr.isVisible());
    assert.ok(await gameQr.evaluate(c=>c.width>100&&c.getContext('2d').getImageData(0,0,1,1).data[0]===255));
    await page.clock.runFor(46000);
    assert.equal(await pop.count(),0,'no popup on game pages or over share dialog');
    await page.goto(`${base}/?lang=zh-TW`);
    await page.waitForFunction(()=>document.body.dataset.view==='home'&&!document.querySelector('#main[aria-busy]'));
    // Hold the browse-page trigger behind a modal. Closing it must show the
    // deferred card without waiting for a second timer or taking focus.
    await page.evaluate(()=>{
      const dialog=document.createElement('dialog');dialog.id='popup-test-dialog';
      dialog.innerHTML='<button type="button">Close test dialog</button>';
      dialog.querySelector('button').addEventListener('click',()=>dialog.close());
      document.body.append(dialog);dialog.showModal();
    });
    await page.clock.runFor(46000);
    assert.equal(await pop.count(),0,'defer while a browse-page modal is open');
    await page.getByRole('button',{name:'Close test dialog',exact:true}).click();
    await pop.waitFor({state:'visible'});
    assert.equal(await pop.getByRole('link',{name:'LINE',exact:true}).count(),1);
    assert.equal(await pop.getByRole('link',{name:'WhatsApp',exact:true}).count(),0);
    await pop.locator('[data-site-share="close"]').click();
    await page.clock.runFor(46000);assert.equal(await pop.count(),0);
    for(const path of ['/publish','/dashboard','/folders','/settings/profile','/login','/not-a-real-page','/teachers/creator','/for-creators']){
      await page.goto(base+path);await page.waitForLoadState('networkidle');
      await page.clock.runFor(46000);
      assert.equal(await pop.count(),0,`no popup on ${path}`);
    }
    assert.deepEqual(requests,[]);assert.deepEqual(errors,[]);
    results.checks.site_share_trigger_copy_dismiss_focus_storage_and_both_qr=true;
    results.checks.site_share_no_external_requests=true;
  } finally {await context.close();}
}
