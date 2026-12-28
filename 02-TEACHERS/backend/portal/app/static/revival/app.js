'use strict';
(() => {
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
// D101: a game on our servers may use its own Submit buttons (its own pages send no form anywhere: form-action
// 'none'; the site's pages refuse every frame unless they name their framers themselves); a page from another site
// keeps the stricter box. The play page's frame decides; only these two boxes exist.
const HOSTED_BOX='allow-scripts allow-pointer-lock allow-forms',OTHER_SITE_BOX='allow-scripts allow-pointer-lock';
const gameBox=source=>source.getAttribute('sandbox')===HOSTED_BOX?HOSTED_BOX:OTHER_SITE_BOX;
// The frame a game plays in. A game of another website that plays inside comes in a page of ours that holds nothing but
// that website's own closed frame (/games/<slug>/inside), so the frame around it needs no box.
function gameFrame(source,title){
 const frame=document.createElement('iframe'),inside=source.hasAttribute('data-inside');
 frame.title=title;frame.allow=inside?'autoplay; fullscreen; gamepad':'fullscreen';frame.referrerPolicy='no-referrer';
 if(!inside)frame.sandbox=gameBox(source);
 return frame;
}
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const configElement=document.getElementById('cbg-config');
const cfg={...(configElement?.dataset||{})};
cfg.initial=Object.fromEntries(['view','language','id','creator','category'].filter(k=>cfg[k]).map(k=>[k,cfg[k]]));
const cleanInstance=cfg.cleanInstance==='1';
// The owner's Choice A (28 Nov 2026): while sign-up is closed, a visitor is not asked to publish, share a prompt or
// make an account; a signed-in teacher keeps every way in. The server's own pages follow the same rule.
const signupClosed=cfg.signup==='closed';
// D87: on Teachers.games the Lessons (Knowledge Chips) and the Game Party belong to ClassboardGames.com.
const lessonsOpen=cfg.lessons!=='0',gameParty=cfg.gameParty!=='0';
// A tool can post a teacher's games by itself (3.5.4): /settings/connections says how. Off unless the server says so.
const connectorOpen=cfg.connector==='1';
const onMain=cfg.surface==='main';
const portal=cfg.portal||location.origin;
const initial=cfg.initial||{};
const base=cfg.base||'';
const profileUrls=new Map();
let screenshotController=null;
function visitorShut(){return signupClosed&&!state.user;}
function rememberProfileUrls(value){
 if(!value||typeof value!=='object')return;
 if(value.username&&(value.public_profile_url||value.creator_profile_url))profileUrls.set(value.username,value.public_profile_url||value.creator_profile_url);
 Object.values(value).forEach(child=>{if(child&&typeof child==='object')rememberProfileUrls(child);});
}
if(cfg.creator&&cfg.profileUrl)profileUrls.set(cfg.creator,cfg.profileUrl);
const readPref = (key,fallback) => { try{return localStorage.getItem('cbg-'+key)||fallback;}catch{return fallback;} };
const savePref = (key,value) => { try{localStorage.setItem('cbg-'+key,value);}catch{} };
let boardView=!onMain&&readPref('board-view','')==='1';
function markBoardView(){if(boardView)document.documentElement.dataset.boardView='';else delete document.documentElement.dataset.boardView;}
markBoardView();
let language=new URLSearchParams(location.search).get('lang')||initial.language||readPref('language','en'), theme=readPref('theme','light'), state={}, currentGame=null, currentRatings=null, currentRecipe=null, currentProfile=null, pageVersion=0, toastTimer, currentComments=null;
if(!CBGLocales.some(l=>l[0]===language)) language=window.CBGChooseLanguage?initial.language:'en';
const paperLabels=JSON.parse(document.getElementById('paper-labels')?.textContent||'{}');
const text = (key,params={}) => {
 const label=paperLabels[key]?.[language];
 return typeof label==='string'?label.replace(/\{(count|total)\}/g,(match,token)=>params[token]??match):CBGI18n.translate(key,params,language);
};
const T = (key,params={}) => `<span data-t="${esc(key)}"${Object.keys(params).length?` data-params="${esc(JSON.stringify(params))}"`:''}>${esc(text(key,params))}</span>`;
const A = (key,params={}) => `data-a="${esc(key)}" data-ap="${esc(JSON.stringify(params))}" aria-label="${esc(text(key,params))}"`;
const option = (value,label,selected=false,params={}) => `<option value="${esc(value)}" data-t="${esc(label)}" data-params="${esc(JSON.stringify(params))}" ${selected?'selected':''}>${esc(text(label,params))}</option>`;
const dateLabel = value => new Intl.DateTimeFormat(CBGI18n.locale(language),{year:'numeric',month:'long',day:'numeric'}).format(new Date(value+'T12:00:00'));
const paths = {
 pause:'<path d="M8 5v14M16 5v14"/>',
 paper:'<rect x="4" y="3" width="14" height="18" rx="2"/><path d="M2 7h4m-4 5h4m-4 5h4M9 8h5M9 12h3m-2 5 1-3 8-8 2 2-8 8-3 1Z"/>',
 whiteboard:'<path d="M2 4h20M4 4v12h16V4m-8-2v2M9 16l-3 5m9-5 3 5M7 12l3-3 2 2 4-4"/>',
 clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
 search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
 arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>', play:'<path d="m8 4 12 8-12 8Z"/>',
 users:'<circle cx="9" cy="8" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3M16 5a3 3 0 0 1 0 6m2 4a5 5 0 0 1 3 4v2"/>',
 board:'<rect x="3" y="3" width="18" height="13" rx="2"/><path d="M12 16v5m-5 0h10"/>',
 cartridge:'<path d="M5 3h14v13l-2 2v3H7v-3l-2-2Z"/><rect x="8.5" y="6" width="7" height="6" rx="1"/><path d="M10 18v3m4-3v3"/>',
 lock:'<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',shield:'<path d="M12 3 5 6v5c0 4.6 3 8.4 7 10 4-1.6 7-5.4 7-10V6Z"/><path d="m9 12 2 2 4-4"/>',
 door:'<path d="M5 21V10a7 7 0 0 1 14 0v11M3 21h18"/><path d="m10 10 5 3-5 3Z"/>',
 camera:'<path d="M4 8h3.5l2-3h5l2 3H20v11H4Z"/><circle cx="12" cy="13" r="3.5"/>',
 chat:'<path d="M4 5h16v11H10l-5 4v-4H4Z"/><path d="M8 9.5h8M8 12.5h5"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/>',
 moon:'<path d="M20 14a8.5 8.5 0 0 1-10-10 8.5 8.5 0 1 0 10 10Z"/>',
 menu:'<path d="M4 6h16M4 12h16M4 18h16"/>',launch:'<path d="M7 17 17 7M8.5 7H17v8.5"/>',chevron:'<path d="m6 9 6 6 6-6"/>',
 plus:'<path d="M12 5v14M5 12h14"/>',check:'<path d="m5 12 4 4L19 6"/>',
 code:'<path d="m8 5-6 7 6 7m8-14 6 7-6 7M14 3l-4 18"/>',link:'<path d="m10 13 4-4M8 16l-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m2 10a4 4 0 0 0 6 0l5-5a4 4 0 0 0-6-6l-2 2" transform="translate(1 0) scale(.9)"/>',
 file:'<path d="M14 2H5v20h14V7Z M14 2v6h5M8 13h8m-8 4h8"/>',folder:'<path d="M3 20V4h7l2 3h9v13Z"/>',
 spark:'<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5Z"/>',
 trophy:'<path d="M7 3h10v7a5 5 0 0 1-10 0ZM7 5H3v3a4 4 0 0 0 4 4m10-7h4v3a4 4 0 0 1-4 4M12 15v5m-5 1h10"/>',
 share:'<circle cx="18" cy="4" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="20" r="3"/><path d="m9 10 6-4M9 14l6 4"/>',
 copy:'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V3H3v13h5"/>',
 expand:'<path d="M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6"/>',download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
 close:'<path d="m6 6 12 12M6 18 18 6"/>',move:'<circle cx="14" cy="4.5" r="2"/><path d="M6 12.5 9.5 9l4 1 2 4 3 1M10 21l2.2-5-3-3.2L11 9M13.5 14.5l1 4 3.5 2.5"/>',shuffle:'<path d="M3 5h3l12 14h3m-4-4 4 4-4 4M3 19h3l12-14h3m-4-4 4 4-4 4"/>',
 mail:'<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m3.6 7.2 8.4 6 8.4-6"/>',
 qr:'<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.3"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1.3"/><rect x="3.5" y="14" width="6.5" height="6.5" rx="1.3"/><path d="M14 14h2.6v2.6M20.5 14v.01M14 20.5h.01M17.4 20.5h3.1v-3.1"/>',
 book:'<path d="M12 5C8 2 4 2 2 3v16c4-1 7 0 10 2 3-2 6-3 10-2V3c-2-1-6-1-10 2Zm0 0v16"/>',
 bag:'<path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7"/><path d="M5.5 7h13A1.5 1.5 0 0 1 20 8.5v9.2a2.3 2.3 0 0 1-2.3 2.3H6.3A2.3 2.3 0 0 1 4 17.7V8.5A1.5 1.5 0 0 1 5.5 7Z"/><path d="M4 9.5v1.3A3.2 3.2 0 0 0 7.2 14h9.6a3.2 3.2 0 0 0 3.2-3.2V9.5"/><path d="M8.5 12v4.3M15.5 12v4.3"/>',
 user:'<circle cx="12" cy="8.2" r="3.7"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/>',
 logout:'<path d="M9 4H3v16h6M8 12h13m-5-5 5 5-5 5"/>',trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>'
};
const icon = name => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${paths[name]||paths.spark}</svg>`;
function url(view='home', args={}){
 const values={...args};let path;
 const id=values.id,creator=values.creator;delete values.id;delete values.creator;delete values.view;
 switch(view){
 case 'home':path='/';break;case 'games':path='/games';break;
 case 'paper':path='/games';values.type='paper';break;
 case 'game':path='/games/'+encodeURIComponent(id);break;
 case 'publish':path=id?'/edit/'+encodeURIComponent(id):'/dashboard/games/new';break;
 case 'dashboard':path='/dashboard/games';break;case 'success':path='/published/'+encodeURIComponent(id);break;
 case 'lessons':path='/lessons';break;case 'lesson-play':path='/lessons/play';break;case 'class-cup':path='/class-cup';break;
 case 'folders':path='/dashboard/folders';break;case 'my-lessons':path='/dashboard/lessons';break;case 'lesson-editor':path='/dashboard/lessons/edit';break;case 'lesson-edit':path='/dashboard/lessons/'+encodeURIComponent(id);break;case 'collections':path='/collections';break;case 'collection':path='/collections/'+encodeURIComponent(id);break;
 case 'recipes':path='/recipes';break;case 'recipe':path='/recipes/'+encodeURIComponent(id);break;
 case 'share-recipe':path=id?'/recipes/'+encodeURIComponent(id)+'/edit':'/recipes/new';break;
 case 'make-game':path='/make-a-game';break;case 'make-lesson':path='/make-a-lesson';break;case 'creators':path='/for-creators';break;case 'how':path='/how-it-works';break;case 'school-it':path='/school-it';break;
 case 'profile':{const username=creator||state.user?.username||'';const saved=profileUrls.get(username);if(saved){const target=new URL(saved,portal);Object.entries({...values,lang:language}).forEach(([key,value])=>target.searchParams.set(key,value));return target.href;}path='/teachers/'+encodeURIComponent(username);break;}
 case 'profile-edit':path='/settings/profile';break;default:path='/';
 }
 values.lang=language;
 const prefix=onMain&&!['home','creators','how','make-game'].includes(view)?portal:base;
 return prefix+path+'?'+new URLSearchParams(values);
}
function pageParams(){const p=new URLSearchParams(location.search);for(const [key,value] of Object.entries(initial))if(key!=='language')p.set(key,value);return p;}
function publicLink(view,args){const u=new URL(url(view,args),location.origin);u.searchParams.delete('lang');return u.href;}
function loginPanel(){return pageTop('Sign in')+`<section class="section"><div class="wrap panel login-panel"><h2>${T('Welcome back')}</h2><div class="row"><a class="btn btn-primary" href="${esc(portal+'/login?next='+encodeURIComponent(location.pathname)+'&lang='+language)}">${T('Sign in')}</a>${signupClosed?'':`<a class="btn btn-outline" href="${esc(portal+'/register?lang='+language)}">${T('Create account')}</a>`}</div></div></section>`;}
const link = (view,label,cls='',args={})=>`<a data-nav class="${cls}" href="${esc(url(view,args))}">${T(label)}</a>`;
function brand(){return `<a data-nav class="brand teachers-brand" href="${url('home')}" ${A('Teachers.games home')}><img class="teachers-logo" src="${base}/static/revival/assets/teachers-games-logo-side.svg" width="140" height="46" alt=""><img class="teachers-logo teachers-logo-dark" src="${base}/static/revival/assets/teachers-games-logo-side-dark.svg" width="140" height="46" alt=""></a>`;}
function glyph(){return "<svg class=\"lang-mark\" viewBox=\"0 0 59.2 22\" aria-hidden=\"true\" focusable=\"false\">\n  <path class=\"lm-a\" d=\"M3.8 18 10 2.6l6.2 15.4M5.9 12.9h8.2\"/>\n  <path class=\"lm-zh\" transform=\"translate(-4.2 0)\" d=\"M28.2273 6.1582H37.7649V7.6029H28.2273ZM35.1028 5.246 36.0082 4.3426Q36.4397 4.5519 36.9121 4.8561Q37.3844 5.1603 37.6334 5.4418L36.6879 6.4232Q36.439 6.138 35.9866 5.8052Q35.5343 5.4723 35.1028 5.246ZM35.8099 8.0747 37.3882 8.3912Q36.751 10.656 35.5365 12.3782Q34.3221 14.1004 32.6429 15.1958Q32.5418 15.0376 32.3379 14.8022Q32.134 14.5668 31.9186 14.3295Q31.7032 14.0922 31.5279 13.9607Q33.1308 13.0481 34.2156 11.5404Q35.3004 10.0327 35.8099 8.0747ZM28.0331 12.6978Q28.9707 12.5954 30.2457 12.4389Q31.5207 12.2825 32.8747 12.1099L32.9223 13.4765Q31.6844 13.6683 30.4674 13.8505Q29.2504 14.0326 28.2177 14.1922ZM29.9788 9.4308V10.5285H31.1231V9.4308ZM28.6639 8.3466H32.5049V11.6127H28.6639ZM32.813 4.6974H34.5115Q34.5646 6.2941 34.6974 7.7816Q34.8303 9.2691 35.0542 10.4667Q35.2782 11.6644 35.6036 12.4048Q35.9291 13.1453 36.3503 13.2481Q36.5061 13.2957 36.6001 12.8384Q36.6941 12.381 36.7567 11.6301Q36.9187 11.7883 37.1474 11.9847Q37.3762 12.1811 37.6202 12.347Q37.8642 12.5129 38.0261 12.6102Q37.832 14.1901 37.2031 14.7228Q36.5742 15.2554 35.7267 14.8589Q34.9148 14.6055 34.394 13.682Q33.8732 12.7584 33.5615 11.3607Q33.2499 9.9629 33.0799 8.2514Q32.9099 6.54 32.813 4.6974ZM25.6625 2.6H40.3375V18H38.3014V4.4454H27.6051V18H25.6625ZM26.8884 15.4379H39.4109V17.2833H26.8884Z\"/>\n  <path class=\"lm-ru\" transform=\"translate(-8.8 0)\" d=\"M53.2 2.6h9.8V15.2M53.2 2.6c0 6.6-.5 10.3-1.8 12.6M50.2 15.2h14M50.2 15.2v3.2M64.2 15.2v3.2\"/>\n</svg>\n";}
function languageMenu(){return `<details class="lang-menu"><summary aria-label="${esc(text('Language'))}" data-a="Language">${glyph()}</summary><div class="dropdown" role="radiogroup" data-a="Language" aria-label="${esc(text("Language"))}">${CBGLocales.map(([id,label,tag])=>`<button type="button" data-language="${id}" role="radio" aria-checked="${id===language}" lang="${tag}">${label}</button>`).join('')}</div></details>`;}
// Two sentences side by side: Mandarin and Japanese put no space after their full stop (。); other languages do.
function sentenceGap(){return ['zh-TW','zh-Hans','ja'].includes(language)?'':' ';}
// The same gap inside a page: applyLanguage() refreshes it with the words, so a switch without a reload keeps it right.
function gap(){return `<span data-gap>${sentenceGap()}</span>`;}
function themeButtons(){return ['light','dark','system'].map((id,n)=>`<button type="button" data-theme-choice="${id}" role="radio" aria-checked="${id===theme}">${icon(['sun','moon','board'][n])}${T(['Light','Dark','System'][n])}</button>`).join('');}
let fitRowsObserver=null;
function fitRows(grid){
 const style=getComputedStyle(grid),cards=$$('.gcard,.pop-tile',grid),columns=style.gridTemplateColumns.trim().split(/\s+/).length;
 let rows=Math.min(Number(grid.dataset.fitRows),Math.max(1,Math.floor(cards.length/columns)));
 const show=()=>cards.forEach((card,index)=>{card.hidden=index>=columns*rows;});
 show();
 // A panel of fixed height (Popular now beside the board) shows whole rows only: a row it would cut is left out.
 if(style.overflowY==='hidden')while(rows>1&&grid.scrollHeight>grid.clientHeight+1){rows--;show();}
}
function fitPageRows(){
 fitRowsObserver?.disconnect();
 const grids=$$('[data-fit-rows]');
 grids.forEach(fitRows);
 if(!grids.length)return;
 // Web fonts can arrive after the first fit and change how the words wrap.
 document.fonts?.ready?.then(()=>$$('[data-fit-rows]').forEach(fitRows));
 fitRowsObserver=new ResizeObserver(entries=>entries.forEach(entry=>fitRows(entry.target)));
 grids.forEach(grid=>fitRowsObserver.observe(grid));
}
async function loadMoreGames(button){
 const grid=$('#catalogue-games');if(!grid||button.disabled)return;
 const page=Number(button.dataset.nextPage),query=new URLSearchParams(button.dataset.query);
 const paper=cleanInstance&&query.get('type')==='paper';
 query.set('page',page);button.disabled=true;button.innerHTML=T(paper?'Loading activities…':'Loading games…');grid.setAttribute('aria-busy','true');
 try{
  const data=await api('catalogue?'+query),seen=new Set($$('.gcard',grid).map(card=>card.dataset.gameId));
  if(Number(data.page)>=page)grid.insertAdjacentHTML('beforeend',data.games.filter(game=>!seen.has(String(game.id))).map(card).join(''));
  $('#catalogue-count').innerHTML=T(paper?'Showing {count} of {total} activities':'Showing {count} of {total} games',{count:$$('.gcard',grid).length,total:data.total});
  button.dataset.nextPage=String(page+1);button.hidden=page>=data.pages||Number(data.page)<page;
  applyLanguage();if(button.hidden)$('#catalogue-count').focus({preventScroll:true});
 }catch{throw Error('Could not load more games. Try again.');}
 finally{button.disabled=false;button.innerHTML=T(paper?'Show more activities':'Show more games');grid.removeAttribute('aria-busy');}
}
const footerPhone=matchMedia('(max-width:600px)');
function footerGroup(title,links){return `<div class="footer-group"><b class="footer-group-title"><span class="footer-group-name">${T(title)}</span></b><div class="footer-group-links">${links}</div></div>`;}
function syncFooterGroups(){
 $$('#footer .footer-group').forEach(group=>{
  if((group.tagName==='DETAILS')===footerPhone.matches)return;
  const next=document.createElement(footerPhone.matches?'details':'div');next.className='footer-group';
  const title=document.createElement(footerPhone.matches?'summary':'b');title.className='footer-group-title';
  title.append($('.footer-group-name',group));
  if(footerPhone.matches)title.insertAdjacentHTML('beforeend','<span class="footer-chevron" aria-hidden="true">⌄</span>');
  next.append(title,$('.footer-group-links',group));group.replaceWith(next);
 });
}
footerPhone.addEventListener('change',syncFooterGroups);
function footerThemeButtons(){return ['light','dark','system'].map((id,n)=>`<button type="button" data-theme-choice="${id}" role="radio" aria-checked="${id===theme}" ${A(['Light','Dark','System'][n])} data-title="${['Light','Dark','System'][n]}" title="${esc(text(['Light','Dark','System'][n]))}">${icon(['sun','moon','board'][n])}</button>`).join('');}
function lessonLibraryLink(label=T('Lesson library'),className=''){if(cfg.lessonLibrary==='0')return '';return `<a class="${className}" href="${esc(portal+'/library?lang='+language)}">${label}</a>`;}
function footerMarkup(){
 const games=footerGroup('Games',link('games','Explore all games')+(cleanInstance?link('paper','Paper & Whiteboard Activities'):'')+link('collections','Curriculum collections')+lessonLibraryLink()+link('lessons','Build a playlist')+link('recipes','Game recipes')+link('make-game','Make a game')+link('how','How it works')+link('school-it','School IT and classroom setup'));
 const creators=footerGroup('For creators',(visitorShut()?'':link('publish','Publish a game'))+link('dashboard','My creations')+link('folders','My folders')+(visitorShut()?'':link('share-recipe','Share a prompt'))+link('creators','Founding creators')+`<a href="${portal}/publish-guide?lang=${language}">${T('Publish guide')}</a>`);
 const about=footerGroup('About',`<a href="https://classboardgames.com/?lang=${language}">ClassBoardGames.com</a><a href="${portal}/about?lang=${language}">${T('About the portal')}</a><a href="${portal}/community-guidelines?lang=${language}">${T('Community guidelines')}</a><a href="${portal}/terms?lang=${language}">${T('Terms')}</a><a href="${portal}/privacy?lang=${language}">${T('Privacy')}</a>${state.user?`<a href="${portal}/settings/security?lang=${language}">${T('Account security')}</a><button class="footer-signout" data-action="logout">${T('Sign out')}</button>`:`<a href="${portal}/login?lang=${language}">${T('Sign in')}</a>`}${state.user&&['admin','moderator'].includes(state.user.role)?`<a href="${portal}/admin?lang=${language}">${T('Admin')}</a>`:''}`);
 return `<div class="wrap"><div class="footer-top"><div class="footer-brand">${brand()}<p class="footer-description">${T('Whole-class games for your board.')}${gap()}${T('Made by teachers.')}</p></div><div class="footer-links">${games}${creators}${about}</div></div><div class="footer-bottom"><span class="copyright">© 2026 Teachers.games</span><div class="footer-languages" role="radiogroup" ${A('Languages')}>${glyph()}${CBGLocales.map(([id,label,tag])=>`<button type="button" data-language="${id}" role="radio" aria-checked="${id===language}" lang="${tag}">${label}</button>`).join('')}</div><div class="theme-segments footer-themes" role="radiogroup" ${A('Appearance')}>${footerThemeButtons()}</div></div></div>`;
}
document.addEventListener('keydown',event=>{
 const group=event.target.closest('#footer [role="radiogroup"]');if(!group||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
 const buttons=$$('button[role="radio"]',group),index=buttons.indexOf(event.target);if(index<0)return;
 event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(['ArrowRight','ArrowDown'].includes(event.key)?1:-1)+buttons.length)%buttons.length;
 buttons[next].focus();if(buttons[next].type!=="submit")buttons[next].click();
});
document.addEventListener('keydown',event=>{
 const group=event.target.closest('#header [role="radiogroup"]');if(!group||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
 const buttons=$$('button[role="radio"]',group),index=buttons.indexOf(event.target);if(index<0)return;
 event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(['ArrowRight','ArrowDown'].includes(event.key)?1:-1)+buttons.length)%buttons.length;
 // A language choice redraws the page and would take focus with it: arrows only move to it; Enter or Space picks.
 buttons[next].focus();if(buttons[next].type!=="submit"&&!buttons[next].dataset.language)buttons[next].click();
});

const TOP_SUBJECTS=['English / ESL','Mathematics','Phonics','Vocabulary','Mandarin'];
function paperUpload(cls=''){
 if(!cleanInstance||visitorShut())return '';
 return `<a class="${cls}" href="${esc((onMain?portal:base)+'/dashboard/activities/new?lang='+language)}">${cls?icon('plus'):''}${T('Upload an activity')}</a>`;
}
function gamesMenuLinks(){
 const chips=(name,items)=>`<div class="dp-chips">${items.map(value=>`<a data-nav class="chip" href="${esc(url('games',{[name]:value}))}">${name==='age'?ageLabel(value):T(value)}</a>`).join('')}</div>`;
 const ages=(state.ages||[]).slice(0,8);
 const filters=(key,name,items)=>`<details class="door-sub"><summary>${T(key)}${icon('chevron')}</summary>${items.length?chips(name,items):link('games','Browse by picture')}</details>`;
 return link('games','Browse by picture')+(cleanInstance?link('paper','Paper & Whiteboard Activities'):'')+filters('Browse by subject','subject',TOP_SUBJECTS)+filters('Browse by age','age',ages)
  +`<details class="door-sub"><summary>${T('Popular now')}${icon('chevron')}</summary><ol class="dp-chart" data-door-chart></ol></details>`
  +link('lessons','Build a Playlist')+(gameParty?link('class-cup','Game Party'):'');
}
// The owner's other site, for ready-made classroom games, and the schools that take part (owner, 22 Nov 2026).
// Names of sites and schools are not translated.
const SCHOOLS=[['Wellesley Portal','https://wellesley.classboardgames.com/']];
function classboardLinks(){
 const out=(label,href)=>`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(label)}${icon('arrow')}</a>`;
 return out('ClassBoardGames.com','https://classboardgames.com/?lang='+language)
  +`<details class="door-sub"><summary>${T('Participating schools')}${icon('chevron')}</summary><div class="dp-schools">${SCHOOLS.map(([name,href])=>out(name,href)).join('')}</div></details>`;
}
function classboardMenu(){
 return `<details class="door door-classboard"><summary><img src="${base}/static/img/brand-icon-clean-64.png" width="28" height="28" alt=""><span>ClassBoard Games</span></summary><div class="door-panel door-list">${classboardLinks()}</div></details>`;
}
// The top bar (owner, 22 Nov 2026): the logo with the games menu straight under it, Create Games, Full Curricula,
// the search, then board view, the satchel, the languages, the account and ClassBoard Games.
const wellNames={"es":"Pozo de Juegos","ja":"ゲームの井戸","ko":"게임 우물","ms-MY":"Telaga Permainan","ru":"Колодец игр","th":"บ่อน้ำแห่งเกม","vi":"Giếng Trò Chơi","zh-Hans":"游戏之井","zh-TW":"遊戲之井","en":"Game Well"};
function wellBrand(){
 const code=Object.hasOwn(wellNames,language)?language:'en';
 return {name:wellNames[code],href:base+'/game-well/?lang='+code,
   src:base+'/game-well/assets/brand/game-well'+(code==='en'?'':'-'+code)+'.svg'};
}
function shell(){
 const signedIn=Boolean(state.user);
 const curricula=link('collections','Find a full curriculum')+(cfg.lessonLibrary!=='0'?lessonLibraryLink():'')+(lessonsOpen?link('make-lesson','Build your own lesson'):'');
 const bench=cleanInstance&&!onMain?`<a class="ludusbench-nav" href="${esc(base+'/ludusbench?lang='+language)}"><img src="${esc(base+'/static/revival/assets/ludusbench.svg')}" width="28" height="22" alt="">LudusBench</a>`:'';
 const groups=[
  ['Games',gamesMenuLinks()],
  ['Create Games',link('make-game','Make a game')+bench+(visitorShut()?'':link('publish','Post your game')+paperUpload())+link('recipes','Game recipes')+link('creators','For creators')],
  ['Full curricula',curricula]
 ];
 const mark=wellBrand();
 const gameWell=cleanInstance&&!onMain?`<a class="game-well-link" href="${mark.href}" title="${esc(mark.name)}"><img src="${mark.src}" width="115" height="32" alt="${esc(mark.name)}"></a>`:'';
 const doors=groups.map(([title,items],n)=>`<details class="door${n?'':' door-browse'}"><summary${n?'':' '+A(title)}>${n?T(title):''}${icon('chevron')}</summary><div class="door-panel door-list">${items}</div></details>${n?'':gameWell}`).join('');
 const search=`<form class="top-search" data-form="search" role="search">${icon('search')}<input type="search" name="q" autocomplete="off" spellcheck="false" enterkeyhint="search" role="combobox" aria-autocomplete="list" aria-haspopup="dialog" aria-expanded="false" aria-controls="top-suggest" data-a="Find a game about…" aria-label="${esc(text('Find a game about…'))}" data-p="Find a game about…" placeholder="${esc(text('Find a game about…'))}"><button class="btn btn-blue" type="submit" ${A('Find games')}>${icon('search')}${T('Find games')}</button><button class="top-search-close" type="button" data-action="close-search" ${A('Close search')}>${icon('close')}</button><div class="top-suggest" id="top-suggest" role="dialog" data-a="Find games" aria-label="${esc(text('Find games'))}" hidden></div></form>`;
 const accountItems=signedIn?`<div class="ap-head">${creatorAvatar(state.user)}<span><b>${esc(state.user.display_name||state.user.username)}</b><small>@${esc(state.user.username)}</small></span></div>${link('profile','View my portfolio','',{creator:state.user.username})}${link('dashboard','My creations')}${link('folders','My folders')}${lessonsOpen?link('my-lessons','My lessons'):''}${link('lessons','Build a playlist')}${link('profile-edit','Personalise my portfolio')}${connectorOpen?`<a href="${esc(portal+'/settings/connections?lang='+language)}">${T('Connected tools')}</a>`:''}<a href="${esc(portal+'/settings/security?lang='+language)}">${T('Account security')}</a>`:`<a class="btn btn-blue" href="${esc(portal+'/login?lang='+language)}">${T('Sign in')}</a>${signupClosed?'':`<a href="${esc(portal+'/register?lang='+language)}">${T('Create account')}</a>`}`;
 // Signed out it says "Sign in"; signed in it is the teacher's own picture with a green tick.
 const accountMenu=`<details class="account-menu${signedIn?' is-signed-in':''}"><summary data-a="${signedIn?'Account':'Sign in'}" aria-label="${esc(text(signedIn?'Account':'Sign in'))}">${signedIn?creatorAvatar(state.user)+'<i class="account-tick" aria-hidden="true"></i>':icon('user')+`<span class="account-word">${T('Sign in')}</span>`}</summary><div class="account-panel">${accountItems}<div class="ap-theme" role="radiogroup" data-a="Appearance" aria-label="${esc(text('Appearance'))}"><small>${T('Appearance')}</small><div>${themeButtons()}</div></div>${signedIn?`<button type="button" class="ap-signout" data-action="logout">${icon('logout')}${T('Sign out')}</button>`:''}</div></details>`;
 const mobileMenu=`<details class="mobile-menu"><summary aria-label="${esc(text('Menu'))}" data-a="Menu">${icon('menu')}</summary><nav class="dropdown">${groups.map(([title,items])=>`<div class="mm-group"><details><summary>${T(title)}${icon('chevron')}</summary><div>${items}</div></details></div>`).join('')}<div class="mm-group mm-classboard"><details><summary>ClassBoard Games${icon('chevron')}</summary><div>${classboardLinks()}</div></details></div></nav></details>`;
 $('#header').classList?.remove('has-header-signout');
 // The server draws the bar first and this replaces it once the account is known: a word typed into the search
 // box in between is carried over, with the cursor, and its suggestions follow.
 const typedBox=$('#header .top-search input'),typed=typedBox?.value||'',typing=Boolean(typed)&&document.activeElement===typedBox;
 // The staff links come from the authenticated server response. Keep the same translated
 // links directly below the account name when the studio redraws the menu.
 const staffLinks=cleanInstance&&!onMain&&['admin','moderator'].includes(state.user?.role)
  ? $('#header .account-panel .staff-nav') : null;
 $('#header').innerHTML=`<div class="wrap header-inner">${brand()}<nav class="top-doors" data-a="Primary navigation" aria-label="${esc(text("Primary navigation"))}">${doors}</nav>${gameWell}${search}<div class="utilities"><button type="button" class="top-search-open" data-action="open-search" aria-expanded="false" aria-controls="top-suggest" data-a="Find games" aria-label="${esc(text('Find games'))}">${icon('search')}</button>${teamsMenu()}${boardSwitch()}${onMain?'':bagMenu()}${languageMenu()}${accountMenu}${classboardMenu()}${mobileMenu}</div></div><div class="team-strip" data-team-strip></div><p class="sr-only" role="status" data-team-said></p>`;
 if(staffLinks)$('#header .account-panel .ap-head')?.after(staffLinks);
 if(typed){const box=$('#header .top-search input');if(box){box.value=typed;if(typing)box.focus?.();}}
 $('#footer').innerHTML=footerMarkup();syncFooterGroups();
 initTopBar();renderBag();paintTeams();
 if(typing)showSuggest();
 applyLanguage(); applyTheme();
}
// Board view (the owner's proposal, 7 Nov 2026): one switch turns the site into a classroom display, with big
// tiles and the grown-up links hidden. It is offered, never switched on by itself; this device remembers it.
// Screens narrower than 1024 px keep the desk layout.
function boardWide(){return boardView&&matchMedia('(min-width:1024px)').matches;}
function boardSwitch(){
 if(onMain)return '';
 return `<button type="button" class="board-view-switch" data-action="board-view-toggle" aria-pressed="${boardView}" data-a="Board view" aria-label="${esc(text('Board view'))}">${icon('board')}</button><button type="button" class="board-view-exit" data-action="board-view-exit">${icon('close')}${T('Exit board view')}</button>`;
}
async function setBoardView(on){
 boardView=Boolean(on);savePref('board-view',boardView?'1':'');savePref('board-offer','1');
 markBoardView();paintTeams();
 $$('[data-action="board-view-toggle"]').forEach(button=>button.setAttribute('aria-pressed',String(boardView)));
 if(!cfg.nativeHeader&&document.body.dataset.view==='home')await render();
 $(boardView?'.board-view-exit':'.board-view-switch')?.focus();
}
// Large touch screens are asked once. Touch laptops answer yes too, so it is only ever a question.
function boardOffer(){
 if(boardView||readPref('board-offer','')||!matchMedia('(min-width:1280px)').matches||!(navigator.maxTouchPoints>0||matchMedia('(any-pointer:coarse)').matches))return '';
 return `<div class="board-offer" role="group" ${A('Board view')}><div class="wrap"><p>${icon('board')}<span>${T('Showing this on a classroom board?')}</span></p><button type="button" class="btn btn-primary btn-small" data-action="board-view-on">${T('Turn on board view')}</button><button type="button" class="btn btn-ghost btn-small" data-action="board-offer-later">${T('Not now')}</button></div></div>`;
}
// The home page on the board: subject tabs, then today's game at double width and big game tiles.
function boardHome(games){
 return `<section class="board-home"><div class="wrap"><div class="board-tabs" role="group" ${A('Subject')}>${['',...TOP_SUBJECTS].map((s,i)=>`<button type="button" class="board-tab" data-action="board-subject" data-board-subject="${esc(s)}" aria-pressed="${i===0}">${T(s||'All subjects')}</button>`).join('')}</div><div class="board-grid">${todayBoard(todaysGame(games))}<div class="board-tiles" data-board-tiles>${boardTiles(games)}</div></div></div></section>`;
}
function boardTiles(games){return games.length?games.slice(0,24).map(card).join(''):`<p class="board-empty">${T('No games found')}</p>`;}
let boardSubjectRun=0;
async function boardSubject(button){
 const tiles=$('[data-board-tiles]');if(!tiles)return;
 const run=++boardSubjectRun,subject=button.dataset.boardSubject||'',previous=$('.board-tab[aria-pressed="true"]');
 $$('.board-tab').forEach(tab=>tab.setAttribute('aria-pressed',String(tab===button)));
 const data=await api('catalogue?sort=newest'+(subject?'&subject='+encodeURIComponent(subject):'')).catch(()=>null);
 if(run!==boardSubjectRun||!tiles.isConnected)return;
 if(!data){$$('.board-tab').forEach(tab=>tab.setAttribute('aria-pressed',String(tab===previous)));toast('The request could not be completed. Please try again.');return;}
 rememberGames(data.games);tiles.innerHTML=boardTiles(data.games);
}
// Next class (the owner's proposal, 7 Nov 2026): a teacher links a folder to a class and its days once, on this
// board; the board's first tile then shows that class's next week, in the folder's teaching order. ‹ › step back
// or forward, and a week played on a class day moves on at the next class day. The week is remembered by its
// folder's id, so a changed folder never moves a class. Kept in this browser; only the week's title travels in
// the lesson's address.
const CLASSES_KEY='cbg-next-classes',CLASSES_MAX=12,HEX32=/^[0-9a-f]{32}$/;
let nextClassData=null,nextClassKey='';
function readClasses(){
 return storedList(CLASSES_KEY).filter(c=>c&&HEX32.test(c.folder||'')&&typeof c.name==='string'&&Array.isArray(c.days)).slice(0,CLASSES_MAX)
  .map(c=>({id:String(c.id||c.folder).replace(/[^a-z0-9-]/gi,'').slice(0,40)||c.folder,name:c.name.replace(/[\u0000-\u001f\u007f]/g,' ').trim().slice(0,40),folder:c.folder,
   folderTitle:String(c.folderTitle||'').replace(/[\u0000-\u001f\u007f]/g,' ').trim().slice(0,120),days:[...new Set(c.days.map(Number).filter(d=>Number.isInteger(d)&&d>=0&&d<=6))],
   time:/^([01]\d|2[0-3]):[0-5]\d$/.test(c.time||'')?c.time:'',week:Math.max(0,Math.floor(Number(c.week)||0)),weekId:HEX32.test(c.weekId||'')?c.weekId:'',
   played:/^\d{4}-\d{2}-\d{2}$/.test(c.played||'')?c.played:'',playedWeek:HEX32.test(c.playedWeek||'')?c.playedWeek:'',private:c.private===true}))
  .filter(c=>c.name&&c.days.length);
}
// Saved, then read back: false when this browser does not keep it (full or blocked storage).
function saveClasses(list){
 const kept=list.slice(0,CLASSES_MAX);storeList(CLASSES_KEY,kept);
 return JSON.stringify(storedList(CLASSES_KEY))===JSON.stringify(kept);
}
function localDay(date=new Date()){return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;}
// The class whose lesson comes next by this device's clock. A class without a time counts from the end of its
// day, so a timed class that day comes first; a timed class more than an hour past waits for its next day; once
// a later class today has started, the earlier ones step aside; and a class played today steps aside while
// another of today's classes is still to come.
function nextClass(list,now=new Date()){
 const today=localDay(now),slots=[];
 for(const c of list){
  for(let ahead=0;ahead<8;ahead++){
   const day=new Date(now.getFullYear(),now.getMonth(),now.getDate()+ahead);
   if(!c.days.includes(day.getDay()))continue;
   const [h,m]=(c.time||'23:59').split(':').map(Number),at=new Date(day.getFullYear(),day.getMonth(),day.getDate(),h,m);
   if(ahead===0&&c.time&&now-at>3600e3)continue;
   slots.push({c,at,today:ahead===0});
   break;
  }
 }
 const started=slots.filter(s=>s.today&&s.c.time&&s.at<=now).reduce((late,s)=>!late||s.at>late.at?s:late,null);
 let pool=started?slots.filter(s=>!(s.today&&s.c.time&&s.at<started.at)):slots;
 if(pool.some(s=>s.today&&s.c.played!==today))pool=pool.filter(s=>!(s.today&&s.c.played===today));
 return pool.reduce((best,s)=>!best||s.at<best.at?s:best,null);
}
// The class's week in the folder's list, found by its id (a changed folder never moves it; the position is only
// for classes saved before ids). A week played on an earlier day moves on once, unless the teacher has since
// stepped to another week. lost: the remembered week is no longer in the folder.
function classWeek(c,weeks,today=localDay()){
 const total=weeks.length;
 if(!total)return {index:0,moved:false,lost:false};
 let index=c.weekId?weeks.findIndex(w=>w.public_id===c.weekId):-1;
 const lost=Boolean(c.weekId)&&index<0;
 if(index<0)index=Math.min(c.week,total-1);
 const moved=!lost&&Boolean(c.played)&&c.played<today&&(!c.playedWeek||c.playedWeek===weeks[index].public_id)&&index<total-1;
 return {index:moved?index+1:index,moved,lost};
}
async function loadNextClass(){
 nextClassData=null;nextClassKey='';
 if(onMain)return;
 const next=nextClass(readClasses());if(!next)return;
 nextClassKey=next.c.id+'|'+localDay()+'|'+next.today;
 let failed=0;
 const folder=await api('collection-weeks/'+next.c.folder).catch(error=>{failed=error.status||1;return null;});
 const weeks=Array.isArray(folder?.weeks)?folder.weeks:null;
 let c=next.c,lost=false;
 if(weeks&&weeks.length){
  const found=classWeek(c,weeks);lost=found.lost;
  c={...c,week:found.index};
  // Moving on after a played day is saved, by the week's id. A shorter or emptied folder is never saved.
  if(found.moved)saveClasses(readClasses().map(item=>item.id===c.id?{...item,week:found.index,weekId:weeks[found.index].public_id,played:'',playedWeek:''}:item));
 }
 nextClassData={...next,c,weeks,lost,failed,folderTitle:folder?.title||next.c.folderTitle};
}
// A board left open: the tile follows the clock, another tab and the page coming back into view.
async function freshenNextClass(force=false){
 if(onMain||document.body.dataset.view!=='home')return;
 const next=nextClass(readClasses()),key=next?next.c.id+'|'+localDay()+'|'+next.today:'';
 if(!force&&key===nextClassKey)return;
 await loadNextClass();refreshReady();
}
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')freshenNextClass();});
addEventListener('pageshow',()=>freshenNextClass());
addEventListener('storage',event=>{if(event.key===CLASSES_KEY||event.key===null)freshenNextClass(true);});
// The main site's build draws pages without timers: the minute check runs only in a browser.
globalThis.setInterval?.(()=>freshenNextClass(),60000);
// A lesson's title: the week's own title (a class name stays on the board), cut at a word near 80 characters.
function weekTitle(title){
 const t=String(title||'');
 return t.length>80?t.slice(0,79).replace(/\s+\S*$/,'')+'…':t;
}
function nextClassBlock(data){
 if(!data)return '';
 const {c,at,weeks}=data,when=new Intl.DateTimeFormat(language,{weekday:'short',...(c.time?{hour:'numeric',minute:'2-digit'}:{})}).format(at);
 const head=`<h3><span class="nc-label">${T('Next class')}</span> ${esc(c.name)} · ${esc(when)}</h3>`;
 const edit=`<button type="button" class="nc-edit" data-action="class-edit" data-class="${esc(c.id)}">${T('Edit class')}</button>`;
 if(!weeks||!weeks.length){
  const signIn=!weeks&&c.private&&!state.user;
  const why=signIn?`${T('Sign in to open this private folder.')} <a class="text-link" href="${esc(signInHref({}))}">${T('Sign in')}</a>`:T(weeks?'This folder has no games yet.':'This folder could not be opened.');
  return `<section class="ready-block next-class" data-class="${esc(c.id)}">${head}<p class="nc-week">${why}</p><div class="nc-row">${edit}</div></section>`;
 }
 const index=Math.min(c.week,weeks.length-1),week=weeks[index];
 const href=url('lesson-play',{games:week.games.map(g=>g.slug).join(','),title:weekTitle(week.title)});
 const played=data.today&&c.played===localDay()&&(c.playedWeek?c.playedWeek===week.public_id:c.week===index);
 return `<section class="ready-block next-class" data-class="${esc(c.id)}">${head}<p class="nc-week">${esc([...week.path,week.title].join(' · '))} · ${T('{count} games',{count:week.games.length})}${played?` · ${T('Played today')}`:''}</p>${data.lost?`<p class="nc-note">${T('This class’s week was moved or archived. Check it with ‹ ›.')}</p>`:''}<div class="nc-row"><button type="button" class="nc-step" data-action="class-week" data-class="${esc(c.id)}" data-step="-1" ${index<=0?'disabled':''} ${A('Previous week')}>‹</button><span class="nc-count">${index+1} / ${weeks.length}</span><button type="button" class="nc-step" data-action="class-week" data-class="${esc(c.id)}" data-step="1" ${index>=weeks.length-1?'disabled':''} ${A('Next week')}>›</button><a class="btn btn-primary" data-nav data-class-play="${esc(c.id)}" href="${esc(href)}">${icon('play')}${T('Play in order')}</a>${edit}</div></section>`;
}
// ‹ ›: the class moves to that week (by its id); a played mark stays with the week it was given for.
function stepClassWeek(button){
 const id=button.dataset.class,weeks=nextClassData?.weeks||[],total=weeks.length;if(!total||nextClassData.c.id!==id)return;
 const week=Math.min(total-1,Math.max(0,Math.min(nextClassData.c.week,total-1)+Number(button.dataset.step)));
 saveClasses(readClasses().map(c=>c.id===id?{...c,week,weekId:weeks[week].public_id}:c));
 nextClassData.c={...nextClassData.c,week,weekId:weeks[week].public_id};nextClassData.lost=false;
 refreshReady();
 const row=$('.next-class .nc-row'),same=row&&$(`[data-step="${button.dataset.step}"]`,row);
 (same&&!same.disabled?same:row&&($('[data-step]:not(:disabled)',row)||$('a[data-class-play]',row)))?.focus();
 const said=$('.today-board [data-spin-said]');
 if(said)said.textContent=`${$('.next-class .nc-week')?.textContent||''} · ${$('.next-class .nc-count')?.textContent||''}`;
}
// Play in order counts as the lesson taught only on the class's own day: a look on another day changes nothing.
function markClassPlayed(id){
 if(!nextClassData?.today||nextClassData.c.id!==id||!nextClassData.weeks?.length)return;
 const weeks=nextClassData.weeks,index=Math.min(nextClassData.c.week,weeks.length-1),weekId=weeks[index].public_id;
 saveClasses(readClasses().map(c=>c.id===id?{...c,week:index,weekId,played:localDay(),playedWeek:weekId}:c));
}
// Linking a folder to a class, from the folder's page (or editing a class from the board). A folder's page lists
// the classes already linked to it on this board, so any of them can be changed or removed.
function openClassDialog(id,folder){
 const list=readClasses(),found=list.find(item=>item.id===id);
 if(id&&!found){toast('This class was removed.');if(document.body.dataset.view==='home')freshenNextClass(true);return;}
 const c=found||{id:'',name:'',folder:folder?.public_id||'',folderTitle:folder?.title||'',days:[],time:'',week:0,private:folder?.visibility==='private'};
 const linked=c.id?[]:list.filter(item=>item.folder===c.folder);
 let dialog=$('#class-dialog');if(!dialog){dialog=document.createElement('dialog');dialog.id='class-dialog';dialog.className='class-dialog';dialog.setAttribute('aria-labelledby','class-dialog-title');document.body.append(dialog);}
 const monday=new Date(2026,10,2),dayName=d=>new Intl.DateTimeFormat(language,{weekday:'short'}).format(new Date(monday.getFullYear(),monday.getMonth(),monday.getDate()+(d+6)%7));
 const already=linked.length?`<div class="nc-linked"><p>${T('Already on this board:')}</p>${linked.map(item=>`<button type="button" class="btn btn-outline btn-small" data-action="class-edit" data-class="${esc(item.id)}">${T('Edit class')} · ${esc(item.name)}</button>`).join('')}</div>`:'';
 dialog.innerHTML=`<form data-form="class" data-class="${esc(c.id)}"><div class="dialog-head"><h2 id="class-dialog-title">${T(c.id?'Edit class':'Use for a class')}</h2><button type="button" class="close-dialog" data-close ${A('Close')}>${icon('close')}</button></div><p class="nc-folder">${icon('folder')}${esc(c.folderTitle||'')}</p>${c.private?`<p class="nc-private">${icon('lock')}${T('This folder is private: it opens on this board only while you are signed in.')}</p>`:''}${already}<label class="field">${T('Class name')}<input name="name" required maxlength="40" value="${esc(c.name)}" autocomplete="off"></label><fieldset class="field nc-days"><legend>${T('Which days?')}</legend>${[1,2,3,4,5,6,0].map(d=>`<label><input type="checkbox" name="days" value="${d}" ${c.days.includes(d)?'checked':''}><span>${esc(dayName(d))}</span></label>`).join('')}</fieldset><label class="field">${T('Time (optional)')}<input type="time" name="time" value="${esc(c.time)}"></label><input type="hidden" name="folder" value="${esc(c.folder)}"><input type="hidden" name="folder_title" value="${esc(c.folderTitle)}"><input type="hidden" name="private" value="${c.private?'1':''}"><p class="error" data-class-error role="alert" hidden></p><div class="row"><button class="btn btn-primary">${T('Save class')}</button>${c.id?`<button type="button" class="btn btn-ghost" data-action="class-remove" data-class="${esc(c.id)}">${T('Remove class')}</button>`:''}</div></form>`;
 if(!dialog.open)dialog.showModal();$('input[name="name"]',dialog)?.focus();
}
function saveClassForm(form){
 const data=new FormData(form),days=data.getAll('days').map(Number),name=String(data.get('name')||'').trim().slice(0,40),error=$('[data-class-error]',form);
 const say=key=>{error.textContent=text(key);error.hidden=false;};
 if(!name||!days.length){say(!name?'Give the class a name.':'Choose at least one day.');return;}
 const folder=String(data.get('folder')||'');if(!HEX32.test(folder)){say('This folder could not be opened.');return;}
 const list=readClasses(),id=form.dataset.class||('c'+crypto.getRandomValues(new Uint32Array(2)).join('').slice(0,12));
 const old=list.find(c=>c.id===id);
 if(form.dataset.class&&!old){say('This class was removed.');return;}
 if(!old&&list.length>=CLASSES_MAX){say('This board keeps up to 12 classes. Remove one first.');return;}
 const c={...(old||{}),id,name,folder,folderTitle:String(data.get('folder_title')||''),days,time:String(data.get('time')||''),week:old?.week||0,
  weekId:old?.weekId||'',played:old?.played||'',playedWeek:old?.playedWeek||'',private:old?old.private:data.get('private')==='1'};
 if(!saveClasses(old?list.map(item=>item.id===id?c:item):[...list,c])){say('This browser could not keep the class.');return;}
 form.closest('dialog')?.close();toast('Class saved.');
 if(document.body.dataset.view==='home')render().then(()=>($('.next-class .nc-edit')||$('.today-board .board-switch')||$('#main'))?.focus());
}
// Team scores in the top bar (the owner's proposal, 7 Nov 2026): on the board, 2 to 4 teams, each with a colour,
// a shape and a name (as in the Class Cup), keep their points through every game of the lesson: in the strip
// under the top bar and in the bar of a game played full screen. Off by default and only in board view; one tap
// hides them; the points stay on this device for 12 hours, like the Cup's, and are never sent anywhere.
const BOARD_TEAMS=[['Red team','star'],['Blue team','circle'],['Green team','triangle'],['Yellow team','square']];
const TEAM_SHAPES={star:'<path d="M12 2.6l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17l-5.7 3.1 1.2-6.4-4.7-4.4 6.4-.8z"/>',circle:'<circle cx="12" cy="12" r="8.6"/>',triangle:'<path d="M12 3.2 21.4 20H2.6z"/>',square:'<rect x="3.6" y="3.6" width="16.8" height="16.8" rx="2.4"/>'};
const TEAMS_KEY='cbg-board-teams',TEAMS_KEEP=12*3600e3;
function readTeams(){
 try{
  const saved=JSON.parse(localStorage.getItem(TEAMS_KEY)||'null');
  if(saved&&[2,3,4].includes(saved.count)&&Array.isArray(saved.scores)&&Date.now()-Number(saved.at||0)<TEAMS_KEEP)
   return {count:saved.count,scores:BOARD_TEAMS.map((_,i)=>Math.min(999,Math.max(0,Math.floor(Number(saved.scores[i])||0)))),hidden:saved.hidden===true};
 }catch{}
 return {count:0,scores:[],hidden:false};
}
function saveTeams(teams){
 try{localStorage.setItem(TEAMS_KEY,JSON.stringify({count:teams.count,scores:teams.scores,hidden:teams.hidden,at:Date.now()}));}catch{}
 paintTeams();
}
function teamChips(teams){
 const playing=teams.scores.slice(0,teams.count),top=Math.max(0,...playing),leaders=playing.filter(score=>score===top).length;
 return BOARD_TEAMS.slice(0,teams.count).map(([name,shape],i)=>`<div class="team-score team-${i}${top>0&&leaders===1&&teams.scores[i]===top?' is-leading':''}"><button type="button" class="team-chip" data-action="team-point" data-team="${i}" aria-label="${esc(text('{team}: {count} points',{team:text(name),count:teams.scores[i]}))}"><svg class="team-shape" viewBox="0 0 24 24" aria-hidden="true">${TEAM_SHAPES[shape]}</svg><span class="team-name">${T(name)}</span><b${teams.scores[i]>=100?' class="is-wide"':''}>${teams.scores[i]}</b></button><button type="button" class="team-minus" data-action="team-minus" data-team="${i}" aria-label="${esc(text('Take a point from {team}',{team:text(name)}))}">−</button></div>`).join('');
}
function teamsMenu(){
 return `<details class="teams-menu"><summary data-a="Teams" aria-label="${esc(text('Teams'))}">${icon('users')}<span>${T('Teams')}</span></summary><div class="teams-panel" data-teams-panel></div></details>`;
}
// Every copy of the chips is drawn from the same saved points, so they always agree.
let paintedTeams='';
function paintTeams(){
 const teams=readTeams(),on=boardView&&teams.count>0&&!teams.hidden,chips=on?teamChips(teams):'';
 paintedTeams=JSON.stringify([teams,boardView]);
 if(on)document.documentElement.dataset.teamsOn='';else delete document.documentElement.dataset.teamsOn;
 $$('[data-team-chips]').forEach(box=>{box.innerHTML=chips;});
 const strip=$('[data-team-strip]');
 if(strip)strip.innerHTML=on?`<div class="wrap team-row" role="group" aria-label="${esc(text('Team scores'))}">${chips}<button type="button" class="team-hide" data-action="teams-hidden" aria-label="${esc(text('Hide scores'))}">${icon('close')}</button></div>`:'';
 const panel=$('[data-teams-panel]');
 if(panel)panel.innerHTML=`<h2>${T('Team scores')}</h2><p id="teams-count-label">${T('How many teams?')}</p><div class="teams-count" role="group" aria-labelledby="teams-count-label">${[2,3,4].map(n=>`<button type="button" data-action="teams-count" data-count="${n}" aria-pressed="${teams.count===n}">${n}</button>`).join('')}</div>${teams.count?`<button type="button" class="btn btn-outline btn-small" data-action="teams-round">${T('New round')}</button><button type="button" class="btn btn-outline btn-small" data-action="teams-hidden">${T(teams.hidden?'Show scores':'Hide scores')}</button><button type="button" class="btn btn-ghost btn-small" data-action="teams-off">${T('Turn off team scores')}</button>`:''}`;
}
// Two taps for what wipes points, so one stray tap never does.
function teamsArmed(target,said,ask,label){
 if(target.dataset.armed==='1')return true;
 target.dataset.armed='1';target.innerHTML=T(ask);if(said)said.textContent=text(ask);
 setTimeout(()=>{if(target.isConnected&&target.dataset.armed==='1'){delete target.dataset.armed;target.innerHTML=T(label);}},4000);
 return false;
}
function teamAction(target,action){
 const teams=readTeams(),i=Number(target.dataset.team),box=target.closest('[data-team-chips],[data-team-strip],[data-teams-panel]');
 // Announced where it can be heard: inside the full-screen sheet, the game's player or the lesson's stage.
 const said=target.closest('.quickplay,#player-shell,#lesson-stage-shell')?.querySelector('[data-team-said]')||$('#header [data-team-said]');
 const name=Number.isInteger(i)&&i>=0&&i<teams.count?text(BOARD_TEAMS[i][0]):'';
 // Chips drawn before the points ran out (12 hours) or were turned off in another tab show the real state.
 if(!teams.count&&action!=='teams-count'){paintTeams();return;}
 if(action==='team-point'||action==='team-minus'){
  if(!name)return;
  teams.scores[i]=Math.min(999,Math.max(0,teams.scores[i]+(action==='team-point'?1:-1)));saveTeams(teams);
  if(said)said.textContent=text('{team}: {count} points',{team:name,count:teams.scores[i]});
 }else if(action==='teams-count'){
  const count=Number(target.dataset.count);if(![2,3,4].includes(count))return;
  saveTeams({count,scores:BOARD_TEAMS.map((_,n)=>teams.scores[n]||0),hidden:false});
 }else if(action==='teams-round'){
  if(!teamsArmed(target,said,'Tap again to start a new round','New round'))return;
  saveTeams({...teams,scores:teams.scores.map(()=>0)});if(said)said.textContent=text('New round');
 }else if(action==='teams-hidden'){
  saveTeams({...teams,hidden:!teams.hidden});
  if(!teams.hidden&&box?.matches('[data-team-strip]')){$('.teams-menu>summary')?.focus();return;}
 }else if(action==='teams-off'){
  if(!teamsArmed(target,said,'Tap again to turn off team scores','Turn off team scores'))return;
  saveTeams({count:0,scores:[],hidden:false});
 }
 // The pressed button was drawn again: focus moves to its new copy (or the first choice in the panel).
 const selector=`[data-action="${action}"]`+(target.dataset.team?`[data-team="${target.dataset.team}"]`:'')+(target.dataset.count?`[data-count="${target.dataset.count}"]`:'');
 (box&&($(selector,box)||$('button',box)))?.focus();
}
addEventListener('storage',event=>{if(event.key===TEAMS_KEY||event.key===null)paintTeams();});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'&&paintedTeams&&JSON.stringify([readTeams(),boardView])!==paintedTeams)paintTeams();});
// The lesson bag in the top bar (the owner's proposal, 7 Nov 2026): like a shopping cart, ＋ on any game adds
// it, and Play lesson works from any page. The bag itself lives in lessons.js (this browser only).
function bagMenu(){
 return `<details class="bag-menu"><summary data-a="Your bag" aria-label="${esc(text('Your bag'))}">${icon('bag')}<span class="bag-count" data-bag-count hidden>0</span></summary><div class="bag-panel" data-bag-panel></div></details><p class="sr-only" role="status" data-bag-said></p>`;
}
function renderBag(){
 const api=lessonUI?.bag;if(!api)return;
 const games=api.games(),count=games.length;
 $$('[data-bag-count]').forEach(badge=>{badge.textContent=count;badge.hidden=!count;});
 const summary=$('.bag-menu>summary');
 if(summary){const key=count?'Your bag · {count} games':'Your bag';summary.dataset.a=key;summary.dataset.ap=JSON.stringify({count});summary.setAttribute('aria-label',text(key,{count}));}
 const panel=$('[data-bag-panel]');
 if(panel)panel.innerHTML=`<h2>${T('Your bag')}</h2>${count?`<ol class="bag-list">${games.map((g,i)=>`<li><span class="bag-num">${i+1}</span><a data-nav href="${esc(url('game',{id:g.slug}))}">${esc(g.title)}</a><button type="button" class="bag-remove" data-action="bag-remove" data-slug="${esc(g.slug)}" ${A('Remove {title}',{title:g.title})}>${icon('close')}</button></li>`).join('')}</ol><a class="btn btn-primary" data-nav href="${esc(api.playUrl())}">${icon('play')}${T('Play the playlist')}</a><a class="text-link" data-nav href="${esc(url('lessons'))}">${T('Edit in the playlist builder')}</a>`:`<p class="bag-empty">${T('Empty for now: press ＋ on any game.')}</p><a class="text-link" data-nav href="${esc(url('lessons'))}">${T('Build a playlist')}</a>`}`;
 $$('[data-action="bag-toggle"]').forEach(button=>paintBagButton(button,api.has(button.dataset.slug)));
}
function paintBagButton(button,on){
 button.setAttribute('aria-pressed',String(on));
 button.innerHTML=button.classList.contains('bag-add-page')?`${icon(on?'check':'plus')}${T(on?'In your playlist':'Add to playlist')}`:icon(on?'check':'plus');
}
// ＋ on a card or the game page. The game's own data travels on the button, so nothing is fetched.
function bagButton(g,cls='card-add'){
 const on=Boolean(lessonUI?.bag?.has(g.slug)),page=cls.includes('bag-add-page');
 const attrs=`type="button" class="${cls}" data-action="bag-toggle" data-slug="${esc(g.slug)}" data-game-title="${esc(g.title)}" data-by="${esc(g.display_name||g.username||'')}"${g.members_only?' data-locked="1"':''} aria-pressed="${on}"`;
 return page?`<button ${attrs}>${icon(on?'check':'plus')}${T(on?'In your playlist':'Add to playlist')}</button>`:`<button ${attrs} ${A('Add {title} to your playlist',{title:g.title})}>${icon(on?'check':'plus')}</button>`;
}
function toggleBag(button){
 const api=lessonUI?.bag;if(!api)return;
 const game={slug:button.dataset.slug,title:button.dataset.gameTitle,display_name:button.dataset.by,members_only:button.dataset.locked==='1'};
 const outcome=api.toggle(game);
 if(outcome==='full'){toast('A playlist holds up to 20 games.');return;}
 if(outcome!=='added'&&outcome!=='removed')return;
 const said=$('[data-bag-said]');
 if(said)said.textContent=outcome==='added'?text('Added “{title}”. {count} games in your playlist.',{title:game.title,count:api.count()}):text('Removed “{title}”.',{title:game.title});
 if(outcome==='added')flyToBag(button);
}
function flyToBag(from){
 const target=$('.bag-menu>summary');
 if(!from||!target?.offsetParent||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 const a=from.getBoundingClientRect(),b=target.getBoundingClientRect(),token=document.createElement('span');
 token.className='bag-flyer';token.textContent='+1';token.setAttribute('aria-hidden','true');
 token.style.left=a.left+a.width/2-14+'px';token.style.top=a.top+'px';document.body.append(token);
 requestAnimationFrame(()=>{token.style.transform=`translate(${b.left+b.width/2-a.left-a.width/2}px,${b.top+b.height/2-a.top}px) scale(.6)`;token.style.opacity='.2';});
 setTimeout(()=>token.remove(),480);
 target.classList.remove('bag-bump');void target.offsetWidth;target.classList.add('bag-bump');
}
window.addEventListener('cbg:lesson-bag',()=>{renderBag();refreshReady();});
// Quick starts by lesson moment (the owner's proposal, 7 Nov 2026): creators tick the moments their game
// suits; the home page offers one tap per moment that has games, and the Games page filters by moment.
const MOMENTS=[['warmup','Warm-up','sun'],['review','Review','book'],['team','Team game','users'],['moving','Get moving','move']];
function quickStarts(counts){
 const tiles=MOMENTS.filter(([key])=>Number(counts?.[key])>0);
 if(!tiles.length)return '';
 return `<section class="quick-starts" aria-labelledby="quick-starts-heading"><div class="wrap qs-row"><h2 class="qs-label" id="quick-starts-heading">${T('Quick starts')}</h2>${tiles.map(([key,label,ic])=>`<a data-nav class="qs-tile qs-${key}" href="${esc(url('games',{moment:key}))}"><span class="qs-icon">${icon(ic)}</span><span class="qs-text"><b>${T(label)}</b><small>${T('{count} games',{count:Number(counts[key])})}</small></span></a>`).join('')}</div></section>`;
}
// The Games page's active lesson moment, as one chip that takes it off again.
function momentChip(params){
 const moment=MOMENTS.find(([key])=>key===params.get('moment'));if(!moment)return '';
 const rest=Object.fromEntries([...params].filter(([key])=>!['moment','view','page'].includes(key)));
 return `<a data-nav class="chip moment-chip" href="${esc(url('games',rest))}" data-moment-label="${esc(moment[1])}" aria-label="${esc(text('Remove the filter {name}',{name:text(moment[1])}))}">${icon(moment[2])}${T(moment[1])}${icon('close')}</a>`;
}
function momentField(g){
 const chosen=new Set(g.moments||[]);
 return `<fieldset class="field moment-field"><legend>${T('Lesson moments')}</legend><input type="hidden" name="moments_present" value="1"><div class="moment-choices">${MOMENTS.map(([key,label,ic])=>`<label class="moment-choice"><input type="checkbox" name="moments" value="${key}" ${chosen.has(key)?'checked':''}><span>${icon(ic)}${T(label)}</span></label>`).join('')}</div><small>${T('Tick the moments of a lesson your game suits. Teachers find it under Quick starts on the home page.')}</small></fieldset>`;
}
const RECENT_KEY='cbg-recent-searches',PLAYED_KEY='cbg-played-here';
let topBarReady=false,composing=false,suggestTimer=0,suggestAbort=null,popularPromise=null,suggestRun=0,quietFocus=false;
const suggestCache=new Map();
function storedList(key){try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value:[];}catch{return [];}}
function storeList(key,list){try{localStorage.setItem(key,JSON.stringify(list));}catch{}}
function rememberSearch(query){const q=String(query||'').trim().slice(0,60);if(q)storeList(RECENT_KEY,[q,...storedList(RECENT_KEY).filter(item=>item!==q)].slice(0,5));}
// A saved game has only its slug. Resolve its current card and visibility when showing it.
function playedSlugs(){
 const saved=storedList(PLAYED_KEY);
 const slugs=[...new Set(saved.map(item=>typeof item==='string'?item:item?.slug).filter(slug=>/^[a-z0-9-]{1,80}$/.test(slug||'')))].slice(0,6);
 if(slugs.length!==saved.length||saved.some((value,index)=>value!==slugs[index]))storeList(PLAYED_KEY,slugs);
 return slugs;
}
function rememberPlayed(game){
 if(!game?.slug||(game.status&&game.status!=='published'))return;
 rememberGames([game]);
 storeList(PLAYED_KEY,[game.slug,...playedSlugs().filter(slug=>slug!==game.slug)].slice(0,6));
}
async function fillKnownGames(slugs){
 const missing=[...new Set(slugs)].filter(slug=>slug&&!knownGames.has(slug)).slice(0,20);
 if(!missing.length)return;
 const found=await api('lesson?games='+encodeURIComponent(missing.join(','))).catch(()=>null);
 if(found){rememberGames(found.games);forgetGone(missing.filter(slug=>!knownGames.has(slug)));}
}
function gameCover(game,kind='empty-cover',attrs='',alt=''){
 const tag=kind==='empty-cover'?'div':'span';
 const label=kind==='reel-blank'?`<b>${esc(game.title||'')}</b>`:'';
 const fallback=`<${tag} class="${kind}">${icon(kind==='chart-cover'?'play':'board')}${label}</${tag}>`;
 return game.thumbnail?`<img src="${esc(game.thumbnail)}" data-game-cover alt="${esc(alt)}" ${attrs}><template>${fallback}</template>`:fallback;
}
function useCoverFallback(image){
 const fallback=image.nextElementSibling;
 if(fallback instanceof HTMLTemplateElement)image.replaceWith(fallback.content.cloneNode(true));
}
document.addEventListener('error',event=>{
 if(event.target.matches?.('img[data-game-cover]'))useCoverFallback(event.target);
},true);
$$('img[data-game-cover]').forEach(image=>{if(image.complete&&!image.naturalWidth)useCoverFallback(image);});
function popularGames(){return popularPromise||(popularPromise=api('popular').then(result=>result.games||[]).catch(()=>[]));}
// Latin text waits for two letters; one Chinese, Japanese or Korean character is already a word.
function tooShort(q){return !q||(q.length<2&&!/[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/.test(q));}
function suggestThumb(game){
 if(cleanInstance&&game.creation_type==='paper')return `<span class="sg-cover">${icon(paperFormat(game)[2])}</span>`;
 return gameCover(game,'sg-cover','loading="lazy"');
}
function chartRows(games){return games.map((g,n)=>`<li><a ${launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}"`}><em>${n+1}</em>${suggestThumb(g)}<span><b>${esc(g.title)}</b><small>${T('{count} play starts',{count:g.recent_starts||0})}</small></span></a></li>`).join('');}
function closeSuggest(){
 clearTimeout(suggestTimer);suggestRun++;suggestAbort?.abort();
 const panel=$('#top-suggest'),input=$('.top-search input'),header=$('#header'),opener=$('[data-action="open-search"]');
 const inside=input?.form?.contains(document.activeElement)||document.activeElement===input||panel?.contains(document.activeElement);
 if(panel)panel.hidden=true;input?.setAttribute('aria-expanded','false');
 // On phones the box itself hides: focus goes back to the magnifier that opened it.
 if(header?.classList.contains('search-open')){header.classList.remove('search-open');opener?.setAttribute('aria-expanded','false');if(inside&&opener?.offsetParent)opener.focus();}
}
function showSuggest(){clearTimeout(suggestTimer);suggestTimer=setTimeout(renderSuggest,160);}
async function renderSuggest(){
 const input=$('.top-search input'),panel=$('#top-suggest');if(!input||!panel)return;
 const q=input.value.trim(),run=++suggestRun;
 // Every await below may end after Escape, a click elsewhere or newer typing: then this answer is dropped.
 const stale=()=>run!==suggestRun||input.value.trim()!==q;
 if(tooShort(q)){
  const slugs=playedSlugs().slice(0,3),recent=storedList(RECENT_KEY);
  const [games]=await Promise.all([popularGames(),fillKnownGames(slugs)]);
  const played=slugs.map(slug=>knownGames.get(slug)).filter(Boolean),popular=games.slice(0,5);
  if(stale())return;
  const mine=played.length||recent.length?`<div>${played.length?`<h2>${icon('board')}${T('Played on this board')}<button type="button" class="sg-clear" data-action="clear-played">${T('Clear')}</button></h2><ul class="sg-list">${played.map(g=>`<li><a ${launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}"`}>${suggestThumb(g)}<span><b>${esc(g.title)}</b><small>${esc(g.display_name||g.username||'')}</small></span></a>${playButton(g,'sg-play')}</li>`).join('')}</ul>`:''}${recent.length?`<h2>${icon('search')}${T('Recent searches')}<button type="button" class="sg-clear" data-action="clear-recent">${T('Clear')}</button></h2><div class="sg-recent">${recent.map(r=>`<a data-nav class="chip" href="${esc(url('games',{q:r}))}">${esc(r)}</a>`).join('')}</div>`:''}</div>`:'';
  panel.innerHTML=`<div class="sg-grid${mine?'':' one'}">${mine}${popular.length?`<div><h2>${icon('trophy')}${T('Popular now')}</h2><ol class="sg-chart">${chartRows(popular)}</ol></div>`:''}</div><div class="sg-subjects"><small>${T('Subject')}</small>${TOP_SUBJECTS.map(s=>`<a data-nav class="chip" href="${esc(url('games',{subject:s}))}">${T(s)}</a>`).join('')}</div>${agentSearchSoon()}`;
 }else{
  let data=suggestCache.get(q);
  if(!data){
   suggestAbort?.abort();suggestAbort=new AbortController();
   try{const response=await fetch(backendUrl((onMain?portal+'/api/library/':base+'/api/studio/')+'suggest?q='+encodeURIComponent(q)),{credentials:onMain?'omit':'same-origin',signal:suggestAbort.signal});if(!response.ok)return;data=await response.json();suggestCache.set(q,data);}catch{return;}
  }
  if(stale())return;
  // A board code's game comes first, as its own row: "K7M3 → Moon Phonics ▶".
  const coded=data.code?`<li class="sg-code"><a data-nav href="${esc(url('game',{id:data.code.slug}))}"><span class="sg-code-chip">${esc(data.code.board_code)}</span><span><small>${T('Board code')}</small><b>${esc(data.code.title)}</b></span></a>${playButton(data.code,'sg-play')}</li>`:'';
  panel.innerHTML=data.games.length||coded?`<p class="sr-only" role="status">${T('{count} games',{count:data.total+(coded?1:0)})}</p><ul class="sg-results">${coded}${data.games.map(g=>`<li><a ${launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}"`}>${suggestThumb(g)}<span><small>${cleanInstance&&g.creation_type==='paper'?T(paperFormat(g)[1]):g.language_focus?esc(g.language_focus):T('Classroom game')}</small><b>${esc(g.title)}</b><em>${esc(g.display_name||g.username||'')}${g.stars?.count?`<i>${starCap(g.stars.count)}${esc(g.stars.count)}</i>`:''}</em></span></a>${playButton(g,'sg-play')}</li>`).join('')}</ul><button type="submit" class="sg-all">${T('See all games for “{query}”',{query:q})}${icon('arrow')}</button>`:`<p class="sg-empty" role="status">${T('No games found')}</p><button type="submit" class="sg-all">${T('See all games for “{query}”',{query:q})}${icon('arrow')}</button>`;
 }
 panel.hidden=false;input.setAttribute('aria-expanded','true');
}
async function fillDoorChart(door){const list=door.querySelector('[data-door-chart]');if(!list||list.dataset.filled)return;list.dataset.filled='1';const games=(await popularGames()).slice(0,5);list.innerHTML=games.length?chartRows(games):`<li class="dp-empty">${T('The chart will appear as teachers start playing.')}</li>`;}
function initTopBar(){
 // The release build draws the bar with a stand-in page that has no DOM to watch.
 if(!topBarReady&&typeof document.createElement==='function'){
  topBarReady=true;
  // A 1px marker at the top of the page: once it scrolls away, the bar slims.
  const marker=document.createElement('div');marker.className='top-sentinel';marker.setAttribute('aria-hidden','true');document.body.prepend(marker);
  if('IntersectionObserver' in window)new IntersectionObserver(([entry])=>$('#header')?.classList.toggle('is-scrolled',!entry.isIntersecting)).observe(marker);
  // Sticky bars below the header (the cartridge summary) sit under its real height, team strip included.
  const header=$('#header');
  if(header&&'ResizeObserver' in window)new ResizeObserver(()=>document.documentElement.style.setProperty('--header-bottom',Math.round(header.getBoundingClientRect().height)+'px')).observe(header);
  document.addEventListener('keydown',event=>{
   if(event.key!=='/'||event.ctrlKey||event.metaKey||event.altKey||event.target.closest?.('input,textarea,select,[contenteditable="true"],iframe'))return;
   const input=$('.top-search input'),opener=$('#header .top-search-open');if(!input)return;
   event.preventDefault();if(opener?.offsetParent)opener.click();else input.focus();
  });
  document.addEventListener('click',event=>{const form=$('.top-search');if(!event.target.isConnected)return;if(form&&!form.contains(event.target)&&!event.target.closest('[data-action="open-search"]'))closeSuggest();});
 }
 const input=$('.top-search input'),panel=$('#top-suggest');if(!input||!panel)return;
 if(initial.view==='games'){const q=new URLSearchParams(location.search).get('q');if(q)input.value=q;}
 // Focus that the list itself hands back (Escape, arrow up) must not reopen it.
 input.addEventListener('focus',()=>{if(quietFocus){quietFocus=false;return;}showSuggest();});
 input.addEventListener('click',()=>{if(panel.hidden)showSuggest();});
 // Tabbing out closes the list; a pointer click elsewhere is handled by the document listener, because
 // some browsers do not focus a clicked link and the list would vanish under the pointer.
 input.form.addEventListener('focusout',event=>{if(event.relatedTarget&&!input.form.contains(event.relatedTarget))closeSuggest();});
 input.addEventListener('compositionstart',()=>{composing=true;});
 input.addEventListener('compositionend',()=>{composing=false;showSuggest();});
 input.addEventListener('input',()=>{if(!composing)showSuggest();});
 input.addEventListener('keydown',event=>{
  // Keys that pick a Chinese or Japanese word belong to the input method, not to the list.
  if(event.isComposing||composing)return;
  if(event.key==='ArrowDown'){const first=panel.querySelector('a,button');if(first&&!panel.hidden){event.preventDefault();clearTimeout(suggestTimer);suggestRun++;first.focus();}}
  // The browser would clear a search box on Escape and so reopen the list: close it instead, or clear quietly.
  if(event.key==='Escape'){event.preventDefault();if(!panel.hidden||$('#header')?.classList.contains('search-open'))closeSuggest();else if(input.value){input.value='';}}
 });
 panel.addEventListener('keydown',event=>{const items=[...panel.querySelectorAll('a,button')],at=items.indexOf(document.activeElement);if(event.key==='ArrowDown'){event.preventDefault();(items[at+1]||items[0]).focus();}else if(event.key==='ArrowUp'){event.preventDefault();if(at<=0){quietFocus=true;input.focus();}else items[at-1].focus();}else if(event.key==='Escape'){const phone=$('#header')?.classList.contains('search-open');closeSuggest();if(!phone){quietFocus=true;input.focus();}}});
 $('#header').addEventListener('toggle',handleMenuToggle,true);
}
function handleMenuToggle(event){
  const details=event.target;
  if(details.tagName!=='DETAILS'||!details.open)return;
  const topLevel='.top-doors > details, .utilities > details, .utilities > .header-languages > details';
  if(details.matches(topLevel)){
   $$(topLevel).forEach(other=>{if(other!==details)other.open=false;});
  }else if(details.parentElement.classList.contains('mm-group')){
   $$('.mm-group > details[open]').forEach(other=>{if(other!==details)other.open=false;});
  }
  if(details.classList.contains('door-sub'))fillDoorChart(details);
}
function applyLanguage(){
 const mark=wellBrand();
 $$('.game-well-link').forEach(link=>{
   link.href=mark.href;link.title=mark.name;
   const picture=link.querySelector('img');
   picture.alt=mark.name;
   if(picture.getAttribute('src')!==mark.src)picture.src=mark.src;
 });
 document.documentElement.lang=CBGLocales.find(l=>l[0]===language)[2];
 $$('.staff-nav a').forEach(anchor=>{
  const label=$('[data-label-en]',anchor);
  if(label)label.textContent=label.getAttribute('data-label-'+language)||label.dataset.labelEn;
  const target=new URL(anchor.href);
  target.searchParams.set('lang',language);
  anchor.href=target.href;
 });
 $$('[data-link-note]').forEach(el=>el.textContent=linkReviewText(el.dataset.linkNote));
 $$('[data-t]').forEach(el=>el.textContent=text(el.dataset.t,JSON.parse(el.dataset.params||'{}')));
 $$('[data-p]').forEach(el=>el.placeholder=text(el.dataset.p));
 $$('[data-a]').forEach(el=>el.setAttribute('aria-label',text(el.dataset.a,JSON.parse(el.dataset.ap||'{}'))));
 $$('[data-avatar-name]').forEach(el=>el.setAttribute(el.tagName==='IMG'?'alt':'aria-label',text('Profile picture of {name}',{name:el.dataset.avatarName})));
 $$('[data-alt]').forEach(el=>el.alt=text(el.dataset.alt));
 $$('[data-gap]').forEach(el=>el.textContent=sentenceGap());
 $$('[data-colour-label]').forEach(el=>el.setAttribute('aria-label',text('{label} colour',{label:text(el.dataset.colourLabel)})));
 $$('[data-moment-label]').forEach(el=>el.setAttribute('aria-label',text('Remove the filter {name}',{name:text(el.dataset.momentLabel)})));
 paintTeams();
 wellUI?.applyLanguage();
 $$('[data-title]').forEach(el=>el.title=text(el.dataset.title));
 $$('[data-date]').forEach(el=>el.textContent=text('Joined {date}',{date:dateLabel(el.dataset.date)}));
 $$('[data-language]').forEach(el=>{el.setAttribute('aria-checked',String(el.dataset.language===language));if(el.closest('#footer,#header'))el.tabIndex=el.dataset.language===language?0:-1;});
 if(!cfg.shellOnly)document.title=(cleanInstance&&initial.view==='games'&&pageParams().get('type')==='paper'?text('Paper & Whiteboard Activities'):currentGame?.title||currentRecipe?.title||currentProfile?.display_name||(['folders','collections','collection'].includes(initial.view)?folderUI.title:'')||(['lessons','lesson-play'].includes(initial.view)?lessonUI.title:'')||(initial.view==='class-cup'?text('Game Party'):'')||text(({home:'Whole-class games for your board.',games:'Games',recipes:'Game recipes',creators:'For creators','make-game':'Make a game','make-lesson':'Make a lesson','my-lessons':'My lessons','school-it':'School IT and classroom setup',how:'How it works',dashboard:'My creations',publish:'Publish a game',"share-recipe":'Share a prompt',"profile-edit":'Personalise my portfolio'})[initial.view]||'Teachers.games'))+' · Teachers.games';
 $$('[data-validation-key]').forEach(el=>el.setCustomValidity(text(el.dataset.validationKey)));
 $$('[data-interface-message]').forEach(el=>el.textContent=CBGI18n.error(el.dataset.interfaceMessage,language));
 localizeFileControls();
 if($('[data-form="publish"]'))updateLiveCard();
 if($('[data-form="profile-editor"]'))updateProfilePreview();
 if(siteShareInitialized&&$('#site-share-popup'))renderSiteShare();
}
function localizeFileControls(){
 $$('input[type="file"]').forEach(input=>{
  let control=input.closest('.localized-file');
  if(!control){
   control=document.createElement('span');control.className='localized-file';
   input.before(control);control.append(input);
   const button=document.createElement('span');button.className='file-choice-label';button.setAttribute('aria-hidden','true');control.append(button);
   const selection=document.createElement('span');selection.className='file-selection';selection.setAttribute('aria-hidden','true');control.append(selection);
  }
  $('.file-choice-label',control).textContent=text(input.dataset.fileLabel||(input.hasAttribute('webkitdirectory')?'Choose folder':'Choose file'));
  let selection=input.files.length===1?input.files[0].name:input.files.length?text('{count} files selected',{count:input.files.length}):text('No file selected');
  if(input.hasAttribute('webkitdirectory')){
   const folder=input.files[0]?.webkitRelativePath.split('/')[0];
   selection=input.files.length?[folder,text('{count} files selected',{count:input.files.length})].filter(Boolean).join(' · '):text('No folder selected yet.');
  }
  $('.file-selection',control).textContent=selection;
 });
}
function applyTheme(){
 document.documentElement.dataset.theme=theme==='system'?(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'):theme;
 $$('[data-theme-choice]').forEach(el=>{el.setAttribute('aria-checked',String(el.dataset.themeChoice===theme));if(el.closest('#footer,#header'))el.tabIndex=el.dataset.themeChoice===theme?0:-1;});
}
matchMedia('(prefers-color-scheme:dark)').addEventListener('change',()=>{if(theme==='system')applyTheme();});
function interfaceMessage(element,message){element.dataset.interfaceMessage=String(message);element.textContent=CBGI18n.error(message,language);}
const messageMarkup=message=>`<span data-interface-message="${esc(message)}">${esc(CBGI18n.error(message,language))}</span>`;
function toast(message){clearTimeout(toastTimer);interfaceMessage($('#toast'),message);$('#toast').classList.add('visible');toastTimer=setTimeout(()=>$('#toast').classList.remove('visible'),3500);}
// Stable backend messages are translated at this UI boundary in all ten locales.
// Locale changes never rewrite stored game/profile/prompt values.
function backendUrl(path){return path+(path.includes('?')?'&':'?')+'lang=en';}
async function api(path){const response=await fetch(backendUrl((onMain?portal+'/api/library/':base+'/api/studio/')+path),{credentials:onMain?'omit':'same-origin'});if(!response.ok){const error=new Error(response.status===401?'Sign in':'The request could not be completed. Please try again.');error.status=response.status;error.reply=await response.json().catch(()=>null);throw error;}const result=await response.json();rememberProfileUrls(result);return result;}
async function publicRead(path,errorMessage='This folder is unavailable.'){const response=await fetch(backendUrl(portal+path),{credentials:'omit'});if(!response.ok)throw Error(errorMessage);const value=await response.json();rememberProfileUrls(value);return value;}
function publicApi(path,errorMessage){return publicRead('/api/teacher-shares/'+path,errorMessage);}
function publicProfileApi(handle,errorMessage){return publicRead('/api/profile/'+encodeURIComponent(handle),errorMessage);}
async function refreshState(){
 state=await api('state');
 if(!['admin','moderator'].includes(state.user?.role))$('.staff-nav')?.remove();
}
const lessonUI=window.CBGLessons?.({T,text,esc,icon,cleanInstance,url,api,publicApi,toast,base,A,ageLabel,getState:()=>state,getLanguage:()=>language,publicLink,recordActivity,refreshState,playGate,lockedForVisitor});
// The Class Cup: a lesson's games played in a row as one team match (carousel.js).
// The main site never loads carousel.js: the Class Cup page lives on the portal only.
const cupUI=window.CBGCarousel?window.CBGCarousel({T,text,esc,icon,gameCover,url,api,base,A,getLanguage:()=>language,recordActivity,toast,playGate}):null;
// Game cartridges (7 Nov 2026): Make a cartridge lives in cartridges.js (portal only; the main site has none).
const cartUI=window.CBGCartridges?window.CBGCartridges({T,text,A,cleanInstance,libraryOpen:cfg.lessonLibrary!=='0',esc,icon,gameCover,url,api,base,getLanguage:()=>language,getState:()=>state,refreshState,toast,
 signInLink:()=>`<a class="text-link" href="${esc(signInHref({}))}">${T('Sign in')}</a>`,dateLabel,copyValue,render,
 getInitial:()=>initial}):null;
// A game's room and window in the 3D Game Well (well-home.js). Portal only.
const wellUI=window.CBGWellHome?.({T,text,esc,icon,base,assets:base+'/static/revival/assets/well-rooms',getLanguage:()=>language,getState:()=>state,getGame:()=>currentGame,refreshState})??null;
const folderUI=window.CBGCollections?.({T,text,esc,icon,url,api,publicApi,toast,applyLanguage,base,getState:()=>state,refreshState,render,modeSwitch:lessonUI?.modeSwitch,openClass:folder=>openClassDialog('',folder)});
async function postRecipe(path,data){
 await refreshState();
 if(!(data instanceof FormData)){const form=new FormData();Object.entries(data).forEach(([k,v])=>form.set(k,v));data=form;}
 data.set('csrf_token',state.csrf);
 const response=await fetch(base+'/api/community/'+path,{method:'POST',body:data,credentials:'same-origin'});
 const result=await response.json().catch(()=>({}));
 if(!response.ok)throw new Error(result.error||(response.status===401?'Sign in to save your prompt.':`Your recipe could not be saved (${response.status}).`));
 return result;
}
async function postBackend(path,data){
 await refreshState();
 if(!(data instanceof FormData)){const f=new FormData();Object.entries(data).forEach(([k,v])=>Array.isArray(v)?v.forEach(x=>f.append(k,x)):f.set(k,v));data=f;}
 data.set('csrf_token',state.csrf);
 const response=await fetch(backendUrl(base+path),{method:'POST',body:data,credentials:'same-origin',headers:{'X-Classboard-Form':'1'}});
 const html=await response.text(), doc=new DOMParser().parseFromString(html,'text/html');
 const errors=$$('.error-list li,.flash.error',doc).map(e=>e.textContent.trim());
 if(!response.ok||errors.length)throw new Error(errors.join('\n')||`The backend could not save this request (${response.status}).`);
 if(!response.redirected)throw new Error($('.error-list',doc)?.textContent.trim()||'The backend did not confirm this change.');
 await refreshState();
 return {url:new URL(response.url),messages:$$('.flash',doc).map(e=>e.textContent.trim())};
}
function sameRequestUrl(left,right){try{return new URL(left,location.origin).href===new URL(right,location.origin).href;}catch{return left===right;}}
function backendHtmlError(html,status){const doc=new DOMParser().parseFromString(html||'','text/html');const errors=$$('.error-list li,.flash.error',doc).map(item=>item.textContent.trim()).filter(Boolean);return errors.join('\n')||`The backend could not save this request (${status}).`;}
async function postBackendWithProgress(path,data,ui){
 await refreshState();
 if(!(data instanceof FormData)){const f=new FormData();Object.entries(data).forEach(([k,v])=>Array.isArray(v)?v.forEach(x=>f.append(k,x)):f.set(k,v));data=f;}
 data.set('csrf_token',state.csrf);
 const opened=backendUrl(base+path);
 let result;
 try{result=await CBGUpload.uploadWithProgress({url:opened,body:data,headers:{'X-Classboard-Form':'1'},signal:ui?.signal,onProgress:ui?.onProgress,onUploaded:ui?.onUploaded});}
 catch(failure){
  if(failure?.kind==='http'){const error=new Error(backendHtmlError(failure.body,failure.status));error.kind='http';error.status=failure.status;throw error;}
  throw failure;
 }
 const doc=new DOMParser().parseFromString(result.body||'','text/html');
 const errors=$$('.error-list li,.flash.error',doc).map(item=>item.textContent.trim()).filter(Boolean);
 if(result.status<200||result.status>=300||errors.length){const error=new Error(errors.join('\n')||`The backend could not save this request (${result.status}).`);error.kind='http';error.status=result.status;throw error;}
 const finalUrl=result.responseURL||opened;
 if(sameRequestUrl(finalUrl,opened))throw new Error($('.error-list',doc)?.textContent.trim()||'The backend did not confirm this change.');
 await refreshState();
 return {url:new URL(finalUrl,location.origin),messages:$$('.flash',doc).map(item=>item.textContent.trim())};
}
function crumb(label){return `<div class="breadcrumbs">${link('home','Home')} <span>/</span> ${T(label)}</div>`;}
function pageTop(label,description='',modes=''){return `<section class="page-top"><div class="wrap">${modes||crumb(label)}<h1>${T(label)}</h1>${description?`<p class="lede">${T(description)}</p>`:''}</div></section>`;}
function agentSearchSoon(){return `<p class="agent-search-soon">${icon('spark')}${T('Coming very soon: super intelligence agents will search for you.')}</p>`;}
function searchBox(value=''){return `<div class="search-box">${icon('search')}<input aria-label="${esc(text('Find a game about…'))}" data-a="Find a game about…" data-p="Find a game about…" placeholder="${esc(text('Find a game about…'))}" type="search" name="q" value="${esc(value)}"><button class="btn btn-blue" type="submit">${T('Find games')}</button></div>`;}
function subjectChips(){return `<div class="topics"><span class="muted">${T('Browse by subject')}:</span>${['English / ESL','Mathematics','Phonics','Vocabulary'].map(subject=>link('games',subject,'',{subject})).join('')}</div>`;}
function cardMaker(g){
 const pairs=Number(g.laurel_pairs)||0;
 return pairs?`<span class="card-laurels" role="img" ${A('{count} laurels, {pairs} on each side',{count:pairs*2,pairs})}>${laurelBranch(pairs,'left')}${creatorAvatar(g)}${laurelBranch(pairs,'right')}</span>`:creatorAvatar(g);
}
function creatorLine(g){return `<a data-nav class="creator-line" href="${url('profile',{creator:g.username||state.user?.username||''})}">${cardMaker(g)}<span class="card-maker-name">${esc(g.display_name||g.username||'')}</span></a>`;}
function ageLabel(value){const match=String(value||'').match(/^(\d+)–(\d+) years$/);return match?T('{min}–{max} years',{min:match[1],max:match[2]}):esc(value);}
// A paper activity opens directly on its instructions. Its cover identifies the format.
const PAPER_FORMATS=[
 ['paper','Pen and paper','paper'],
 ['whiteboard','Whiteboard','whiteboard'],
 ['speaking','Speaking','chat'],
 ['traditional','Traditional games','trophy'],
 ['case_study','Case studies','book']
];
function paperFormat(g){return PAPER_FORMATS.find(([id])=>id===g.classroom_mode)||PAPER_FORMATS[0];}
function paperCard(g,variant){
 const compact=variant==='compact'||variant==='compact-by',href=esc(url('game',{id:g.slug}));
 const [format,label,glyph]=paperFormat(g);
 const duration=Number(g.duration_minutes);
 const details=[
   duration>0?`<span>${icon('clock')}${T('{count} min',{count:duration})}</span>`:'',
   g.students?`<span>${icon('users')}${esc(g.students)}</span>`:''
 ].join('');
 const summary=g.summary||g.learning_objective;
 return `<article class="gcard paper-card${compact?' compact':''}" data-game-id="${esc(g.id)}" data-paper-kind="${format}">
  <div class="thumb-wrap"><a data-nav class="thumb" href="${href}" aria-label="${esc(g.title)}">
   <span class="paper-cover">${icon(glyph)}<b>${T(label)}</b></span>
  </a></div>
  <div class="card-body">
   <div class="card-subject">${g.language_focus?esc(g.language_focus):T('No devices required')}</div>
   <h3><a data-nav href="${href}">${esc(g.title)}</a></h3>
   ${!compact&&summary?`<p class="card-desc">${esc(summary)}</p>`:''}
   ${!compact&&details?`<div class="paper-facts">${details}</div>`:''}
   <div class="card-foot">${creatorLine(g)}${starBadge(g)}</div>
  </div>
 </article>`;
}
// Game cards as the owner wants them (28 Dec 2026): pressing a game opens it at once, here on the website.
// "Details" leads to its page, "More" shows what is inside, and the creator and the points stay, but small. The Game Well has
// its own door in the top bar; no card leads there any more. To bring the older cards back, set launchCards to false.
const launchCards=cleanInstance;
const playAddress=slug=>(onMain?portal:base)+'/games/'+encodeURIComponent(slug)+'/play?lang='+language+'&go=1';
// Its own website, in a new tab: go=out leads there also for a game that plays inside our page.
const ownSiteAddress=slug=>playAddress(slug).replace(/1$/,'out');
// True for a game that can only be played on its own website, false for one that plays here.
const playsElsewhere=g=>Boolean(g.external)&&!(g.inside||g.external.inside);
// What a press on a game does. A game that plays here opens over the page and keeps its own address in the address bar.
// A game that only plays on another website opens there, in a new tab. A paper activity is read on its own page.
function pressing(g){
 if(g.creation_type==='paper'||g.link_pending)return `data-nav href="${esc(url('game',{id:g.slug}))}" aria-label="${esc(g.title)}"`;
 const said=`data-a="Play {title}" data-ap="${esc(JSON.stringify({title:g.title}))}" aria-label="${esc(text('Play {title}',{title:g.title}))}"`;
 return `href="${esc(playAddress(g.slug))}" ${said} `+(playsElsewhere(g)?'target="_blank" rel="noopener noreferrer"':onMain?'':`data-action="quickplay" data-slug="${esc(g.slug)}"${g.members_only?' data-locked="1"':''}`);
}
// The colour of a card comes from its subject, so that a class finds "the green ones" again.
// The colour of a card comes from its subject: the subject that is named first decides ("Animals, numbers" is about animals).
const CARD_TONES=[
 ['gold',/\b(?:maths?|mathem|number|counting|counts?\b|addition|subtract|multipl|divi[sd]|fraction|times tables?|geometr|shapes?\b|matem)|[數数算]|матем|числ|toán|คณิต|수학|숫자/i],
 ['blue',/\b(?:phonic|spell|letters?\b|sounds?\b|alphabet|fon[ée]t)|拼|字母|發音|发音|фонет|발음|つづり/i],
 ['purple',/\b(?:grammar|sentence|verbs?\b|tenses?\b|gram[áa]t)|文法|语法|語法|грамм|ngữ pháp|ไวยากรณ์|문법/i],
 ['green',/\b(?:vocab|words?\b|palabra)|單字|[词詞]|字彙|слов|từ vựng|คำศัพท์|어휘|単語/i],
 ['teal',/\b(?:scien|nature|animal|plants?\b|physic|biolog|chemi|space\b|weather|ciencia)|自然|科學|科学|動物|动物|наук|khoa học|วิทย|과학|理科/i],
 ['coral',/\b(?:geogra|histor|world\b|cultur|social|countr(?:y|ies)\b)|地理|歷史|历史|歴史|文化|геогр|истор|địa lý|ภูมิ|지리|역사|社会|社會/i],
 ['rose',/\b(?:speak|talk|conversation|music|songs?\b|arts?\b|drama|colou?rs?\b|habl|música)|口說|口说|會話|会话|会話|音樂|音乐|音楽|美術|美术|музык|nói|พูด|말하기|음악/i]
];
function cardTone(g){
 let first=Infinity,tone='blue';
 for(const [name,words] of CARD_TONES){const at=String(g.language_focus||'').search(words);if(at>=0&&at<first){first=at;tone=name;}}
 return tone;
}
function launchCard(g,variant){
 const compact=variant==='compact'||variant==='compact-by',preview=variant==='preview',paper=g.creation_type==='paper',press=preview?'':pressing(g);
 const [format,label,glyph]=paperFormat(g),about=g.summary||(paper?g.learning_objective:''),minutes=Number(g.duration_minutes);
 const picture=paper?`<span class="paper-cover">${icon(glyph)}<b>${T(label)}</b></span>`:gameCover(g,'empty-cover','loading="lazy" width="960" height="540"');
 const facts=paper?`${minutes>0?`<span class="tag">${T('{count} min',{count:minutes})}</span>`:''}${g.students?`<span class="tag blue">${esc(g.students)}</span>`:''}`
  :`${g.age_band?`<span class="tag">${ageLabel(g.age_band)}</span>`:''}${g.classroom_mode?`<span class="tag blue">${T(g.classroom_mode)}</span>`:''}`;
 const subject=g.language_focus?esc(g.language_focus):T(paper?'No devices required':'Classroom game');
 const bag=preview||paper||onMain||(g.status&&g.status!=='published')?'':bagButton(g);
 const more=about&&!preview?`<button type="button" class="lc-more" data-action="card-more" data-slug="${esc(g.slug)}" aria-expanded="false">${T('More')}${icon('chevron')}<span class="sr-only">: ${esc(g.title)}</span></button>`:'';
 const launch=T(paper?'Open activity':'Launch')+icon('launch'),details=url('game',{id:g.slug});
 return `<article class="gcard launch-card${compact?' compact':''}${paper?' paper-card':''}" data-game-id="${esc(g.id)}" data-tone="${cardTone(g)}"${paper?` data-paper-kind="${format}"`:''}>
  <div class="thumb-wrap"><a class="thumb" ${press}>${picture}</a><span class="lc-subject">${subject}</span>${bag}${g.members_only&&!state.user?`<span class="card-free">${icon('trophy')}${T('Free for teachers')}</span>`:''}</div>
  <div class="card-body"><h3><a class="lc-title" title="${esc(g.title)}" ${press} tabindex="-1">${esc(g.title)}</a></h3>
   ${!compact&&facts?`<div class="card-meta">${facts}</div>`:''}
   ${!compact&&about?`<div class="lc-text"><p class="card-desc">${esc(about)}</p>${more}</div>`:''}
   ${compact?'':`<div class="lc-actions"><a class="lc-launch" ${press}>${launch}</a>${paper?'':preview?`<span class="lc-details">${T('Details')}</span>`:`<a data-nav class="lc-details" href="${esc(details)}">${T('Details')}<span class="sr-only">: ${esc(g.title)}</span></a>`}</div>`}
   <div class="card-foot">${creatorLine(g)}${starBadge(g)}</div>
  </div></article>`;
}
// "More" opens a box under the card with the whole text of the game. One box is open at a time.
function closeInside(focus=false){
 const box=$('.lc-box');if(!box)return;
 const card=box.closest('.launch-card'),button=$('.lc-more',card);
 box.remove();card.classList.remove('is-open');button?.setAttribute('aria-expanded','false');if(focus)button?.focus();
}
function placeInside(card,box){
 const grid=card.parentElement.getBoundingClientRect(),own=card.getBoundingClientRect(),edge=document.documentElement.clientWidth-8;
 const width=Math.min(Math.max(own.width*2+21,320),grid.width,edge-8),left=Math.max(8,Math.min(own.left,Math.min(grid.right,edge)-width));
 box.style.width=width+'px';box.style.left=left-own.left-card.clientLeft+'px';
 box.style.setProperty('--at',Math.max(24,own.left-left+34)+'px');
}
async function openInside(button){
 const card=button.closest('.launch-card'),mine=Boolean($('.lc-box',card));closeInside();if(mine)return;
 const box=document.createElement('section'),title=$('.lc-title',card).textContent;
 box.className='lc-box';box.id='lc-box';box.setAttribute('aria-label',title);
 box.innerHTML=`<div class="lc-box-head"><b>${T('What’s inside')}</b><h4>${esc(title)}</h4><button type="button" class="lc-box-close" data-action="card-less" ${A('Close')}>${icon('close')}</button></div><div class="lc-box-text authored-description">${esc($('.card-desc',card).textContent)}</div><p class="lc-box-skills" hidden></p>`;
 card.append(box);card.classList.add('is-open');button.setAttribute('aria-expanded','true');button.setAttribute('aria-controls','lc-box');placeInside(card,box);
 const show=()=>box.scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});show();
 let g;try{g=await api('game/'+encodeURIComponent(button.dataset.slug));}catch{return;}
 if(!box.isConnected)return;
 const summary=(g.summary||'').trim(),description=(g.description||'').trim();
 $('.lc-box-text',box).textContent=!description?summary||(g.learning_objective||''):!summary||description.includes(summary.replace(/[….]+$/,''))?description:summary+'\n\n'+description;
 const skills=(g.learning_objective||'').trim(),line=$('.lc-box-skills',box);
 if(skills&&(summary||description)){line.innerHTML=`<b>${T('Skills')}</b> ${esc(skills)}`;line.hidden=false;}
 show();
}
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&$('.lc-box')&&!$('.quickplay')){event.preventDefault();closeInside(true);}});
document.addEventListener('click',event=>{const box=$('.lc-box');if(box&&!event.target.closest('.lc-box,.lc-more'))closeInside();},true);
window.addEventListener('resize',()=>{const box=$('.lc-box');if(box)placeInside(box.closest('.launch-card'),box);});
// Game cards are short (owner, 6 Nov 2026): the picture keeps its full size, the text below is tight,
// and the creator and the merit cap share the bottom line. 'compact' cards (the creator's own shelf)
// leave out the summary, tags and creator; 'compact-by' cards (related games) keep the creator.
function card(g,variant){
 if(launchCards)return launchCard(g,variant);
 if(cleanInstance&&g.creation_type==='paper')return paperCard(g,variant);
 // 'preview' is the publish form's sample card: it shows the game as teachers will see it, with nothing to press.
 const compact=variant==='compact'||variant==='compact-by',preview=variant==='preview',badge=starBadge(g),href=esc(url('game',{id:g.slug}));
 const tags=compact?'':`${g.age_band?`<span class="tag">${ageLabel(g.age_band)}</span>`:''}${g.classroom_mode?`<span class="tag blue">${T(g.classroom_mode)}</span>`:''}`;
 const foot=`<div class="card-foot">${creatorLine(g)}${badge}</div>`;
 return `<article class="gcard${compact?' compact':''}" data-game-id="${esc(g.id)}"><div class="thumb-wrap"><a data-nav class="thumb" href="${href}" aria-label="${esc(g.title)}">${gameCover(g,'empty-cover','loading="lazy" width="960" height="540"')}</a>${preview?'':playButton(g,'card-play')+(onMain||(g.status&&g.status!=='published')?'':bagButton(g))+(wellUI?.cardLink(g)||'')}${g.members_only&&!state.user?`<span class="card-free">${icon('trophy')}${T('Free for teachers')}</span>`:''}</div><div class="card-body"><div class="card-subject">${g.language_focus?esc(g.language_focus):T('Classroom game')}</div><h3><a data-nav href="${href}">${esc(g.title)}</a></h3>${g.summary?`<p class="card-desc">${esc(g.summary)}</p>`:''}${tags?`<div class="card-meta">${tags}</div>`:''}${foot}</div></article>`;
}
function recipeCredit(r){const name=r.display_name||r.username;return `<a data-nav class="recipe-credit" href="${url('profile',{creator:r.username})}">${creatorAvatar(r)}<span><b>${esc(name)}</b><small>@${esc(r.username)}</small></span></a>`;}
function recipeCard(r){return `<article class="recipe-card community-recipe"><div class="row"><div class="recipe-icon">${icon('code')}</div><span class="tag">${T(r.kind==='game'?'With a game':'Prompt only')}</span></div><h3><a data-nav href="${url('recipe',{id:r.id})}">${esc(r.title)}</a></h3>${r.summary?`<p>${esc(r.summary)}</p>`:''}<div class="recipe-meta">${[r.subject,r.made_with,r.game_language].filter(Boolean).map(value=>`<span class="tag">${esc(value)}</span>`).join('')}</div>${recipeCredit(r)}<div class="recipe-actions">${link('recipe','Read prompt','',{id:r.id})}${r.game?link('game','Play game','',{id:r.game.slug}):''}</div></article>`;}
function recipeCards(rows,filtered=false){return rows.length?`<div class="recipe-grid">${rows.map(recipeCard).join('')}</div>`:`<div class="empty recipe-empty"><div class="recipe-icon">${icon('code')}</div><h2>${T(filtered?'No matching recipes yet.':'Every great game starts with an idea.')}</h2>${filtered||!visitorShut()?`<p>${T(filtered?'Try a different search or browse all recipes.':'Share the prompt behind your game, or contribute a prompt on its own. Published contributions will appear here with your name.')}</p><div class="row">${filtered?link('recipes','View all recipes','btn btn-outline'):link('share-recipe','Share a prompt','btn btn-primary')}${!filtered?link('publish','Upload a game','btn btn-outline'):''}</div>`:''}</div>`;}
// The home page's welcome is one band (6 Nov 2026): the headline and subject chips share a line, and
// the board picture below shows today's game beside Popular now, so real games start on the first
// screen. The search lives in the top bar.
function homeBand(){return `<section class="home-band" aria-labelledby="home-heading"><div class="wrap band-inner"><div class="band-title"><h1 id="home-heading">${T('Classroom games made by teachers')}</h1>${cleanInstance?`<p class="band-free">${T('Every game is free.')}</p>`:''}</div><nav class="band-chips" ${A('Browse by subject')}>${TOP_SUBJECTS.map(subject=>link('games',subject,'chip',{subject})).join('')}</nav></div></section>`;}
function homeResources(){
 // Where the lesson library is open it has its own door; elsewhere building a lesson sits with the curricula.
 const library=lessonLibraryLink(T('Find a lesson'),'btn btn-outline');
 const lessons=lessonsOpen&&library?`<article class="panel home-resource"><h2>${icon('book')}${T('Lessons')}</h2><p>${T('Find ready-to-use classroom questions, or make a lesson of your own.')}</p>
 <div class="row">${library}${link('make-lesson','Make a lesson','btn btn-outline')}</div></article>`:'';
 const build=lessonsOpen&&!library?link('make-lesson','Build your own lesson','btn btn-outline'):'';
 return `<section class="home-resources" ${A(lessons?'Lessons & curricula':'Full curricula')}><div class="wrap home-resource-grid">
 ${cleanInstance?`<article class="panel home-resource paper-home">
   <h2>${icon('paper')}${T('Paper & Whiteboard Activities')}</h2><p>${T('No devices required')}</p>
   <div class="row">${link('paper','Browse activities','btn btn-outline')}${paperUpload('text-link')}</div>
 </article>`:''}
 ${lessons}<article class="panel home-resource"><h2>${icon('folder')}${T('Full curricula')}</h2><p>${T('Plan several classes together, with games in order for each class.')}</p>
 <div class="row">${link('collections','Find a full curriculum','btn btn-outline')}${build}</div></article></div></section>`;
}
// Today's game is the same for everyone on a given day (UTC), chosen from the newest games and
// preferring ones with a picture.
function todaysGame(games){
 const day=Math.floor(Date.now()/864e5),settled=games.filter(g=>!g.published_at||Date.parse(g.published_at)<day*864e5);
 const pictured=settled.filter(g=>g.thumbnail),pool=pictured.length?pictured:settled;
 // A small hash of the day and each game's address, so the order of the list never matters.
 const score=g=>{let h=2166136261^day;for(const ch of String(g.slug))h=Math.imul(h^ch.codePointAt(0),16777619);return h>>>0;};
 return pool.reduce((best,g)=>!best||score(g)<score(best)?g:best,null);
}
function boardCover(g){return gameCover(g,'empty-cover','width="960" height="540"');}
function todayCaption(g){
 return `<div class="tc-text"><small>${g.language_focus?esc(g.language_focus):T('Classroom game')}</small><a ${launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}"`}>${esc(g.title)}</a><span class="tc-by">${cardMaker(g)}<span>${esc(g.display_name||g.username)}</span>${starBadge(g)}</span></div>${playButton(g,'btn btn-primary',T('Play now'))}`;
}
function todayBoard(g,readyByDefault=true){
 const ready=readyContent(),hasReady=ready.lesson.length>0||ready.played.length>0||Boolean(ready.next);
 if(!g&&!hasReady)return '';
 const showReady=!g||Boolean(ready.next?.weeks?.length)||readyByDefault&&(ready.lesson.length>0||ready.played.length>0);
 const spin=g&&spinPool.length>1?`<button type="button" class="board-spin" data-action="spin">${icon('shuffle')}${T('Spin')}</button>`:'';
 const toReady=hasReady?`<button type="button" class="board-switch" data-action="board-view" data-view="ready">${icon('board')}${T('Ready for class')}</button>`:'';
 const today=g?`${boardCover(g)}<span class="today-label">${icon('spark')}${T('Today’s game')}</span><div class="board-buttons">${toReady}${spin}</div><div class="today-caption">${todayCaption(g)}</div>`:'';
 return `<div class="today-board${hasReady&&showReady?' show-ready':''}" data-slug="${g?esc(g.slug):''}"><div class="classroom-board"><div class="board-screen">${today}${readyView(ready,Boolean(g))}</div></div><div class="board-base"></div><p class="sr-only" role="status" data-spin-said></p></div>`;
}
// Ready for class (the owner's proposal, 7 Nov 2026): this board's lesson bag and the games played on it show
// as one-tap tiles on the board, in place of today's game, and one tap brings today's game back. Both lists
// live in this browser only; game pictures come from the games already on the page (or one lesson lookup).
const knownGames=new Map();
function rememberGames(list){(list||[]).forEach(g=>{if(g?.slug)knownGames.set(g.slug,{...(knownGames.get(g.slug)||{}),...g});});}
function readyContent(){
 const lesson=onMain?[]:(lessonUI?.bag?.games()||[]).map(item=>({...item,...(knownGames.get(item.slug)||{}),slug:item.slug}));
 return {lesson,played:playedSlugs().map(slug=>knownGames.get(slug)).filter(Boolean).slice(0,4),next:onMain?null:nextClassData};
}
function readyTile(g,named=false){return gameCover(g,'reel-blank','loading="lazy"',named?g.title:'');}
// A game that is gone (taken down) leaves this browser's bag and the games played on this board.
function forgetGone(slugs){
 const gone=new Set(slugs.filter(Boolean));if(!gone.size)return;
 const played=playedSlugs();if(played.some(slug=>gone.has(slug)))storeList(PLAYED_KEY,played.filter(slug=>!gone.has(slug)));
 const removed=[...gone].filter(slug=>lessonUI?.bag?.has(slug)).map(slug=>lessonUI.bag.remove(slug)).filter(Boolean).length;
 if(removed)toast(text('{count} games are no longer available and were taken out of your bag.',{count:removed}));
 refreshReady();
}
function readyView(ready,withToday){
 if(!ready.lesson.length&&!ready.played.length&&!ready.next)return '';
 const lesson=ready.lesson.length?`<section class="ready-block"><h3>${T('Your playlist · {count} games',{count:ready.lesson.length})}</h3><div class="ready-thumbs">${ready.lesson.slice(0,4).map((g,i)=>`<span class="ready-thumb" title="${esc(g.title||'')}">${readyTile(g,true)}<em aria-hidden="true">${i+1}</em></span>`).join('')}${ready.lesson.length>4?`<span class="ready-more" aria-hidden="true">+${ready.lesson.length-4}</span><span class="sr-only">${T('{count} more games',{count:ready.lesson.length-4})}</span>`:''}</div><a class="btn btn-primary" data-nav href="${esc(lessonUI.bag.playUrl())}">${icon('play')}${T('Play in order')}</a></section>`:'';
 const played=ready.played.length?`<section class="ready-block"><h3>${T('Played on this board')}</h3><div class="ready-thumbs">${ready.played.map(g=>`<button type="button" class="ready-thumb" data-action="quickplay" data-slug="${esc(g.slug)}"${g.members_only?' data-locked="1"':''} ${A('Play {title}',{title:g.title||g.slug})}>${readyTile(g)}<i>${icon('play')}</i></button>`).join('')}</div></section>`:'';
 const toToday=withToday?`<div class="board-buttons"><button type="button" class="board-switch" data-action="board-view" data-view="today">${icon('spark')}${T('Today’s game')}</button></div>`:'';
 return `<div class="ready-view"><span class="today-label">${icon('board')}${T('Ready for class')}</span>${toToday}<div class="ready-panel">${nextClassBlock(ready.next)}${lesson}${played}</div></div>`;
}
// The bag changed on this page (＋ on a card): the board follows.
function refreshReady(){
 const board=$('.today-board'),ready=readyContent(),hasReady=ready.lesson.length>0||ready.played.length>0||Boolean(ready.next);
 if(!board){const row=$('.home-today .today-row')||$('.board-grid');if(hasReady&&row)row.insertAdjacentHTML('afterbegin',todayBoard(null));return;}
 const withToday=Boolean(board.dataset.slug);
 if(!hasReady&&!withToday){board.remove();return;}
 const view=$('.ready-view',board),screen=$('.board-screen',board);
 if(view)view.outerHTML=readyView(ready,withToday);else if(hasReady)screen.insertAdjacentHTML('beforeend',readyView(ready,withToday));
 const buttons=$('.board-screen>.board-buttons',board);
 if(buttons&&hasReady&&!$('[data-view="ready"]',buttons))buttons.insertAdjacentHTML('afterbegin',`<button type="button" class="board-switch" data-action="board-view" data-view="ready">${icon('board')}${T('Ready for class')}</button>`);
 if(buttons&&!hasReady)$('[data-view="ready"]',buttons)?.remove();
 if(!hasReady)board.classList.remove('show-ready');
}
// Spin (the owner's proposal, 7 Nov 2026): the board flicks through game pictures like a slot machine and
// stops on one, so the class picks without anyone typing in front of them. The reel holds the home page's
// games and Popular now; games a visitor could not play (the owner's carousel games) stay out of it, so the
// class's moment never ends on a sign-in card. On the main site everyone counts as a visitor: it never knows
// who is signed in. Nothing is sent to the server, and nothing starts until a tap.
let spinPool=[],spinBusy=false;
function spinCandidates(games){
 const seen=new Set();
 return games.filter(g=>g&&g.slug&&!seen.has(g.slug)&&seen.add(g.slug)&&(!g.status||g.status==='published')&&!(g.members_only&&!state.user));
}
function reelTile(g){return `<span class="reel-blank">${icon('board')}<b>${esc(g.title)}</b>${g.thumbnail?`<img src="${esc(g.thumbnail)}" data-game-cover alt=""><template></template>`:''}</span>`;}
const pickAt=n=>crypto.getRandomValues(new Uint32Array(1))[0]%n;
async function spinBoard(button){
 const board=button.closest('.today-board'),screen=board&&$('.board-screen',board);
 const pool=spinPool.filter(g=>g.slug!==board?.dataset.slug);
 if(spinBusy||!screen||!pool.length)return;
 spinBusy=true;button.setAttribute('aria-disabled','true');board.classList.remove('is-picked');$('.board-flash',board)?.remove();
 const pick=pool[pickAt(pool.length)];
 if(!matchMedia('(prefers-reduced-motion: reduce)').matches){
  // Six pictures flick past and the pick lands last, in a gold window. Few, calm frames: the board never
  // changes more than six times in any second, so mixed light and dark pictures cannot flash (WCAG 2.3.1).
  const frames=Array.from({length:6},()=>pool[pickAt(pool.length)]).concat(pick);
  const reel=document.createElement('div');reel.className='board-reel';reel.setAttribute('aria-hidden','true');
  reel.innerHTML=`<div class="board-reel-strip">${frames.map(reelTile).join('')}</div>`;
  screen.append(reel);board.classList.add('is-spinning');
  const strip=reel.firstElementChild,picture=strip.lastElementChild.querySelector('img');
  await Promise.race([picture?.decode?picture.decode().catch(()=>{}):null,new Promise(resolve=>setTimeout(resolve,700))]);
  // The strip is one window tall, so a percentage stops on the pick even if the board is resized mid-spin.
  await strip.animate([{transform:'translateY(0)'},{transform:`translateY(-${(frames.length-1)*100}%)`}],
   {duration:2400,easing:'cubic-bezier(.3,.3,.2,1)',fill:'forwards'}).finished.catch(()=>{});
 }
 if(board.isConnected)showSpinPick(board,pick);
 spinBusy=false;button.removeAttribute('aria-disabled');
}
function showSpinPick(board,g){
 board.dataset.slug=g.slug;
 const screen=$('.board-screen',board),old=$(':scope>img,:scope>.empty-cover',screen);
 if(old){if(old.nextElementSibling instanceof HTMLTemplateElement)old.nextElementSibling.remove();old.outerHTML=boardCover(g);}
 $('.today-label',board).innerHTML=`${icon('shuffle')}${T('Picked by the class')}`;
 $('.today-caption',board).innerHTML=todayCaption(g);
 $('.board-reel',board)?.remove();
 screen.insertAdjacentHTML('beforeend',`<span class="board-flash" aria-hidden="true">${icon('spark')}${icon('spark')}</span>`);
 board.classList.remove('is-spinning');board.classList.add('is-picked');
 $('[data-spin-said]',board).innerHTML=T('Picked by the class: {title}',{title:g.title});
}
async function home(){
 const nextLoad=loadNextClass();
 const [data,recipeData,chart,moments]=await Promise.all([api('catalogue?sort=newest'),api('recipes'),api('popular').catch(()=>null),api('moments').catch(()=>null)]);const games=data.games;
 const boardGames=cleanInstance?games.filter(g=>g.creation_type!=='paper'):games;
 spinPool=spinCandidates([...boardGames,...(chart?.games||[])]);
 await Promise.race([nextLoad,new Promise(done=>setTimeout(done,1500))]);
 nextLoad.then(()=>{if(document.body.dataset.view==='home')refreshReady();});
 rememberGames(games);rememberGames(chart?.games);
 // The bag and the games played here may hold games that are not on the home page: one lookup brings their
 // pictures, and a game it no longer finds (taken down) leaves the bag and the board.
 await fillKnownGames([...(lessonUI?.bag?.games()||[]).map(g=>g.slug),...playedSlugs()]);
 if(boardWide())return boardHome(games);
 return `${boardOffer()}${homeBand()}<section class="home-today"><div class="wrap today-row${boardGames.length?'':' chart-only'}">${todayBoard(todaysGame(boardGames),false)}${popularChart(chart,true)}</div></section>${quickStarts(moments?.moments)}
 <section class="section home-games"><div class="wrap"><div class="discovery-main"><div class="section-head"><h2>${T('Browse games by picture')}</h2><a data-nav class="text-link" href="${url('games')}">${T('Explore all games')}${icon('arrow')}</a></div>${games.length?`<div class="game-grid" data-fit-rows="2">${games.slice(0,16).map(card).join('')}</div>`:`<div class="empty"><h2>${T('No games yet')}</h2><p>${T(cleanInstance?'Published games will appear here.':'Made a classroom game with ChatGPT, Claude, Gemini, or another tool? Bring it here. Your work gets a page, your name, and a place in the library.')}</p>${!cleanInstance||state.user?link('publish','Publish a game','btn btn-primary'):''}</div>`}</div></div></section>
 ${homeResources()}
 <section class="section section-alt"><div class="wrap"><div class="section-head"><div><div class="kicker">${T('How it works')}</div><h2>${T("A good lesson is three steps away.")}</h2></div>${link('how','How it works','text-link')}</div><div class="steps">${[['1','Find your class’s next favourite','Browse by subject and level, then open a game that fits your lesson.'],['2','Put it on the board','Open the game on your shared screen. Invite the whole class to think and play.'],['3','Make it your own moment','Pause, ask why, change teams. You lead the lesson; the game starts the conversation.']].map(([n,h,p])=>`<div class="step"><span class="step-number">${n}</span><div><h3>${T(h)}</h3><p>${T(p)}</p></div></div>`).join('')}</div></div></section>
 ${visitorShut()?'':`<section class="section"><div class="wrap"><div class="creator-band"><div><div class="kicker">${T('For creators')}</div><h2>${T('Make something your class will love.')}</h2><p>${T("Made a classroom game with ChatGPT, Claude, Gemini, or another tool? Bring it here. Your work gets a page, your name, and a place in the library.")}</p><a data-nav class="btn btn-primary" href="${url('publish')}">${T('Publish a game')}${icon('arrow')}</a></div><div class="creator-methods">${[['link','Public link','Share a creation already hosted elsewhere','external'],['code','Paste HTML','Bring your self-contained game code','paste'],['folder','Folder / ZIP','Upload your files and keep them together','static_zip']].map(([i,h,p,m])=>`<a data-nav href="${url('publish',{method:m})}">${icon(i)}<span>${T(h)}<small>${T(p)}</small></span>${icon('arrow')}</a>`).join('')}</div></div></div></section>`}
 <section class="section section-alt"><div class="wrap"><div class="section-head"><div><div class="kicker">${T('Game recipes')}</div><h2>${T("Good ideas are worth sharing.")}</h2><p>${T("Prompts shared by teachers, with a game or simply an idea to build on.")}</p></div>${link('recipes','View recipes','text-link')}</div>${recipeCards(recipeData.recipes.slice(0,3))}</div></section>
 <section class="section"><div class="wrap"><div class="founder-panel"><div class="founder-art">${icon('trophy')}</div><div class="grow"><div class="kicker">${T('Founding creators')}</div><h2>${T('Help shape the home for teacher-made games.')}</h2><p>${T("An early group of teachers, sharing useful games and helping us build a better place for everyone who follows.")}</p></div>${link('creators','Meet the idea','btn btn-outline')}</div></div></section>`;
}
function paperCatalogue(data,filters){
 const {q,mode,sort}=data.filters;
 const hasFilters=Boolean(q||mode||data.filters.subject||data.filters.category);
 const reset=link('paper','Clear filters');
 const formats=[['','All formats'],...PAPER_FORMATS];
 const sorts=[['discover','Discover'],['newest','Newest'],['updated','Recently updated'],['title','Title A–Z']];
 const hidden=['subject','category'].filter(k=>data.filters[k]).map(k=>`<input type="hidden" name="${k}" value="${esc(data.filters[k])}">`).join('');
 const list=data.games.length?data.games.map(card).join(''):`<div class="empty">
   ${icon('paper')}<h2>${T(hasFilters?'No matching activities':'No activities yet')}</h2>
   ${hasFilters?`<p>${T('Try another subject or a shorter search.')}</p>${reset}`:paperUpload('btn btn-blue')}
 </div>`;
 return `<section class="page-top"><div class="wrap">
   ${lessonUI.modeSwitch('paper')}
   <div class="paper-intro">
    <div><span class="paper-badge">${icon('paper')}${T('No devices required')}</span>
     <h1>${T('Paper & Whiteboard Activities')}</h1>
     <p>${T('Find everything you need to run each activity right here.')}</p>
    </div>
    ${paperUpload('btn btn-primary')}
   </div>
  </div></section>
  <section class="paper-gallery"><div class="wrap">
   <form data-form="catalogue" role="search">
    <input type="hidden" name="type" value="paper">${hidden}
    <div class="catalogue-toolbar">
     <div class="search-box">${icon('search')}
      <input type="search" name="q" maxlength="200" value="${esc(q)}" placeholder="${esc(text('Search activities'))}" data-p="Search activities" ${A('Search activities')}>
      <button type="submit" class="btn btn-blue">${T('Search')}</button>
     </div>
     <select name="activity_mobile" ${A('Activity format')}>${formats.map(([id,label])=>option(id,label,id===mode)).join('')}</select>
     <select name="sort" ${A('Sort activities')}>${sorts.map(([id,label])=>option(id,label,id===sort)).join('')}</select>
    </div>
    <fieldset class="paper-formats"><legend class="sr-only">${T('Activity format')}</legend>
     ${formats.map(([id,label,glyph])=>`<label><input type="radio" class="sr-only" name="mode" value="${id}"${id===mode?' checked':''}><span class="chip">${glyph?icon(glyph):''}${T(label)}</span></label>`).join('')}
    </fieldset>
   </form>
   <div class="results-line">
    <span id="catalogue-count" role="status" tabindex="-1">${data.total===1?T('1 activity'):T('Showing {count} of {total} activities',{count:data.games.length,total:data.total})}</span>
    ${hasFilters?reset:''}
   </div>
   <div class="game-grid" id="catalogue-games">${list}</div>
   ${data.page<data.pages?`<div class="catalogue-more"><button type="button" class="btn btn-blue" data-action="more-games" data-query="${esc(filters.toString())}" data-next-page="${data.page+1}">${T('Show more activities')}</button></div>`:''}
  </div></section>`;
}
async function cataloguePage(params){
 const filters=new URLSearchParams(params);filters.delete('view');
 const paper=cleanInstance&&filters.get('type')==='paper';
 const [data,chart]=await Promise.all([api('catalogue?'+filters),paper?null:api('popular').catch(()=>null)]);
 filters.set('sort',data.filters.sort);if(data.filters.seed)filters.set('seed',data.filters.seed);
 if(paper)return paperCatalogue(data,filters);
 const subject=params.get('subject')||'';
 const coded=data.code?`<div class="catalogue-code"><a data-nav href="${esc(url('game',{id:data.code.slug}))}"><span class="sg-code-chip">${esc(data.code.board_code)}</span><span><small>${T('Board code')}</small><b>${esc(data.code.title)}</b></span></a>${playButton(data.code,'btn btn-primary',T('Play'))}</div>`:'';
 return `${pageTop('Games','Find something that fits today’s lesson.',lessonUI.modeSwitch('games'))}<section class="section catalogue-section"><div class="wrap discovery-layout">${popularChart(chart)}<div class="discovery-main"><form data-form="catalogue"><div class="catalogue-toolbar">${searchBox(params.get('q')||'')}<label><span class="sr-only">${T("Sort games")}</span><select name="sort" data-a="Sort games" aria-label="${esc(text("Sort games"))}">${[['discover','Discover'],['newest','Newest'],['popular','Most opened'],['remixed','Most remixed'],['updated','Recently updated'],['title','Title A–Z']].map(([v,k])=>`<option value="${v}" ${data.filters.sort===v?'selected':''} data-t="${k}">${esc(text(k))}</option>`).join('')}</select></label><button type="button" class="btn btn-outline" data-action="shuffle">${icon('shuffle')}${T('Mix it up')}</button></div>${agentSearchSoon()}<div class="catalogue-filters">${['','English / ESL','Mathematics','Phonics','Vocabulary','Mandarin'].map(s=>`<button type="button" class="chip" data-subject="${esc(s)}" aria-pressed="${subject===s}">${T(s||'All subjects')}</button>`).join('')}${momentChip(params)}<details class="extra-filters"><summary class="chip">${T('More filters')} ${icon('chevron')}</summary><div class="field-row"><label class="field mobile-subject-field">${T('Subject')}<select name="subject_mobile">${['','English / ESL','Mathematics','Phonics','Vocabulary','Mandarin'].map(s=>`<option value="${esc(s)}" data-t="${esc(s||'All subjects')}" ${subject===s?'selected':''}>${esc(text(s||'All subjects'))}</option>`).join('')}</select></label><label class="field">${T('Age / level')}<select name="age"><option value="" data-t="All ages">${text('All ages')}</option>${state.ages.map(a=>`<option ${params.get('age')===a?'selected':''}>${esc(a)}</option>`).join('')}</select></label><label class="field">${T('Classroom mode')}<select name="mode"><option value="" data-t="All modes">${text('All modes')}</option><option value="Teams" ${params.get('mode')==='Teams'?'selected':''} data-t="Teams">${text('Teams')}</option></select></label><label class="field">${T('Lesson moment')}<select name="moment"><option value="" data-t="All moments">${text('All moments')}</option>${MOMENTS.map(([key,label])=>`<option value="${key}" ${params.get('moment')===key?'selected':''} data-t="${label}">${esc(text(label))}</option>`).join('')}</select></label></div></details></div><input type="hidden" name="subject" value="${esc(subject)}"></form>${coded}<div class="results-line"><span>${T('{count} games',{count:data.total})}${data.filters.sort==='discover'?' · '+T('Daily discovery order'):''}</span>${link('games','Clear filters')}</div><div class="game-grid catalogue-grid" id="catalogue-games">${data.games.length?data.games.map(card).join(''):data.code?'':`<div class="empty"><h2>${T('No games found')}</h2><p>${T("Try another subject or a shorter search.")}</p>${link('games','Clear filters','btn btn-blue')}</div>`}</div><div class="catalogue-more"><p id="catalogue-count" class="small muted" role="status" tabindex="-1">${T('Showing {count} of {total} games',{count:data.games.length,total:data.total})}</p>${data.page<data.pages?`<button type="button" class="btn btn-blue" data-action="more-games" data-query="${esc(filters.toString())}" data-next-page="${data.page+1}">${T('Show more games')}</button>`:''}</div>${data.pages>1?`<nav class="row pagination" ${A('Game pages')}>${Array.from({length:data.pages},(_,n)=>`<a data-nav class="btn btn-outline" ${n+1===data.page?'aria-current="page"':''} href="${url('games',{...Object.fromEntries(filters),page:n+1})}">${n+1}</a>`).join('')}</nav>`:''}</div></div></section>`;
}
function facts(g){return `<div class="game-facts">${[['Age / level',g.age_band],['Classroom mode',g.classroom_mode],['Subject',g.language_focus],['Version',g.current_version||1]].map(([label,value])=>`<div class="fact"><small>${T(label)}</small><b>${!value?T('Not specified'):label==='Classroom mode'?T(value):label==='Age / level'?ageLabel(value):esc(value)}</b></div>`).join('')}</div>`;}
// One graduation cap that levels up with the number of stars a game has (the owner's chart, 6 Nov
// 2026): charcoal at 0, green from 1, red from 10, bronze with a short tassel from 50, silver with a
// longer tassel from 100 and gold with a full tassel from 500. The tassel bands count up: 1, 2, 3.
// Colours: board highlight, board, board shadow, crown, button, outline. Drawn in code, so it stays
// sharp at every size and needs no image files.
const CAP_TIERS=[
 [500,'gold',['#fdda59','#eeb025','#e09811','#c37400','#bd7203','#864700'],{fill:'#e3a21c',knob:282,r:19,top:298,bottom:446,a:22,b:54,bands:3}],
 [100,'silver',['#e5e8ee','#bfcad4','#a5b2c0','#6b7b8d','#657384','#425462'],{fill:'#64748a',knob:274,r:16,top:290,bottom:406,a:18,b:46,bands:2}],
 [50,'bronze',['#f7a966','#e58e48','#d67b35','#ab5217','#a84f0f','#732a03'],{fill:'#c96a2a',knob:274,r:16,top:290,bottom:378,a:18,b:42,bands:1}],
 [10,'red',['#fe5659','#f6343a','#e22126','#aa0608','#a80305','#6a0102'],null],
 [1,'green',['#18cd60','#06a741','#028c30','#015a17','#02500f','#003601'],null],
 [0,'charcoal',['#788089','#626a73','#535b62','#353b41','#31383c','#202128'],null]
];
function capTier(count){const n=Math.max(Number(count)||0,0);return CAP_TIERS.find(([from])=>n>=from);}
const CAP_BOARD='M35.75 125.55L222.25 22.45Q252 6 281.75 22.45L468.25 125.55Q498 142 468.25 158.45L281.75 261.55Q252 278 222.25 261.55L35.75 158.45Q6 142 35.75 125.55Z';
// The viewer's own star: a small gold star pinned on the cap's corner, so starred and not starred
// differ by shape, not only by the button's colour.
const CAP_STAR='M420 -10L443.5 49.6L507.5 53.6L458 94.4L474.1 156.4L420 122L365.9 156.4L382 94.4L332.5 53.6L396.5 49.6Z';
let capSeq=0;
function starCap(count,mine=false){
 const [,name,[light,board,shade,crown,button,ink],tassel]=capTier(count),shine='cap-shine-'+(++capSeq);
 let hang='';
 if(tassel){
  // The tassel hangs from under the board's right corner: cord, knob, then the tassel with its bands.
  const {fill,knob,r,top,bottom,a,b,bands}=tassel,x=458,half=y=>a+(b-a)*(y-top)/(bottom-top),parts=[],fringe=bottom-(bottom-top)*.3;
  for(let i=0;i<bands;i++){const y1=top+14+i*24,y2=y1+12;parts.push(`<path d="M${(x-half(y1)).toFixed(1)} ${y1}H${(x+half(y1)).toFixed(1)}L${(x+half(y2)).toFixed(1)} ${y2}H${(x-half(y2)).toFixed(1)}Z" fill="#fff4dc"/>`);}
  for(const f of [-.55,-.18,.18,.55])parts.push(`<path d="M${(x+f*b).toFixed(1)} ${fringe.toFixed(1)}V${bottom-6}" stroke="${ink}" stroke-width="4" stroke-linecap="round" opacity=".5"/>`);
  hang=`<path d="M${x} 168V${knob}" stroke="${ink}" stroke-width="17" stroke-linecap="round"/><path d="M${x} 168V${knob}" stroke="${fill}" stroke-width="8"/><path d="M${x-a} ${top}H${x+a}L${x+b} ${bottom}H${x-b}Z" fill="${fill}" stroke="${ink}" stroke-width="8" stroke-linejoin="round"/>${parts.join('')}<circle cx="${x}" cy="${knob}" r="${r}" fill="${fill}" stroke="${ink}" stroke-width="8"/>`;
 }
 return `<svg class="star-cap cap-${name}" viewBox="-10 -10 524 400" width="1.965em" height="1.5em" overflow="visible" aria-hidden="true" focusable="false"><defs><radialGradient id="${shine}" cx=".32" cy=".22" r=".85"><stop offset="0" stop-color="${light}"/><stop offset=".5" stop-color="${board}"/><stop offset="1" stop-color="${shade}"/></radialGradient></defs><path class="cap-crown" d="M89 150V312A163 68 0 0 0 415 312V150Z" fill="${crown}" stroke="${ink}" stroke-width="12" stroke-linejoin="round"/>${hang}<path class="cap-board" d="${CAP_BOARD}" fill="url(#${shine})" stroke="${ink}" stroke-width="12" stroke-linejoin="round"/><ellipse cx="252" cy="121" rx="25" ry="16" fill="${button}"/>${mine?`<g class="cap-mine"><path d="${CAP_STAR}" fill="#fff" stroke="#fff" stroke-width="34" stroke-linejoin="round"/><path d="${CAP_STAR}" fill="#ffc634" stroke="#8a4a00" stroke-width="12" stroke-linejoin="round"/></g>`:''}</svg>`;
}
function starBadge(g){const count=g.stars?.count??0;return g.status==='published'||count?`<p class="card-stars">${starCap(count)}<span aria-hidden="true">${esc(count)}</span><span class="sr-only">${T('{count} merits',{count})}</span></p>`:'';}
function starButton(){
 const s=currentRatings&&currentRatings.stars;if(!s)return '';
 const viewer=s.viewer||{},count=s.count||0,starred=!!viewer.starred,readOnly=!s.viewer||viewer.reason==='own_game'||!!viewer.held;
 if(viewer.reason==='not_published')return '';
 const label=readOnly?A('{count} merits',{count}):A(starred?'Take back your merit':'Give this game a merit');
 return `<button type="button" class="btn btn-outline star-toggle${starred?' on':''}" data-action="star-toggle" ${label}${readOnly?' disabled':''}>${starCap(count,starred)}<span class="star-count" aria-hidden="true">${esc(count)}</span></button><span class="sr-only" aria-live="polite">${T('{count} merits',{count})}</span>`;
}
// Updated in place: focus stays where the teacher left it (no ring after a tap) and the
// existing live region announces the new count.
function paintStars(){
 const slot=$('#star-slot');if(!slot)return;
 const button=slot.querySelector('.star-toggle'),live=slot.querySelector('[aria-live]');
 const next=document.createElement('template');next.innerHTML=starButton();
 const fresh=next.content.querySelector('.star-toggle'),freshLive=next.content.querySelector('[aria-live]');
 if(!button||!live||!fresh||!freshLive){slot.innerHTML=starButton();return;}
 for(const name of button.getAttributeNames())if(!fresh.hasAttribute(name))button.removeAttribute(name);
 for(const name of fresh.getAttributeNames())button.setAttribute(name,fresh.getAttribute(name));
 button.innerHTML=fresh.innerHTML;live.innerHTML=freshLive.innerHTML;
}
let starBusy=false;
async function toggleStar(button){
 const s=currentRatings&&currentRatings.stars,game=currentGame;if(!s||!game||starBusy)return;
 const was=!!(s.viewer&&s.viewer.starred);
 starBusy=true;button.setAttribute('aria-busy','true');
 try{const result=await postRating('/api/community/game/'+encodeURIComponent(game.slug)+'/stars'+(s.viewer&&s.viewer.starred?'/delete':''),{});if(currentGame===game)currentRatings={...currentRatings,stars:result};}
 catch(error){
  // The page may be out of date (changed in another tab, or by a moderator): fetch the true state so the next tap works.
  const fresh=await api('game/'+encodeURIComponent(game.slug)+'/ratings').catch(()=>null);
  if(fresh&&fresh.stars&&currentGame===game)currentRatings={...currentRatings,stars:fresh.stars};
  toast(error.message);
 }
 finally{
  starBusy=false;
  if(currentGame===game){paintStars();const now=currentRatings.stars&&currentRatings.stars.viewer;if(!was&&now&&now.starred)celebrateStar($('#star-slot .star-toggle'));}
 }
}
// The cap is tossed in the air, turning once, and a ring of sparks flies out when a star is added;
// nothing moves for reduced motion.
function celebrateStar(button){
 if(!button||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 const front=button.querySelector('.star-cap');if(!front)return;
 const box=button.getBoundingClientRect(),star=front.getBoundingClientRect();
 const burst=document.createElement('span');burst.className='star-burst';burst.setAttribute('aria-hidden','true');burst.innerHTML='<i></i>'.repeat(8);
 burst.style.left=(star.left-box.left+star.width/2)+'px';burst.style.top=(star.top-box.top+star.height/2)+'px';
 // A quick unstar and re-star restarts the toss instead of letting the earlier timer cut it short.
 clearTimeout(button._starPop);button.querySelectorAll('.star-burst').forEach(old=>old.remove());
 button.classList.remove('pop');void button.offsetWidth;button.classList.add('pop');button.appendChild(burst);
 button._starPop=setTimeout(()=>{button.classList.remove('pop');burst.remove();},950);
}
function commentItem(c){
 const actions=`${c.status==='pending'?`<span class="tag comment-wait">${T('Waiting for a quick check')}</span>`:''}${c.mine?`<button type="button" class="link-btn" data-action="comment-delete" data-id="${esc(c.id)}">${T('Delete comment')}</button>`:c.status==='visible'?`<button type="button" class="link-btn" data-action="comment-report" data-id="${esc(c.id)}">${T('Report comment')}</button>`:''}`;
 return `<article class="comment${c.status==='pending'?' pending':''}" data-comment="${esc(c.id)}"><div class="comment-head">${c.avatar_url?`<img class="comment-avatar" src="${esc(c.avatar_url)}" alt="" width="32" height="32" loading="lazy">`:''}<b>${esc(c.display_name||c.username)}</b>${c.is_creator?`<span class="comment-badge">${T('Creator')}</span>`:''}<span class="small muted">@${esc(c.username)} · ${esc(dateLabel(c.date))}</span></div><p class="comment-text" lang="${esc(c.lang||'en')}">${esc(c.text)}</p><div class="comment-actions">${actions}</div></article>`;
}
function commentsPanel(){
 const data=currentComments;if(!data||!currentGame||currentGame.status!=='published')return '';
 const viewer=data.viewer,max=(viewer&&viewer.max)||1000;
 const list=[...((viewer&&viewer.pending)||[]),...(data.comments||[])];
 const form=viewer&&viewer.can_comment?`<form class="comment-form" data-form="comment"><label class="field comment-field"><span>${T('Add a comment')}</span><textarea name="body" id="comment-body" rows="3" maxlength="${esc(max)}" required></textarea></label><div class="comment-form-meta"><p class="small muted">${T("Comments are checked before they appear. Please don't include pupils' names, contact details or links.")}</p><span class="small muted" id="comment-count">${T('{count} / {max}',{count:0,max})}</span></div><div class="error" role="alert" id="comment-error" hidden></div><button class="btn btn-primary" type="submit">${T('Post comment')}</button></form>`:`<p class="comment-signin"><button class="btn btn-blue" type="button" data-action="login">${T('Sign in to comment')}</button></p>`;
 const more=data.page<data.pages?`<button type="button" class="btn btn-ghost comments-more" data-action="comments-more">${T('Show more comments')}</button>`:'';
 return `<section class="panel comments-panel" id="comments" aria-labelledby="comments-heading"><h2 id="comments-heading">${T('Comments')}<span class="comment-total">${esc(data.total||0)}</span></h2>${form}<div class="comment-list">${list.length?list.map(commentItem).join(''):`<p class="muted comment-empty">${T('No comments yet. Share how it went in your class.')}</p>`}</div>${more}</section>`;
}
function paintComments(){const panel=$('#comments');if(panel)panel.outerHTML=commentsPanel();}
async function loadComments(page=1){return api('game/'+encodeURIComponent(currentGame.slug)+'/comments'+(page>1?'?page='+page:''));}
async function moreComments(button){button.disabled=true;const next=await loadComments((currentComments.page||1)+1);currentComments={...next,comments:[...currentComments.comments,...next.comments]};paintComments();}
async function submitComment(form){
 const error=$('#comment-error'),button=$('[type="submit"]',form);error.hidden=true;button.disabled=true;
 try{const result=await postRating('/api/community/game/'+encodeURIComponent(currentGame.slug)+'/comments',new FormData(form));currentComments=await loadComments();paintComments();toast(result.status==='visible'?'Your comment is posted.':'Thanks! Your comment will show after a quick check.');}
 catch(e){interfaceMessage(error,e.message);error.hidden=false;button.disabled=false;}
}
async function deleteComment(id){if(!confirm(text('Delete this comment?')))return;await postRating('/api/community/comments/'+encodeURIComponent(id)+'/delete',{});currentComments=await loadComments();paintComments();toast('Your comment was deleted.');}
function showCommentReport(id){
 let dialog=$('#comment-report-dialog');if(!dialog){dialog=document.createElement('dialog');dialog.id='comment-report-dialog';dialog.className='concern-dialog';dialog.setAttribute('aria-labelledby','comment-report-heading');document.body.append(dialog);}
 dialog.innerHTML=`<div class="dialog-head"><h2 id="comment-report-heading">${T('Report this comment')}</h2><button type="button" class="close-dialog" data-close ${A('Close')}>${icon('close')}</button></div><form data-form="comment-report" data-id="${esc(id)}"><div class="error" role="alert" data-report-error hidden></div><fieldset class="report-reasons"><legend>${T('Reason')}</legend>${[['unkind','Unkind or rude'],['personal','Shares personal information'],['spam','Spam or advertising'],['other','Something else']].map(([value,label])=>`<label class="report-reason"><input type="radio" name="reason" value="${value}" required>${T(label)}</label>`).join('')}</fieldset><div class="row report-actions"><button class="btn btn-ghost" type="button" data-close>${T('Cancel')}</button><button class="btn btn-primary" type="submit">${T('Send report')}</button></div></form>`;
 dialog.showModal();
}
async function submitCommentReport(form){
 const error=$('[data-report-error]',form),button=$('[type="submit"]',form);error.hidden=true;button.disabled=true;
 try{await postRating('/api/community/comments/'+encodeURIComponent(form.dataset.id)+'/report',new FormData(form));$('#comment-report-dialog').close();toast('Thank you. Your report has been sent for review.');}
 catch(e){interfaceMessage(error,e.message);error.hidden=false;}
 finally{button.disabled=false;}
}
async function postRating(path,data){
 await refreshState();
 if(!(data instanceof FormData)){const form=new FormData();Object.entries(data).forEach(([key,value])=>form.set(key,value));data=form;}
 data.set('csrf_token',state.csrf);
 const response=await fetch(base+path,{method:'POST',body:data,credentials:'same-origin'});
 const result=await response.json().catch(()=>({}));
 if(!response.ok)throw new Error(result.error||'The request could not be completed. Please try again.');
 return result;
}
// These two notices use the same translations as the classic upload and edit forms.
function linkReviewText(key){
 const copy=$('#link-review-copy');
 return copy?.getAttribute('data-'+key+'-'+language.toLowerCase())||copy?.getAttribute('data-'+key+'-en')||'';
}
function linkReviewNote(key){
 return `<span data-link-note="${key}">${esc(linkReviewText(key))}</span>`;
}
function linkReviewStatus(g){
 const status={draft:'Draft',pending_review:'Pending review',quarantined:'Quarantined',archived:'Archived',unpublished:'Unpublished',rejected:'Rejected'};
 return `<div class="panel" role="status"><span class="tag">${T(status[g.status]||'Private')}</span><p>${linkReviewNote(g.status==='pending_review'?'pending':'hint')}</p></div>`;
}
async function gamePage(params){
 const id=encodeURIComponent(params.get('id')||'');
 const [g,ratings,comments]=await Promise.all([api('game/'+id),api('game/'+id+'/ratings').catch(()=>null),api('game/'+id+'/comments').catch(()=>null)]);
 currentGame=g;currentRatings=ratings;currentComments=comments;
 const staff=cleanInstance&&['admin','moderator'].includes(state.user?.role);
 const held=cleanInstance&&g.status==='quarantined';
 const queue=staff?`<a href="${base}/admin/games?lang=${language}&amp;q=%23${Number(g.id)}${held?'&amp;status=quarantined':''}#upload-${Number(g.id)}" class="btn btn-outline btn-small">${icon('arrow')}${T('Moderation')} · #${Number(g.id)}</a>`:'';
 const intro=`<div class="game-info"><div class="kicker">${g.language_focus?esc(g.language_focus):T('Classroom game')}</div><h1>${esc(g.title)}</h1>${creatorLine(g)}<p class="description">${esc(g.summary)}</p>${facts(g)}<div class="row"><span class="tag green">${['MIT Licence','View & Play Only'].includes(g.licence_name)?T(g.licence_name):esc(g.licence_name||'CC BY 4.0')}</span><span class="small muted" data-opens>${T('{count} play-page opens',{count:g.play_count||0})}</span></div></div>`;
 if(g.link_pending){
  const edit=g.owned&&!held?link('publish','Edit','btn btn-primary',{id:g.slug}):'';
  return `<section class="page-top"><div class="wrap">${crumb('Games')}${queue}${g.owned?copyrightNotice(g,'game'):''}</div></section><section class="section game-section"><div class="wrap wrap-form stack">${intro}${linkReviewStatus(g)}${edit}</div></section>`;
 }
 const actions=held?'':`<div class="row player-actions">${g.board_code?`<div class="board-code"><span>${T('Board code')}</span><b>${esc(g.board_code)}</b><button type="button" class="btn btn-ghost btn-small" data-action="copy-board-code" data-code="${esc(g.board_code)}" ${A('Copy board code')}>${icon('copy')}</button></div>`:''}<span class="star-slot" id="star-slot">${starButton()}</span>${g.status==='published'?bagButton(g,'btn btn-outline bag-add-page'):''}${state.user?`<button class="btn btn-outline" data-action="save-folder">${icon('folder')}${T('Add to folder')}</button>`:''}${wellUI?.findLink(g)||''}<button class="btn btn-outline" data-action="share">${icon('share')}${T('Share')}</button><button class="btn btn-ghost" data-action="copy-game">${icon('copy')}${T('Copy link')}</button>${g.owned?link('publish','Edit','btn btn-ghost',{id:g.slug}):''}</div>`;
 const player=`<div class="game-main"><div class="player-shell" id="player-shell"><div class="player-screen" id="player-screen">${g.thumbnail?gameCover(g,'empty-cover','',g.title):''}${lockedForVisitor(g)?playGate(g,'cover'):launchCards&&playsElsewhere(g)?`<a class="btn btn-primary" ${pressing(g)}>${icon('play')}${T('Play game')}</a>`:`<button class="btn btn-primary" data-action="play">${icon('play')}${T('Play game')}</button>`}</div><div class="player-toolbar"><span>Teachers.games</span><div class="player-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p>${g.external&&!playsElsewhere(g)&&!lockedForVisitor(g)?`<a class="player-out" href="${esc(ownSiteAddress(g.slug))}" target="_blank" rel="noopener noreferrer">${icon('launch')}${T('Open in a new tab')}</a>`:''}<button data-action="fullscreen">${icon('expand')}${T('Fullscreen')}</button></div></div>${g.status==='published'&&!lockedForVisitor(g)?`<p class="player-access small muted">${g.members_only?T('This game is free for teachers with a Teachers.games account.'):T('Play without signing in')}</p>`:''}${actions}</div>`;
 const sharing=held?`<aside class="panel game-share tg-review"><span class="tag">${T('Staff preview')}</span><h2>${T('Quarantined')}</h2>${queue}</aside>`:`<div class="panel game-share"><h2>${T("Made to be shared")}</h2><p>${T("Your name. Your creation.")}</p><div class="stack">${!g.external&&(g.allows_copy||g.owned)?(state.user?`<a class="btn btn-outline" href="${base}/download/${encodeURIComponent(g.slug)}.${g.package?'zip':'html'}">${icon('download')}${T('Download source')}</a><a href="${base}/games/${encodeURIComponent(g.slug)}/source?lang=${language}">${T('View & copy code')}</a>`:`<a class="btn btn-outline" href="${esc(signInHref(g))}">${icon('download')}${T('Sign in to download')}</a>`):''}${link('profile','Portfolio','btn btn-ghost',{creator:g.username})}${g.shared_recipe?link('recipe','See the creator’s prompt','btn btn-blue',{id:g.shared_recipe.id}):''}</div>${g.status==='published'?`<button type="button" class="report-link" data-action="report">${T("Report a concern about this game")}</button>`:''}</div>`;
 const about=`<div class="game-detail-lower"><div class="panel"><div class="mobile-facts">${facts(g)}</div><h2>${T('About this game')}</h2><div class="authored-description">${esc(g.description)}</div></div></div>`;
 return `<section class="page-top"><div class="wrap">${crumb('Games')}${held?'':queue}${g.owned?copyrightNotice(g,'game'):''}</div></section><section class="section game-section"><div class="wrap"><div class="game-layout chosen-game-layout">${intro}${player}${held?'':gameCommunity(g)}${sharing}${about}</div></div></section>`;
}
function inputField(name,label,value='',opts={}){return `<div class="field"><label for="${name}">${T(label)}</label><input id="${name}" name="${name}" value="${esc(value)}" ${opts.required?'required':''} ${opts.max?`maxlength="${opts.max}"`:''} type="${opts.type||'text'}" ${opts.min!==undefined?`min="${opts.min}"`:''}></div>`;}
const linkOpensOutside='<input type="hidden" name="runtime_type" value="external_launch">';
function formMethod(method){
 return `<div class="methods">${[['external','link','Public link'],['paste','code','Paste HTML'],['html','file','HTML file'],['static_zip','folder','Folder / ZIP']].map(([id,i,k])=>`<button type="button" class="method" data-method="${id}" aria-pressed="${method===id}">${icon(i)}${T(k)}</button>`).join('')}</div><input type="hidden" name="ingest_path" value="${method==='html'?'paste':method}"><div data-method-panel="external" ${method!=='external'?'hidden':''}>${inputField('external_url','Public link','',{type:'url'})}<p class="small muted">${T("A publicly accessible HTTPS creation link. Check that a signed-out visitor can open it.")}</p>${cfg.linkServices?`<p class="link-names"><b>${T('Works with')}</b>${cfg.linkServices.split('|').map(name=>`<span>${esc(name)}</span>`).join('')}</p>`:''}${cleanInstance?`<p class="notice">${linkReviewNote('hint')}</p>`:''}<div class="link-state" data-link-state aria-live="polite">${linkOpensOutside}</div></div><div data-method-panel="paste" ${method!=='paste'?'hidden':''}><div class="field"><label for="html">${T('Paste HTML')}</label><textarea class="code" id="html" name="html" rows="7" placeholder="&lt;!doctype html&gt;…"></textarea><small>${T("Paste the complete HTML for your game. We check the files for unsafe content without running the game.")}</small></div></div><div data-method-panel="html" ${method!=='html'?'hidden':''}><label class="dropzone">${T("Choose a single HTML game file")}<input type="file" name="html_upload" accept=".html,.htm"></label><p class="small muted">${T("Use a self-contained .html or .htm game. For separate images, sounds or scripts, choose Folder / ZIP.")}</p></div><div data-method-panel="static_zip" ${method!=='static_zip'?'hidden':''}><fieldset class="package-choices"><legend>${T("Upload a folder or a zipped folder")}</legend><div class="package-options"><div class="package-option"><input data-a="Choose folder" aria-label="${esc(text("Choose folder"))}" aria-describedby="folder-help" type="file" name="project_files" webkitdirectory multiple><p id="folder-help">${T("Select the folder containing your game, pictures, sounds and other files. You do not need to compress it.")}</p></div><div class="package-option"><input data-a="Choose zipped folder (.zip)" aria-label="${esc(text("Choose zipped folder (.zip)"))}" data-file-label="Choose zipped folder (.zip)" aria-describedby="zip-help" type="file" name="package" accept=".zip,application/zip"><p id="zip-help">${T("A zipped folder is a folder compressed into one file ending in .zip. Choose it here if your game is already in a ZIP file.")}</p></div></div></fieldset><p class="small muted" data-folder-hint hidden>${T("This browser can't choose folders (for example on iPhone and iPad). Upload a ZIP instead.")}</p></div>`;
}
function coverImageField(game){
 const saved=!!game.id;
 const initialMessage=saved?'Checking your automatic preview…':cfg.autoScreenshotsEnabled==='1'?'After you save, Teachers.games opens your game securely on the server and creates its preview image automatically. You can close this page once your game is saved.':'Automatic previews are currently unavailable. Your game can still be saved. You can add an image below or return later.';
 const previewMessage=cleanInstance&&!saved&&cfg.autoScreenshotsEnabled==='1'&&linkReviewText('capture')?linkReviewNote('capture'):T(initialMessage);
 return `<div class="field" data-cover-image><label for="thumbnail">${T('Cover image')}</label><p class="small muted" data-thumbnail-status role="status" aria-live="polite">${previewMessage}</p><button type="button" class="btn btn-outline btn-small" data-thumbnail-retry hidden>${T('Retry automatic preview')}</button><small><b>${T('Show your game in action')}</b> ${T('Have a great gameplay screenshot? Upload your own to help teachers see what they’ll be playing.')}</small><label for="thumbnail" class="small">${T('Upload your own screenshot (optional)')}</label><input type="file" id="thumbnail" name="thumbnail" accept="image/png,image/jpeg,image/webp"><small>${T('PNG, JPG or WebP. Leave empty to keep the existing cover.')}</small></div>`;
}
function bindAutomaticScreenshot(){
 fitRowsObserver?.disconnect();
 screenshotController?.stop();screenshotController=null;
 const form=$('[data-form="publish"]');if(!form)return;
 const status=$('[data-thumbnail-status]',form),file=form.elements.thumbnail;
 const setMessage=(element,key)=>{element.innerHTML=T(key);};
 if(!form.dataset.gameId||currentGame?.link_pending){
  const savedMarkup=status.innerHTML;
  syncLinkPreview(form);
  file.addEventListener('change',()=>{status.innerHTML=file.files.length?T('Screenshot selected. Save your creation to use it on its card.'):savedMarkup;syncLinkPreview(form);applyLanguage();});
  return;
 }
 screenshotController=CBGAutomaticScreenshot.attach({endpoint:base+'/dashboard/games/'+form.dataset.gameId+'/screenshot',file,status,retry:$('[data-thumbnail-retry]',form),setMessage,
  getCsrf:async()=>{await refreshState();return state.csrf;},
  onImage:image=>{if(!form.isConnected||!currentGame)return;const imageUrl=new URL(image,portal);if(form.dataset.savedThumbnail===imageUrl.href)return;form.dataset.savedThumbnail=imageUrl.href;imageUrl.searchParams.set('preview',Date.now());currentGame.thumbnail=imageUrl.href;updateLiveCard();}
 });
}
window.addEventListener('pagehide',()=>screenshotController?.stop());
let uploadInProgress=false;
window.addEventListener('beforeunload',event=>{if(!uploadInProgress)return;event.preventDefault();event.returnValue=text('Your upload is still in progress.');});
window.addEventListener('pageshow',event=>{if(event.persisted)screenshotController?.resume();});
// Copyright notices (D94, 26 Nov 2026): only a game's own teacher sees them. Held (a sure sign) and waiting (a possible
// one): nobody else can see the game; reading: the check needs a little longer and nothing was found so far; quiet: live
// by its link (only where HOLD_FLAGGED_GAMES is 0); banned: removed.
const heldBack=c=>c.state==='held'||c.state==='waiting';
const copyrightSigns={banned_file:'{file} is the same file as one in a game removed for copyright.',banned_picture:'The picture {file} looks the same as one in a game removed for copyright.',portal_code:'{file} contains code from the games website {detail}. This looks like a game copied from that website.',music_code:'The sound {file} carries a recording code ({detail}). Songs that are sold have one, and so does some free music.',store_purchase:'{file} was bought from an online store. Bought music and films are for your own use, not for posting.',stock_photo:'The picture {file} is tagged by the stock photo agency {detail}.',font_vendor:'The font {file} is made by {detail} and is not free to share.',search_picture:'{file} loads a picture straight from {detail}.',copyright_line:'{file} says “{detail}”.',unreadable:'Part of the game could not be checked ({file}).'};
const copyrightReasons={copied_game:'Copied game',pictures:"Other people's pictures",music:"Other people's music or sounds",fonts:'Unlicensed fonts',characters:'Famous characters or brands',other:'Other copyright reason'};
function copyrightFinding(f){
 if(f.sign==='famous_name')return f.file?T('“{detail}” in {file} is a character or brand that someone else owns.',{detail:f.detail,file:f.file}):T('“{detail}” in the title or description is a character or brand that someone else owns.',{detail:f.detail});
 if(f.sign==='unreadable'&&!f.file)return T('Part of the game could not be checked.');
 if(f.sign==='more_findings')return f.detail?T('We found more than this list can show. Left out: {count}.',{count:f.detail}):T('We found more than this list can show.');
 return copyrightSigns[f.sign]?T(copyrightSigns[f.sign],{file:f.file,detail:f.detail}):esc(f.sign);
}
function copyrightTag(c){if(!c)return '';const look=c.state==='banned'?'banned':heldBack(c)?'held':'quiet';return `<span class="tag copyright-tag copyright-tag-${look}">${T({banned:'Removed for copyright',held:'Held: possible copyright breach',quiet:c.state==='reading'?'Still being checked':'Flagged: possible copyright breach'}[look])}</span>`;}
function copyrightNotice(g,where=''){
 const c=g&&g.copyright;if(!c)return '';
 if(c.state==='banned')return `<div class="copyright-notice copyright-notice-banned" role="alert">${icon('shield')}<div><h2>${T('This game was removed for copyright.')}</h2><p>${T('A moderator removed it on {date}. Reason: {reason}.',{date:c.date,reason:text(copyrightReasons[c.reason]||'Other copyright reason')})}</p>${c.note?`<p>${T('The moderator’s note: “{note}”',{note:c.note})}</p>`:''}<p>${T('Nobody else can see it, and it cannot be put back on Teachers.games. Removals for copyright are recorded on your account.')}</p></div></div>`;
 if(c.state==='reading')return `<div class="copyright-notice copyright-notice-quiet" role="status">${icon('shield')}<div><h2>${T('We are still checking your game.')}</h2><p>${T('It is a big game, so this takes a little longer. When the check finds nothing, the game goes live by itself.')}</p></div></div>`;
 const held=heldBack(c);
 const editLink=where!=='edit'&&g.slug?`<p>${link('publish','See what we found and what you can do','btn btn-primary',{id:g.slug})}</p>`:'';
 const answer=where==='edit'?(c.note?`<p class="copyright-answer">${T('You told the moderator on {date}: “{note}”',{date:c.note_date,note:c.note})}</p>`:`<form data-form="copyright-note" class="copyright-answer"><label for="copyright-note">${T('If you made it or have permission to use it, tell the moderator:')}</label><textarea id="copyright-note" name="note" rows="3" minlength="3" maxlength="1000" required></textarea><div id="copyright-note-error" class="error" role="alert" hidden></div><button class="btn btn-outline" type="submit">${T('Send to the moderator')}</button></form>`):'';
 return `<div class="copyright-notice copyright-notice-${held?'held':'quiet'}" role="alert">${icon('shield')}<div><h2>${T(held?'Your game is held: it may break copyright.':'Your game is flagged: it may break copyright.')}</h2><p>${T(c.state==='held'?'Our check found something in this game that looks like someone else’s work, so we treat it as a possible copyright breach. Nobody else can see the game until a moderator looks at it.':held?'Our check found something that may belong to someone else, so we treat it as a possible copyright breach. Nobody else can see the game until a moderator looks at it.':'Our check found something that may belong to someone else, so we treat it as a possible copyright breach. The game plays from its link and shows on your page, but it stays out of search and the home page until a moderator looks at it.')}</p>${where==='game'?'':`<h3>${T('What we found')}</h3><ul>${(c.findings||[]).map(f=>`<li>${copyrightFinding(f)}</li>`).join('')}</ul><h3>${T('What you can do')}</h3><p>${T('Replace anything that is not yours and upload a new version. The new version is checked again.')}</p>${answer}`}${editLink}</div></div>`;
}
// Copyright on Teachers.games (D94, 26 Nov 2026): the rule, said plainly where teachers post and make games.
function copyrightRule(where){const body=where==='make'?T('Ask the chat assistant for your own characters, pictures and music. Games with famous characters, songs, logos or fonts are held or removed.'):`${T('No characters, pictures, music, sounds or fonts from films, TV, games, books or brands unless you made them or have permission. Using them in your own class is not the same as posting them on a public site.')}${gap()}${T(cfg.holdFlagged==='1'?'We check every game. Anything that looks copied is held until we look, and you will see why.':'We check every game. Anything that looks copied is held or kept out of search until we look, and you will see why.')}`;return `<div class="copyright-rule" role="note">${icon('shield')}<p><strong>${T('Only post what is yours to share.')}</strong>${gap()}${body}${gap()}<a href="${portal}/community-guidelines?lang=${language}">${T('Read the rules')}</a></p></div>`;}
function syncLinkPreview(form){
 if(!cleanInstance)return;
 const waiting=currentGame?.link_pending||(!form.dataset.gameId&&form.dataset.method==='external');
 $('[data-thumbnail-status]',form).hidden=Boolean(waiting&&!form.elements.thumbnail.files.length);
 $('.preview-sticky .check-list').hidden=Boolean(waiting);
}
// What a pasted link is. The server compares it with the services it knows (link_services.py) and never opens it. A
// game that can play inside our page is shown right here, and its teacher says where it should open.
function linkState(link){
 if(link?.workshop)return linkOpensOutside+`<p class="link-warning" role="alert">${T('This link opens the place where you make your game, so nobody else can play there. Publish the game in {service}, then paste the address it gives you. It looks like this: {example}',{service:link.service,example:link.example})}</p>`;
 if(!link?.known)return linkOpensOutside;
 const service=`<span class="link-service">${esc(link.service)}</span>`;
 if(!link.inside)return `${linkOpensOutside}${service}<p>${T('{service} does not let other websites show its games, so your game opens in a new tab.',{service:link.service})}</p>`;
 const look='How your game looks inside Teachers.games';
 return `${service}<h3>${T(look)}</h3><iframe class="link-look" title="${esc(text(look))}" src="${esc(base+'/dashboard/link-preview?url='+encodeURIComponent(link.address))}" allow="autoplay; fullscreen; gamepad" referrerpolicy="no-referrer"></iframe><fieldset class="link-choice"><legend>${T('Where should your game open?')}</legend><label><input type="radio" name="runtime_type" value="external_embed" checked><span>${T('Inside Teachers.games')}</span></label><label><input type="radio" name="runtime_type" value="external_launch"><span>${T('In a new tab. Choose this if the window above stays empty or shows an error.')}</span></label></fieldset>${link.claim?`<p class="small muted">${T('Did you drop your files there without signing in? Claim the site at {service} first, or it disappears after a short time.',{service:link.service})}</p>`:''}`;
}
function bindLinkCheck(form){
 const field=form.elements.external_url,box=$('[data-link-state]',form);
 if(!cleanInstance||!field||!box||box.dataset.bound)return;
 box.dataset.bound='1';
 let timer=0,seen='',left='',problem='';
 // A half-typed address is no mistake yet: what is wrong with it is said when the teacher leaves the field.
 const complain=()=>{if(problem&&left===seen)box.innerHTML=linkOpensOutside+`<p class="link-warning" role="alert">${esc(problem)}</p>`;};
 const check=async()=>{
  clearTimeout(timer);
  const address=field.value.trim();if(address===seen)return;
  seen=address;problem='';
  const link=/^[a-z]+:\/\/[^/]+\.[^/]/i.test(address)?await api('link?url='+encodeURIComponent(address)).catch(()=>null):null;
  if(address!==seen||!box.isConnected)return;
  problem=link?.problem||'';box.innerHTML=linkState(link);complain();
 };
 field.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(check,450);});
 field.addEventListener('change',()=>{left=field.value.trim();void check();complain();});
 if(field.value)void check();
}
function linkEditor(g){
 if(!g.link_pending||!g.owned)return '';
 const address=g.edit_external_url?`<input type="text" value="${esc(g.edit_external_url)}" readonly>`:'';
 return `${linkReviewStatus(g)}<div class="panel form-panel"><label class="field">${T('Public link')}${address}</label><a class="text-link" href="${base}/dashboard/games/${Number(g.id)}/edit?classic=1&amp;lang=${esc(language)}#external-url">${icon('link')}${T('Edit')}</a></div>`;
}
function benchLink(game=null,style='btn btn-outline btn-small'){
 const block=$('#lb-creator');
 if(!cleanInstance||onMain||!block)return '';
 if(game&&(!game.id||game.external||game.link_pending||!['game','quiz'].includes(game.creation_type)||['archived','quarantined'].includes(game.status)))return '';
 const href=base+'/ludusbench/submit?lang='+encodeURIComponent(language)+(game?'&game='+encodeURIComponent(game.id):'');
 return `<a class="${style} lb-check-link" href="${esc(href)}"><img src="${esc(base+'/static/revival/assets/ludusbench.svg')}" width="29" height="22" alt="">${esc(game?'LudusBench':block.dataset.check)}</a>`;
}
function checkOptionalBenchKey(form){
 const hint=form?.querySelector('[data-bench-hint]');
 if(!hint)return;
 const key=form.elements.bench_key.value.trim();
 const goal=form.elements.bench_goal.value.trim()||form.elements.learning_objective?.value.trim();
 const lines=key.split(/\r?\n/).filter(line=>line.trim()).map(line=>line.split('|').map(part=>part.trim()));
 const questions=new Set(lines.map(parts=>parts[0].normalize('NFKC').toLowerCase()));
 const bad=lines.length<2||lines.length>40||questions.size!==lines.length||lines.some(parts=>parts.length!==2||parts.some(part=>!part||part.length>200));
 hint.hidden=!key||(!bad&&!!goal&&goal.length<=200);
 hint.textContent=hint.hidden?'':bad?hint.dataset.question:hint.dataset.missing;
}
function benchFields(){
 return cleanInstance&&!onMain?($('#lb-creator')?.innerHTML||''):'';
}
async function publishPage(params){
 const editId=params.get('id');const game=editId?await api('game/'+encodeURIComponent(editId)+(cleanInstance?'?edit=1':'')):null;currentGame=game;
 if(!state.user)return loginPanel();
 const g=game||{}, age=g.age_band?.match(/^(\d+)–(\d+)/)||[];
 const method=['external','paste','html','static_zip'].includes(params.get('method'))?params.get('method'):'paste';
 return `${pageTop(game?'Edit':cleanInstance?'Publish a game':'Bring your game to the board.',game?'Update the page around your creation.':'From your idea to a place in the library.')}<section class="section form-section">${game&&game.copyright?`<div class="wrap">${copyrightNotice(game,'edit')}</div>`:''}<div class="wrap form-layout"><form data-form="publish" data-game-id="${g.id||''}" data-slug="${esc(g.slug||'')}" data-method="${method}" enctype="multipart/form-data"><div id="form-error" class="error" role="alert" hidden></div>${copyrightRule()}${linkEditor(g)}${!game?`<div class="panel form-panel"><div class="section-title"><span class="step-number">1</span><h2>${T('Add your game')}</h2></div>${formMethod(method)}${connectorOpen?`<div class="tool-hint"><p class="small"><b>${T('Or let your tool do it.')}</b>${gap()}${T('Claude, ChatGPT, Lovable and other tools can post a finished game here by themselves.')}</p><a class="btn btn-outline btn-small" href="${esc(portal+'/settings/connections?lang='+language)}">${T('Connect a tool')}</a></div>`:''}</div>`:''}<div class="panel form-panel"><div class="section-title"><span class="step-number">${game?'1':'2'}</span><h2>${T('Game details')}</h2></div>${inputField('title','Game title',g.title||'',{required:true,max:120})}${inputField('summary','Short description',g.summary||'',{max:220})}<div class="field"><label for="description">${T('Description')}</label><textarea id="description" name="description" rows="5" maxlength="5000">${esc(g.description||'')}</textarea><small>${T("Explain how to play, the skills practised and the time needed. Your words stay yours.")}</small></div><div class="field-row">${inputField('age_min','Minimum age',age[1]||'',{type:'number',min:0})}${inputField('age_max','Maximum age',age[2]||'',{type:'number',min:0})}</div><div class="field-row">${inputField('language_focus','Subject',g.language_focus||'')}<div class="field"><label for="classroom_mode">${T('Classroom mode')}</label><select id="classroom_mode" name="classroom_mode">${[...new Set([g.classroom_mode||'', 'Teams','Whole Class (One Player)','Hybrid Movement'])].map(mode=>`<option ${g.classroom_mode===mode?'selected':''} value="${esc(mode)}" data-t="${esc(mode)}">${esc(text(mode||'Not specified'))}</option>`).join('')}</select></div></div>${momentField(g)}${inputField('learning_objective','Learning objective',g.learning_objective||'',{max:600})}${inputField('made_with','Made with',g.made_with||'',{max:60})}${coverImageField(g)}<div class="field"><label for="licence_id">${T("Licence")}</label><select id="licence_id" name="licence_id">${state.licences.map(l=>['MIT Licence','View & Play Only'].includes(l.name)?option(l.id,l.name,g.licence_id===l.id||(!game&&l.is_default)):`<option value="${l.id}" ${g.licence_id===l.id||(!game&&l.is_default)?'selected':''}>${esc(l.name)}</option>`).join('')}</select></div><label class="field">${T("Creation type")}<select name="creation_type">${Object.entries(state.creation_types||{game:"Game"}).map(([value,label])=>option(value,label,value===(g.creation_type||"game"))).join('')}</select></label><fieldset class="category-choices"><legend>${T("Categories")}</legend><input type="hidden" name="categories_present" value="1">${state.categories.map(cat=>`<label><input type="checkbox" name="categories" value="${cat.id}" ${(g.categories||[]).includes(cat.id)?'checked':''}><span>${T(cat.name)}</span></label>`).join('')}</fieldset>${wellUI?.fields(g)||''}<label class="rights"><input type="checkbox" name="ownership_attested" value="1" ${game?'checked':''}><span>${T("I have the rights to publish this game under the selected licence.")}</span></label>${game?`<p><a href="${base}/dashboard/games/${g.id}/edit?classic=1&lang=${language}">${T('Version history')}</a></p>`:''}${gamePromptFields(g)}${game?benchLink(g):benchFields()}<div class="upload-progress" data-upload-progress hidden><p class="upload-stage" data-upload-stage>${T('Checking.')}</p><div class="upload-bar" data-upload-bar role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" ${A('Upload progress')}><i data-upload-fill></i></div><p class="upload-detail" data-upload-detail></p><p class="sr-only" aria-live="polite" data-upload-announce></p><div class="row"><button type="button" class="btn btn-outline btn-small" data-upload-cancel hidden>${T('Cancel')}</button><button type="button" class="btn btn-outline btn-small" data-upload-retry hidden>${T('Try again')}</button></div></div><div class="form-actions"><button class="btn btn-primary" name="action" value="${game?'save':'publish'}">${icon(game?'check':'plus')}${T(game?'Save changes':'Publish a game')}</button>${!game?`<button class="btn btn-outline" name="action" value="draft">${T('Save draft')}</button>`:`${g.link_pending&&g.status==='pending_review'?'':`<button class="btn btn-outline" name="action" value="${g.status==='published'?'unpublish':'publish'}">${T(g.status==='published'?'Unpublish':'Publish')}</button>`}<button class="btn btn-ghost" name="action" value="archive">${T('Archive')}</button>`}</div></div>${game?`<div class="panel danger-zone"><h3>${T('Delete game permanently')}</h3><p>${T("This action cannot be undone.")}</p><button type="button" class="btn btn-danger" data-action="delete">${icon('trash')}${T('Delete game permanently')}</button></div>`:''}</form><aside class="preview-sticky"><div class="kicker">${T("Your game in the library")}</div><div id="live-card">${card({...g,title:g.title||text('Your next great classroom game'),summary:g.summary||text('A short description will help teachers find their next lesson.'),display_name:state.user.display_name,username:state.user.username,avatar_url:state.user.avatar_url,slug:g.slug||'preview',thumbnail:g.thumbnail||'',language_focus:g.language_focus||text('Your subject')},'preview')}</div>${wellUI?.preview(g)||''}<ul class="check-list"><li>${icon('check')}${T('Published under your creator name')}</li><li>${icon('check')}${T('Listed as soon as publishing succeeds')}</li><li>${icon('check')}${T('Shareable game page and source access')}</li></ul><div class="sample-note">${T("The card reflects your title, description, subject and selected cover. Changing appearance or language preserves your form.")}</div></aside></div></section>`;
}
function dashboardGameRow(g){
 if(cleanInstance&&g.status==='quarantined'){
  const notice=g.copyright?.state==='banned'?copyrightNotice(g):`<p class="small muted">${T('This game is hidden from the public catalogue until a moderator releases it.')}</p>`;
  return `<div class="dashboard-row"><div class="grow"><h3>${esc(g.title)}</h3><span class="tag">${T('Quarantined')}</span>${notice}</div></div>`;
 }
 if(g.link_pending&&g.status==='pending_review'){
  return `<div class="dashboard-row"><div class="grow"><h3>${esc(g.title)}</h3><span class="tag">${T('Pending review')}</span> ${copyrightTag(g.copyright)}<p class="small muted">${linkReviewNote('pending')}</p></div>${link('publish','Edit','btn btn-outline',{id:g.slug})}</div>`;
 }
 return `<div class="dashboard-row">${g.thumbnail?`<img src="${esc(g.thumbnail)}" alt="">`:''}<div class="grow"><h3>${esc(g.title)}</h3>${g.copyright&&g.copyright.state!=='quiet'?'':`<span class="tag ${g.status==='published'?'green':''}">${T({published:'Published',draft:'Draft',unpublished:'Unpublished',archived:'Archived',pending_review:'Pending review',rejected:'Rejected',quarantined:'Quarantined'}[g.status]||g.status)}</span>`} ${copyrightTag(g.copyright)} <span class="small muted">${T('{count} play-page opens',{count:g.play_count||0})}</span>${starBadge(g)}</div><div class="row">${g.case_review_url?`<a class="btn btn-primary" href="${esc(g.case_review_url)}">${T('Review case study')}</a>`:''}${g.bench_available?benchLink(g):''}${link('game',g.creation_type==='paper'?'Open activity':'Open game','btn btn-ghost',{id:g.slug})}${link('publish','Edit','btn btn-outline',{id:g.slug})}</div></div>`;
}
async function dashboardPage(){
 if(!state.user)return publishPage(new URLSearchParams());
 const [data,recipeData]=await Promise.all([api('dashboard'),api('my-recipes')]);
 const activities=data.games.filter(g=>g.creation_type==='paper'),games=data.games.filter(g=>g.creation_type!=='paper');
 const paperSection=cleanInstance?`<div class="section-head"><h2>${T('Your activities')}</h2>${paperUpload('btn btn-outline')}</div>${activities.length?`<div class="panel">${activities.map(dashboardGameRow).join('')}</div>`:''}`:'';
 return `${pageTop('My creations','Your ideas, all in one place.')}<section class="section dashboard-section"><div class="wrap">${profileStudioHeader(recipeData,data)}${activityPanel(data.activity)}<div class="curriculum-intro studio-folders">${icon('folder')}<div class="grow"><h2>${T('Folders and curricula')}</h2><p>${T('Organise games into a curriculum you can play on the board.')}</p></div>${link('folders','My folders','btn btn-primary')}</div>${paperSection}<div class="section-head"><h2>${T('Your games')}</h2><span class="small muted">${T('{count} published games',{count:games.filter(g=>g.status==='published').length})}</span></div><div class="panel">${games.map(dashboardGameRow).join('')||`<div class="empty"><h2>${T("Your next game starts here.")}</h2></div>`}</div><div class="section-head studio-recipes-heading"><div><h2>${T('Your recipes')}</h2><p>${T("Prompts you have saved or chosen to share.")}</p></div>${link('share-recipe','Share a prompt','text-link')}</div><div class="panel">${recipeData.recipes.length?recipeData.recipes.map(r=>`<div class="dashboard-row"><div class="recipe-icon">${icon('code')}</div><div class="grow"><h3>${esc(r.title)}</h3><span class="tag ${r.is_public?'green':''}">${T(recipeVisibility(r))}</span><p class="small muted">${r.game?T('Linked to {title}',{title:r.game.title}):T(r.kind==='game'?'Linked game removed · prompt retained privately':'Prompt only')}</p></div><div class="row">${link('recipe','Read prompt','btn btn-ghost',{id:r.id})}${link('share-recipe','Edit recipe','btn btn-outline',{id:r.id})}</div></div>`).join(''):`<div class="empty"><h3>${T("Your prompts belong here too.")}</h3><p>${T("Add one while uploading a game, or share a prompt on its own.")}</p>${link('share-recipe','Share a prompt','btn btn-primary')}</div>`}</div></div></section>`;
}
const portfolioIntroductions=new Set();
function portfolioAddressRow(username,extraClass=''){
 return `<div class="portfolio-address-row ${extraClass}"><span class="portfolio-address" ${A('Your portfolio address')}>${esc(profileAddress(username))}</span><div class="portfolio-address-actions"><button type="button" class="btn btn-outline btn-small" data-action="copy-profile" data-creator="${esc(username)}" ${A('Copy portfolio link')}>${icon('copy')}${T('Copy')}</button><button type="button" class="btn btn-blue btn-small" data-action="share-profile" data-creator="${esc(username)}" ${A('Share portfolio')}>${icon('share')}${T('Share')}</button></div></div>`;
}
function portfolioReadyCard(game){
 const username=state.user?.username;
 if(game.status!=='published'||!game.owned||!username)return '';
 const full=!portfolioIntroductions.has(username)&&readPref('portfolio-ready-'+username,'')!=='1';
 return `<aside class="portfolio-ready${full?'':' is-compact'}" data-portfolio-ready="${esc(username)}" aria-labelledby="portfolio-ready-heading"><div class="portfolio-ready-intro">${full?`<h2 id="portfolio-ready-heading">${T('Your teaching portfolio is ready')}</h2><p>${T('Your published games, shared recipes and public collections, together. Share this address with colleagues and tutoring families; they can open it without signing in.')}</p>`:`<span id="portfolio-ready-heading">${T('In your teaching portfolio')}</span>`}</div>${portfolioAddressRow(username)}${link('profile','View my portfolio','text-link portfolio-ready-view',{creator:username,visitor:'1'})}</aside>`;
}
function rememberPortfolioIntroduction(){
 const username=$('[data-portfolio-ready]')?.dataset.portfolioReady;
 if(username){portfolioIntroductions.add(username);savePref('portfolio-ready-'+username,'1');}
}
// Game cartridges (7 Nov 2026): what the game's classboard-cartridge line says, for its owner and admins: every need
// it declares, one chip each.
function cartridgeLine(check){
 if(!check||!lessonsOpen)return '';
 if(check.kind==='ready'){
  const s=check.spec||{},cards=Number(s.cards)||0,needs=[];
  if(cards)needs.push(T(s.pictures&&s.meanings?'Needs {count} words with pictures and meanings':s.pictures?'Needs {count} words with pictures':s.meanings?'Needs {count} words with meanings':'Needs {count} words',{count:cards}));
  if(Number(s.sentences))needs.push(T('Needs {count} sentences',{count:s.sentences}));
  if(Number(s.gaps))needs.push(T('Needs {count} sentences with a gap',{count:s.gaps}));
  if(Number(s.questions))needs.push(T('Needs {count} questions',{count:s.questions}));
  return `<div class="cart-owner-line is-ready">${icon('file')}<span>${T('Plays lessons.')}</span>${needs.map(n=>`<span class="cart-need">${n}</span>`).join('')}</div>`;
 }
 const key={not_carousel:'Only Game carousel games take lessons for now.',not_admin:'Only versions uploaded by an admin take lessons for now.',
  unreadable:'The game’s lesson readiness line could not be read.',no_helper:'The line is there, but the game is missing the helper that loads lessons.'}[check.kind];
 return key?`<p class="cart-owner-line">${icon('file')}<span>${T(key)}</span></p>`:'';
}
async function successPage(params){
 const g=await api('game/'+encodeURIComponent(params.get('id')||''));currentGame=g;
 if(cleanInstance&&(g.link_pending||g.status==='pending_review')){
  const heading=g.status==='pending_review'?T('Uploaded · awaiting review'):g.status==='draft'?T('Your draft is saved.'):esc(g.title);
  const notice=g.link_pending?linkReviewStatus(g):T('Game submitted for review. It will appear in All Games after approval.');
  return `<section class="section"><div class="wrap stack"><h1>${heading}</h1>${g.copyright?copyrightNotice(g,'success'):''}${notice}<div class="row">${benchLink(g)}${link('dashboard','Back to my creations','btn btn-primary')}${link('publish','Edit','btn btn-outline',{id:g.slug})}</div></div></section>`;
 }
 if(g.copyright)return `<section class="section"><div class="wrap">${copyrightNotice(g,'success')}<div class="success-card">${card(g)}<div class="stack">${benchLink(g)}${link('dashboard','Back to my creations','btn btn-ghost')}</div></div></div></section>`;
 return `<section class="section"><div class="wrap"><div class="success-hero"><div class="success-icon">${icon('check')}</div><div class="kicker">${T('Your name. Your creation.')}</div><h1>${T(g.status==='published'?'Game published! It is now visible in All Games and in your teaching portfolio.':'Your draft is saved.')}</h1><p class="lede">${T(g.status==='published'?'Your name. Your creation.':'Game saved as draft. It is private until you publish it.')}</p>${cartridgeLine(g.cartridge_check)}</div><div class="success-card">${card(g)}<div class="stack">${benchLink(g)}${link('game','Open game','btn btn-primary',{id:g.slug})}${g.status==='published'?`<button class="btn btn-blue" data-action="share">${icon('share')}${T('Share a game')}</button><button class="btn btn-outline" data-action="download-card">${icon('download')}${T('Download image')}</button>`:''}${link('dashboard','Back to my creations','btn btn-ghost')}</div></div>${wellUI?.journey(g)||''}${portfolioReadyCard(g)}<div class="success-foot">${g.shared_recipe?`<p>${T("Your prompt is also shared in Game recipes.")} ${link('recipe','Read your recipe','text-link',{id:g.shared_recipe.id})}</p>`:g.own_recipe?`<p>${T("Your prompt is saved privately with this game.")}</p>`:''}${link('games','See the latest creations','text-link',{sort:'newest'})}</div></div></section>`;
}
function promptFields(r={},prefix=''){
 return `<div class="field"><label for="${prefix}prompt">${T('Your prompt')}</label><textarea id="${prefix}prompt" name="${prefix}prompt" class="authored-prompt" rows="10" maxlength="20000" ${prefix?'':'required'} data-p="Paste the prompt you used. You can include follow-up instructions too." placeholder="${esc(text("Paste the prompt you used. You can include follow-up instructions too."))}">${esc(r.prompt||'')}</textarea><div class="prompt-import"><label for="${prefix}prompt_file">${T('Or import a .txt file')}</label><input type="file" id="${prefix}prompt_file" accept=".txt,text/plain" data-prompt-file="${prefix}prompt"><small>${T("Up to 20,000 characters. Your wording and line breaks are kept.")}</small></div></div><div class="field"><label for="${prefix}notes">${T('Tips for other teachers (optional)')}</label><textarea id="${prefix}notes" name="${prefix}notes" rows="3" maxlength="3000" data-p="What should they change? Did you need any follow-up prompts?" placeholder="${esc(text("What should they change? Did you need any follow-up prompts?"))}">${esc(r.notes||'')}</textarea></div>${inputField(prefix+'game_language','Game language (optional)',r.game_language||'',{max:80})}`;
}
function gamePromptFields(game){
 const r=game.own_recipe||{};
 return `<details class="game-prompt-section" ${r.id?'open':''}><summary><span class="recipe-icon">${icon('code')}</span><span><b>${T('Share the prompt behind this game')}</b><small>${T('Optional · Help another teacher make something of their own')}</small></span>${icon('chevron')}</summary><div class="game-prompt-fields"><p>${T("Add the prompt you used to create this game. You decide whether other teachers can see it.")}</p>${promptFields(r,'recipe_')}<label class="prompt-consent"><input type="checkbox" name="recipe_share" value="1" ${r.status==='published'?'checked':''}><span><b>${T('Share this prompt in Game recipes')}</b><small>${T("With this box unchecked, the prompt stays private. Sharing adds your name and a link to this game once the game is published. Unpublishing the game hides its recipe too.")}</small></span></label>${r.id?`<p class="small">${link('share-recipe','Manage this recipe','text-link',{id:r.id})}</p>`:''}</div></details>`;
}
function recipeVisibility(r){
 if(r.is_public)return 'Shared publicly';
 if(r.status==='published'&&r.kind==='game')return 'Private · linked game is not published';
 return 'Private draft';
}
async function recipesPage(params){
 const query=new URLSearchParams(params);query.delete('view');const data=await api('recipes?'+query);
 return `${pageTop('Game recipes','The prompts behind the games. Shared by teachers.')}<section class="section recipe-section"><div class="wrap"><div class="recipe-intro"><p class="lede">${T("Found a way to make a great classroom game? Share your prompt with your game, or publish just the prompt. Other teachers can copy it, adapt it and build on your idea.")}<span class="agent-search-soon">${icon('spark')}${T('Very soon, super intelligence agents will help other teachers discover your creation and build on it.')}</span></p>${visitorShut()?'':link('share-recipe','Share a prompt','btn btn-primary')}</div><form data-form="recipe-search" class="recipe-toolbar"><div class="search-box">${icon('search')}<input type="search" name="q" data-a="Search recipes" aria-label="${esc(text("Search recipes"))}" data-p="Search prompts, topics or tools" placeholder="${esc(text("Search prompts, topics or tools"))}" value="${esc(params.get('q')||'')}"><button class="btn btn-blue" type="submit">${T('Search')}</button></div><label class="field"><span class="sr-only">${T("Recipe type")}</span><select name="kind" data-a="Recipe type" aria-label="${esc(text("Recipe type"))}">${[['','All recipes'],['game','With a game'],['prompt','Prompt only']].map(([value,label])=>`<option value="${value}" data-t="${esc(label)}" ${params.get('kind')===value?'selected':''}>${esc(text(label))}</option>`).join('')}</select></label></form>${agentSearchSoon()}<div class="results-line"><span>${T('{count} shared recipes',{count:data.total})}</span>${params.get('q')||params.get('kind')?link('recipes','Clear filters'):''}</div>${recipeCards(data.recipes,!!(params.get('q')||params.get('kind')))}${data.pages>1?`<div class="row pagination">${Array.from({length:data.pages},(_,n)=>link('recipes',String(n+1),'btn btn-outline',{...Object.fromEntries(query),page:n+1})).join('')}</div>`:''}<div class="panel recipe-guide"><h2>${T("Share what helped you create.")}</h2><div class="steps">${[['1','Add your prompt','Include it while uploading a game, or share a prompt on its own.'],['2','Choose to share','Your prompt appears here only when you choose to publish it. Your name stays attached.'],['3','Help another teacher','They copy your prompt into the tool they use, adapt it to their class and check the result.']].map(([n,h,p])=>`<div class="step"><span class="step-number">${n}</span><div><h3>${T(h)}</h3><p>${T(p)}</p></div></div>`).join('')}</div></div></div></section>`;
}
async function recipePage(params){
 const r=await api('recipes/'+encodeURIComponent(params.get('id')||''));currentRecipe=r;
 return `<section class="page-top"><div class="wrap">${crumb('Game recipes')}</div></section><section class="section recipe-section"><div class="wrap"><div class="section-head recipe-heading"><div><div class="kicker">${T(r.kind==='game'?'Prompt behind a game':'A prompt to build on')}</div><h1>${esc(r.title)}</h1>${r.summary?`<p>${esc(r.summary)}</p>`:''}${recipeCredit(r)}</div><div class="stack">${r.owned?link('share-recipe','Edit recipe','btn btn-outline',{id:r.id}):''}${r.game?link('game','Open game','btn btn-primary',{id:r.game.slug}):''}</div></div>${!r.is_public?`<p class="sample-note">${T(recipeVisibility(r))}. ${T("Only you can see this recipe.")}</p>`:''}<div class="recipe-reading"><article class="panel"><div class="row"><h2 class="grow">${T('The creator’s prompt')}</h2><button class="btn btn-primary btn-small" data-action="copy-prompt">${icon('copy')}${T('Copy prompt')}</button></div><pre class="prompt-box shared-prompt" id="prompt-output">${esc(r.prompt)}</pre>${r.notes?`<div class="recipe-notes"><h3>${T('Tips from the creator')}</h3><div class="authored-description">${esc(r.notes)}</div></div>`:''}</article><aside class="panel recipe-context"><h2>${T("Make it your own")}</h2><ol><li>${T("Copy the prompt into the tool you prefer.")}</li><li>${T("Adapt the topic, language and questions for your class.")}</li><li>${T("Check the answers and play through the game before teaching with it.")}</li></ol><dl>${[['Subject',r.subject],['Made with',r.made_with],['Game language',r.game_language]].filter(([,value])=>value).map(([label,value])=>`<div><dt>${T(label)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl><p class="small muted">${T("Shared by the creator. Results can vary by tool and version.")}</p>${visitorShut()?'':link('publish','Publish your game','btn btn-blue')}${r.game?`<p class="small linked-game">${T('Linked game')}: ${link('game','Open game','',{id:r.game.slug})}</p>`:''}</aside></div><div class="row recipe-bottom">${link('recipes','Back to recipes','btn btn-outline')}<button class="btn btn-ghost" data-action="copy-recipe-link">${icon('link')}${T('Copy link')}</button></div></div></section>`;
}
async function recipeEditor(params){
 if(!state.user)return loginPanel();
 const r=params.get('id')?await api('recipes/'+encodeURIComponent(params.get('id'))):null;
 if(r&&!r.owned)throw new Error('This recipe belongs to another creator.');
 currentRecipe=r;
 return `${pageTop(r?'Edit recipe':'Share a prompt',r?'Your words. Your decision to share.':'A useful prompt deserves a home, even without a finished game.')}<section class="section recipe-section"><div class="wrap recipe-editor-layout"><form class="panel" data-form="recipe-editor" data-recipe-id="${r?.id||''}"><div class="error" id="recipe-error" role="alert" hidden></div>${inputField('title','Recipe title',r?.title||'',{required:true,max:120})}${inputField('summary','Short description (optional)',r?.summary||'',{max:280})}<div class="field-row">${inputField('subject','Subject (optional)',r?.subject||'',{max:120})}${inputField('made_with','Tool used (optional)',r?.made_with||'',{max:100})}</div>${promptFields(r||{})}<p class="small muted">${T("Publish recipe shares the prompt and tips above under your creator name. Save draft keeps them private.")}</p>${r?.kind==='game'?`<p class="sample-note">${r.game?T('Linked to {title}. This recipe is public only while that game is published.',{title:r.game.title}):T('The linked game has been removed. This recipe stays private so you can recover your prompt.')}</p>`:''}<div class="form-actions"><button class="btn btn-primary" name="action" value="publish">${icon('share')}${T(r?.status==='published'?'Save changes':'Publish recipe')}</button><button class="btn btn-outline" name="action" value="draft">${T(r?.status==='published'?'Stop sharing':'Save draft')}</button>${link('recipes','Cancel','btn btn-ghost')}</div>${r?`<div class="recipe-delete-area"><button type="button" class="btn btn-danger btn-small" data-action="delete-recipe">${icon('trash')}${T('Delete recipe permanently')}</button></div>`:''}</form><aside class="panel recipe-editor-help"><div class="recipe-icon">${icon('code')}</div><h2>${T("Let another teacher in on the idea.")}</h2><p>${T("Share the actual prompt you used, including any follow-up instructions that made a difference.")}</p><ul><li>${T("Add placeholders where teachers can change the topic or questions.")}</li><li>${T("Mention the tool you used if it helps.")}</li><li>${T("Explain what you tried and what you would improve.")}</li></ul><p>${T("Your wording stays yours. You can edit your recipe or stop sharing it whenever you like.")}</p><div class="recipe-credit">${creatorAvatar(state.user)}<span><b>${esc(state.user.display_name||state.user.username)}</b><small>${T("Published under your name")}</small></span></div>${r?`<p class="small">${T(recipeVisibility(r))}</p>`:`<p class="small muted">${T("A finished game is optional.")}</p>`}</aside></div></section>`;
}
async function submitRecipe(form,submitter){
 const error=$('#recipe-error');error.hidden=true;const data=new FormData(form);data.set('action',submitter?.value||'draft');
 const buttons=$$('button',form);buttons.forEach(button=>button.disabled=true);
 try{const saved=await postRecipe('recipes'+(form.dataset.recipeId?'/'+form.dataset.recipeId:''),data);await navigate(url('recipe',{id:saved.id}));toast(saved.is_public?'Your recipe is shared.':'Your recipe is saved privately.');}
 catch(e){interfaceMessage(error,e.message);error.hidden=false;error.scrollIntoView({block:'center'});}
 finally{buttons.forEach(button=>button.disabled=false);}
}
function showRecipeDelete(){
 const r=currentRecipe;if(!r?.owned)return;
 $('#delete-dialog').innerHTML=`<div class="dialog-head"><h2 id="delete-heading">${T('Delete recipe permanently')}</h2><button class="close-dialog" data-close data-a="Close" aria-label="${esc(text("Close"))}">${icon('close')}</button></div><p>${T('Delete {title} and its saved prompt?',{title:r.title})} ${r.kind==='game'?T('The linked game and its uploaded files stay as they are.'):''}</p><form data-form="delete-recipe"><div id="recipe-delete-error" class="error" role="alert" hidden></div>${inputField('confirm_title','Type the recipe title to confirm','',{required:true})}<div class="form-actions"><button class="btn btn-danger" type="submit">${T('Delete recipe permanently')}</button><button class="btn btn-outline" type="button" data-close>${T('Cancel')}</button></div></form>`;
 $('#delete-dialog').showModal();
}

function missionBoard(){return `<section class="creator-mission"><img class="mission-cap" src="/static/revival/assets/mission-cap.svg" alt="" aria-hidden="true" width="260" height="160"><div class="mission-board"><div class="mission-console" aria-hidden="true"><div class="mission-tiles"><span class="mission-tile tile-play">${icon('play')}</span><span class="mission-tile tile-star"><svg viewBox="0 0 24 24"><path d="m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z"/></svg></span><span class="mission-tile tile-question">?</span><span class="mission-tile tile-check">${icon('check')}</span></div><div class="mission-sparkles">${icon('spark')}<i></i><i></i><i></i></div></div><div class="mission-screen"><p class="lede">${T('Teachers’ creativity has no limits. For too long, so many brilliant classroom ideas have been buried inside separate platforms, where they can be hard for other teachers to discover. Teachers.games gives that creativity a home: a place to share ideas, build on each other’s inspiration and bring it to the classroom board. New creative tools are opening even more possibilities, helping teachers turn imagination into games, interactive stories, quizzes and whole curricula. Every teacher brings something different. Together, we can give those ideas a wider life and make tomorrow’s lessons even more unforgettable.')}</p></div><div class="mission-tray" aria-hidden="true"><span class="mission-stylus"></span><span class="mission-stylus stylus-gold"></span><span class="mission-power"></span></div></div><div class="mission-stand" aria-hidden="true"></div></section>`;}

const makeGameMethods={paste:'Paste HTML',external:'Public link'};
const makeGameIntro='Describe a classroom game to a chat assistant, try it, then post it for other teachers to play.';
const makeGamePrompt='Make a single-file HTML classroom game about [topic] for [age group]. Include all CSS and JavaScript. Use large projector-friendly text, simple rules, keyboard and touch controls, and a restart button. Use only fictional names. Do not use external libraries, accounts, a server or API keys.';
function makeGamePage(){
 const guide=JSON.parse(cfg.makeGameTools||'{}'),tools=guide.tools||[];
 const steps=[['Describe it','Start with a game recipe, or write your own lesson idea.'],['Play and fix','Try it on your classroom screen. Ask for bigger text or clearer rules.'],['Bring it here','Paste complete HTML, add a public link, or upload static game files.']];
 return `<section class="make-game-page"><div class="wrap">${crumb('Make a game')}<div class="make-game-heading"><h1>${T('Make a game')}</h1><p class="lede">${T(makeGameIntro)}</p><div class="row make-game-actions"><a class="btn btn-primary" href="#make-game-tools">${T('Choose a tool')}</a>${visitorShut()?'':link('publish','Post your game','btn btn-outline')}${benchLink(null,'btn btn-ghost')}</div></div>${copyrightRule('make')}
 <section aria-labelledby="make-game-tools-heading"><h2 id="make-game-tools-heading">${T('Game-making tools')}</h2><div class="make-game-toolbar"><div class="make-game-filters" role="group" ${A('Choose a game-making tool')}>${[['all','All tools'],['easy','Easy to start'],['paste','Paste HTML'],['external','Public link']].map(([id,label])=>`<button type="button" class="chip" data-tool-filter="${id}" aria-controls="make-game-tools" aria-pressed="${id==='all'}">${T(label)}</button>`).join('')}</div><p class="small muted" role="status" aria-live="polite" data-tool-count>${T('{count} tools shown',{count:tools.length})}</p></div>
 <div class="make-game-grid" id="make-game-tools">${tools.map(tool=>`<article class="make-tool" data-tool="${esc(tool.id)}" data-tool-easy="${tool.easy}" data-tool-methods="${esc(tool.methods.join(' '))}" aria-labelledby="tool-${esc(tool.id)}"><div class="make-tool-heading"><span class="make-tool-mark make-tool-logo" aria-hidden="true"><img src="${base}/static/revival/${esc(tool.logo)}" width="34" height="34" alt="" decoding="async"></span><div><h2 id="tool-${esc(tool.id)}">${esc(tool.name)}</h2></div></div><p class="make-tool-description">${T(tool.summary)}</p><div class="make-tool-methods">${tool.methods.map(m=>`<span class="tag ${m==='paste'?'make-method-html':''}">${T(makeGameMethods[m])}</span>`).join('')}</div><details class="make-tool-guide"><summary>${T('How to bring it to Teachers.games')}</summary><ol>${tool.steps.map(step=>`<li>${T(step)}</li>`).join('')}<li>${T('In Teachers.games, choose Publish a game, then the matching import option above.')}</li></ol>${tool.note?`<p>${T(tool.note)}</p>`:''}<a class="make-tool-source" href="${esc(tool.source)}" target="_blank" rel="noopener noreferrer" ${A('Official guide for {tool}',{tool:tool.name})}>${T('Official guide')} ↗</a>${tool.extra_source?` · <a href="${esc(tool.extra_source)}" target="_blank" rel="noopener noreferrer">${T('Sharing and limits')} ↗</a>`:''}</details><a class="btn btn-blue make-tool-create" href="${esc(tool.start)}" target="_blank" rel="noopener noreferrer" ${A('Create a game with {tool}',{tool:tool.name})}>${T('Open')} <span aria-hidden="true">↗</span></a></article>`).join('')}</div>
 </section>
 <div class="make-game-steps">${steps.map(([h,p],n)=>`<article><h2><span aria-hidden="true">${n+1}</span>${T(h)}</h2><p>${T(p)}</p>${n===0?link('recipes','Browse game recipes','make-step-link'):''}</article>`).join('')}</div>
 <p class="make-game-ranking small">${T('Our suggested starting order for small classroom games: ease of use, previewing, chat iteration and bringing the result here. This is an editorial guide, not a performance test.')}</p>
 <div class="make-game-after"><details class="make-game-starter"><summary>${icon('spark')}${T('Start with a classroom game prompt')}</summary><p>${T('Replace the topic and age group, then paste this into your chosen tool.')}</p><blockquote data-game-prompt>${T(makeGamePrompt)}</blockquote><button type="button" class="btn btn-outline btn-small" data-action="copy-game-prompt">${icon('copy')}${T('Copy prompt')}</button></details><div class="make-game-note">${T('For HTML uploads, bring one complete HTML file. For Folder / ZIP, bring ready-to-run static files with an index.html. Server projects and API keys belong on their own hosting.')}</div><p class="small muted make-game-harnesses">${T('For bigger projects, use a coding environment that works with your project files:')} <a href="https://antigravity.google/" target="_blank" rel="noopener noreferrer">Google Antigravity ↗</a><a href="https://chatgpt.com/codex/" target="_blank" rel="noopener noreferrer">ChatGPT Codex ↗</a><a href="https://claude.com/product/claude-code" target="_blank" rel="noopener noreferrer">Claude Code ↗</a><span>${T('Also worth a try:')} <a href="https://opencode.ai/" target="_blank" rel="noopener noreferrer">OpenCode ↗</a></span></p><p class="make-game-care small">${T('Use a tool your school allows. Keep pupils’ personal details out of prompts. Account, age, plan and regional limits vary; check each service before using it.')}</p><p class="small muted">${T('Teachers.games is not affiliated with these services. Features checked against official guides: {date}.',{date:guide.reviewed})}</p><p class="small">${T('Before publishing, check that the game opens while signed out and test it on your classroom screen. A public link may open on the provider’s website.')}</p><div class="row">${link('recipes','Browse game recipes','btn btn-primary')}${visitorShut()?'':link('publish','Publish a game','btn btn-outline')}</div></div></div></section>`;
}
function filterMakeGameTools(filter){
 if(!['all','easy','paste','external'].includes(filter))return;
 const cards=$$('[data-tool]');let count=0;
 for(const card of cards){card.hidden=!(filter==='all'||(filter==='easy'?card.dataset.toolEasy==='true':card.dataset.toolMethods.split(' ').includes(filter)));if(!card.hidden)count++;}
 $$('[data-tool-filter]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.toolFilter===filter)));
 const status=$('[data-tool-count]');if(status)status.innerHTML=T('{count} tools shown',{count});
}

function profileAddress(username){const target=new URL(publicLink('profile',{creator:username}));return target.host+target.pathname;}
function portfolioIntro(){
 const account=state.user;
 const actions=account?`${link('profile','View my portfolio','btn btn-blue',{creator:account.username})}<button type="button" class="btn btn-outline" data-action="share-profile" data-creator="${esc(account.username)}">${icon('share')}${T('Share my portfolio')}</button>`:signupClosed?'':`<a class="btn btn-blue" href="${esc(portal+'/register?lang='+language)}">${T('Create my teaching portfolio')}</a>`;
 return `<section class="panel portfolio-intro" aria-labelledby="portfolio-intro-heading"><div><div class="kicker">${T('Your teaching portfolio')}</div><h2 id="portfolio-intro-heading">${T('Your teaching portfolio, wherever you teach.')}</h2><p>${T('Create a teacher account and keep your published games, shared recipes and curriculum collections together. Take your portfolio from school to school, or share it with fellow teachers and tutoring clients.')}</p>${actions?`<div class="row">${actions}</div>`:''}</div><div class="portfolio-uses">${[['link','One address for your work','Your teacher username gives your teaching portfolio its own address. Copy the link from your portfolio whenever you need it.'],['board','Ready for your next lesson','Open your published games on another classroom board without signing in.'],['users','Share with other teachers','Let colleagues explore your work, try your games and find your collections.']].map(([mark,title,detail])=>`<div>${icon(mark)}<div><h3>${T(title)}</h3><p>${T(detail)}</p></div></div>`).join('')}</div></section>`;
}
function creatorsPage(){return `${pageTop('For creators','Your next classroom idea deserves a home.')}<section class="section"><div class="wrap"><div class="creator-band"><div><div class="kicker">${T('Founding creators')}</div><h2>${T('Help shape the home for teacher-made games.')}</h2><p>${T("All existing members are Founding Creators. The first 25 members receive this seal for being here at the beginning. Publishing games earns laurels separately.")}</p>${visitorShut()?'':link('publish','Publish a game','btn btn-primary')}</div><div class="stack"><div><h3>${T("A name behind every game")}</h3><p>${T("A teaching portfolio, clear credit, and links that lead back to your work.")}</p></div><div><h3>${T("A voice in what comes next")}</h3><p>${T("Early feedback on the publishing flow, recipes, discovery and the classroom experience.")}</p></div></div></div>${portfolioIntro()}${missionBoard()}<div class="section"><div class="steps">${[['1','Bring your best lesson','Start with one game you would happily use with your own class.'],['2','Share the useful details','Who it suits, how to play and what pupils will practise.'],['3','Help the next teacher','Tell us what worked. Share a recipe or an improvement to the platform.']].map(([n,h,p])=>`<div class="step"><span class="step-number">${n}</span><div><h3>${T(h)}</h3><p>${T(p)}</p></div></div>`).join('')}</div></div>${laurelSection()}<div class="panel creator-decisions"><h2>${T("Your studio, your decisions.")}</h2><p>${T("Publishing, unpublishing, archiving and permanent deletion remain clear creator controls. Your titles, descriptions and game files stay under your control.")}</p>${link('dashboard','Open the creator studio','btn btn-blue')}</div></div></section>`;}
function howPage(){return `${pageTop('How it works','Find a game. Make a moment. Share what works.')}<section class="section"><div class="wrap"><div class="guide-grid"><article class="panel"><div class="recipe-icon">${icon('board')}</div><h2>${T("For your next lesson")}</h2><ol><li>${T("Browse the library by subject and age, or search for your lesson topic.")}</li><li>${T("Read the teacher’s description and try the game first.")}</li><li>${T("Open it on your classroom display and invite everyone to take part.")}</li></ol>${link('games','Explore all games','btn btn-primary')}</article><article class="panel"><div class="recipe-icon">${icon('spark')}</div><h2>${T("For your next creation")}</h2><ol><li>${T("Make a game with your preferred tool, or start with a recipe.")}</li><li>${T("Bring a public link, paste the HTML, or upload your files.")}</li><li>${T("Add your title, cover, class details and licence, then publish under your name.")}</li></ol>${visitorShut()?'':link('publish','Publish a game','btn btn-blue')}</article></div><div class="section-head faq-title"><h2>${T("A few useful answers")}</h2></div><div class="faq-grid">${[['Do students need accounts?','Check each game’s requirements before teaching. Most public games can be played without an account; games marked “Free for teachers” need a free teacher account.'],['Does Teachers.games generate the game for me?','They copy your prompt into the tool they use, adapt it to their class and check the result.'],['What happens to my original game?','The backend keeps uploaded versions and source files. Interface language and appearance settings change the surrounding site, not your game.'],['Can I delete a game completely?','Yes. Open My creations, choose Edit, then Delete game permanently. The real backend checks ownership and the exact confirmation title.'],].map(([q,a])=>`<details><summary>${T(q)}</summary><p>${T(a)}</p></details>`).join('')}</div></div></section>`;}
function creatorAvatar(user,cls='avatar',alt=''){
 const name=user?.display_name||user?.username||'';
 return user?.avatar_url?`<img class="${cls}" src="${esc(user.avatar_url)}" alt="${esc(alt)}" ${alt?`data-avatar-name="${esc(name)}"`:""} width="120" height="120">`:`<span class="${cls}" ${alt?`role="img" data-avatar-name="${esc(name)}" aria-label="${esc(alt)}"`:'aria-hidden="true"'}>${name?esc(Array.from(name).slice(0,2).join('').toUpperCase()):icon('users')}</span>`;
}
const creatorSeals=[
 {id:'founding',name:'Founding Creator',detail:'A member from the beginning.',symbol:'<path d="m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z"/>'},
 {id:'curriculum',name:'Curriculum Contributor',detail:'For a coherent game collection covering a topic or curriculum unit',symbol:paths.book},
 {id:'favourite',name:'Teacher Favourite',detail:'Awarded from genuine recommendations by other teachers',symbol:'<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>'},
];
// A laurel branch follows the portrait's circle (owner, 24 Nov 2026). It is drawn for a portrait of radius 50
// about the point 0,0: the stem is an arc just outside the circle and each leaf lies along it, from the foot of
// the portrait upwards, one leaf a side for each level. The right branch is this one mirrored. teachers-look.css
// places the drawing from the portrait's own size, so one drawing fits every size. picture-cropper.js holds the
// same numbers (a test keeps the two alike).
function laurelBranch(pairs,side){
 const leaves=['M-17.6 54.2Q-33.7 63.2 -43.9 47.9Q-30.1 48.1 -17.6 54.2Z','M-39.6 41Q-58 42.1 -60.5 23.8Q-48.1 30.1 -39.6 41Z','M-53.6 19.5Q-70.6 12.4 -64.8 -5.1Q-56.5 6 -53.6 19.5Z','M-56.7 -6Q-68.8 -19.8 -56 -33Q-53.3 -19.4 -56.7 -6Z','M-48.3 -30.2Q-53.2 -48 -35.9 -54.2Q-39.4 -40.8 -48.3 -30.2Z'];
 const stems=['','M-4 56.9A57 57 0 0 1 -19 53.7','M-4 56.9A57 57 0 0 1 -40.7 40','M-4 56.9A57 57 0 0 1 -54.1 18.1','M-4 56.9A57 57 0 0 1 -56.5 -7.4','M-4 56.9A57 57 0 0 1 -47.5 -31.5'];
 return pairs?`<svg class="laurel-branch laurel-${side}" viewBox="-76 -66 76 132" aria-hidden="true"><path class="laurel-stem" d="${stems[pairs]}"/>${leaves.slice(0,pairs).map(d=>`<path class="laurel-leaf" d="${d}"/>`).join('')}</svg>`:'';
}
function laurelPortrait(profile,pairs=0){return `<div class="laurel-portrait" ${pairs?`role="group" ${A("{count} laurels, {pairs} on each side",{count:pairs*2,pairs})}`:''}>${laurelBranch(pairs,'left')}${creatorAvatar(profile,'corner-avatar',`${text('Profile picture of {name}',{name:profile.display_name||profile.username})}`)}${laurelBranch(pairs,'right')}</div>`;}
function sealMarkup(seal){
 const points=Array.from({length:40},(_,i)=>{const angle=i*Math.PI/20-Math.PI/2,r=i%2?27:31;return `${32+Math.cos(angle)*r},${32+Math.sin(angle)*r}`;}).join(' ');
 return `<span class="creator-seal seal-${seal.id}" data-title="${esc(seal.detail)}" title="${esc(text(seal.detail))}"><svg viewBox="0 0 64 64" aria-hidden="true"><polygon class="seal-edge" points="${points}"/><circle class="seal-ring" cx="32" cy="32" r="23"/><g class="seal-symbol" transform="translate(20 18)">${seal.symbol}</g><path class="seal-underline" d="M25 48h14"/></svg><span><b>${T(seal.name)}</b></span></span>`;
}
function recognitionView(params,recognition={laurel_pairs:1,seals:[]}){return {preview:false,pairs:recognition.laurel_pairs,seals:creatorSeals.filter(seal=>(recognition.seals||[]).includes(seal.id))};}
function laurelSection(recognition=null){
 const next=recognition?.next_level;
 return `<section class="laurel-section" id="creator-recognition" aria-labelledby="laurel-heading"><div class="laurel-section-heading"><div><div class="kicker">${T('Creator recognition')}</div><h2 id="laurel-heading">${T('How laurels grow')}</h2><p>${T('Every member starts with two laurels. Publishing games adds matching leaves on both sides of your profile picture.')}</p></div>${recognition?`<div class="laurel-current"><b>${recognition.laurels}</b><span>${T('Laurels')}<br><small>${T('{count} on each side',{count:recognition.laurel_pairs})}</small></span></div>`:''}</div>${recognition?`<div class="laurel-progress"><div><strong>${T('{count} published games',{count:recognition.published_games})}</strong><span>${next?T('{count} more games to reach {laurels} laurels',{count:next.remaining,laurels:next.laurels}):T('Top level reached · 10 laurels')}</span></div><progress value="${recognition.published_games}" max="${next?.games||50}" ${next?A('Progress towards {laurels} laurels at {count} published games',{laurels:next.laurels,count:next.games}):A('Highest laurel level reached')}></progress></div>`:''}<ol class="laurel-levels">${state.laurel_levels.map(level=>{const current=recognition?.laurels===level.laurels;return `<li class="laurel-tier" ${current?'aria-current="step"':''}><div class="laurel-level-art" aria-hidden="true">${laurelBranch(level.laurels/2,'left')}<b>${level.laurels}</b>${laurelBranch(level.laurels/2,'right')}</div><h3>${T('{count} laurels',{count:level.laurels})}</h3><p><b>${level.games?T('{count} games',{count:level.games}):T('Basic member')}</b><span>${T(level.games?'Published':'0–4 published games')}</span></p><small>${T('{count} on each side',{count:level.laurels/2})}</small>${recognition?`<span class="laurel-tier-state">${current?T('Current level'):recognition.published_games>=level.games?T('Reached'):''}</span>`:''}</li>`;}).join('')}</ol><p class="laurel-count-note">${T('Based on games currently published in the creator’s portfolio. Private drafts, shared prompts and new versions of the same game do not add to this count.')}</p></section>`;
}
function colourLuminance(colour){
 const channels=colour.match(/[0-9a-f]{2}/gi).map(value=>parseInt(value,16)/255).map(value=>value<=.04045?value/12.92:((value+.055)/1.055)**2.4);
 return channels.reduce((sum,value,index)=>sum+value*[.2126,.7152,.0722][index],0);
}
function colourContrast(a,b){const values=[colourLuminance(a),colourLuminance(b)].sort((x,y)=>y-x);return (values[0]+.05)/(values[1]+.05);}
function readableButtonText(colour){return colourContrast(colour,'#000000')>=colourContrast(colour,'#ffffff')?'#000000':'#ffffff';}
function cornerTheme(theme){
 const defaults={background:'#101d35',accent:'#67c9c2',card:'#182a46',text:'#f2f6ff'};
 const colours=Object.fromEntries(Object.keys(defaults).map(key=>[key,/^#[0-9a-f]{6}$/i.test(theme?.[key]||'')?theme[key]:defaults[key]]));
 // This is the same sRGB mixture used by the scoped tag background in CSS.
 const pill='#'+[1,3,5].map(index=>Math.round(parseInt(colours.accent.slice(index,index+2),16)*.18+parseInt(colours.card.slice(index,index+2),16)*.82).toString(16).padStart(2,'0')).join('');
 const tagText=[colours.accent,colours.text].find(colour=>colourContrast(colour,pill)>=4.6)||readableButtonText(pill);
 return Object.entries(colours).map(([key,value])=>`--corner-${key}:${value}`).concat(`--corner-button-text:${readableButtonText(colours.accent)}`,`--corner-tag-text:${tagText}`).join(';');
}
function digitalBoard(cover,extraClass=''){
 return `<div class="digital-board ${extraClass}"><span class="board-camera" aria-hidden="true"></span><div class="digital-board-screen ${cover.mode==='photo'?'has-cover-photo':'has-classroom-board'}">${cover.mode==='photo'&&cover.url?`<img src="${esc(cover.url)}" alt="${esc(cover.text)}" width="1600" height="520">`:`<div class="classroom-board-surface"><p>${cover.default_text?T('Welcome to {name}’s portfolio.',{name:cover.default_name}):esc(cover.text)}</p><span class="corner-chalk" aria-hidden="true"></span></div>`}</div><div class="digital-board-bezel" aria-hidden="true"><span>Teachers.games</span><i></i></div><span class="digital-board-foot" aria-hidden="true"></span></div>`;
}
async function profilePage(params){
 const username=params.get('creator')||state.user?.username||'';
 const query=new URLSearchParams();for(const key of ['q','type','sort','page'])if(params.has(key))query.set(key,params.get(key));
 const data=await api('creators/'+encodeURIComponent(username)+'?'+query);const p=data.profile;currentProfile=p;
 const awards=recognitionView(params,data.recognition),visitor=params.get('visitor')==='1',own=p.owned&&!visitor,tab=['recipes','collections'].includes(params.get('tab'))?params.get('tab'):'creations';
 const args={creator:p.username,...awards.preview?{recognition:'preview',laurels:awards.pairs*2,seals:awards.seals.map(s=>s.id).join(',')}:{},...visitor?{visitor:'1'}:{}};
 const lessons=data.lessons||[];
 const publicLessons=lessons.length?`<section class="corner-collection portfolio-lessons" aria-labelledby="portfolio-lessons-heading">
 <div class="section-head"><h2 id="portfolio-lessons-heading">${T('Lessons')}</h2></div>
 <ul class="portfolio-lesson-grid">${lessons.map(lesson=>`<li class="panel"><a href="${esc(lesson.url+'?lang='+language)}">${icon('book')}${esc(lesson.title)}</a></li>`).join('')}</ul></section>`:'';
 let collection;
 if(tab==='collections')collection=`<section class="corner-collection"><div class="section-head"><h2>${T('Curriculum collections')}</h2>${link('collections','View all collections','text-link',{creator:p.username})}</div>${data.collections.length?folderUI.folderCards(data.collections):`<div class="corner-empty"><h3>${T('No shared collections yet.')}</h3></div>`}</section>`;
 else if(tab==='recipes')collection=`<section class="corner-collection"><div class="section-head"><h2>${T('Game recipes')}</h2><span class="small muted">${T('{count} publicly shared recipes',{count:data.recipe_total})}</span></div>${data.recipes.length?`<div class="recipe-grid">${data.recipes.map(recipeCard).join('')}</div>`:`<div class="corner-empty"><h3>${T("No shared recipes yet.")}</h3><p>${T("Prompts will appear here when this creator chooses to share them.")}</p></div>`}</section>`;
 else collection=`<section class="corner-collection"><div class="section-head"><h2>${T('Creations')}</h2><form data-form="creator-search" class="corner-search"><input type="hidden" name="creator" value="${esc(p.username)}"><label class="sr-only" for="corner-search">${T("Search this creator’s work")}</label><input id="corner-search" type="search" name="q" value="${esc(params.get('q')||'')}" data-p="Search this creator’s work" placeholder="${esc(text("Search this creator’s work"))}"><button class="btn btn-small btn-outline" type="submit">${icon('search')}<span class="sr-only">${T("Search")}</span></button></form></div>${data.sections.length>1?`<div class="corner-type-filters">${link('profile','All creations','chip',args)}${data.sections.map(s=>link('profile',s.label,'chip',{...args,type:s.type})).join('')}</div>`:''}<div class="game-grid catalogue-grid">${data.games.length?data.games.map(card).join(''):`<div class="corner-empty"><h3>${T("No published creations here yet.")}</h3><p>${T("Only this teacher’s published work appears in their teaching portfolio.")}</p></div>`}</div>${data.pages>1?`<div class="row pagination">${Array.from({length:data.pages},(_,n)=>link('profile',String(n+1),'btn btn-outline',{...args,...Object.fromEntries(query),page:n+1})).join('')}</div>`:''}</section>`;
 return `<section class="corner-page"><div class="wrap"><div class="corner-page-tools"><div class="breadcrumbs">${link('home','Home')}<span>/</span><span>${T('Teaching portfolio')}</span></div><div class="row">${own?`${link('profile','View as a visitor','text-link',{...args,visitor:'1'})}${link('profile-edit','Personalise my portfolio','btn btn-outline btn-small')}`:visitor?`<span class="small muted">${T("Visitor view · published work only")}</span>${p.owned?link('profile','Back to my view','text-link',{creator:p.username}):''}`:''}</div></div><div class="creator-corner" style="${cornerTheme(p.theme)}">${digitalBoard(p.cover)}<div class="corner-content"><section class="corner-summary"><div class="corner-portrait-slot">${laurelPortrait(p,awards.pairs)}${awards.seals.length?`<div class="creator-seals" data-a="Creator recognition" aria-label="${esc(text("Creator recognition"))}">${awards.seals.map(sealMarkup).join('')}</div>`:''}</div><div class="corner-identity"><div class="kicker">${T('Teaching portfolio')}</div><h1>${esc(p.display_name||p.username)}</h1><p class="corner-handle">@${esc(p.username)} <span>· <span data-date="${esc(p.joined)}">${esc(text("Joined {date}",{date:dateLabel(p.joined)}))}</span></span></p><div class="corner-stats"><span>${T('{count} published creations',{count:data.game_total})}</span><span>${T('{count} shared prompts',{count:data.recipe_total})}</span><span>${T('{count} play-page opens',{count:data.opens})}</span></div><a class="corner-laurel-link" href="#creator-recognition">${icon('spark')}<b>${T('{count} laurels',{count:data.recognition.laurels})}</b><span>${data.recognition.next_level?T('Next level: {count} games',{count:data.recognition.next_level.games}):T('Top level')}</span>${icon('chevron')}</a></div><div class="corner-sharing"><div class="portfolio-actions"><button type="button" class="btn btn-blue btn-small" data-action="share-profile" data-creator="${esc(p.username)}">${icon('share')}${T('Share portfolio')}</button><button type="button" class="btn btn-outline portfolio-copy" data-action="copy-profile" data-creator="${esc(p.username)}" ${A('Copy portfolio link')} data-title="Copy portfolio link" title="${esc(text('Copy portfolio link'))}">${icon('link')}</button></div><span class="portfolio-address">${esc(profileAddress(p.username))}</span></div></section>${p.bio?`<section class="corner-bio"><h2>${T('About this teacher')}</h2><div class="authored-description">${esc(p.bio)}</div></section>`:''}<nav class="corner-tabs" data-a="Creator collections" aria-label="${esc(text("Creator collections"))}">${[['creations','Creations',data.game_total],['recipes','Game recipes',data.recipe_total],['collections','Collections',data.collection_total]].map(([id,label,count])=>`<a data-nav href="${url('profile',{...args,tab:id})}" ${tab===id?'aria-current="page"':''}>${T(label)}<span>${count}</span></a>`).join('')}</nav>${collection}${tab==='creations'?publicLessons:''}${laurelSection(data.recognition)}</div></div></div></section>`;
}
function profileStudioHeader(recipeData,data){
 const activities=data.games.filter(g=>g.creation_type==='paper').length;
 const activityCount=activities===1?T('1 activity'):T('{count} activities',{count:activities});
 return `<div class="studio-overview"><div class="studio-identity">${creatorAvatar(state.user,'studio-avatar')}<div><div class="kicker">${T("Creator studio")}</div><h2>${esc(state.user.display_name||state.user.username)}</h2><p>${T('{count} games',{count:data.games.length-activities})}${activities?' · '+activityCount:''} · ${T('{count} recipes',{count:recipeData.recipes.length})}</p><p class="studio-portfolio-note">${T('Your teaching portfolio, wherever you teach.')}</p><div class="studio-profile-links">${link('profile','View my portfolio','text-link',{creator:state.user.username,visitor:'1'})}${link('profile-edit','Personalise my portfolio','text-link')}</div></div></div><div class="studio-actions">${link('publish','Publish a game','btn btn-primary btn-small')}${link('share-recipe','Share a prompt','btn btn-outline btn-small')}</div>${portfolioAddressRow(state.user.username,'studio-portfolio-address')}</div>`;}
async function profileEditor(){
 if(!state.user)return loginPanel();
 const p=await api('profile-settings');currentProfile=p;
 return `${pageTop('Personalise my portfolio','Your board. Your picture. Your space.')}<section class="section profile-editor-section"><div class="wrap profile-editor-layout"><form data-form="profile-editor" class="profile-settings-form" enctype="multipart/form-data"><div id="profile-error" class="error" role="alert" hidden></div><section class="panel"><h2>${T('Your classroom board')}</h2><p>${T("Keep your board, upload a photo of your blackboard or whiteboard, or use your own cover artwork. It sits inside the digital board frame.")}</p><fieldset class="profile-choice-list"><legend class="sr-only">${T("Cover options")}</legend><label><input type="radio" name="cover_action" value="keep" checked>${T("Keep my current cover")}</label><label><input type="radio" name="cover_action" value="board">${T("Use the classroom board")}</label>${p.cover.url?`<label><input type="radio" name="cover_action" value="photo">${T("Use my saved cover image")}</label>`:''}<label><input type="radio" name="cover_action" value="upload">${T("Upload a cover image")}</label></fieldset><div class="field"><label for="corner_cover">${T("Cover image")}</label><input type="file" id="corner_cover" name="cover" accept="image/jpeg,image/png,image/webp"><button type="button" class="btn btn-outline btn-small" data-crop-adjust="cover" hidden>${T('Adjust')}</button><small>${T("JPG, PNG or WebP · up to 5 MB. The existing upload system fits covers to 1600 × 520.")}</small></div><div class="field"><label for="cover_text">${T("Board message / image description")}</label><textarea id="cover_text" name="cover_text" rows="4" maxlength="240">${esc(p.cover_text)}</textarea><small>${T("Up to 240 characters and five lines. Shown on your classroom board, or used to describe your uploaded image.")}</small></div></section><section class="panel"><h2>${T('Your profile picture')}</h2><div class="current-picture">${creatorAvatar(p,'studio-avatar')}<p>${T("Your picture stays at the lower-left edge of the board. Laurels will sit on either side.")}</p></div><fieldset class="profile-choice-list"><legend class="sr-only">${T("Profile picture options")}</legend><label><input type="radio" name="avatar_action" value="keep" checked>${T("Keep my current picture")}</label><label><input type="radio" name="avatar_action" value="upload">${T("Upload my own picture or logo")}</label><div class="field"><label for="corner_avatar">${T("Profile image")}</label><input type="file" id="corner_avatar" name="avatar" accept="image/jpeg,image/png,image/webp"><button type="button" class="btn btn-outline btn-small" data-crop-adjust="avatar" hidden>${T('Adjust')}</button><small>${T("JPG, PNG or WebP · up to 2 MB.")}</small></div><label><input type="radio" name="avatar_action" value="choose">${T("Choose a Teachers.games avatar")}</label><div class="corner-avatar-choices">${p.avatar_choices.map(a=>`<label title="${esc(text(a.label))}"><input type="radio" name="avatar_choice" value="${a.key}" aria-label="${esc(text(a.label))}" ${p.avatar_choice===a.key?'checked':''}><img src="${esc(a.url)}" alt="" width="56" height="56" loading="lazy" decoding="async"></label>`).join('')}</div><label><input type="radio" name="avatar_action" value="generate">${T("Surprise me with a Teachers.games avatar")}</label></fieldset></section><section class="panel"><h2>${T('About you')}</h2>${inputField('display_name','Display name',p.display_name,{max:80})}<div class="field"><label for="bio">${T("Your bio")}</label><textarea id="bio" name="bio" rows="5" maxlength="800">${esc(p.bio)}</textarea></div></section><section class="panel"><h2>${T('Your portfolio’s colours')}</h2><p>${T("Your saved colours personalise your portfolio within the Teachers.games site.")}</p><div class="corner-colour-fields">${[['background','Background'],['card','Cards'],['accent','Accent'],['text','Text']].map(([key,label])=>`<label><span>${T(label)}</span><input type="color" name="theme_${key}" value="${esc(p.theme[key])}" data-colour-label="${esc(label)}" aria-label="${esc(text("{label} colour",{label:text(label)}))}"></label>`).join('')}</div></section><div class="profile-save-row"><button class="btn btn-primary" type="submit">${icon('check')}${T('Save my portfolio')}</button>${link('profile','View my portfolio','btn btn-outline',{creator:p.username})}</div></form><aside class="profile-live-preview"><div class="kicker">${T('Teaching portfolio')}</div><div id="corner-preview" class="creator-corner" style="${cornerTheme(p.theme)}">${digitalBoard(p.cover,'board-mini')}<div class="mini-corner-identity">${creatorAvatar(p,'studio-avatar')}<div><h3 data-profile-name>${esc(p.display_name||p.username)}</h3><p>@${esc(p.username)}</p></div></div><div class="mini-corner-bio" data-profile-bio>${esc(p.bio)}</div></div><p class="small muted">${T("The preview reflects your picture, board, name, bio and colours. Changes are saved when you press Save my portfolio.")}</p><p class="small muted">${T("Recognition is awarded separately. These profile settings cannot grant laurels or seals.")}</p></aside></div></section>`;
}
function updateProfilePreview(){
 const form=$('[data-form="profile-editor"]');if(!form||!currentProfile)return;
 const d=new FormData(form),p=currentProfile;const theme=Object.fromEntries(['background','card','accent','text'].map(key=>[key,d.get('theme_'+key)]));
 $('#corner-preview').setAttribute('style',cornerTheme(theme));
 const coverAction=d.get('cover_action'),cover={...p.cover,text:d.get('cover_text'),default_text:!d.get('cover_text'),default_name:d.get('display_name')||p.username};
 if(coverAction==='board')cover.mode='board';
 if(coverAction==='photo')cover.mode='photo';
 if(coverAction==='upload'&&form.dataset.coverPreview){cover.mode='photo';cover.url=form.dataset.coverPreview;}
 $('#corner-preview .digital-board').outerHTML=digitalBoard(cover,'board-mini');
 let avatar=p.avatar_url;
 if(d.get('avatar_action')==='upload'&&form.dataset.avatarPreview)avatar=form.dataset.avatarPreview;
 if(d.get('avatar_action')==='choose')avatar=p.avatar_choices.find(a=>a.key===d.get('avatar_choice'))?.url||avatar;
 $('#corner-preview .mini-corner-identity').innerHTML=`${creatorAvatar({...p,avatar_url:avatar},'studio-avatar')}<div><h3>${esc(d.get('display_name')||p.username)}</h3><p>@${esc(p.username)}</p></div>`;
 $('[data-profile-bio]').textContent=d.get('bio')||'';
}
async function openProfileCrop(form,input,file,adjusting){
 const kind=input.name==='cover'?'cover':'avatar';
 const action=kind==='cover'?'cover_action':'avatar_action';
 const previewKey=kind+'Preview';
 const useOriginal=()=>{
  if(adjusting)return;
  if(form.dataset[previewKey])URL.revokeObjectURL(form.dataset[previewKey]);
  form.dataset[previewKey]=URL.createObjectURL(file);
  if(form._pictureCrops)delete form._pictureCrops[kind];
  const adjust=form.querySelector(`[data-crop-adjust="${kind}"]`);
  if(adjust)adjust.hidden=true;
  form.querySelector(`[name="${action}"][value="upload"]`).checked=true;
  updateProfilePreview();
 };
 try{
  if(!window.CBGCropper)throw new Error('The picture cropper is unavailable.');
  const result=await CBGCropper.open(file,{kind,laurelPairs:currentProfile?.recognition?.laurel_pairs});
  if(!result){if(!adjusting)input.value='';return;}
  form._pictureCrops=form._pictureCrops||{};
  const previous=form._pictureCrops[kind];
  if(previous?.previewUrl)URL.revokeObjectURL(previous.previewUrl);
  if(form.dataset[previewKey]&&form.dataset[previewKey]!==result.previewUrl)URL.revokeObjectURL(form.dataset[previewKey]);
  form._pictureCrops[kind]={blob:result.blob,filename:result.filename,previewUrl:result.previewUrl,source:result.source||file};
  form.dataset[previewKey]=result.previewUrl;
  input.value='';
  form.querySelector(`[name="${action}"][value="upload"]`).checked=true;
  const adjust=form.querySelector(`[data-crop-adjust="${kind}"]`);
  if(adjust)adjust.hidden=false;
  updateProfilePreview();
  localizeFileControls();
 }catch{useOriginal();}
}
async function submitProfile(form){
 const error=$('#profile-error');error.hidden=true;const data=new FormData(form);
 if(data.get('cover_action')!=='upload')data.delete('cover');if(data.get('avatar_action')!=='upload')data.delete('avatar');
 const crops=form._pictureCrops||{};
 if(data.get('avatar_action')==='upload'&&crops.avatar)data.set('avatar',crops.avatar.blob,crops.avatar.filename);
 if(data.get('cover_action')==='upload'&&crops.cover)data.set('cover',crops.cover.blob,crops.cover.filename);
 const buttons=$$('button',form);buttons.forEach(b=>b.disabled=true);
 try{const result=await postBackend('/settings/profile',data);if(!result.url.pathname.endsWith('/settings/profile'))throw new Error('The profile update was not confirmed.');shell();await navigate(url('profile',{creator:state.user.username}));toast('Your portfolio is saved.');}
 catch(e){interfaceMessage(error,e.message);error.hidden=false;error.scrollIntoView({block:'center'});}
 finally{buttons.forEach(b=>b.disabled=false);}
}

async function render(){
 renderedAt=location.pathname+location.search;
 siteShareReady=false;syncSiteShare();
 screenshotController?.stop();screenshotController=null;
 const version=++pageVersion;const params=pageParams();const view=params.get('view')||'home';document.body.dataset.view=view;currentGame=null;currentRecipe=null;currentProfile=null;
 $('#main').setAttribute('aria-busy','true');
 try{let content;
  switch(view){case 'folders':case 'collections':case 'collection':content=await folderUI.page(view,params);break;case 'lessons':case 'lesson-play':content=await lessonUI.page(view,params);break;case 'class-cup':content=cupUI?await cupUI.page(params):'';break;case 'games':content=await cataloguePage(params);break;case 'game':content=await gamePage(params);break;case 'publish':content=await publishPage(params);break;case 'dashboard':content=await dashboardPage();break;case 'success':content=await successPage(params);break;case 'recipes':content=await recipesPage(params);break;case 'recipe':content=await recipePage(params);break;case 'share-recipe':content=await recipeEditor(params);break;case 'make-game':content=makeGamePage();break;case 'make-lesson':content=cartUI?await cartUI.page(params):'';break;case 'my-lessons':content=cartUI?await cartUI.listPage(params):'';break;case 'creators':content=creatorsPage();break;case 'how':content=howPage();break;case 'school-it':content=await schoolItPage();break;case 'profile':content=await profilePage(params);break;case 'profile-edit':content=await profileEditor();break;default:content=await home();}
  if(version!==pageVersion)return;const flashes=$('.flash-stack');if(flashes){flashes.classList.add('wrap');$('#main').before(flashes);}$('#main').innerHTML=content;
  if(view==='my-lessons')window.CBGLessonOwnerSearch?.($('#main'));
  rememberPortfolioIntroduction();$('link[data-classic-style]')?.remove();document.body.removeAttribute('data-classboard-native');document.body.classList.remove('creator-page');if(['publish','profile-edit','dashboard','folders','share-recipe','success'].includes(view))$$('#main .wrap,#main .wide').forEach(frame=>frame.classList.add('wrap-form'));applyLanguage();fitPageRows();wellUI?.attach();if($('[data-form="publish"]')){updateLiveCard();bindAutomaticScreenshot();bindPublishUpload($('[data-form="publish"]'));bindLinkCheck($('[data-form="publish"]'));}
  $$('#header .top-doors a,#header .mobile-menu a').forEach(a=>{const addr=new URL(a.href);if(addr.pathname===new URL(url(view),location.origin).pathname&&(!cleanInstance||view!=='games'||(addr.searchParams.get('type')==='paper')===(params.get('type')==='paper')))a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
  if(!cfg.shellOnly)document.title=(cleanInstance&&initial.view==='games'&&pageParams().get('type')==='paper'?text('Paper & Whiteboard Activities'):currentGame?.title||currentRecipe?.title||currentProfile?.display_name||(['folders','collections','collection'].includes(initial.view)?folderUI.title:'')||(['lessons','lesson-play'].includes(initial.view)?lessonUI.title:'')||(initial.view==='class-cup'?text('Game Party'):'')||text(({home:'Whole-class games for your board.',games:'Games',recipes:'Game recipes',creators:'For creators','make-game':'Make a game','make-lesson':'Make a lesson','my-lessons':'My lessons','school-it':'School IT and classroom setup',how:'How it works',dashboard:'My creations',publish:'Publish a game',"share-recipe":'Share a prompt',"profile-edit":'Personalise my portfolio'})[initial.view]||'Teachers.games'))+' · Teachers.games';
  siteShareReady=true;initSiteShare();syncSiteShare();
 }catch(error){if($('#main').textContent.trim()){toast(error.message);return;}$('#main').innerHTML=`<section class="section"><div class="wrap"><div class="empty"><h1>${T("That page isn’t available.")}</h1><p>${messageMarkup(error.message)}</p>${link('games','Explore all games','btn btn-blue')}</div></div></section>`;}
 finally{if(version===pageVersion)$('#main').removeAttribute('aria-busy');}
}
async function navigate(target){location.assign(target);}
// Popular now. Beside today's game on the home page it is a few games you can see (owner, 22 Nov 2026: "they have
// to be bigger ... you can have just their description and their screens shown ... 3, 4, 5, whatever"): six at
// most, in whole rows, each with its place in the chart, its picture, its title, what it is about and its play
// starts. teachers-look.css sets them as rows in a narrow panel and side by side in a wide one; fitRows leaves out
// a row the panel would cut. The whole top ten, with how it is counted, is the list on the Games page.
function popularChart(chart,compact=false){
 const games=chart?.games||[];
 const empty=`<p class="chart-empty">${T(chart?'The chart will appear as teachers start playing.':'The chart is temporarily unavailable.')}</p>`;
 if(compact){
  const tiles=games.slice(0,6).map((g,n)=>{
   const press=launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}" aria-label="${esc(g.title)}"`;
   return `<li class="pop-tile"><div class="pop-shot"><a ${press}>${gameCover(g,'pop-cover','loading="lazy" width="960" height="540"')}</a><span class="pop-rank" aria-hidden="true">${n+1}</span>${playButton(g,'pop-play')}</div><div class="pop-text"><a class="pop-title" ${press}>${esc(g.title)}</a>${g.summary?`<p class="pop-about">${esc(g.summary)}</p>`:''}<small class="pop-starts">${T('{count} play starts',{count:g.recent_starts})}</small></div></li>`;
  }).join('');
  return `<aside class="popular-chart chart-band chart-tiles" aria-labelledby="popular-title"><div class="chart-heading"><span class="chart-symbol">${icon('trophy')}</span><h2 id="popular-title">${T('Popular now')}</h2><a class="kicker" data-nav href="${esc(url('games',{sort:'popular'})+'#popular-title')}">${T('Top 10 · last 7 days')}${icon('arrow')}</a></div>${tiles?`<ol class="pop-grid" data-fit-rows="3" ${A('Popular games ranking')}>${tiles}</ol>`:empty}</aside>`;
 }
 const rows=games.map((g,n)=>`<li><a ${launchCards?pressing(g):`data-nav href="${esc(url('game',{id:g.slug}))}"`}><span class="chart-rank">${n+1}</span>${gameCover(g,'chart-cover','loading="lazy"')}<span class="chart-info"><b>${esc(g.title)}</b><small>${esc(g.display_name||g.username)}</small><span>${T('{count} play starts',{count:g.recent_starts})}</span></span></a></li>`).join('');
 const about=`<details class="chart-about"><summary>${T('How the chart works')}</summary><p>${T('Recorded play starts over seven UTC calendar days. One start per game, browser or signed-in account each day, capped at ten per network per game each day. Creator self-plays are excluded when signed in. These are not classroom sessions or verified people.')}</p></details>`;
 return `<aside class="popular-chart" aria-labelledby="popular-title"><div class="chart-heading"><span class="chart-symbol">${icon('trophy')}</span><div><span class="kicker">${T('Top 10 · last 7 days')}</span><h2 id="popular-title">${T('Popular now')}</h2></div></div>${rows?`<ol class="chart-list" tabindex="0" ${A('Popular games ranking')}>${rows}</ol>`:empty}${about}</aside>`;
}
// Below the game: the comments, with the creator's other games and related games beside them as
// shorter cards, at most four each (owner, 6 Nov 2026). On phones the comments come first.
function gameShelf(title,games,opts){
 if(!games?.length)return '';
 return `<section class="game-shelf" aria-labelledby="${opts.id}"><div class="section-head"><div><h2 id="${opts.id}">${T(title)}</h2>${opts.note?`<p>${T(opts.note)}</p>`:''}</div>${opts.more||''}</div><div class="game-grid compact-grid">${games.slice(0,4).map(game=>card(game,opts.variant)).join('')}</div></section>`;
}
function gameCommunity(g){
 const side=gameShelf('More from this creator',g.more_from_creator,{id:'creator-shelf-title',variant:'compact',more:link('profile','Portfolio','text-link',{creator:g.username})})
  +gameShelf('Related games',g.related_games,{id:'related-shelf-title',variant:'compact-by',note:'Shared subjects, categories or topic words.'});
 const comments=commentsPanel();
 if(!side)return comments;
 // Drafts and unpublished games have no comments: the shelves then take the whole width.
 if(!comments)return `<div class="game-community shelves-only"><div class="community-side">${side}</div></div>`;
 return `<div class="game-community">${comments}<div class="community-side">${side}</div></div>`;
}
function activityPanel(activity){
 if(!activity)return '';
 return `<section class="panel activity-panel"><h2>${T('Recorded activity')}</h2><div class="activity-totals">${[['play_starts','Play starts'],['share_clicks','Share clicks'],['successful_publishing','Games successfully published']].map(([key,label])=>`<div><b>${activity[key]||0}</b><span>${T(label)}</span></div>`).join('')}</div><p class="small muted">${T('Since activity tracking began. Share clicks are not confirmed shares. Page opens, play starts and classroom use are different measures.')}</p></section>`;
}
async function recordActivity(game,event){
 if(!game||game.status!=='published'||onMain)return;
 try{const body=new FormData();body.set('event',event);body.set('csrf_token',state.csrf);await fetch(base+'/api/community/game/'+encodeURIComponent(game.slug)+'/activity',{method:'POST',credentials:'same-origin',body,keepalive:true});}catch{}
}
function showReport(){
 if(!currentGame||currentGame.status!=='published')return;
 let dialog=$('#report-dialog');if(!dialog){dialog=document.createElement('dialog');dialog.id='report-dialog';dialog.setAttribute('aria-labelledby','report-heading');document.body.append(dialog);}
 dialog.className='concern-dialog';dialog.innerHTML=`<div class="dialog-head"><h2 id="report-heading">${T('Report a concern about this game')}</h2><button type="button" class="close-dialog" data-close ${A('Close')}>${icon('close')}</button></div><p class="small muted">${T('No sign-in required. Do not include pupil names or personal information.')}</p><p class="report-game-title">${esc(currentGame.title)}</p><form data-form="game-report" data-slug="${esc(currentGame.slug)}"><div class="error" role="alert" data-report-error hidden></div><label class="field">${T('Reason')}<select name="reason" required>${[['','Choose a reason'],['incorrect','Incorrect educational content'],['broken','Game or sound not working'],['unsafe','Unsafe or inappropriate content'],['privacy','Privacy or personal information'],['copyright','Copyright or licence concern'],['other','Other concern']].map(([value,label])=>option(value,label)).join('')}</select></label><label class="field">${T('What happened?')}<textarea name="details" maxlength="1200" rows="4"></textarea><small>${T('For an incorrect answer, include the question and expected answer. For a technical problem, include your browser and device. Other concerns need at least 10 characters.')}</small></label><label class="report-trap" aria-hidden="true">Website<input name="website" tabindex="-1" autocomplete="off"></label><div class="form-actions"><button class="btn btn-primary" type="submit">${T('Send report')}</button><button type="button" class="btn btn-outline" data-close>${T('Cancel')}</button></div></form>`;dialog.showModal();
}
async function submitReport(form){
 const button=$('[type="submit"]',form),error=$('[data-report-error]',form);button.disabled=true;error.hidden=true;
 try{await refreshState();const body=new FormData(form);body.set('csrf_token',state.csrf);const response=await fetch(backendUrl(base+'/games/'+encodeURIComponent(form.dataset.slug)+'/report'),{method:'POST',credentials:'same-origin',body,headers:{Accept:'application/json'}});const result=await response.json().catch(()=>null);if(!response.ok||!result?.ok)throw Error(response.status===429?'Too many reports. Please try again later.':'Your report could not be sent. Please check the details and try again.');$('#report-dialog').close();toast('Thank you. Your report has been sent for review.');}
 catch(e){error.textContent=text(e.message);error.hidden=false;}
 finally{button.disabled=false;}
}
async function schoolItPage(){
 const setup=await api('school-it');
 return `${pageTop('School IT and classroom setup','Domains, short links and checks for your classroom screen.')}<section class="section"><div class="wrap school-it-page"><section class="panel"><h2>${T('School network allowlist')}</h2><p>${T('Allow HTTPS on port 443 for these origins, including their page and asset paths. Use a current browser with JavaScript, images, audio and fullscreen enabled.')}</p>${setup.local?`<p class="sample-note">${T('Local preview: the portal and player addresses below belong to this computer. Use the published guide for your school allowlist.')}</p>`:''}<dl class="school-domains">${setup.domains.map(d=>`<div><dt><code>${esc(d.origin)}</code></dt><dd>${T(d.purpose)}</dd></div>`).join('')}</dl><p>${T('An externally hosted game may need its provider and asset domains too. Check that specific game with school IT; this list does not cover every external service.')}</p><p>${T('Do not disable school filtering or browser security. The hosted player is sandboxed. Most games need no teacher login; games marked “Free for teachers” need a signed-in teacher.')}</p></section><section class="panel"><h2>${T('Five checks on the actual board')}</h2><ol class="classroom-checks">${setup.checks.map(c=>`<li>${T(c)}</li>`).join('')}</ol><p class="small muted">${T('A phone or desktop preview cannot certify an interactive board. Record the board model, browser, date and any failed checks before using a game in class.')}</p></section><section class="panel"><h2>${T('From your phone to the board')}</h2><p>${T(cleanInstance?'Open Share on a game page. Scan its QR code or copy the Teachers.games link to the classroom computer.':'Open Share on a game page. Type its short link on the classroom computer, or scan its QR code. The link opens the game page without signing in.')}</p><p>${T('For a problem with a game or an incorrect answer, use Report a concern on its page. No sign-in is required. Keep pupil names and personal information out of reports.')}</p></section></div></section>`;
}
function gameShareUrl(){return currentGame.short_url||publicLink('game',{id:currentGame.slug});}
async function copyValue(value){try{await navigator.clipboard.writeText(value);toast('Copied to clipboard.');}catch{toast('Clipboard access was unavailable. Select and copy the text manually.');}}
function showShare(){if(!currentGame)return;$('#share-dialog').className='';const g=currentGame, u=gameShareUrl(), encoded=encodeURIComponent(u), title=encodeURIComponent(g.title), message=encodeURIComponent(text('{title} — by {name}',{title:g.title,name:g.display_name||g.username})+'\n'+u);
 const destinations=[['WhatsApp','◉','https://wa.me/?text='+message],['Facebook','f','https://www.facebook.com/sharer/sharer.php?u='+encoded],['LINE','LINE','https://social-plugins.line.me/lineit/share?url='+encoded+'&text='+title],['Reddit','r/','https://www.reddit.com/submit?url='+encoded+'&title='+title],['X','𝕏','https://twitter.com/intent/tweet?text='+title+'&url='+encoded],['Google Classroom','▣','https://classroom.google.com/u/0/share?url='+encoded+'&title='+title]];
 $('#share-dialog').innerHTML=`<div class="dialog-head"><h2 id="share-heading">${T('Share a game')}</h2><button class="close-dialog" data-close data-a="Close" aria-label="${esc(text("Close"))}">${icon('close')}</button></div><div class="share-preview">${g.thumbnail?`<img src="${esc(g.thumbnail)}" alt="">`:''}<div><h3>${esc(g.title)}</h3><p>${T('By {name}',{name:g.display_name||g.username})}</p></div></div><div class="share-grid">${destinations.map(([label,symbol,href])=>`<a class="share-choice" data-share-click href="${esc(href)}" target="_blank" rel="noopener noreferrer"><span class="social-symbol" ${label==='LINE'?'style="font-size:14px;padding-top:5px"':''}>${symbol}</span>${label}</a>`).join('')}</div>${g.board_code?`<p class="share-board-code">${T('Board code')} <b>${esc(g.board_code)}</b></p>`:''}<p class="small muted">${T(g.short_url?'Short link for your classroom computer':'Game link')}</p><div class="share-copy"><input data-a="Game link" aria-label="${esc(text("Game link"))}" readonly value="${esc(u)}"><button class="btn btn-blue btn-small" data-action="copy-game">${T('Copy link')}</button></div><div class="qr-area"><canvas id="share-qr" width="240" height="240" role="img" aria-label="QR code"></canvas><button class="btn btn-outline btn-small" data-action="download-card">${icon('download')}${T('Download image')}</button></div>`;
 $('#share-dialog').showModal();drawQr($('#share-qr'),u);
}
let profileShareData=null;
async function showProfileShare(username,opener){
 if(!username)return;
 const version=pageVersion,data=await publicProfileApi(username,'The request could not be completed. Please try again.');
 if(version!==pageVersion)return;
 const p=data.profile,u=publicLink('profile',{creator:p.username}),name=p.display_name||p.username;
 const title=text('{name}’s teaching portfolio',{name}),message=title+'\n'+u,encoded=encodeURIComponent(u),asset=file=>`${base}/static/revival/assets/share-icons/${file}`;
 profileShareData={username:p.username,title,url:u};
 const destinations=[['LINE','line.png','https://social-plugins.line.me/lineit/share?url='+encoded+'&text='+encodeURIComponent(title)],['WhatsApp','whatsapp.svg','https://wa.me/?text='+encodeURIComponent(message)],['Facebook','facebook.png','https://www.facebook.com/sharer/sharer.php?u='+encoded],['Email',null,'mailto:?subject='+encodeURIComponent(title)+'&body='+encodeURIComponent(message)]];
 const dialog=$('#share-dialog');dialog.className='portfolio-share-dialog';
 dialog.innerHTML=`<div class="dialog-head"><h2 id="share-heading">${T('Share portfolio')}</h2><button type="button" class="close-dialog" data-close ${A('Close')}>${icon('close')}</button></div><div class="portfolio-share-preview">${creatorAvatar(p,'portfolio-avatar')}<div><h3>${esc(name)}</h3><p>@${esc(p.username)}</p></div></div><p class="portfolio-share-description">${T('Explore this teacher’s published games, shared recipes and collections. No sign-in needed.')}</p><div class="portfolio-share-destinations">${destinations.map(([label,file,href])=>`<a class="portfolio-share-choice" href="${esc(href)}" ${label==='Email'?A('Email'):''} ${file?'target="_blank" rel="noopener noreferrer"':''}>${file?`<img src="${asset(file)}" alt="" width="22" height="22">`:icon('mail')}<span>${label==='Email'?T('Email'):label}</span></a>`).join('')}</div><div class="portfolio-share-details"><div><label class="portfolio-link-label" for="portfolio-link">${T('Portfolio link')}</label><div class="share-copy"><input id="portfolio-link" readonly value="${esc(u)}"><button type="button" class="btn btn-blue btn-small" data-action="copy-profile" data-creator="${esc(p.username)}">${T('Copy link')}</button></div><p class="small muted">${T('Private drafts and private folders are kept out of this public portfolio.')}</p>${typeof navigator.share==='function'?`<button type="button" class="btn btn-outline btn-small portfolio-native-share" data-action="native-profile-share">${icon('share')}${T('Share from your device')}</button>`:''}</div><div class="portfolio-qr"><canvas id="portfolio-share-qr" role="img" ${A('QR code')}></canvas><p>${T('Scan to open this teacher’s portfolio.')}</p></div></div>`;
 dialog.addEventListener('close',()=>{profileShareData=null;if(opener?.isConnected)opener.focus({preventScroll:true});},{once:true});
 dialog.showModal();drawQr($('#portfolio-share-qr'),u);
}
function showDelete(){if(!currentGame)return;$('#delete-dialog').innerHTML=`<div class="dialog-head"><h2 id="delete-heading">${T('Delete game permanently')}</h2><button class="close-dialog" data-close data-a="Close" aria-label="${esc(text("Close"))}">${icon('close')}</button></div><p>${T('This permanently deletes {title}, all its versions and stored files.',{title:currentGame.title})}</p><p class="small muted">${T("This action cannot be undone.")}</p><form data-form="delete"><div class="field"><label for="confirm_title">${T('Type {title} to confirm',{title:currentGame.title})}</label><input id="confirm_title" name="confirm_title" autocomplete="off" required></div><div id="delete-error" class="error" hidden role="alert"></div><div class="row"><button class="btn btn-danger" type="submit">${T('Confirm deletion')}</button><button type="button" class="btn btn-outline" data-close>${T('Cancel')}</button></div></form>`;$('#delete-dialog').showModal();}
function drawQr(canvas,value){const qr=qrcodegen.QrCode.encodeText(value,qrcodegen.QrCode.Ecc.MEDIUM),scale=5,border=4;canvas.width=canvas.height=(qr.size+border*2)*scale;const c=canvas.getContext('2d');c.fillStyle='#fff';c.fillRect(0,0,canvas.width,canvas.height);c.fillStyle='#061426';for(let y=0;y<qr.size;y++)for(let x=0;x<qr.size;x++)if(qr.getModule(x,y))c.fillRect((x+border)*scale,(y+border)*scale,scale,scale);}

