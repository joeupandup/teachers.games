import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdir, readFile } from 'node:fs/promises';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.CBG_PLAYWRIGHT_MODULE || '../tests/browser/node_modules/playwright');
const base = process.env.CBG_BROWSER_BASE;
assert.equal(new URL(base).hostname,'127.0.0.1');
const screenshots=process.env.CBG_COVER_SCREENSHOTS;
const browser=await chromium.launch({chromiumSandbox:true,headless:true,channel:process.env.CBG_BROWSER_CHANNEL || (process.platform === 'darwin' ? 'chrome' : undefined)});
const checks={};
try {
  const context=await browser.newContext({viewport:{width:1280,height:900}});
  const errors=[];
  await context.route('**/*',route=>new URL(route.request().url()).origin===base?route.continue():route.abort());
  const page=await context.newPage();
  page.on('pageerror',error=>errors.push(error.message));
  const save=async editor=>{
    const invalid=await editor.locator('#profile-form').evaluate(form=>[...form.querySelectorAll(':invalid')]
      .map(field=>[field.name,field.validationMessage]));
    assert.deepEqual(invalid, [], 'the cover fixture meets the form field requirements');
    const [response]=await Promise.all([
      editor.waitForResponse(reply=>reply.request().method()==='POST'&&new URL(reply.url()).pathname==='/settings/profile'),
      editor.getByRole('button',{name:'Save my portfolio',exact:true}).click(),
    ]);
    assert.equal(response.status(),302, `profile save returned ${response.status()}`);
    await editor.waitForLoadState();
  };
  await page.goto(base+'/login');
  await page.locator('#login').fill('creator');
  await page.locator('#password').fill('LocalFixture!42Password');
  await Promise.all([page.waitForURL('**/dashboard'),page.getByRole('button',{name:'Sign in',exact:true}).click()]);
  await page.goto(base+'/settings/profile?classic=1');
  await page.locator('#display_name').fill('Ms Harper');
  await page.locator('#bio').fill('Primary teacher · Taipei\nMaking room for curiosity and playful learning.');
  for(const [name,value] of Object.entries({background:'#efe9dc',card:'#ffffff',accent:'#13665e',text:'#18324a'})) await page.locator(`[name=theme_${name}]`).fill(value);
  await page.locator('#cover-text').fill('Hello, curious minds!\nLet’s learn something wonderful.');
  await page.locator('[data-create-board]').click();
  assert.equal(await page.locator('[name=cover_action]:checked').inputValue(),'board');
  assert.equal(await page.locator('[data-cover-message]').evaluate(el=>getComputedStyle(el).color),'rgb(255, 255, 255)');
  if(screenshots) {await mkdir(screenshots,{recursive:true});await page.locator('[data-cover-editor]').screenshot({path:screenshots+'/cover-editor.png'});}
  await save(page);
  await page.goto(base+'/teachers/creator?classic=1');
  assert.match(await page.locator('.board-message').textContent(),/curious minds/);
  assert.equal(await page.locator('.board-message').evaluate(el=>getComputedStyle(el).color),'rgb(255, 255, 255)');
  assert.equal(await page.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(239, 233, 220)');
  checks.board_generation_saved_and_theme_covers_page=true;
  for(const width of [320,390,768,1024,1280,1920,3840]) {
    await page.setViewportSize({width,height:width>=1920?1080:900});
    const r=await page.evaluate(()=>{
      const box=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,bottom:r.bottom};};
      return {scroll:document.documentElement.scrollWidth,cover:box('.creator-cover'),avatar:box('.avatar-hero'),identity:box('.teacher-identity'),about:box('.teacher-bio')};
    });
    assert.ok(r.scroll<=width,`profile overflow at ${width}`);
    assert.ok(r.avatar.y<r.cover.bottom&&r.avatar.bottom>r.cover.bottom,`avatar overlap at ${width}`);
    assert.ok(width>600?r.about.x>r.identity.x+r.identity.width:r.about.y>=r.identity.bottom,`About layout at ${width}`);
    if(screenshots&&[390,768,1280,1920].includes(width)) await page.screenshot({path:`${screenshots}/creator-${width}.png`,fullPage:true});
  }
  checks.phone_tablet_desktop_classroom_board_layouts=true;
  await page.setViewportSize({width:1280,height:900});
  await page.goto(base+'/settings/profile?classic=1');
  const photo=await readFile(new URL('../app/static/img/avatars/fox.webp',import.meta.url));
  await page.locator('#cover-photo').setInputFiles({name:'board.webp',mimeType:'image/webp',buffer:photo});
  assert.equal(await page.locator('[name=cover_action]:checked').inputValue(),'upload');
  assert.equal(await page.locator('[data-cover-photo]').isVisible(),true);
  await save(page);await page.goto(base+'/teachers/creator?classic=1');
  await page.locator('.creator-cover-photo img').waitFor();
  assert.equal(await page.locator('.creator-cover-photo img').evaluate(el=>el.complete&&el.naturalWidth===1600),true);
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.goto(base+'/settings/profile?classic=1');await page.locator('[data-create-board]').click();await save(page);
  checks.photo_upload_preview_and_switch_back=true;
  await page.setViewportSize({width:1280,height:900});
  await page.goto(base+'/dashboard/games/1/edit?classic=1');
  // Automatic rendering is verified separately by verify_automatic_screenshots.py.
  // The browser editor now offers only an optional image upload, never tab capture.
  assert.equal(await page.locator('[data-capture-screenshot]').count(),0);
  await page.locator('.screenshot-manual summary').click();
  await page.locator('#thumbnail').setInputFiles({name:'chosen.webp',mimeType:'image/webp',buffer:photo});
  await page.waitForFunction(()=>document.querySelector('[data-screenshot-preview]').complete);
  assert.equal(await page.locator('[data-screenshot-preview]').isVisible(),true);
  assert.equal(await page.locator('#thumbnail').evaluate(el=>el.files.length),1);
  if(screenshots) await page.locator('[data-screenshot-editor]').screenshot({path:screenshots+'/screenshot-editor.png'});
  await Promise.all([page.waitForURL('**/edit'),page.getByRole('button',{name:'Save changes',exact:true}).click()]);
  await page.goto(base+'/teachers/creator?classic=1');
  assert.equal(await page.locator('.game-thumb img').count(),1);
  assert.equal(await page.locator('.game-thumb img').evaluate(el=>el.complete&&el.naturalWidth===256),true);
  checks.optional_image_upload_and_no_tab_capture=true;
  const fallback=await context.newPage();
  await fallback.addInitScript(()=>Object.defineProperty(navigator,'mediaDevices',{value:{}}));
  await fallback.goto(base+'/dashboard/games/new?classic=1');
  assert.equal(await fallback.locator('[data-capture-screenshot]').count(),0);
  await fallback.locator('.screenshot-manual summary').click();
  assert.equal(await fallback.locator('#thumbnail').isVisible(),true);
  for(const width of [390,768,1920]) {
    await fallback.setViewportSize({width,height:900});
    for(const path of ['/settings/profile','/dashboard/games/new']) {
      await fallback.goto(base+path+'?classic=1');
      assert.equal(await fallback.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${path} at ${width}`);
    }
  }
  const nojs=await browser.newContext({javaScriptEnabled:false,storageState:await context.storageState()});
  const plain=await nojs.newPage();
  await plain.goto(base+'/settings/profile?classic=1');await plain.locator('[name=cover_action][value=board]').check();
  await plain.locator('#cover-text').fill('Saved without JavaScript.');
  await save(plain);
  await plain.goto(base+'/teachers/creator?classic=1');assert.equal(await plain.locator('.board-message').textContent(),'Saved without JavaScript.');
  await plain.goto(base+'/dashboard/games/new?classic=1');
  await plain.locator('.screenshot-manual summary').click();
  assert.equal(await plain.locator('#thumbnail').isVisible(),true);
  checks.mobile_no_capture_api_and_no_javascript_fallback=true;
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({browser:await browser.version(),checks},null,2));
} finally {await browser.close();}
