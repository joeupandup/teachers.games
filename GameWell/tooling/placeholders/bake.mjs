// Produce games entirely in memory. Each served file is a self-contained page.
// No old demos, donor filenames, control scripts or source folders are copied.
import {readFileSync,readdirSync} from "node:fs";
import path from "node:path";
import {pathToFileURL} from "node:url";
import {createHash} from "node:crypto";
import sharp from "sharp";
import {sources} from "./sources.mjs";
import {adapt} from "./boards.mjs";
const expected="f0e03988cacf110bc1940cde0892890a40214e555b50d78b5eb6d04f1a97adf8";
const digest=data=>createHash("sha256").update(data).digest("hex");
const attr=value=>value.replaceAll("&","&amp;").replaceAll('"',"&quot;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const read=name=>readFileSync(new URL(name,import.meta.url),"utf8");
const labels={english:"English",maths:"Maths",science:"Science",languages:"Languages",world:"World & history"};
const inline=buf=>"data:image/webp;base64,"+buf.toString("base64");

export async function bankFor(src){
  const file=path.resolve(src,"../dev/samples.mjs");
  if(digest(readFileSync(file))!==expected)throw Error("Check the original Game Well question bank");
  const {samples}=await import(pathToFileURL(file));
  const bank=samples.map(({slug,title,categories,_demo:{kind,rounds}})=>[slug,categories[0],title,kind,rounds]);
  const rows=bank.flatMap(([slug,subject,title,type,rounds])=>{
    if(!labels[subject]||!["pick","build"].includes(type)||!slug||!title)throw Error("Unexpected topic");
    for(const r of rounds){
      if(r.length!==(type==="pick"?4:2)||new Set(r.slice(1)).size!==r.length-1||
         r.some(s=>!s.trim())||(type==="build"&&!/^[A-Z]+$/.test(r[1])))throw Error("Check "+slug);
    }
    return rounds;
  });
  if(new Set(bank.map(p=>p[0])).size!==72||rows.length!==293||rows.filter(r=>r.length===2).length!==33)throw Error("Incomplete question bank");
  return bank;
}

function controls(bank){
  const choices=['<option value="all">All subjects · 293</option>'];
  for(const [key,label] of Object.entries(labels)){
    const packs=bank.filter(p=>p[1]===key).sort((a,b)=>a[2]<b[2]?-1:1);
    const total=packs.reduce((n,p)=>n+p[4].length,0);
    choices.push(`<optgroup label="${attr(label)}"><option value="${key}">${attr(label)} · ${total}</option>`);
    for(const [slug,,title,,rows] of packs)choices.push(`<option value="${slug}">${attr(title)} · ${rows.length}</option>`);
    choices.push("</optgroup>");
  }
  return '<label><span>Questions</span><select aria-label="Question pack" id="pack">'+choices.join("")+"</select></label>";
}

function wrap(game,board,logos,css,selector){
  const quiz=game.group==="quiz",title=attr(game.title);
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>${css}</style></head><body class="${game.group}">
<header><div class="brands">${logos}</div>
<div class="mode"><b>Placeholder game</b><span>${quiz?"Team quiz":"English · Very early learners"}</span></div>
${quiz?selector:""}</header>
<iframe id="board" title="${title}" sandbox="allow-scripts allow-forms" referrerpolicy="no-referrer" srcdoc="${attr(board)}"></iframe>
${quiz?controller:""}
</body></html>`;
}

const controller=`<script>
  const pack=document.getElementById("pack"), board=document.getElementById("board");
  function update(){board.contentWindow.postMessage({type:"well:pack",key:pack.value},"*");}
  pack.addEventListener("change",update);
  board.addEventListener("load",update);
  addEventListener("message",event=>{
    if(event.source===board.contentWindow&&event.data?.type==="well:turn"){
      pack.disabled=event.data.busy===true;
      if(!pack.disabled)update();
    }
  });
</script>`;

function imageIn(html,regex){
  const match=html.match(regex);
  if(!match)throw Error("Missing original felt illustration");
  return Buffer.from(match[1],"base64");
}
async function coverFor(game,html){
  if(game.id!==1)return imageIn(html,/width="720" height="440" href="data:image\/webp;base64,([A-Za-z0-9+/=]+)/);
  const stage=imageIn(html,/--theatre:url\(data:image\/webp;base64,([A-Za-z0-9+/=]+)/);
  const monster=imageIn(html,/\.puppet-1\{--awake:url\(data:image\/webp;base64,([A-Za-z0-9+/=]+)/);
  const apple=imageIn(html,/\.food-apple\{--snack:url\(data:image\/webp;base64,([A-Za-z0-9+/=]+)/);
  const puppet=await sharp(monster).resize(356,356,{fit:"contain",background:"#0000"}).png().toBuffer();
  const food=await sharp(apple).resize(104,104,{fit:"contain",background:"#0000"}).png().toBuffer();
  return sharp(stage).resize(480,480).composite([{input:puppet,left:42,top:86},{input:food,left:325,top:284}]).png().toBuffer();
}

export async function bakePlaceholders(here,src,add){
  const donor=path.resolve(here,"../../!~Data/Placeholder  Games"),folders=readdirSync(donor);
  const assets=path.resolve(here,"../02-TEACHERS/backend/portal/app/static");
  const bank=await bankFor(src);
  const quiz=read("quiz.js").replace("__WELL_BANK__",()=>JSON.stringify(bank).replaceAll("<","\\u003c"))
    .replace("__WELL_QUESTION_STYLE__",()=>read("quiz.css"));
  const selector=controls(bank),css=read("brand.css");
  const logo=async(file,alt)=>'<img alt="'+alt+'" src="'+inline(await sharp(path.join(assets,file)).trim({threshold:6}).resize(384).webp({quality:94,alphaQuality:100}).toBuffer())+'">';
  const logos=await logo("revival/assets/teachers-games-logo-side-dark.svg","Teachers.games")+
    '<i aria-hidden="true"></i>'+await logo("img/classboard-games-logo.png","ClassBoard Games");
  if(sources.length!==16||new Set(sources.map(g=>g.slug)).size!==16)throw Error("Expected sixteen games");
  for(const game of sources){
    const prefix=String(game.id).padStart(3,"0")+" ";
    const dirs=folders.filter(f=>f.startsWith(prefix));
    if(dirs.length!==1)throw Error("Check source for "+game.slug);
    const raw=readFileSync(path.join(donor,dirs[0],"index.html"));
    if(digest(raw)!==game.sha256)throw Error("Changed source for "+game.slug);
    const html=raw.toString("utf8");
    const board=adapt(html,game.id,quiz).replace("</head>",()=>"<style>"+read("fit.css")+"</style></head>");
    if(board.includes("window.wellTurn")!==(game.group==="quiz"))throw Error("Incorrect group for "+game.slug);
    add("placeholders/"+game.slug+".html",wrap(game,board,logos,css,selector));
    const art=await coverFor(game,html);
    for(const [size,sub,quality] of [[384,"",82],[172,"small/",76]]){
      const pic=await sharp(art).resize(size,size,{fit:"cover"}).webp({quality,effort:5}).toBuffer();
      add("assets/placeholders/"+sub+game.slug+".webp",pic);
    }
  }
}