// The site-share card follows Claude's compact prototype. It has no analytics
// or third-party embeds; the game-share dialog keeps its separate QR canvas.
const siteShareViews=new Set(['home','games','collections','collection','recipes','recipe','make-game','how']);
let siteShareInitialized=false,siteShareReady=false,siteShareTriggered=false,siteShareClaimed=false,siteShareTimer=0,siteShareCopyTimer=0,siteShareFooter=null,siteShareSize=null;
function sessionPref(key,value){try{if(value!==undefined)sessionStorage.setItem('cbg-'+key,value);return sessionStorage.getItem('cbg-'+key);}catch{return null;}}
function siteShareEligible(){
 return siteShareReady&&siteShareViews.has(document.body.dataset.view)&&!$('.curriculum-status');
}
function reserveSiteShareSpace(){
 const pop=$('#site-share-popup');
 document.body.style.setProperty('--site-share-space',pop&&!pop.hidden?Math.ceil(pop.getBoundingClientRect().height)+28+'px':'0px');
}
function renderSiteShare(){
 const pop=$('#site-share-popup');if(!pop)return;
 const qrOpen=$('#site-share-qr-panel',pop)?.hidden===false;
 const home=publicLink('home'),message='Teachers.games — '+text('Whole-class games for your board.')+sentenceGap()+text('Made by teachers.');
 const encoded=encodeURIComponent(home),asset=name=>`${base}/static/revival/assets/share-icons/${name}`;
 const messenger=['zh-TW','ja','th'].includes(language)?['LINE','line.png','https://social-plugins.line.me/lineit/share?url='+encoded+'&text='+encodeURIComponent(message)]:['WhatsApp','whatsapp.svg','https://wa.me/?text='+encodeURIComponent(message+'\n'+home)];
 const links=[messenger,['Facebook','facebook.png','https://www.facebook.com/sharer/sharer.php?u='+encoded]];
 pop.innerHTML=`<img class="site-share-logo" src="${base}/static/revival/assets/teachers-games-book.svg" width="38" height="30" alt=""><div class="site-share-text"><h2 id="site-share-heading">${T('Good games travel from teacher to teacher.')}</h2></div><div class="site-share-qr-panel" id="site-share-qr-panel" ${qrOpen?'':'hidden'}><canvas id="site-share-qr" role="img" ${A('QR code')}></canvas><b>${esc(new URL(home).host)}</b><p>${T('Scan to open Teachers.games.')}</p></div><div class="site-share-actions" role="group" ${A('Send Teachers.games to a colleague.')}><button type="button" class="site-share-copy" data-site-share="copy">${icon('link')}${T('Copy link')}</button>${links.map(([name,file,href])=>`<a class="site-share-icon" href="${esc(href)}" target="_blank" rel="noopener noreferrer" aria-label="${name}" title="${name}"><img src="${asset(file)}" width="20" height="20" alt=""></a>`).join('')}<a class="site-share-icon" href="mailto:?subject=Teachers.games%20Games&body=${encodeURIComponent(message+'\n\n'+home)}" ${A('Email')} data-title="Email" title="${esc(text('Email'))}">${icon('mail')}</a><button type="button" class="site-share-icon" data-site-share="qr" aria-expanded="${qrOpen}" aria-controls="site-share-qr-panel" ${A('QR code')} data-title="QR code" title="${esc(text('QR code'))}">${icon('qr')}</button></div><button type="button" class="site-share-close" data-site-share="close" ${A('Close')} data-title="Close" title="${esc(text('Close'))}">${icon('close')}</button><span class="sr-only" id="site-share-status" aria-live="polite"></span>`;
 if(qrOpen)drawQr($('#site-share-qr'),home);
 reserveSiteShareSpace();
}
function syncSiteShare(){
 if(!siteShareInitialized)return;
 const eligible=siteShareEligible(),pop=$('#site-share-popup');
 const blocked=!eligible||boardWide()||document.fullscreenElement||$('dialog[open]')||document.visibilityState==='hidden';
 if(pop){pop.hidden=Boolean(blocked);reserveSiteShareSpace();return;}
 if(!eligible||!siteShareTriggered||blocked||siteShareClaimed||sessionPref('site-share-seen')==='1'||Number(readPref('share-popup-until',0))>Date.now())return;
 siteShareClaimed=true;sessionPref('site-share-seen','1');
 const card=document.createElement('aside');card.id='site-share-popup';card.className='site-share-pop is-out';card.setAttribute('aria-labelledby','site-share-heading');document.body.append(card);
 renderSiteShare();siteShareSize=new ResizeObserver(reserveSiteShareSpace);siteShareSize.observe(card);
 requestAnimationFrame(()=>card.classList.remove('is-out'));
}
function closeSiteShare(){
 const pop=$('#site-share-popup');if(!pop)return;
 const restoreFocus=pop.contains(document.activeElement);
 savePref('share-popup-until',String(Date.now()+90*24*60*60*1000));
 siteShareSize?.disconnect();clearTimeout(siteShareCopyTimer);pop.remove();reserveSiteShareSpace();
 if(restoreFocus)$('#main')?.focus({preventScroll:true});
}
function initSiteShare(){
 if(siteShareInitialized)return;
 if(cfg.shellOnly){document.body.dataset.view=initial.view||'';siteShareReady=true;}
 if(!siteShareEligible())return;
 siteShareInitialized=true;
 if(sessionPref('site-share-seen')==='1'||Number(readPref('share-popup-until',0))>Date.now())return;
 const started=Number(sessionPref('site-share-start'))||Date.now();sessionPref('site-share-start',String(started));
 siteShareTimer=setTimeout(()=>{siteShareTriggered=true;syncSiteShare();},Math.max(0,45000-(Date.now()-started)));
 siteShareFooter=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){siteShareTriggered=true;syncSiteShare();}});
 if($('#footer'))siteShareFooter.observe($('#footer'));
 new MutationObserver(records=>{if(records.some(r=>r.target.tagName==='DIALOG'))syncSiteShare();}).observe(document.body,{subtree:true,attributes:true,attributeFilter:['open']});
 document.addEventListener('fullscreenchange',syncSiteShare);document.addEventListener('visibilitychange',syncSiteShare);
}
document.addEventListener('click',async event=>{
 const action=event.target.closest('[data-site-share]')?.dataset.siteShare;if(!action)return;
 if(action==='close'){closeSiteShare();return;}
 if(action==='qr'){
  const panel=$('#site-share-qr-panel'),button=$('[data-site-share="qr"]');panel.hidden=!panel.hidden;button.setAttribute('aria-expanded',String(!panel.hidden));
  if(!panel.hidden)drawQr($('#site-share-qr'),publicLink('home'));reserveSiteShareSpace();return;
 }
 if(action==='copy'){
  try{await navigator.clipboard.writeText(publicLink('home'));const button=$('[data-site-share="copy"]');if(!button)return;button.classList.add('is-done');button.innerHTML=icon('check')+T('Copied!');$('#site-share-status').textContent=text('Link copied.');clearTimeout(siteShareCopyTimer);siteShareCopyTimer=setTimeout(()=>{const b=$('[data-site-share="copy"]');if(b){b.classList.remove('is-done');b.innerHTML=icon('link')+T('Copy link');}},2400);}
  catch{toast('Clipboard access was unavailable. Select and copy the text manually.');}
 }
});
document.addEventListener('keydown',event=>{
 const pop=$('#site-share-popup');if(event.key!=='Escape'||!pop||pop.hidden)return;
 const panel=$('#site-share-qr-panel');
 if(!panel.hidden){event.preventDefault();panel.hidden=true;$('[data-site-share="qr"]').setAttribute('aria-expanded','false');$('[data-site-share="qr"]').focus();reserveSiteShareSpace();}
 else if(pop.contains(document.activeElement)){event.preventDefault();closeSiteShare();}
});
// One tap to play (6 Nov 2026): ▶ on a card, on today's game or in the search list opens the game over
// the page and fills the board at once, with Back to games above it. The game page stays one tap away
// (the title) for teachers who want to read first. Games that open on their creator's own website
// keep their usual page. Nothing starts until someone taps.
function playButton(g,cls,label=''){
 if(cleanInstance&&g.creation_type==='paper')return `<a data-nav class="${cls}" href="${esc(url('game',{id:g.slug}))}" aria-label="${esc(g.title)}">${icon('paper')}</a>`;
 const aria=esc(text('Play {title}',{title:g.title}));
 if(onMain&&!label)return `<span class="${cls} is-static" aria-hidden="true">${icon('play')}</span>`;
 if(launchCards&&(playsElsewhere(g)||onMain))return `<a class="${cls}" ${pressing(g)}>${icon('play')}${label}</a>`;
 if(playsElsewhere(g)||onMain)return `<a data-nav class="${cls}" href="${esc(url('game',{id:g.slug}))}" aria-label="${aria}">${icon('play')}${label}</a>`;
 return `<button type="button" class="${cls}" data-action="quickplay" data-slug="${esc(g.slug)}"${g.members_only?' data-locked="1"':''} data-a="Play {title}" data-ap="${esc(JSON.stringify({title:g.title}))}" aria-label="${aria}">${icon('play')}${label}</button>`;
}
// The owner's Game carousel games are free for signed-in teachers (6 Nov 2026). Visitors see this card
// instead of the game; the server enforces it and sends them no game. The main site never knows who is
// signed in, so there the card appears only once the Portal answers "sign in" (401).
// A function declaration, not a const: the lesson and Cup modules receive it while app.js is still loading.
function lockedForVisitor(g){return Boolean(g?.members_only)&&!state.user&&!onMain;}
function signInHref(g){
 // Back to the same page after signing in. The sign-in page accepts only plain ASCII return addresses,
 // so values in other scripts (a Chinese search, a lesson's title) are left out, and so is lang: the
 // sign-in link's own lang and the saved choice decide the language.
 let next=location.pathname;
 if(onMain){try{next=new URL(g.url).pathname;}catch{next='';}}
 else{const kept=new URLSearchParams();for(const [key,value] of new URLSearchParams(location.search))if(key!=='lang'&&/^[A-Za-z0-9._~ ,-]*$/.test(key+value))kept.append(key,value);if(kept.toString())next+='?'+kept;}
 return portal+'/login?'+(next?'next='+encodeURIComponent(next)+'&':'')+'lang='+language;
}
let gateCount=0;
// kind: 'cover' over the game page's picture, 'sheet' in the one-tap sheet, 'compact' in a lesson step,
// 'frame' in the Class Cup. Its title is a heading only where it starts its own part of the page.
function playGate(g,kind='cover'){
 const id='play-gate-'+(++gateCount),title=T('Sign in to play');
 const head=kind==='sheet'?`<h2 id="${id}">${title}</h2>`:kind==='compact'?`<h3 id="${id}">${title}</h3>`:`<p class="play-gate-title" id="${id}">${title}</p>`;
 return `<div class="play-gate is-${kind}" role="group" aria-labelledby="${id}">${kind==='compact'?'':`<span class="play-gate-mark" aria-hidden="true">${icon('trophy')}</span>`}${head}<p>${T('This game is free for teachers with a Teachers.games account.')}</p><div class="row"><a class="btn btn-primary" href="${esc(signInHref(g))}">${T('Sign in')}</a>${signupClosed?'':`<a class="btn btn-outline" href="${esc(portal+'/register?lang='+language)}">${T('New here? Create a free account')}</a>`}</div></div>`;
}
function showQuickGate(sheet,g){
 if(!sheet.isConnected)return;
 // Full screen may still be on its way from the tap: leave it as soon as it arrives.
 const leave=()=>{if(sheet.isConnected&&document.fullscreenElement===sheet)document.exitFullscreen().catch(()=>{});};
 leave();Promise.resolve(sheet.fullscreenRequest).then(leave,()=>{});
 if(g.title){sheet.setAttribute('aria-label',g.title);$('.qp-title',sheet).textContent=g.title;}
 sheet.classList.add('is-gate');$('.qp-screen',sheet).innerHTML=playGate(g,'sheet');
 $('.play-gate .btn-primary',sheet)?.focus();
}
let quickReturn=null,quickInert=[],quickLink=null,pageLink=null;
// While a game is open over the page, the address bar shows the game's own address: it can be copied and reloaded, and the
// Back button of the browser closes the game and returns to the games.
let quickAddress=null;
function showAddress(slug,title){
 if(!cleanInstance||onMain)return;
 if(!quickAddress){quickAddress={title:document.title};history.pushState({cbgPlay:slug},'',playAddress(slug));}
 if(title)document.title=title+' · Teachers.games';
}
window.addEventListener('popstate',()=>{
 if(quickAddress){document.title=quickAddress.title;quickAddress=null;closeQuickPlay();}
 // Forward again, to a game that was closed: its own page starts it.
 else if(history.state?.cbgPlay&&!$('.quickplay'))location.reload();
});
// Board messages (7 Nov 2026): a game frame that says hello gets the cartridge chosen in Insert into, or
// "none" so a cartridge-ready game starts at once with its own words. Today's games never say hello.
function boardLink(frame,chosen,mode){
 return window.CBGBoardMessages?CBGBoardMessages.attach(frame,{cartridge:chosen?.cartridge||null,mode,ui:language,onReady:result=>{
  if(chosen&&(result.fits===false||result.own===true))ownWords(frame,chosen);}}):null;
}
// A game that turned the cartridge down plays its own words: the bar says so, inside the sheet (the page's toast is
// behind the full-screen game and inert), and its chip stops naming the cartridge.
function ownWords(frame,chosen){
 const message=text('This game couldn’t use “{title}”, so it plays its own words.',{title:chosen.title});
 const sheet=frame.closest('.quickplay');
 if(!sheet){toast(message);return;}
 // Once per sheet: a page that reloads itself can't raise the notice again and again.
 if($('.qp-cartridge.is-off',sheet))return;
 const chip=$('.qp-cartridge',sheet);
 if(chip)chip.outerHTML=`<span class="qp-cartridge is-off"><span class="sr-only">${T('Own words')}</span><span aria-hidden="true">${icon('file')}${T('Own words')}</span></span>`;
 // Spoken through the bar's status line, which is there from the start (a region made and filled at once is often
 // not read out); the visible note is for the class.
 const said=$('[data-team-said]',sheet);if(said)said.textContent=message;
 let note=$('.qp-note',sheet);
 if(!note){note=document.createElement('p');note.className='qp-note';$('.qp-bar',sheet).after(note);}
 note.textContent=message;note.hidden=false;
 clearTimeout(note.timer);note.timer=setTimeout(()=>{note.hidden=true;},9000);
}
// Signing out on a shared board drops the unsaved cartridge text kept in this tab (a reply, an edit a save refused).
function dropCartridgeDrafts(){
 cartUI?.discardDraftMemory?.();
 try{for(const key of Object.keys(sessionStorage))if(/^cbg-(?:lesson|cartridge)-(?:reply$|edit-)/.test(key))sessionStorage.removeItem(key);}catch{}
}
async function quickPlay(trigger){
 const slug=trigger.dataset.slug;if(!slug||$('.quickplay'))return;
 quickReturn=trigger.closest?.('.cart-insert')?.cbgOpener||trigger;
 const cartridgeId=/^[0-9a-f]{32}$/.test(trigger.dataset.cartridge||'')?trigger.dataset.cartridge:'';
 // A visitor tapping ▶ on one of the owner's carousel games gets the free sign-in card, without full screen.
 const locked=trigger.dataset.locked==='1'&&!state.user;
 const sheet=document.createElement('div');sheet.className='quickplay';sheet.setAttribute('role','dialog');sheet.setAttribute('aria-modal','true');
 sheet.innerHTML=`<div class="qp-bar"><button type="button" class="qp-back" data-action="quickplay-close">${icon('arrow')}${T('Back to games')}</button><a data-nav class="qp-title" href="${esc(url('game',{id:slug}))}"></a><div class="qp-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p><button type="button" class="qp-full" data-action="quickplay-full" data-a="Fullscreen" aria-label="${esc(text('Fullscreen'))}">${icon('expand')}</button></div><div class="qp-screen"><span class="qp-wait" role="status">${icon('play')}</span></div>`;
 document.body.append(sheet);document.body.classList.add('quickplay-open');paintTeams();
 // The page behind the sheet can't be reached by keyboard or screen reader while it is open.
 quickInert=[...document.body.children].filter(element=>element!==sheet&&!element.inert);quickInert.forEach(element=>{element.inert=true;});
 sheet.addEventListener('keydown',event=>{if(event.key==='Escape'&&!document.fullscreenElement)closeQuickPlay();});
 // Full screen needs the tap itself, so it is asked for before anything loads.
 if(!locked)sheet.fullscreenRequest=sheet.requestFullscreen?.().catch(()=>{});
 // The cartridge's game form loads beside the game's play page, so the game hears it as soon as it asks.
 const played=cartridgeId&&!locked
  ? (trigger.dataset.lessonRecord==='1'?cartUI.play(cartridgeId,slug):api('cartridges/'+cartridgeId+'/play?into='+encodeURIComponent(slug))).catch(error=>({error}))
  : Promise.resolve(null);
 $('.qp-back',sheet).focus();
 if(locked){let title='';try{title=JSON.parse(trigger.dataset.ap||'{}').title||'';}catch{}showQuickGate(sheet,{slug,title});return;}
 try{
  // The game first: one on its creator's own site goes to its page, so its play page is opened (and
  // counted) only once, by the teacher.
  const game=await api('game/'+encodeURIComponent(slug));
  if(!sheet.isConnected)return;
  if(playsElsewhere(game)){closeQuickPlay();location.assign(launchCards?playAddress(game.slug):url('game',{id:game.slug}));return;}
  sheet.setAttribute('aria-label',game.title);$('.qp-title',sheet).textContent=game.title;showAddress(game.slug,game.title);
  if(lockedForVisitor(game)){showQuickGate(sheet,game);return;}
  // A chosen cartridge is read for this game before its play page opens, so a refused one never counts an open.
  // One that can't be read (archived in another tab, or the game no longer takes it) never starts the game with
  // other words: the server's own reason is said, and My cartridges is drawn again with what is true now.
  const chosen=await played;if(!sheet.isConnected)return;
  if(chosen?.error){
   if(chosen.error.status===401){showQuickGate(sheet,game);return;}
   closeQuickPlay();toast(chosen.error.reply?.error||chosen.error.message);
   if([404,409].includes(chosen.error.status)&&document.body.dataset.view==='my-lessons'){
    // Focus goes back to that cartridge, or (archived elsewhere) to the row that took its place, as rowAction does.
    const active=()=>$$('.cart-rows > .cart-row').filter(row=>!row.closest('.cart-archived'));
    const place=active().findIndex(row=>row.dataset.cartId===cartridgeId);
    await render();
    const rows=active(),next=rows.find(row=>row.dataset.cartId===cartridgeId)||rows[Math.min(Math.max(place,0),rows.length-1)];
    (next?.querySelector('[data-cart-row="insert"]')||$('.cart-list-head .btn')||$('#main h1'))?.focus();
   }
   return;
  }
  const response=await fetch(base+'/games/'+encodeURIComponent(slug)+'/play?lang='+language,{credentials:'same-origin',headers:{'X-Classboard-Form':'1'}});
  if(!sheet.isConnected)return;
  if(response.status===401){showQuickGate(sheet,game);return;}
  if(!response.ok)throw new Error('The game could not be opened.');
  const source=new DOMParser().parseFromString(await response.text(),'text/html').querySelector('#player-wrap iframe');
  if(!source)throw new Error('The game could not be opened.');
  if(!sheet.isConnected)return;
  const frame=gameFrame(source,game.title);
  // A game of another website: that website may ask for something a frame cannot give, so its own page is one press away.
  if(game.external)$('.qp-full',sheet).insertAdjacentHTML('beforebegin',`<a class="qp-out" href="${esc(ownSiteAddress(slug))}" target="_blank" rel="noopener noreferrer">${icon('launch')}${T('Open in a new tab')}</a>`);
  if(chosen)$('.qp-title',sheet).insertAdjacentHTML('afterend',`<span class="qp-cartridge"><span class="sr-only">${T('Lesson: {title}',{title:chosen.title})}</span><span aria-hidden="true">${icon('file')}${esc(chosen.title)}</span></span>`);
  quickLink?.detach();quickLink=boardLink(frame,chosen,'sheet');
  const address=source.getAttribute('data-src')||source.getAttribute('src');
  frame.src=chosen?.cartridge&&quickLink?.address?quickLink.address(address):address;
  $('.qp-screen',sheet).replaceChildren(frame);frame.focus();
  void recordActivity(game,'play_start');rememberPlayed(game);
 }catch(error){
  if(!sheet.isConnected)return;closeQuickPlay();
  if(error.status===404){forgetGone([slug]);toast('This game is not available.');return;}
  toast(error.message);
 }
}
function closeQuickPlay(){
 const sheet=$('.quickplay');if(!sheet)return;
 if(document.fullscreenElement===sheet)document.exitFullscreen().catch(()=>{});
 sheet.remove();document.body.classList.remove('quickplay-open');quickLink?.detach();quickLink=null;
 quickInert.forEach(element=>{element.inert=false;});quickInert=[];
 // Back to the ▶ that opened the game (one hidden on the board hands focus to its tile's picture, so a
 // clicker keeps its place); one in a list that has closed since hands focus to the search box.
 const back=quickReturn?.offsetParent?quickReturn:quickReturn?.closest?.('.gcard')?.querySelector('a.thumb');
 if(back?.isConnected&&back.offsetParent)back.focus();
 else if(quickReturn?.closest('.top-suggest')){
  const input=$('.top-search input');
  if(input?.offsetParent){quietFocus=true;input.focus();}
  else $('#header .top-search-open')?.focus();
 }
 quickReturn=null;
 if(quickAddress){document.title=quickAddress.title;quickAddress=null;history.back();}
}
// The server answered "sign in" (a sign-in that ended, or a game that joined the carousel after this page
// was drawn): the card replaces Play over the picture, the line under the player goes, and focus moves to
// the card's Sign in button.
function showPageGate(game){
 const screen=$('#player-screen');if(!screen)return;
 screen.innerHTML=`${game.thumbnail?gameCover(game,'empty-cover','',game.title):''}${playGate(game,'cover')}`;
 $('.player-access')?.remove();
 $('.play-gate .btn-primary',screen)?.focus();
}
async function startGame(){
 const game=currentGame;if(!game)return;
 if(playsElsewhere(game)){location.assign(base+'/games/'+encodeURIComponent(game.slug)+'/play?lang='+language);return;}
 // The trusted play page chooses the configured hosted/private player and
 // applies its existing counter and sandbox policy.
 if(lockedForVisitor(game)){showPageGate(game);return;}
 const response=await fetch(base+'/games/'+encodeURIComponent(game.slug)+'/play?lang='+language,{credentials:'same-origin',headers:{'X-Classboard-Form':'1'}});
 if(response.status===401){if(currentGame===game)showPageGate(game);return;}
 if(!response.ok)throw new Error('The game could not be opened.');
 const doc=new DOMParser().parseFromString(await response.text(),'text/html');
 const source=doc.querySelector('#player-wrap iframe');if(!source)throw new Error('The game could not be opened.');
 const frame=gameFrame(source,game.title);pageLink?.detach();pageLink=boardLink(frame,null,'page');frame.src=source.getAttribute('data-src')||source.getAttribute('src');$('#player-screen').replaceChildren(frame);void recordActivity(game,'play_start');rememberPlayed(game);
 const [updated,ratings]=await Promise.all([api('game/'+encodeURIComponent(game.slug)),api('game/'+encodeURIComponent(game.slug)+'/ratings').catch(()=>null)]);
 if(currentGame!==game)return;
 if($('[data-opens]'))$('[data-opens]').textContent=text('{count} play-page opens',{count:updated.play_count});
 if(ratings){currentRatings=ratings;paintStars();}
}
async function downloadCard(){
 const g=currentGame;if(!g)return;await document.fonts.ready;const canvas=document.createElement('canvas');canvas.width=1200;canvas.height=630;const c=canvas.getContext('2d');c.fillStyle='#101f3b';c.fillRect(0,0,1200,630);
 if(g.thumbnail){const img=new Image();img.src=g.thumbnail;await img.decode();c.save();c.beginPath();c.roundRect(40,60,610,380,22);c.clip();c.drawImage(img,40,60,610,380);c.restore();}
 c.fillStyle='#ffb447';c.font='800 22px Nunito';c.fillText('Teachers.games',690,105);c.fillStyle='#fff';c.font='900 46px Nunito';let y=180,line='';for(const word of g.title.split(' ')){const next=line+word+' ';if(c.measureText(next).width>450&&line){c.fillText(line,690,y);line=word+' ';y+=54;}else line=next;}c.fillText(line,690,y);c.font='400 23px Nunito';c.fillStyle='#cad6ed';c.fillText(text('By {name}',{name:g.display_name||g.username}),690,y+57,450);c.font='800 28px Nunito';c.fillText(text('Whole-class games. Made by teachers.'),40,520,1120);c.font='400 20px Nunito';c.fillStyle='#a9bbd9';c.fillText(gameShareUrl(),40,576,1120);
 const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw new Error('Image download could not be prepared.');const objectUrl=URL.createObjectURL(blob), a=document.createElement('a');a.href=objectUrl;a.download=g.slug+'-teachers-games.png';a.click();setTimeout(()=>URL.revokeObjectURL(objectUrl),1000);toast('Image downloaded.');
}
function updateLiveCard(){const form=$('[data-form="publish"]');if(!form)return;const d=new FormData(form);const block=$('#live-card');const g={...currentGame,title:d.get('title')||text('Your next great classroom game'),summary:d.get('summary')||text('Your short description goes here.'),language_focus:d.get('language_focus')||text('Your subject'),age_band:d.get('age_min')&&d.get('age_max')?text('{min}–{max} years',{min:d.get('age_min'),max:d.get('age_max')}):'',classroom_mode:d.get('classroom_mode'),display_name:state.user.display_name,username:state.user.username,avatar_url:state.user.avatar_url,slug:currentGame?.slug||'preview',thumbnail:form.dataset.coverUrl||currentGame?.thumbnail||''};block.innerHTML=card(g,'preview');$$('a',block).forEach(a=>{a.removeAttribute('data-nav');a.removeAttribute('href');});}
function changeMethod(method){const form=$('[data-form="publish"]');form.dataset.method=method;$$('[data-method]').forEach(b=>{if(b.tagName==='BUTTON')b.setAttribute('aria-pressed',String(b.dataset.method===method));});$$('[data-method-panel]').forEach(panel=>panel.hidden=panel.dataset.methodPanel!==method);form.elements.ingest_path.value=method==='html'?'paste':method;syncLinkPreview(form);}
function publishPackageFiles(form){
 if(form.dataset.gameId)return [];
 const method=form.dataset.method;
 if(method==='html')return [...(form.elements.html_upload?.files||[])];
 if(method==='static_zip'){const folder=[...(form.elements.project_files?.files||[])];if(folder.length)return folder;return [...(form.elements.package?.files||[])];}
 return [];
}
function uploadLimitMessage(check){
 const problem=check.problems[0];
 if(problem.code==='file')return `“${problem.name}” is ${CBGUpload.formatBytes(problem.size)}. Each file must be under 25 MB.`;
 if(problem.code==='count')return `This folder has ${problem.count} files. The limit is 5,000.`;
 if(problem.code==='names')return 'This folder exceeds 50 MB including its file names. Choose a smaller folder or use a browser-ready ZIP.';
 return `This upload is ${CBGUpload.formatBytes(check.total)}. The limit is 50 MB. Remove large videos or compress images.`;
}
function showUploadStage(form,stage){
 const panel=$('[data-upload-progress]',form);if(!panel)return;
 panel.hidden=false;panel.dataset.stage=stage;
 const labels={checking:'Checking.',uploading:'Uploading',processing:'Checking your files'};
 const stageEl=$('[data-upload-stage]',panel);stageEl.dataset.t=labels[stage];stageEl.textContent=text(labels[stage]);
 $('[data-upload-retry]',panel).hidden=true;$('[data-upload-cancel]',panel).hidden=stage!=='uploading';
 const bar=$('[data-upload-bar]',panel);
 if(stage==='checking'){bar.classList.remove('indeterminate');bar.setAttribute('aria-valuenow','0');$('[data-upload-fill]',panel).style.width='0%';$('[data-upload-detail]',panel).textContent='';}
 if(stage==='uploading')bar.classList.remove('indeterminate');
 if(stage==='processing'){bar.classList.add('indeterminate');bar.setAttribute('aria-valuenow','100');$('[data-upload-fill]',panel).style.width='100%';$('[data-upload-detail]',panel).textContent=text('Keep this page open');$('[data-upload-announce]',panel).textContent=text('All files sent. Checking and saving your game. Big projects can take up to a minute; please keep this page open.');}
}
function uploadProgressUi(form,controller){
 let lastMark=0;const samples=[];
 return {signal:controller.signal,onProgress(loaded,total){
  const pct=total?Math.floor(loaded/total*100):0;form._uploadPct=pct;
  const bar=$('[data-upload-bar]',form);bar.setAttribute('aria-valuenow',String(pct));
  $('[data-upload-fill]',form).style.width=(total?loaded/total*100:0).toFixed(1)+'%';
  const estimate=CBGUpload.estimateTransfer(samples,performance.now(),loaded,total);
  const eta=estimate.secondsLeft==null?text('estimating time…'):estimate.secondsLeft<90?text('about {n} s left',{n:Math.max(1,Math.round(estimate.secondsLeft))}):text('about {n} min left',{n:Math.max(1,Math.round(estimate.secondsLeft/60))});
  const speed=estimate.speed?CBGUpload.formatBytes(estimate.speed):'…';
  $('[data-upload-detail]',form).textContent=`${text('{sent} of {total}',{sent:CBGUpload.formatBytes(loaded),total:CBGUpload.formatBytes(total)})} · ${text('{speed}/s',{speed})} · ${eta}`;
  if(pct>=lastMark+10||pct===100){lastMark=pct-(pct%10);$('[data-upload-announce]',form).textContent=text('Uploading: {pct}%',{pct});}
 },onUploaded(){uploadInProgress=false;showUploadStage(form,'processing');}};
}
function showUploadCancelled(form){
 const panel=$('[data-upload-progress]',form);if(!panel)return;
 const stageEl=$('[data-upload-stage]',panel);stageEl.dataset.t='Upload cancelled. Your choices are still here.';stageEl.textContent=text(stageEl.dataset.t);
 $('[data-upload-cancel]',panel).hidden=true;$('[data-upload-bar]',panel).classList.remove('indeterminate');
 $('[data-upload-detail]',panel).textContent='';$('[data-upload-announce]',panel).textContent='';
}
function showUploadFailure(form,error,kind){
 const box=$('#form-error');const pct=form._uploadPct||0;
 let message=error.message||'The request could not be completed. Please try again.';
 if(kind==='network')message=`The connection dropped at ${pct}%. We couldn't confirm whether your game was saved. Your form is still filled in. Check My games before trying again.`;
 if(kind==='413')message='This upload is larger than the server accepts (50 MB). Remove large videos or compress images, then try again.';
 if(kind==='http'&&error.status>=500)message="Your files arrived, but we couldn't confirm whether your game was saved. Check My games before trying again.";
 interfaceMessage(box,message);box.hidden=false;
 const retry=$('[data-upload-retry]',form);if(retry)retry.hidden=!(kind==='network'||error.status>=500);
 const panel=$('[data-upload-progress]',form);
 if(panel){$('[data-upload-bar]',panel).classList.remove('indeterminate');$('[data-upload-cancel]',panel).hidden=true;$('[data-upload-detail]',panel).textContent='';}
 box.scrollIntoView({block:'center'});
}
function bindPublishUpload(form){
 const folder=form.elements.project_files,hint=$('[data-folder-hint]',form);
 if(folder&&hint&&!('webkitdirectory' in folder))hint.hidden=false;
 if(form.dataset.uploadBound)return;form.dataset.uploadBound='1';
 form.addEventListener('click',event=>{
  if(event.target.closest('[data-upload-cancel]')){event.preventDefault();form._uploadAbort?.abort();}
  if(event.target.closest('[data-upload-retry]')){event.preventDefault();const retry=event.target.closest('[data-upload-retry]');retry.hidden=true;submitPublish(form,form._uploadSubmitter).catch(error=>{interfaceMessage($('#form-error'),error.message);$('#form-error').hidden=false;});}
 });
}
async function submitPublish(form,submitter){
 const error=$('#form-error');error.hidden=true;
 const packageFiles=publishPackageFiles(form);const trackUpload=packageFiles.some(file=>file.size>0);
 if(trackUpload){
  showUploadStage(form,'checking');
  try{if(navigator.onLine===false)throw new Error("You're offline. Reconnect, then try again.");const individualFiles=form.dataset.method==='static_zip'&&form.elements.project_files.files.length>0;const check=CBGUpload.precheck(packageFiles,{individualFiles,folder:individualFiles});if(!check.ok)throw new Error(uploadLimitMessage(check));}
  catch(limitError){$('[data-upload-progress]',form).hidden=true;throw limitError;}
 }
 // A chosen HTML file goes as the file itself (a file part), so its bytes
 // arrive unchanged. As a text field every line break would become CRLF.
 const data=new FormData(form);let action=submitter?.value||'publish';const isEdit=!!form.dataset.gameId;
 const promptData={prompt:data.get('recipe_prompt')||'',notes:data.get('recipe_notes')||'',game_language:data.get('recipe_game_language')||'',share:data.get('recipe_share')==='1'?'1':'0'};
 if(promptData.share==='1'&&!promptData.prompt.trim())throw new Error('Add your prompt before choosing to share it.');
 if(currentGame?.own_recipe&&!promptData.prompt.trim())throw new Error('Use Manage this recipe to delete a saved prompt, or keep it private.');
 if(promptData.prompt.length>20000||promptData.notes.length>3000||promptData.game_language.length>80)throw new Error('Check the length of your prompt and recipe notes before saving.');
 for(const key of ['recipe_prompt','recipe_notes','recipe_game_language','recipe_share'])data.delete(key);
 if(isEdit&&action==='draft')action='save';data.set('action',action);
 if(!isEdit){const method=form.dataset.method; if(method!=='external'){data.delete('external_url');data.delete('runtime_type');}if(method==='html'){const file=form.elements.html_upload.files[0];if(!file)throw new Error('Choose an HTML file first.');data.delete('html');data.set('html_upload',file,file.name);}else data.delete('html_upload');if(method!=='paste'&&method!=='html')data.delete('html');if(method!=='static_zip'){data.delete('package');data.delete('project_files');}else {const files=[...form.elements.project_files.files];if(files.length){data.set('ingest_path','folder');data.delete('package');data.set('folder_paths',JSON.stringify(files.map(f=>f.webkitRelativePath)));}else data.delete('project_files');}}
 const buttons=$$('button',form).filter(button=>!button.hasAttribute('data-upload-cancel')&&!button.hasAttribute('data-upload-retry'));
 buttons.forEach(b=>b.disabled=true);let savedGame=null;
 const controller=trackUpload?new AbortController():null;form._uploadAbort=controller;form._uploadSubmitter=submitter;
 if(trackUpload){showUploadStage(form,'uploading');uploadInProgress=true;}
 try{
  const result=await (trackUpload?postBackendWithProgress(isEdit?'/dashboard/games/'+form.dataset.gameId+'/edit':'/dashboard/games/new',data,uploadProgressUi(form,controller)):postBackend(isEdit?'/dashboard/games/'+form.dataset.gameId+'/edit':'/dashboard/games/new',data));
  const match=result.url.pathname.match(/\/games\/(\d+)\/edit/);if(!match)throw new Error('The backend did not return the saved game.');
  // Keep the returned identity before saving the prompt. If that second save
  // fails, retry updates this game instead of creating a duplicate upload.
  form.dataset.gameId=match[1];
  const dashboard=await api('dashboard');savedGame=dashboard.games.find(g=>g.id===Number(match[1]));if(!savedGame)throw new Error('Saved game was not found in this account.');
  form.dataset.slug=savedGame.slug;
  if(promptData.prompt.trim())await postRecipe('game/'+encodeURIComponent(savedGame.slug)+'/recipe',promptData);
  shell();
  if(action==='publish'||!isEdit)await navigate(url('success',{id:savedGame.slug}));
  else{toast(result.messages[0]||'Changes saved.');await navigate(url('dashboard'));}
 }catch(e){
  const kind=CBGUpload.classifyFailure(e);
  if(kind==='cancel'){showUploadCancelled(form);return;}
  if(kind==='network'||kind==='413'||(kind==='http'&&e.status>=500)){showUploadFailure(form,e,kind);return;}
  const panel=$('[data-upload-progress]',form);if(panel)panel.hidden=true;
  interfaceMessage(error,(savedGame?'Your game was saved, but the prompt was not saved. Your text is still in this form. Save again to retry.\n':'')+(e.message||'The request could not be completed. Please try again.'));
  error.hidden=false;error.scrollIntoView({block:'center'});
  if(savedGame){const primary=$('button[name="action"]',form);primary.value='save';primary.innerHTML=T('Save changes');}
 }finally{uploadInProgress=false;buttons.forEach(b=>b.disabled=false);}
}
document.addEventListener('click',async event=>{
 const target=event.target.closest('button,a');if(!target)return;
 if(cfg.nativeHeader&&!target.closest('.top-search,.top-search-open,.quickplay,.board-view-switch,.board-view-exit,.teams-menu,.team-strip'))return;
 if(target.dataset.toolFilter){filterMakeGameTools(target.dataset.toolFilter);return;}
 if(target.dataset.cropAdjust){const form=target.closest('form');const kind=target.dataset.cropAdjust;const stored=form?._pictureCrops?.[kind];if(stored?.source)openProfileCrop(form,form.elements[kind],stored.source,true);return;}
 if(target.dataset.language){
  if(window.CBGChooseLanguage&&!await CBGChooseLanguage(target.dataset.language))return;
  language=target.dataset.language;savePref('language',language);applyLanguage();if(nextClassData&&document.body.dataset.view==='home')refreshReady();if(cfg.shellOnly||cfg.nativeHeader){const next=new URL(location.href);next.searchParams.set('lang',language);location.assign(next.href);}else{$$('a[href]').forEach(a=>{const next=new URL(a.href);if([location.origin,new URL(portal,location.origin).origin,...[...profileUrls.values()].map(value=>new URL(value,portal).origin)].includes(next.origin)&&(a.hasAttribute('data-nav')||next.searchParams.has('lang'))){next.searchParams.set('lang',language);a.href=next.href;}});const here=new URL(location.href);here.searchParams.set('lang',language);history.replaceState(null,'',here.href);}$$('details.lang-menu').forEach(d=>d.open=false);return;}
 if(target.dataset.themeChoice){theme=target.dataset.themeChoice;savePref('theme',theme);applyTheme();$$('details.appearance').forEach(d=>d.open=false);return;}
 if(target.hasAttribute('data-close')){target.closest('dialog').close();return;}
 // A tile drawn on another day (a board left open) is drawn again before anything counts.
 if(target.dataset.classPlay&&nextClassData&&nextClassKey!==((nextClass(readClasses())?.c.id||'')+'|'+localDay()+'|'+Boolean(nextClass(readClasses())?.today))){event.preventDefault();await freshenNextClass(true);$('.next-class a[data-class-play]')?.focus();return;}
 if(target.dataset.classPlay)markClassPlayed(target.dataset.classPlay);
 // On the board, a game's picture or title plays it at once, full screen (a game on its creator's site keeps its page).
 if(boardWide()&&target.matches('.gcard a.thumb,.gcard h3 a')&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey){const play=target.closest('.gcard').querySelector('button[data-action="quickplay"]');if(play){event.preventDefault();play.click();quickReturn=target.closest('.gcard').querySelector('a.thumb');return;}}
 if(target.matches('a[data-nav]')&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey){event.preventDefault();$$('header details[open]').forEach(d=>d.open=false);closeSuggest();await navigate(target.href);return;}
 if(target.dataset.method){changeMethod(target.dataset.method);return;}
 if(target.hasAttribute('data-subject')){const p=pageParams();p.set('subject',target.dataset.subject);p.delete('page');await navigate(url('games',Object.fromEntries(p)));return;}
 const action=target.dataset.action;if(!action)return;
 // A game's link opens the game over this page. With a key held down it is an ordinary link to the game's own address.
 if(target.matches('a[href]')&&action==='quickplay'){if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();}
 try{switch(action){
  case 'copy-game-prompt':await copyValue($('[data-game-prompt]').textContent);break;
  case 'login':location.assign(portal+'/login?lang='+language);break;
  case 'logout':dropCartridgeDrafts();await postBackend('/logout',{});shell();await navigate(url());break;
  case 'open-search':{const header=$('#header'),input=$('.top-search input');if(header.classList.contains('search-open')){closeSuggest();break;}header.classList.add('search-open');target.setAttribute('aria-expanded','true');quietFocus=true;input?.focus();renderSuggest();break;}
  case 'close-search':closeSuggest();$('#header .top-search-open')?.focus();break;
  case 'clear-played':storeList(PLAYED_KEY,[]);$('.top-search input')?.focus();renderSuggest();break;
  case 'clear-recent':storeList(RECENT_KEY,[]);$('.top-search input')?.focus();renderSuggest();break;
  case 'shuffle':{const p=pageParams();p.set('sort','discover');p.set('seed',crypto.getRandomValues(new Uint32Array(1))[0].toString(16).padStart(8,'0'));p.delete('page');await navigate(url('games',Object.fromEntries(p)));break;}
  case 'more-games':await loadMoreGames(target);break;
  case 'play':await startGame();break;
  case 'spin':await spinBoard(target);break;
  case 'board-view':{const board=target.closest('.today-board');if(!board)break;const ready=target.dataset.view==='ready';board.classList.toggle('show-ready',ready);$(ready?'.ready-view [data-view="today"],.ready-view .btn':'.board-screen>.board-buttons [data-view="ready"]',board)?.focus();break;}
  case 'bag-toggle':toggleBag(target);break;
  case 'board-view-toggle':await setBoardView(!boardView);break;
  case 'board-view-exit':await setBoardView(false);break;
  case 'board-view-on':await setBoardView(true);break;
  case 'board-offer-later':{savePref('board-offer','1');const offer=target.closest('.board-offer');if(offer)offer.hidden=true;$('#main')?.focus();break;}
  case 'board-subject':await boardSubject(target);break;
  case 'class-week':stepClassWeek(target);break;
  case 'class-edit':openClassDialog(target.dataset.class);break;
  case 'class-remove':{saveClasses(readClasses().filter(c=>c.id!==target.dataset.class));target.closest('dialog')?.close();toast('Class removed.');if(document.body.dataset.view==='home')render().then(()=>($('.next-class .nc-edit')||$('.today-board .board-switch')||$('#main'))?.focus());break;}
  case 'team-point':case 'team-minus':case 'teams-count':case 'teams-round':case 'teams-hidden':case 'teams-off':teamAction(target,target.dataset.action);break;
  case 'bag-remove':{const index=$$('.bag-menu .bag-remove').indexOf(target);const game=lessonUI?.bag?.remove(target.dataset.slug);const said=$('[data-bag-said]');if(game&&said)said.textContent=text('Removed “{title}”.',{title:game.title});const left=$$('.bag-menu .bag-remove');(left[Math.min(index,left.length-1)]||$('.bag-menu>summary'))?.focus();break;}
  case 'card-more':await openInside(target);break;
  case 'card-less':closeInside(true);break;
  case 'quickplay':closeSuggest();$$('header details[open]').forEach(d=>d.open=false);await quickPlay(target);break;
  case 'quickplay-close':closeQuickPlay();break;
  case 'quickplay-full':{const sheet=$('.quickplay');if(document.fullscreenElement)await document.exitFullscreen();else await sheet?.requestFullscreen();break;}
  case 'fullscreen':if(document.fullscreenElement)await document.exitFullscreen();else await $('#player-shell').requestFullscreen();break;
  case 'share':showShare();break;
  case 'copy-board-code':await copyValue(target.dataset.code||'');break;
  case 'save-folder':await folderUI.saveGame(currentGame);break;
  case 'copy-game':await copyValue(gameShareUrl());void recordActivity(currentGame,'share_click');break;
  case 'report':showReport();break;
  case 'delete':showDelete();break;
  case 'star-toggle':await toggleStar(target);break;
  case 'comment-delete':await deleteComment(target.dataset.id);break;
  case 'comment-report':showCommentReport(target.dataset.id);break;
  case 'comments-more':await moreComments(target);break;
  case 'copy-prompt':await copyValue($('#prompt-output').textContent);break;
  case 'share-profile':target.disabled=true;try{await showProfileShare(target.dataset.creator||currentProfile?.username||state.user?.username,target);}finally{target.disabled=false;}break;
  case 'copy-profile':await copyValue(publicLink('profile',{creator:target.dataset.creator||currentProfile?.username||state.user?.username}));break;
  case 'native-profile-share':if(profileShareData&&typeof navigator.share==='function'){try{await navigator.share({title:profileShareData.title,url:profileShareData.url});}catch(error){if(error.name!=='AbortError')throw error;}}break;
  case 'copy-recipe-link':await copyValue(publicLink('recipe',{id:currentRecipe.id}));break;
  case 'delete-recipe':showRecipeDelete();break;
  case 'download-card':await downloadCard();void recordActivity(currentGame,'share_click');break;
 }}catch(error){toast(error.message);target.disabled=false;}
});
document.addEventListener('submit',event=>{const form=event.target.closest?.('[data-form="class"]');if(!form)return;event.preventDefault();event.stopImmediatePropagation();saveClassForm(form);},true);
document.addEventListener('submit',async event=>{
 const form=event.target;if(!form.dataset.form||(cfg.nativeHeader&&!form.matches('.top-search')))return;event.preventDefault();
 const kind=form.dataset.form;
 if(kind==='game-report'){await submitReport(form);return;}
 if(kind==='comment'){await submitComment(form);return;}
 if(kind==='comment-report'){await submitCommentReport(form);return;}
 if(kind==='search'||kind==='catalogue'){
  const p=Object.fromEntries(new FormData(form));
  if(kind==='search'){rememberSearch(p.q);closeSuggest();}
  if(matchMedia('(max-width:720px)').matches){
   if(p.subject_mobile!==undefined)p.subject=p.subject_mobile;
   if(p.activity_mobile!==undefined)p.mode=p.activity_mobile;
  }
  delete p.subject_mobile;delete p.activity_mobile;
  Object.keys(p).forEach(k=>{if(!p[k])delete p[k];});
  await navigate(url('games',p));
 }
 if(kind==='profile-editor')await submitProfile(form);
 if(kind==='creator-search'){const p=Object.fromEntries(new FormData(form));await navigate(url('profile',p));}
 if(kind==='recipe-search'){const p=Object.fromEntries(new FormData(form));Object.keys(p).forEach(k=>{if(!p[k])delete p[k];});await navigate(url('recipes',p));}
 if(kind==='recipe-editor')await submitRecipe(form,event.submitter);
 if(kind==='delete-recipe'){const error=$('#recipe-delete-error');try{await postRecipe('recipes/'+currentRecipe.id+'/delete',new FormData(form));$('#delete-dialog').close();await navigate(url('dashboard'));toast('Recipe deleted.');}catch(e){interfaceMessage(error,e.message);error.hidden=false;}}
 if(kind==='copyright-note'){const error=$('#copyright-note-error');try{await postBackend('/dashboard/games/'+currentGame.id+'/copyright-note',new FormData(form));toast('Sent to the moderator.');await navigate(location.href);}catch(e){interfaceMessage(error,e.message);error.hidden=false;}return;}
 if(kind==='publish'){try{await submitPublish(form,event.submitter);}catch(error){interfaceMessage($('#form-error'),error.message);$('#form-error').hidden=false;}}
 if(kind==='delete'){const error=$('#delete-error');try{const result=await postBackend('/dashboard/games/'+currentGame.id+'/delete',new FormData(form));if(!result.url.pathname.endsWith('/dashboard/games'))throw new Error(result.messages.join(' ')||'The backend did not confirm deletion.');$('#delete-dialog').close();toast('Game permanently deleted from the live portal.');await navigate(url('dashboard'));}catch(e){interfaceMessage(error,e.message);error.hidden=false;}}
});
document.addEventListener('change',async event=>{
 if(cfg.nativeHeader)return;
 if(event.target.matches('[name="project_files"],[name="package"]')&&event.target.closest('.package-choices')&&event.target.files.length){
  const other=event.target.name==='project_files'?'package':'project_files';
  event.target.form.elements[other].value='';
 }
 if(event.target.matches('input[type="file"]')&&!event.target.hasAttribute('data-crop-file'))localizeFileControls();
 if(event.target.closest('[data-form="profile-editor"]')){const form=event.target.form;if(event.target.type==='file'&&['cover','avatar'].includes(event.target.name)){const file=event.target.files[0];if(file)openProfileCrop(form,event.target,file,false);return;}if(event.target.name==='avatar_choice')form.querySelector('[name="avatar_action"][value="choose"]').checked=true;updateProfilePreview();}

 if(event.target.matches('[data-prompt-file]')){const file=event.target.files[0];if(!file)return;try{if(!file.name.toLowerCase().endsWith('.txt')||file.size>80000)throw new Error('Choose a .txt file containing up to 20,000 characters.');const value=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());if(value.length>20000)throw new Error('Your prompt is longer than 20,000 characters.');const textarea=document.getElementById(event.target.dataset.promptFile);textarea.value=value;textarea.dispatchEvent(new Event('input',{bubbles:true}));toast('Prompt imported. Review it before sharing.');}catch(e){toast(e.message);}event.target.value='';localizeFileControls();}

 if(event.target.closest('[data-form="catalogue"]')&&(event.target.tagName==='SELECT'||event.target.matches('.paper-formats input')))event.target.form.requestSubmit();
 if(event.target.name==='thumbnail'){const form=event.target.form,file=event.target.files[0];if(form.dataset.coverUrl)URL.revokeObjectURL(form.dataset.coverUrl);if(file)form.dataset.coverUrl=URL.createObjectURL(file);else delete form.dataset.coverUrl;updateLiveCard();}
});
document.addEventListener('invalid',event=>{if(cfg.nativeHeader)return;const input=event.target;if(!input.validity)return;const key=input.validity.valueMissing?'Please fill in this field.':input.type==='url'?'Please enter a valid URL.':'Please enter a valid value.';input.dataset.validationKey=key;input.setCustomValidity(text(key));},true);
document.addEventListener('input',event=>{
 if(cfg.nativeHeader)return;
 const input=event.target;
 if(typeof input.setCustomValidity==='function'){
  input.setCustomValidity('');delete input.dataset.validationKey;
 }
 if(input.closest('[data-form="profile-editor"]'))updateProfilePreview();
 if(input.closest('[data-form="publish"]')){
   updateLiveCard();
   if(cleanInstance&&(input.name?.startsWith('bench_')||input.name==='learning_objective'))checkOptionalBenchKey(input.form);
 }
 if(input.id==='comment-body'){const count=$('#comment-count');if(count)count.innerHTML=T('{count} / {max}',{count:input.value.length,max:input.maxLength});}
});
document.addEventListener('keydown',event=>{
 if(event.key!=='Escape'||event.isComposing)return;
 const details=event.target.closest?.('#header details[open],#footer details[open]');
 if(details){details.open=false;details.querySelector('summary')?.focus();}
});
document.addEventListener('click',event=>{const path=event.composedPath();$$('header details[open],footer details[open]').forEach(d=>{if(!path.includes(d))d.open=false;});});
document.addEventListener('click',event=>{if(event.target.closest('[data-share-click]'))void recordActivity(currentGame,'share_click');});
// The app never routes by the # part, so a fragment link (Skip to content) or Back between fragments keeps
// the page as it is, with a class's Spin pick and a half-filled form, instead of drawing it again.
let renderedAt='';
if(!cfg.nativeHeader)window.addEventListener('popstate',()=>{if(!history.state?.cbgPlay&&location.pathname+location.search!==renderedAt)render();});
// A window that crosses 1024 px with board view on gets the home page that fits it.
matchMedia('(min-width:1024px)').addEventListener?.('change',()=>{if(boardView&&document.body.dataset.view==='home')render();});
// Board view: arrow keys and presentation clickers (Page Up / Page Down) walk the game tiles with a thick
// ring, and Enter plays. The lesson player keeps Page Up / Page Down for its own steps.
document.addEventListener('keydown',event=>{
 const step={ArrowRight:'next',PageDown:'next',ArrowLeft:'prev',PageUp:'prev',ArrowDown:'down',ArrowUp:'up'}[event.key];
 if(!step||!boardWide()||event.defaultPrevented||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
 if(!['home','games'].includes(document.body.dataset.view)||event.target.closest?.('input,textarea,select,[contenteditable],details[open],.quickplay,.top-suggest,[role="dialog"]'))return;
 const today=$$('#main .board-grid>.today-board .btn-primary').filter(button=>button.offsetParent&&getComputedStyle(button).visibility!=='hidden').slice(0,1);
 const tiles=[...today,...$$('#main .gcard a.thumb').filter(link=>link.offsetParent)];if(!tiles.length)return;
 const at=tiles.indexOf(event.target.closest?.('.gcard')?.querySelector('a.thumb')||event.target);
 let next=at<0?0:at;
 if(at>=0&&(step==='next'||step==='prev'))next=Math.min(tiles.length-1,Math.max(0,at+(step==='next'?1:-1)));
 else if(at>=0){
  const box=tiles[at].getBoundingClientRect(),centre=box.left+box.width/2,down=step==='down';
  const others=tiles.map((tile,i)=>({i,box:tile.getBoundingClientRect()})).filter(({box:b})=>down?b.top>=box.bottom-1:b.bottom<=box.top+1);
  if(others.length){
   const edge=down?Math.min(...others.map(o=>o.box.top)):Math.max(...others.map(o=>o.box.bottom));
   const row=others.filter(o=>Math.abs((down?o.box.top:o.box.bottom)-edge)<2);
   next=row.reduce((best,o)=>Math.abs(o.box.left+o.box.width/2-centre)<Math.abs(best.box.left+best.box.width/2-centre)?o:best).i;
  }
 }
 event.preventDefault();
 tiles[next].focus();tiles[next].scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
});
if(cfg.nativeHeader){
 initTopBar();
 $('[data-action="board-view-toggle"]')?.setAttribute('aria-pressed',String(boardView));
 paintTeams();
 refreshState().then(()=>{
  $$('[data-native-games]').forEach(panel=>{panel.innerHTML=gamesMenuLinks();});
 }).catch(()=>{});
}else (async()=>{try{await refreshState();shell();if(!cfg.shellOnly)await render();initSiteShare();}catch(error){if($('#main').textContent.trim()){toast(error.message);return;}$('#main').innerHTML=`<div class="wrap panel"><h1>${T("The request could not be completed. Please try again.")}</h1><p>${messageMarkup(error.message)}</p></div>`;}})();
})();
