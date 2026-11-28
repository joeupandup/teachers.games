// Isolated frontend fixtures only. Never connects to production or changes games.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static/revival');
const image=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==','base64');
const browser=await chromium.launch({headless:true});
const failures=[];
async function fixture({view='publish',saved=true,enabled=true,short=true,status={state:'queued'},gameStatus='published',owned=true,siteTheme='light',accent='#67c9c2',coverMode='board'}={}){
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']});const page=await context.newPage();
 const user={id:1,username:'TeacherOne',display_name:'Teacher One',role:'teacher',public_profile_url:short?'https://classboardgames.com/teacherone':'http://classboard.test/teachers/TeacherOne'};
 const game={id:7,slug:'fixture-game',title:'Saved title',summary:'Saved summary',description:'Original words',username:user.username,display_name:user.display_name,creator_profile_url:user.public_profile_url,status:gameStatus,thumbnail:'',licence_id:1,categories:[],classroom_mode:'Teams',owned};
 const state={user,csrf:'isolated-csrf',categories:[],ages:[],licences:[{id:1,name:'View & Play Only',is_default:true}],laurel_levels:[{games:0,laurels:2},{games:5,laurels:4},{games:15,laurels:6},{games:25,laurels:8},{games:50,laurels:10}]};
 const profile={...user,owned:false,avatar_url:'',bio:'Original teacher biography.',joined:'2026-10-09',
  theme:{background:'#101d35',accent,card:'#182a46',text:'#f2f6ff'},
  cover:{mode:coverMode,text:'First line\nSecond line\nThird line\nFourth line\nFifth line',url:coverMode==='photo'?'/game-thumb/fixture-game':''}};
 const portfolio={profile,games:[game],collections:[],recipes:[],sections:[],game_total:1,recipe_total:0,collection_total:0,opens:0,pages:1,recognition:{laurels:2,laurel_pairs:1,seals:[],published_games:1,next_level:{games:5,laurels:4,remaining:4}}};
 const calls=[],publicCalls=[];let current=status;
 await context.addInitScript(theme=>{
  localStorage.setItem('cbg-theme',theme);
  navigator.share=async value=>{window.fixtureNativeShare=value;};
  Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.fixtureClipboard=value;}}});
 },siteTheme);
 page.on('pageerror',error=>failures.push(error.message));
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.pathname.startsWith('/static/revival/')){
   const name=url.pathname.slice('/static/revival/'.length);
   if(name.includes('..'))throw new Error('Unexpected path');
   try{return await route.fulfill({body:await fs.readFile(path.join(root,name)),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png'});}catch{return route.fulfill({status:404});}
  }
  if(url.pathname==='/dashboard/games/7/screenshot'){
   calls.push({method:request.method(),headers:request.headers()});
   if(request.method()==='POST'){assert.equal(request.headers()['x-csrf-token'],'isolated-csrf');current={state:'ready',automatic:true,image_url:'/game-thumb/fixture-game'};}
   return route.fulfill({json:current});
  }
  if(url.pathname.startsWith('/game-thumb/'))return route.fulfill({body:image,contentType:'image/png'});
  if(url.pathname==='/api/studio/state')return route.fulfill({json:state});
  if(url.pathname==='/api/studio/game/fixture-game')return route.fulfill({json:game});
  if(url.pathname==='/api/studio/dashboard')return route.fulfill({json:{games:[game]}});
  if(url.pathname==='/api/studio/my-recipes')return route.fulfill({json:{recipes:[]}});
  if(url.pathname==='/api/studio/creators/TeacherOne')return route.fulfill({json:portfolio});
  if(url.pathname==='/api/library/creators/TeacherOne'){
   publicCalls.push(request.headers());
   return route.fulfill({json:portfolio});
  }
  if(url.pathname==='/test')return route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/revival/styles.css"><script defer src="/static/revival/i18n.js"></script><script defer src="/static/revival/i18n-complete.js"></script><script defer src="/static/revival/automatic-screenshot.js"></script><script defer src="/static/revival/lessons.js"></script><script defer src="/static/revival/collections.js"></script><script defer src="/static/revival/app.js"></script></head><body><div id="cbg-config" data-surface="portal" data-portal="http://classboard.test" data-view="${view}" data-language="en" data-id="${saved?'fixture-game':''}" data-auto-screenshots-enabled="${enabled?'1':'0'}"></div><header id="header"></header><main id="main"></main><footer id="footer"></footer><dialog id="share-dialog"></dialog><dialog id="delete-dialog"></dialog><div id="toast"></div></body></html>`});
  return route.fulfill({status:404});
 });
 await page.goto('http://classboard.test/test');
 await page.locator(({publish:'[data-form="publish"]',dashboard:'.studio-profile-links',profile:'.creator-corner',success:'.success-card',creators:'.portfolio-intro'})[view]).waitFor();
 return {page,context,calls,publicCalls,user,setStatus:value=>{current=value;}};
}
async function check(name,run){await run();console.log('PASS '+name);}
try{
 await check('capture completion, language switch and custom selection preserve unsaved form',async()=>{
  const f=await fixture();const {page}=f;
  await page.waitForFunction(()=>document.querySelector('[data-thumbnail-status]').textContent.includes('queued'));
  await page.locator('#title').fill('Unsaved teacher title');
  await page.locator('#thumbnail').setInputFiles({name:'my-game.png',mimeType:'image/png',buffer:image});
  const blob=await page.locator('#live-card .thumb img').getAttribute('src');assert.ok(blob.startsWith('blob:'));
  f.setStatus({state:'ready',automatic:true,image_url:'/game-thumb/fixture-game'});
  await page.locator('[data-language="zh-TW"]').last().click();
  await page.waitForTimeout(3300);
  assert.equal(await page.locator('#title').inputValue(),'Unsaved teacher title');
  assert.equal(await page.locator('#thumbnail').evaluate(el=>el.files[0].name),'my-game.png');
  assert.equal(await page.locator('#live-card .thumb img').getAttribute('src'),blob);
  assert.equal(await page.locator('[data-thumbnail-status] [data-t]').getAttribute('data-t'),'Screenshot selected. Save your creation to use it on its card.');
  assert.ok(!(await page.locator('[data-thumbnail-status]').innerText()).includes('Screenshot selected'));
  await page.locator('#thumbnail').setInputFiles([]);
  assert.ok((await page.locator('#live-card .thumb img').getAttribute('src')).includes('/game-thumb/fixture-game?preview='));
  assert.equal(await page.locator('#title').inputValue(),'Unsaved teacher title');
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.locator('[data-cover-image]').evaluate(el=>el.getBoundingClientRect().right<=innerWidth));
  await f.context.close();
 });
 await check('failed captures retry with CSRF and ready custom status hides retry',async()=>{
  const f=await fixture({status:{state:'failed'}});const {page}=f;
  await page.locator('[data-thumbnail-retry]').waitFor({state:'visible'});
  await page.locator('[data-thumbnail-retry]').click();
  await page.waitForFunction(()=>document.querySelector('[data-thumbnail-status]').textContent.includes('ready'));
  assert.equal(f.calls.filter(call=>call.method==='POST').length,1);
  assert.equal(await page.locator('[data-thumbnail-retry]').isVisible(),false);
  await f.context.close();
  const chosen=await fixture({status:{state:'ready',automatic:false,image_url:'/game-thumb/fixture-game'}});
  await chosen.page.waitForFunction(()=>document.querySelector('[data-thumbnail-status]').textContent.includes('chosen screenshot is saved'));
  assert.equal(await chosen.page.locator('[data-thumbnail-retry]').isVisible(),false);
  await chosen.context.close();
 });
 await check('unsaved or disabled uploads do not claim an active job or request capture',async()=>{
  for(const enabled of [false,true]){
   const f=await fixture({saved:false,enabled});
   const copy=await f.page.locator('[data-thumbnail-status]').innerText();
   assert.ok(copy.includes(enabled?'After you save':'currently unavailable'));
   assert.equal(f.calls.length,0);
   await f.context.close();
  }
  const f=await fixture({enabled:false,status:{state:'unavailable'}});
  await f.page.waitForFunction(()=>document.querySelector('[data-thumbnail-status]').textContent.includes('temporarily unavailable'));
  assert.equal(await f.page.locator('[data-thumbnail-retry]').isVisible(),false);
  await f.context.close();
 });
 await check('profile links obey backend activation/collisions and language keeps portal actions',async()=>{
  for(const short of [false,true]){
   const f=await fixture({view:'dashboard',short});const {page}=f;
   const profile=page.locator('.studio-profile-links a').first();
   let link=new URL(await profile.getAttribute('href'));
   assert.equal(link.origin,short?'https://classboardgames.com':'http://classboard.test');
   assert.equal(link.pathname,short?'/teacherone':'/teachers/TeacherOne');assert.equal(link.searchParams.get('visitor'),'1');
   await page.locator('[data-language="zh-TW"]').last().click();
   link=new URL(await profile.getAttribute('href'));assert.equal(link.searchParams.get('lang'),'zh-TW');
   assert.equal(new URL(await page.locator('.studio-profile-links a').last().getAttribute('href'),'http://classboard.test').pathname,'/settings/profile');
   await f.context.close();
  }
 });
 await check('studio portfolio shares the authoritative public address without visitor/search/language parameters',async()=>{
  for(const short of [false,true]){
   const f=await fixture({view:'dashboard',short});const {page}=f;
   await page.goto('http://classboard.test/test?lang=ru&visitor=1&q=private-draft&tab=recipes');
   const opener=page.locator('.studio-portfolio-address [data-action="share-profile"]');
   await opener.click();const dialog=page.locator('#share-dialog');
   await dialog.waitFor({state:'visible'});
   const expected=f.user.public_profile_url;
   assert.equal(await dialog.locator('#portfolio-link').inputValue(),expected);
   assert.equal(f.publicCalls.length,1);
   assert.equal(f.publicCalls[0].cookie,undefined,'share fetch uses the stateless public library');
   const links=await dialog.locator('.portfolio-share-choice').evaluateAll(elements=>elements.map(el=>el.href));
   assert.equal(new URL(links[0]).searchParams.get('url'),expected);
   assert.ok(new URL(links[1]).searchParams.get('text').endsWith('\n'+expected));
   assert.equal(new URL(links[2]).searchParams.get('u'),expected);
   assert.ok(new URL(links[3]).searchParams.get('body').endsWith('\n'+expected));
   assert.ok(!links.some(link=>link.includes('private-draft')||link.includes('visitor%3D')||link.includes('lang%3D')));
   await dialog.locator('[data-action="copy-profile"]').click();
   assert.equal(await page.evaluate(()=>window.fixtureClipboard),expected);
   await dialog.locator('[data-action="native-profile-share"]').click();
   assert.equal(await page.evaluate(()=>window.fixtureNativeShare.url),expected);
   assert.equal(await dialog.locator('#portfolio-share-qr').getAttribute('aria-label'),'QR-код');
   assert.ok(await dialog.locator('#portfolio-share-qr').evaluate(canvas=>canvas.width>100));
   await page.setViewportSize({width:390,height:844});
   assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth&&document.documentElement.scrollWidth<=innerWidth));
   await dialog.locator('.close-dialog').press('Escape');
   assert.equal(await dialog.isVisible(),false);
   await page.locator('[data-action="share-profile"]:focus').waitFor({state:'visible'});
   assert.ok(await opener.evaluate(el=>el===document.activeElement));
   await f.context.close();
  }
 });
 await check('portfolio buttons and tag labels meet text contrast in all five presets and both site themes',async()=>{
  for(const siteTheme of ['light','dark'])for(const accent of ['#67c9c2','#18324a','#467c72','#8064aa','#c56849','#ddae57']){
   const f=await fixture({view:'profile',siteTheme,accent});
   const contrasts=await f.page.locator('.creator-corner').evaluate(root=>{
    const rgb=colour=>{
     const canvas=document.createElement('canvas');canvas.width=canvas.height=1;const ctx=canvas.getContext('2d');
     ctx.fillStyle=colour;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3);
    };
    const lum=colour=>rgb(colour).map(c=>c/255).map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4).reduce((s,c,i)=>s+c*[.2126,.7152,.0722][i],0);
    return ['[data-action="share-profile"]','.tag.blue'].map(selector=>{
     const style=getComputedStyle(root.querySelector(selector));const a=lum(style.color),b=lum(style.backgroundColor);
     return {selector,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),text:style.color,background:style.backgroundColor};
    });
   });
   for(const result of contrasts)assert.ok(result.ratio>=4.5,JSON.stringify({siteTheme,accent,...result}));
   console.log(JSON.stringify({siteTheme,accent,contrasts}));
   await f.context.close();
  }
 });
 await check('publication introduces the clean portfolio address once per account, with copy/share/view and no draft card',async()=>{
  const f=await fixture({view:'success'});const {page}=f;
  assert.equal(await page.locator('.portfolio-ready h2').innerText(),'Your teaching portfolio is ready');
  assert.equal(await page.locator('.portfolio-ready .portfolio-address').innerText(),'classboardgames.com/teacherone');
  const view=new URL(await page.locator('.portfolio-ready-view').getAttribute('href'));
  assert.equal(view.pathname,'/teacherone');assert.equal(view.searchParams.get('visitor'),'1');
  await page.locator('.portfolio-ready [data-action="copy-profile"]').click();
  assert.equal(await page.evaluate(()=>window.fixtureClipboard),f.user.public_profile_url);
  await page.locator('.portfolio-ready [data-action="share-profile"]').click();
  assert.equal(await page.locator('#portfolio-link').inputValue(),f.user.public_profile_url);
  await page.locator('#share-dialog .close-dialog').press('Escape');
  await page.reload();await page.locator('.portfolio-ready.is-compact').waitFor();
  assert.equal(await page.locator('.portfolio-ready h2').count(),0);
  for(const language of ['en','zh-TW','zh-Hans','es','ru','vi','th','ms-MY','ko','ja']){
   await page.locator(`[data-language="${language}"]`).last().click();
   const intro=page.locator('.portfolio-ready-intro');
   assert.equal(await intro.locator('[data-t]').getAttribute('data-t'),'In your teaching portfolio');
   if(language!=='en')assert.notEqual(await intro.innerText(),'In your teaching portfolio');
   assert.equal(await page.locator('.portfolio-ready .portfolio-address').innerText(),'classboardgames.com/teacherone');
  }
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await f.context.close();
  for(const options of [{gameStatus:'draft'},{owned:false}]){
   const hidden=await fixture({view:'success',...options});
   assert.equal(await hidden.page.locator('.portfolio-ready').count(),0);
   await hidden.context.close();
  }
 });
 await check('studio exposes the canonical address, and portfolio board is capped only on desktop',async()=>{
  const studio=await fixture({view:'dashboard',short:false});
  await studio.page.locator('.studio-portfolio-address [data-action="copy-profile"]').click();
  assert.equal(await studio.page.evaluate(()=>window.fixtureClipboard),studio.user.public_profile_url);
  assert.equal(await studio.page.locator('.studio-portfolio-address .portfolio-address').innerText(),'classboard.test/teachers/TeacherOne');
  assert.equal(await studio.page.locator('.studio-profile-links a').first().innerText(),'View my portfolio');
  assert.equal(await studio.page.locator('.studio-profile-links a').last().innerText(),'Personalise my portfolio');
  await studio.context.close();
  for(const coverMode of ['board','photo']){
   const f=await fixture({view:'profile',coverMode});
   for(const width of [390,768,1024,1280,1920,2560]){
    await f.page.setViewportSize({width,height:900});
    const shape=await f.page.locator('.creator-corner>.digital-board').evaluate(board=>({
     height:board.getBoundingClientRect().height,max:getComputedStyle(board).maxHeight,
     screenMax:getComputedStyle(board.querySelector('.digital-board-screen')).maxHeight,
     overflow:document.documentElement.scrollWidth>innerWidth,
     textFits:!board.querySelector('.classroom-board-surface')||board.querySelector('.classroom-board-surface').scrollHeight<=board.querySelector('.digital-board-screen').clientHeight
    }));
    assert.equal(shape.overflow,false,JSON.stringify({width,coverMode,shape}));
    if(width>=1024){assert.ok(shape.height<=300.5,JSON.stringify({width,coverMode,shape}));assert.ok(shape.textFits);}
    else assert.equal(shape.max,'none','phone/tablet board retains its previous natural height');
   }
   assert.equal(await f.page.locator('.corner-identity .kicker').textContent(),'Teaching portfolio');
   await f.context.close();
  }
 });
 assert.deepEqual(failures,[]);
}finally{await browser.close();}
