// Compile the supplied Game Well source in memory. No output directory or
// alternate copy of the artwork is created. Only the compiled pages go live.
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath,pathToFileURL} from "node:url";
import {brotliCompressSync,constants} from "node:zlib";
import {build,version} from "esbuild";
import sharp from "sharp";
import {labels,translate} from "./branding.mjs";
import {client} from "./client.mjs";
import {bakePlaceholders} from "./placeholders/bake.mjs";
import {catalogue as placeholders} from "./placeholders/sources.mjs";

const here=fileURLToPath(new URL("../",import.meta.url));
const src=path.resolve(here,"../../3D.Portal.Game/GameWell-1.0.13/app");
const out=path.resolve(src,"../web"); // virtual esbuild paths only, write:false
const read=file=>fs.readFileSync(path.join(src,file),"utf8");
const local=file=>fs.readFileSync(path.join(here,file),"utf8");
const posix=(root,file)=>path.relative(root,file).split(path.sep).join("/");
if(version!=="0.25.12")throw Error("Run npm ci for tooling before building");
const {PLACES,GALLERY}=await import(pathToFileURL(path.join(src,"js/data/facility.js")));
const codes=Object.keys(labels);
const locales=Object.fromEntries(codes.map(code=>[code,translate(code,JSON.parse(read("js/i18n/locales/"+code+".json")))]));
const pages={index:"boot",studio:"history/studio",reward:"game/reward-viewer"};
const archive=local("tooling/archive.js");
const sitePopularity=local("tooling/popularity.mjs");
const names=[...Object.keys(PLACES),GALLERY.module];
if(!names.every(n=>/^[a-z]+$/.test(n)))throw Error("Check exhibit names");
function include(what,folder) {
  const imports=names.map(n=>'import * as '+what+n+' from "../'+folder+'/'+n+'.js"');
  const map=names.map(n=>n+":"+what+n).join(",");
  return [...imports,"const "+what+"={"+map+"}","export const load"+what+"=async name=>"+what+"[name]"].join(";\n");
}
const transformed=new Set();
const integrate={name:"teachers",setup(plugin){
  plugin.onLoad({filter:/\.js$/},args=>{
    const name=posix(src,args.path);
    if(!name.startsWith("js/"))return;
    const code=read(name);
    const contents=name==="js/world/exhibits.js"?include("Place","places")+";\n"+include("Course","game/courses"):
      client(name,code,archive,sitePopularity);
    if(contents!==code)transformed.add(name);
    return {contents,resolveDir:path.dirname(args.path)};
  });
}};
const common={absWorkingDir:src,bundle:true,minify:true,charset:"utf8",legalComments:"eof",
  target:["es2022","safari16","chrome102","firefox104"],metafile:true,write:false};
const modules={...common,alias:{"well-src":path.join(src,"js"),"well-field":path.join(here,"tooling")},define:{GAME_WELL_PLACEHOLDERS:JSON.stringify(placeholders),GAME_WELL_FILES:"null",GAME_WELL_ENGLISH:JSON.stringify(locales.en)},
  entryNames:"[name]-[hash]",chunkNames:"[name]-[hash]",outdir:path.join(out,"js/packed"),format:"esm"};
const scripts=await build({...modules,plugins:[integrate],splitting:true,
  entryPoints:Object.fromEntries(Object.entries(pages).map(([k,v])=>[k==="index"?"recovery":k,"js/"+v+".js"]))});
const outputs=scripts.metafile.outputs;
const entries=Object.fromEntries(Object.entries(outputs).filter(([k,v])=>v.entryPoint).map(([k,v])=>[v.entryPoint,k]));
function checkList(module){
  if(Object.keys(module.inputs).some(n=>/\/(three|places)\/|\/studio\.js$/.test(n)))throw Error("3D dependency in list view");
}
const seen=new Set();
function visit(k){
  if(seen.has(k))return;
  seen.add(k);checkList(outputs[k]);
  for(const imp of outputs[k].imports)if(imp.kind!=="dynamic-import")visit(imp.path);
}
visit(entries["js/boot.js"]);
const entrance=await build({...modules,entryPoints:{index:"js/boot.js"},plugins:[integrate,{name:"defer-world",setup(plugin){
  plugin.onResolve({filter:/.*/},args=>{
    if(args.kind!=="dynamic-import")return;
    const target=posix(src,path.resolve(args.resolveDir,args.path));
    if(!entries[target])throw Error("Missing deferred module "+target);
    return {path:"./"+path.basename(entries[target]),external:true};
  });
}}]});
const [first]=Object.values(entrance.metafile.outputs);
checkList(first);
if(entrance.outputFiles.length!==1||first.imports.some(i=>i.kind!=="dynamic-import"))throw Error("Invalid standalone entrance");
const openingKeys=["loading.title","loading.settings","loading.retrying","loading.failed","loading.file","loading.useList","error.retry"];
const opening=Object.fromEntries(codes.map(code=>[code,Object.fromEntries(openingKeys.map(key=>{
  if(!locales[code][key])throw Error("Missing startup label "+code+"/"+key);
  return [key,locales[code][key]];
}))]));
const observer=await build({...common,entryPoints:["js/startup.js"],format:"iife",
  define:{GAME_WELL_OPENING:JSON.stringify(opening)},outfile:path.join(out,"js/startup.js")});
