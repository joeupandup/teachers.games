// Typeset new SVG lettering into self-contained vector paths using the existing
// site's OFL fonts. Shape complete Thai and Vietnamese runs before outlining.
import * as fontkit from "fontkit";
import woff from "wawoff2";
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {marks,labels,symbol} from "./branding.mjs";
const base=fileURLToPath(new URL("../../", import.meta.url));
const assets=path.join(base,"02-TEACHERS/backend/portal/app/static/revival/assets");
const fonts=path.join(assets,"fonts");
const wellFonts=path.resolve(base,"../3D.Portal.Game/GameWell-1.0.13/web/assets/fonts");
const specs=fs.readFileSync(path.join(fonts,"fonts.css"),"utf8").split("@font-face").slice(1).map(s=>{
  const file=s.match(/url\(\.\/([^)]*)\)/)[1];
  const ranges=[...s.matchAll(/U\+([a-f\d]+)(?:-([a-f\d]+))?/gi)].map(([,a,b])=>[parseInt(a,16),parseInt(b||a,16)]);
  return {file,ranges};
});
const cache=new Map();
async function getFont(file,weight) {
  const key=file+weight;
  if(!cache.has(key)){
    const raw=Buffer.from(await woff.decompress(fs.readFileSync(file)));
    let font=fontkit.create(raw);
    if(font.variationAxes.wght)font=font.getVariation({wght:weight});
    cache.set(key,font);
  }
  return cache.get(key);
}
const families = {"zh-TW":"notosanstc","zh-Hans":"notosanssc",ko:"notosanskr",ja:"notosansjp",th:"notosansthai",vi:"nunito"};
async function fontFor(code,char) {
  const cp=char.codePointAt(0);
  if(code==="ms-MY"||code==="es")return getFont(path.join(wellFonts,"Fredoka-latin.woff2"),700);
  if(code==="ru")return getFont(path.join(wellFonts,"Nunito-cyrillic.woff2"),1000);
  for(const {file,ranges} of specs){
    if(!file.startsWith(families[code])||!ranges.some(([low,hi])=>cp>=low&&cp<=hi))continue;
    const font=await getFont(path.join(fonts,file),code==="vi"?900:code==="th"?810:780);
    if(font.hasGlyphForCodePoint(cp))return font;
  }
  throw new Error("Missing "+char+" in "+code);
}
async function layout(code,part,pen) {
  if(part.startsWith(" "))pen.x+=code==="ko"?230:190;
  const runs=[];
  for (const char of part.trimStart()) {
    const font=await fontFor(code,char), last=runs.at(-1);
    if(last?.font===font)last.text+=char;
    else runs.push({font,text:char});
  }
  const paths=[];
  for (const {font,text} of runs){
    const {glyphs,positions}=font.layout(text);
    const scale=1000/font.unitsPerEm;
    for(let k=0;k<glyphs.length;k++){
      const glyph=glyphs[k], {xOffset,yOffset,xAdvance}=positions[k];
      if(!glyph.id)throw new Error("Tofu in "+code+": "+text);
      for(const {command,args} of glyph.path.commands){
        const letter={moveTo:"M",lineTo:"L",quadraticCurveTo:"Q",bezierCurveTo:"C",closePath:"Z"}[command];
        if(!letter) throw new Error(command);
        const points = args.map((v,i)=>Math.round((i%2?-(v+yOffset)*scale:pen.x+(v+xOffset)*scale)/2));
        paths.push(letter+points.join(" "));
        for(let n=0;n<points.length;n+=2){
          pen.minX=Math.min(pen.minX,points[n]);pen.maxX=Math.max(pen.maxX,points[n]);
          pen.minY=Math.min(pen.minY,points[n+1]);pen.maxY=Math.max(pen.maxY,points[n+1]);
        }
      }
      pen.x+=xAdvance*scale;
    }
  }
  return paths.join("").replace(/ -/g,"-");
}
const outputs=[];
for(const [code,[first,last]] of Object.entries(marks)){
  if(code==="en")continue;
  const pen={x:0,minX:Infinity,minY:Infinity,maxX:-Infinity,maxY:-Infinity};
  const a=await layout(code,first,pen),b=await layout(code,last,pen);
  const w=pen.maxX-pen.minX,h=pen.maxY-pen.minY;
  const sx=Math.min(1.05,5.95*h/w);
  const lean=-.0524;
  const thick=code.startsWith("zh")||code==="ja"?51:code==="th"?55:66;
  const pad=thick/2+7, extrusion=38, name=labels[code];
  const width=Math.ceil(w*sx+2*pad),height=Math.ceil(h-w*sx*lean+extrusion+2*pad);
  const outline=code.startsWith("zh")||code==="ja"?6:code==="th"?5:8;
  const svg='<svg xmlns="http://www.w3.org/2000/svg" width="'+width+'" height="'+height+'" viewBox="0 0 '+width+' '+height+'" role="img" aria-label="'+name+'">'+
    '<title>'+name+'</title><defs><path id="a" d="'+a+'"/><path id="b" d="'+b+'"/>'+
    '<g id="mark" transform="translate('+pad+' '+Math.ceil(pad-w*sx*lean)+') skewY(-3) scale('+sx.toFixed(4)+' 1) translate('+(-pen.minX)+' '+(-pen.minY)+')"><use href="#a"/><use href="#b"/></g></defs>'+
    '<g stroke-linejoin="round" stroke-linecap="round"><g fill="#463767" stroke="#463767" stroke-width="'+thick+'"><use href="#mark" y="'+extrusion+'"/><use href="#mark"/></g>'+
    '<g transform="translate('+pad+' '+Math.ceil(pad-w*sx*lean)+') skewY(-3) scale('+sx.toFixed(4)+' 1) translate('+(-pen.minX)+' '+(-pen.minY)+')" stroke-width="'+outline+'">'+
    '<use href="#a" fill="#fffaf1" stroke="#fffaf1"/><use href="#b" fill="#fde68a" stroke="#fde68a"/></g></g></svg>\n';
  console.log(code,name,Buffer.byteLength(svg),'bytes',+(width/height).toFixed(2));
  outputs.push([path.join(assets,symbol(code)),svg]);
}
if(process.argv.includes("--write"))for(const [file,svg] of outputs)fs.writeFileSync(file,svg);
