// Source adjustments to the supplied 1.0.13 modules. Fail builds when a
// replacement no longer matches, including when an upstream fix lands.
import {labels} from "./branding.mjs";
import {exhibits} from "./exhibits.mjs";

export function client(name, initial, archiveShell, sitePopularity) {
  let s=initial;
  function edit(before,after){
    if(s.split(before).length!==2)throw Error("Update "+name+" for "+before.slice(0,60));
    s=s.replace(before,()=>after);
  }
  function between(start,end,body){
    const a=s.indexOf(start),b=s.indexOf(end,a);
    if(a<0||b<a)throw Error("Missing block in "+name);
    edit(s.slice(a,b),body);
  }
  switch(name) {
    case "js/config.js":
      edit('playBase: "",', 'playBase: "/game-well",');
      break;
    case "js/data/catalogue.js":
      edit('if (card.external || card.members_only) return null;', 'if (card.members_only) return null;');
      edit('if (!slug || slug.length > 160 || !title) return null;', `if (!/^[a-zA-Z0-9_-]{1,160}$/.test(slug) || !title) return null;
  const linked=card.external===true;
  const launch="/game-well/launch/"+slug+"/"+card.current_version;
  if(card.external && (!linked || !Number.isSafeInteger(card.current_version) || card.current_version<1 ||
      card.well_launch!==launch || !card.thumbnail))return null;
  const cover = src => {
    const url=absolute(src,apiBase);
    if(!url||!/^[a-f0-9]{16}$/.test(card.image_key || ""))return url;
    return url+(url.includes("?")?"&":"?")+"c="+card.image_key;
  };`);
      edit('    teacher: text(card.display_name || card.username, 80),', `    teacher: text(card.display_name || card.username, 80),
    handle:text(card.username,80),
    linked,provider:linked?text(card.provider,80):"",`);
      edit('smallPicture:absolute(card.thumbnail_small,apiBase)', 'smallPicture:cover(card.thumbnail_small)');
      edit('    playUrl: `${playRoot}/play-frame/${encodeURIComponent(slug)}`,',
           '    playUrl: linked ? launch : `${playRoot}/play-frame/${encodeURIComponent(slug)}`,');
      edit('  const cap = Math.max(0, Math.floor(Number(maxGames) || 0));',
           '  const cap = bundledSamples ? Math.max(0, Math.floor(Number(maxGames) || 0)) : Number.MAX_SAFE_INTEGER;');
      edit('const pages = Math.max(1, Math.min(Number(first.pages) || 1, 200));',
           'const pages = Math.max(1, Number.isSafeInteger(first.pages) ? first.pages : 1);');
      edit('    if (query) u.searchParams.set("q", query);', `    u.searchParams.set("view","well");
    if (query) u.searchParams.set("q", query);`);
      edit('credentials: "omit", cache: "no-store"', 'credentials: "omit", cache: "no-cache"');
      edit('new URL(`/api/library/catalogue?sort=title', 'new URL(`/game-well/catalogue?sort=popular');
      edit('    picture: absolute(card.thumbnail, apiBase),',`    picture: cover(card.thumbnail),
    playCount: card.play_count,
    version: card.current_version,`);
      break;
    case "js/i18n/i18n.js":
      edit('if(data?.["app.name"]!=="Game Well")','if(data?.["app.name"]!==('+JSON.stringify(labels)+')[code])');
      edit('document.documentElement.lang = info ? info.html : "en";',`document.documentElement.lang = info ? info.html : "en";
    if(document.querySelector("#world")) document.title=t("app.name")+" · teachers.games";
    if(remember) {
      try {
        const next=new URL(location.href);
        if(next.searchParams.get("lang")!==code){
          next.searchParams.set("lang",code);
          history.replaceState(history.state,"",next);
        }
      } catch (_) { /* Optional URL on locked-down devices. */ }
    }`);
      break;
    case "js/ui/site-exit.js":
      edit('const home="https://teachersgames.org/";','');
      edit('href:home,','href:"/?lang="+encodeURIComponent(i18n.lang),');
      edit('const wordmark=el("span",{class:"brand-sub"},["Game ",el("em",{text:"Well"})]);',
        'const wordmark=el("img",{class:"brand-sub",src:'+markURL+',alt:t("app.name")});');
      break;
    case "js/ui/map.js":
      edit('src:"assets/brand/game-well.svg"','src:'+markURL);
      break;
    case "js/well/interface.js":
      edit('$("input").placeholder=t("search.title")+"…";', '$("input").placeholder=t("search.placeholder")+"…";');
      edit('<strong>Game <em>Well</em></strong>', '<img class="gw-wordmark" alt="">');
      edit('  function relabel() {',`  function relabel() {
    const mark=$(".gw-wordmark");
    mark.src=${markURL};
    mark.alt=t("app.name");
    root.setAttribute("aria-label",t("app.name"));`);
      break;
    case "js/history/studio.js":
      edit('t("studio.name")+" · Game Well"','t("studio.name")+" · "+t("app.name")');
      break;
    case "js/game/reward-viewer.js":
      edit('teachers-games-reward.png', 'teachers-games-reward.webp');
      edit('  const probe=probeGraphics();',`  lang.then(({lang,t})=>{
    const mark=document.querySelector(".reward-wordmark");
    if(mark){mark.src="assets/brand/game-well"+(lang==="en"?"":"-"+lang)+".svg";mark.alt=t("app.name");}
    document.title="Bookpad · "+t("app.name");
    document.querySelector("header a").href="./?lang="+encodeURIComponent(lang);
  });
  const probe=probeGraphics();`);
      break;
    case "js/boot.js":
      edit('  bus.emit("ready", {});', `  const teacher=teacherQuery(location.search);
  if(teacher && well?.active && !deepLink.has("history") && !deepLink.has("quick"))well.find(teacher);
  bus.emit("ready", {});`);
      edit('import { loadCatalogue } from "./data/catalogue.js";', `import { loadCatalogue } from "./data/catalogue.js";
import {watchLibrary,teacherQuery} from "well-field/library-refresh.mjs";`);
      edit('  const plan = planFacility(catalogue.games);', `  // Bound lobby geometry only. The Well and list have the complete library.
  const plan = planFacility(bus.popularity.order(catalogue.games).games.slice(0,144));
  if(!cfg.bundledSamples)watchLibrary({catalogue,bus,
    load:signal=>loadCatalogue({...cfg,delivery,signal}),
    updateList:()=>state.list?.update(plan,catalogue)});`);
      edit('  state.catalogue=catalogue;',`  // The hosted teacher catalogue stays separate from owner-supplied placeholders.
  catalogue.placeholders=GAME_WELL_PLACEHOLDERS.map(([id,title,group,subject,summary])=>({
    practice:true,group,slug:"placeholder:"+id,title,summary,language:"English",
    categories:[subject,"placeholder","placeholder games",group==="quiz"?"team quiz":"very early learners"],
    get teacher(){return i18n.t("gw.placeholder");},
    get age(){return i18n.t(group==="quiz"?"gw.teamQuiz":"gw.earlyEnglish");},
    get sub(){return this.teacher+" · "+this.age;},
    picture:"/game-well/assets/placeholders/"+id+".webp",
    smallPicture:"/game-well/assets/placeholders/small/"+id+".webp",
    playUrl:"/game-well/placeholders/"+id+".html",
  }));
  state.catalogue=catalogue;`);
      // Start fetching while the catalogue is in flight. List and no-WebGL
      // sessions must never request any 3D script, even on a fast connection.
      edit('  step(0.16,"loading.games");',`  if (probe.webgl && !state.wantList && delivery.mode!=="save") {
    Promise.allSettled([import("./world/entry.js"),...(opts.mode==="walk"?[]:
      [import("./game/boot-game.js"),import("./well/hub.js")])]);
  }
  step(0.16,"loading.games");`);
      break;
    case "js/core/adaptive.js":
      // A software renderer or a small-memory GPU starts one scale lower.
      // Its ordinary controller can still recover or honour manual quality.
      edit("return {start:light?2:4,top:limited?2:light?4:6};",
           "return {start:limited?1:light?2:4,top:limited?2:light?4:6};");
      break;
    case "js/core/delivery.js":
      edit('export function deliveryPlan(connection,initiallyOnline=true){',
           'export function deliveryPlan(connection,initiallyOnline=true,lightDevice=false){');
      edit('  let hint=linkHint(connection),','  const budget=c=>lightDevice && linkHint(c)==="normal"?"light":linkHint(c);\n  let hint=budget(connection),');
      edit('online=up;hint=linkHint(c);','online=up;hint=budget(c);');
      edit('const plan=deliveryPlan(c||{},navigator.onLine!==false);',`const modest=(navigator.hardwareConcurrency||8)<=4 || (navigator.deviceMemory||8)<=4;
  const plan=deliveryPlan(c||{},navigator.onLine!==false,modest);`);
      break;
    case "js/ui/portraits.js":
      // The grid never needs an entire 256-pixel texture for a 56px button.
      // 'original' stays intact for the selected walking avatar.
      edit('return delivery&&delivery.mode!=="normal"?small:entry.portrait;',
        'return (delivery&&delivery.mode!=="normal")||(globalThis.devicePixelRatio||1)<=2 ? small : entry.portrait;');
      break;
    case "js/core/loading.js":
      edit('loadingSlices(limit=32)','loadingSlices(limit=16)');
      break;
    case "js/core/popularity.js":
      return sitePopularity;
    case "js/ui/play.js":
      edit('function onLaunch(bus,game,iframe,note){', `function linkedPlay(game,bus) {
  if(!game.linked)return false;
  const route="/game-well/launch/"+encodeURIComponent(game.slug)+"/"+game.version;
  if(game.playUrl===route){
    // Synchronous on the play gesture, so the Well stays open on phones.
    window.open(route,"_blank","noopener,noreferrer");
    bus?.popularity?.record(game).then(changed=>{if(changed)bus.emit("ranking:changed",game);});
  }
  return true;
}
function onLaunch(bus,game,iframe,note){`);
      edit(`    if (open || opening) return;
    opening = true;`, `    if (open || opening || linkedPlay(door.game,bus)) return;
    opening = true;`);
      edit(`  const focusBefore = document.activeElement;
  let closed = false;`, `  if(linkedPlay(game,bus))return null;
  const focusBefore = document.activeElement;
  let closed = false;`);
      edit('[i18n.t("door.play")]', '[i18n.t("door.play")+(g.linked?" ↗":"")]');
      edit('text: i18n.t("door.by", { name: g.teacher })',
           'text: i18n.t("door.by", { name: g.teacher })+(g.linked?" · "+g.provider:"")');
      edit('    bus.popularity.record(game.slug);\n    bus.emit("ranking:changed",game);',
           '    bus.popularity.record(game).then(changed=>{if(changed)bus.emit("ranking:changed",game);});');
      break;
    case "js/well/ranking.js":
      edit('import {RECENT_PLAYS} from "../core/popularity.js";','');
      between('  function scope(){','  function refresh(){','  const scope=()=>t("gw.siteRank");\n');
      edit('const description=winners.length?scope():t("gw.firstRank");','const description=scope();');
      between('    dialog.append(winners.length?chart:', '    dialog.addEventListener("close"', '    dialog.append(chart);\n');
      break;
    case "js/well/catalog.js":
      edit('title, game.teacher, game.objective', 'title, game.teacher, game.handle&&"@"+game.handle, game.provider, game.objective');
      break;
    case "js/well/search.js":
      edit('focus(){filter="";input.focus();input.select();}', `focus(teacher){filter="";if(typeof teacher==="string")input.value=teacher;
    input.focus({preventScroll:true});input.select();if(teacher)refresh();}`);
      edit('[id && label(id),g.teacher].filter(Boolean)', '[id && label(id),g.teacher,g.linked&&g.provider+" ↗"].filter(Boolean)');
      edit('  function refresh() {', `  bus.on("catalogue:changed",()=>{if(!panel.hidden)refresh();});
  function refresh() {`);
      edit('const pool = catalogue.games.concat(remote);',
        'const pool = catalogue.games.concat(catalogue.placeholders,remote);');
      break;
    case "js/well/pane-art.js":
      edit('  else text(c,game.title,action?345:328,430,action?38:44);',`  else if(game.practice){
    text(c,game.title,345,405,33);
    c.fillStyle="#ffe2a0";c.font="800 19px "+FONT;
    c.fillText(game.teacher,160,420,274);
  }else text(c,game.title,action?345:328,430,action?38:44);`);
      break;
    case "js/ui/list-mode.js":
      edit('  let closeGame = null,stopVoice=()=>{},query="";',
           '  let closeGame = null,stopVoice=()=>{},query=teacherQuery(location.search);');
      edit('import {normalize,subjectOf} from "../well/catalog.js";', `import {normalize,subjectOf} from "../well/catalog.js";
import {teacherQuery} from "well-field/library-refresh.mjs";`);
      edit('import {normalize,subjectOf} from "../well/catalog.js";', `import {normalize,subjectOf} from "../well/catalog.js";
import {planFacility} from "../data/planner.js";`);
      edit('    function fill(){', `    function fill(){
      if(catalogue?.games)plan=planFacility(catalogue.games);`);
      edit('g.title,g.teacher,g.language', 'g.title,g.teacher,g.handle&&"@"+g.handle,g.provider,g.language');
      edit('"aria-label":t("list.play",{title:g.title})',
           '"aria-label":t("list.play",{title:g.title})+(g.linked?" · "+g.provider+" ↗":"")');
      edit('text:t("door.by",{name:g.teacher})','text:g.practice?g.sub:t("door.by",{name:g.teacher})+(g.linked?" · "+g.provider+" ↗":"")');
      edit('      if(!plan||!byId.size)return;\n      for (const corr of plan.corridors) {','      for (const corr of plan&&byId.size?plan.corridors:[]) {');
      edit('        library.append(section);\n      }\n    }\n    // Keep the search',`        library.append(section);
      }
      if(catalogue?.placeholders?.length){
        const section=el("section",{"aria-label":t("gw.placeholders"),class:"list-placeholders"},
          [el("h2",{text:t("gw.placeholders")})]),groups=[];
        sections.push({section,groups});
        for(const kind of ["quiz","early"]){
          const name=el("h3",{text:t(kind==="quiz"?"gw.teamQuiz":"gw.earlyEnglish")});
          const list=el("ul",{class:"cards"}),items=[];
          groups.push({name,list,items});
          for(const g of catalogue.placeholders.filter(g=>g.group===kind)){
            const row=card(g);
            list.append(row);
            const search=normalize([t("gw.placeholders"),g.title,g.sub,g.summary,...g.categories].join(" "));
            items.push({row,search,title:normalize(g.title)});
          }
          section.append(name,list);
        }
        library.append(section);
      }
    }
    // Keep the search`);
      break;
    case "js/well/windows.js":
      edit('i=>i<12&&offCentre(i)<=2','i=>i>=60&&offCentre(i)<=2');
      edit('[69,68,70,0,1,11]','[69,68,70,60,61,71]');
      break;
    case "js/well/hub.js":
      edit('  function find() {', '  function find(teacher) {');
      edit(`    finishIntro();
    search.focus();`, `    finishIntro();
    search.focus(teacher);`);
      edit('    $(".gw-game p").textContent=[g.teacher, g.age].filter(Boolean).join(" · ");',
           '    $(".gw-game p").textContent=[g.teacher,g.age,g.linked&&g.provider].filter(Boolean).join(" · ");');
      edit('    $(".gw-play span").textContent=t(stars.has(g.slug)?"gw.again":"door.play");',
           '    $(".gw-play span").textContent=t(stars.has(g.slug)?"gw.again":"door.play")+(g.linked?" ↗":"");');
      edit('    if(settings.motion) {entering=performance.now();wake();}',
           '    if(!g.linked && settings.motion) {entering=performance.now();wake();}');
      edit('  function updateUser() {', `  let catalogueChanged=false;
  function applyCatalogue(){
    if(!catalogueChanged || play.isOpen || entering || transfer || down || walking || keys.size)return;
    const choice=panes.records[selected];
    if(choice && pending?.games.includes(choice))return;
    catalogueChanged=false;
    reorder(page);
    level=clamp(level,1,Math.ceil(pool.slice(page*SIZE,(page+1)*SIZE).length/12)||1);
    refresh();wake();
  }
  bus.on("catalogue:changed",()=>{
    library.length=0;
    for(const item of catalogue.games)library.push(item);
    pending=order();catalogueChanged=true;
    refreshRanks();applyCatalogue();wake();
  });
  function updateUser() {`);
      edit('  function update(dt,time){', `  function update(dt,time){
    if(catalogueChanged)applyCatalogue();`);
      edit(`    pending=null;
    selected=-1;showCard();`, `    pending=null;catalogueChanged=false;
    selected=-1;showCard();`);
      edit(`    page=n;
    panes.show`, `    page=clamp(n,0,Math.max(0,Math.ceil(pool.length/SIZE)-1));
    panes.show`);
      edit('    let index=pool.indexOf(g);', `    if(catalogueChanged)reorder(page);
    let index=pool.indexOf(g);`);
      edit(`    selected=-1;panes.illuminate(-1);showCard();
    refresh();wake();`, `    selected=-1;panes.illuminate(-1);showCard();
    applyCatalogue();refresh();wake();`);
      // Start on Very Hot, including on a fresh device and when all counts
      // are zero. Keep the entrance, Look up and the camera path intact.
      edit('SIZE, wallOrder, windowRotation, floorSlots','SIZE, floorSlots');
      edit('import {games as quickIds} from "../quick/rounds.js";','');
      between('  const rotate=windowRotation','  let subject="",pending=null;',`  const library=catalogue.games.slice(),extras=catalogue.placeholders;
  function order(){
    const wall=library.concat(extras);
    return bus.popularity.order(subject?wall.filter(g=>subjectOf(g)===subject):wall);
  }
`);
      edit('if(!library.some(item=>item.slug===g.slug)){library.push(g);initial.push(g);}',
           'if(!g.practice&&!library.some(item=>item.slug===g.slug))library.push(g);');
      edit('if(g.quick)panes.redraw(i);','if(g.practice)panes.redraw(i);');
      between('      if(visited){','      if(chooser)dismissChooser();','');
      edit('const landing=()=>ranked?1:6;','const landing=()=>1;');
      edit('target=0, tier=6;','target=0, tier=1;');
      edit('level=ranked?clamp(n,1,count):clamp(n,7-count,6);','level=clamp(n,1,count);');
      edit('  function wake(){idle=0;engine.requestRender();}',`  function wake(){idle=0;engine.requestRender();}
  function animateAtRest(lookingUp){
    return engine.quality.name==="low"?idle<2.25:idle<16||lookingUp;
  }`);
      edit('(idle<36||looking)','animateAtRest(looking)');
      edit('(idle<36||tilt>.67)','animateAtRest(tilt>.67)');
      break;
    case "js/game/boot-game.js":
      edit("return idle < IDLE_SLEEP_S;",'return idle < (engine.quality.name==="low"?4:IDLE_SLEEP_S);');
      break;
    case "js/world/annex.js":
      between("  for(const [x,y,z,w,h,d,id] of archiveShell()){","  // Brass inlays",archiveShell);
      edit('[P.neck,h,.036]','[P.neck-.04,h,.036]');
      break;
  }
  return exhibits(name,s,edit,between) ?? s;
}
const markURL='("assets/brand/game-well"+(i18n.lang==="en"?"":"-"+i18n.lang)+".svg")';