const music=await build({...common,stdin:{contents:local("music.js"),sourcefile:"music.js"},format:"esm",outfile:path.join(out,"music.js")});
const files=new Map();
function add(name,contents){
  if(files.has(name)||name.startsWith(".."))throw Error("Unexpected output "+name);
  files.set(name,Buffer.from(contents));
}
for(const bundle of [scripts,entrance,observer,music]){
  for(const file of bundle.outputFiles)add(posix(out,file.path),file.contents);
}
for(const [code,data] of Object.entries(locales))add("js/i18n/locales/"+code+".json",JSON.stringify(data));
for(const [id,entry] of Object.entries(pages)){
  let markup=read(id+".html");
  const styles=[...markup.matchAll(/<link rel="stylesheet" href="(css\/[\w-]+\.css)">/g)];
  let css=styles.map(([,file])=>read(file)).join("\n");
  if(id==="index"){
    css+="\n"+local("tooling/well.css")+"\n"+local("tooling/exhibits.css")+"\n"+local("tooling/cabinet.css")+"\n"+local("music.css");
    markup=markup.replace("</head>",'<script type="module" src="music.js"></script></head>');
  }
  if(id==="reward"){
    css+="\nheader a img.reward-wordmark{width:clamp(72px,22vw,132px);height:34px;object-fit:contain}";
    markup=markup.replace(" Game Well</a>",'<img class="reward-wordmark" alt=""></a>');
  }
  const result=await build({...common,stdin:{contents:css,loader:"css",resolveDir:path.join(src,"css"),sourcefile:id+".css"},
    external:["../assets/*"],outfile:path.join(out,"css",id+".css")});
  add("css/"+id+".css",result.outputFiles[0].contents);
  for(const [i,[link]] of styles.entries()){
    const attr=id==="index"?" data-game-styles":"";
    markup=markup.replace(link,i?"":'<link rel="stylesheet"'+attr+' href="css/'+id+'.css">');
  }
  const k=entries["js/"+entry+".js"];
  const packed="js/packed/"+path.basename(id==="index"?entrance.outputFiles[0].path:k);
  if(id==="index"){
    markup=markup.replace('data-recovery="js/boot.js?retry=1"','data-recovery="js/packed/'+path.basename(k)+'"');
    if(!markup.includes('data-recovery="js/packed/recovery-'))throw Error("Missing alternate entrance");
  }
  markup=markup.replace('src="js/'+entry+'.js"','src="'+packed+'"').replace(/\n\s*\n/g,"\n");
  if(!markup.includes(packed)||!styles.length)throw Error("Unexpected markup in "+id);
  add(id+".html",markup);
}
const png=fs.readFileSync(path.join(src,"assets/brand/teachers-games-reward.png"));
const webp=await sharp(png).webp({lossless:true,effort:6}).toBuffer();
if(webp.length>=png.length)throw Error("Recheck reward format");
add("assets/brand/teachers-games-reward.webp",webp);
// The original map name stays stable for bookmarks. Its picture can
// change independently of the immutable upstream atlas.
const farm=await sharp(Buffer.from(local("tooling/farm-atlas.svg"))).webp({quality:91,effort:6}).toBuffer();
if(farm.length>29000)throw Error("Farm atlas over budget");
add("assets/atlas/farm-orchard.webp",farm);
for(const [name,body] of files){
  if(body.length<1100 || !/\.(?:json|js|css|html)$/.test(name))continue;
  const br=brotliCompressSync(body,{params:{[constants.BROTLI_PARAM_QUALITY]:6}});
  if(br.length<body.length)add(name+".br",br);
}
// Only the selected self-contained page is served at launch, with gzip negotiated on demand.
await bakePlaceholders(here,src,add);
for(const [,name] of (local("tooling/client.mjs")+local("tooling/exhibits.mjs")).matchAll(/case "(js\/[a-z./-]+)":/g)){
  if(!transformed.has(name))throw Error("Missed customization "+name);
}
if(process.argv.includes("--check")){
  console.log("Built",files.size,"files in memory.",codes.length,"languages.",transformed.size,"source integrations.");
  console.log("WebP lossless reward",png.length,"->",webp.length,"bytes. Main entry",first.bytes,"bytes.");
}else{
  process.stdout.write(JSON.stringify(Object.fromEntries([...files].map(([k,v])=>[k,v.toString("base64")]))));
}
