// An in-engine film with chapter stops. Spend no GPU time fetching or
// decoding video. Seek to any frame using a chapter and its fraction.
import {el} from "well-src/core/util.js";
import {icon} from "well-src/well/interface.js";
import {localSpeech} from "./voice.mjs";
const {sin,cos,max,min,PI}=Math;
const clamp=x=>max(0,min(1,x));
export const ease=t=>{const x=clamp(t);return x*x*(3-2*x);};
export const lerp=(a,b,t)=>a+(b-a)*t;
const cameraMark='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="2"><path d="M3 9h18v11H3ZM3 9 2 5l18-3 1 4Z" fill="#ffda72"/><path d="m7 4 3 3m3-4 3 3m-7 6 5 2.5-5 2.5Z"/></svg>';
const soundMark='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.1"><path d="M3 9h4l5-5v16l-5-5H3zM16 8q4 4 0 8m3-11q6 7 0 14"/></svg>';
const replayMark='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.3"><path d="M5 8a8.3 8.3 0 1 1-.8 6M4.5 3v6h6"/></svg>';

export function cinema(ctx,{id,scene,durations,render,dispose}){
  const {T,on,dialog,request,settings,t}=ctx;
  const camera=new T.PerspectiveCamera(32,1,.025,170);
  const n=durations.length, speech=localSpeech(ctx);
  let current=Number.isInteger(ctx.at)&&ctx.at>=0&&ctx.at<n?ctx.at:0,paused=settings.motion===false,ended=false,listen=false;
  let elapsed=paused?.55*durations[current]:0,extra=0,dirty=true;
  const offsets=durations.map((d,i)=>durations.slice(0,i).reduce((a,b)=>a+b,0));
  const name=el("div",{class:"film-name"});name.innerHTML=cameraMark;
  name.append(el("span",{text:ctx.title}));
  const bar=el("div",{class:"film-bar"},[name]);
  function button(label,klass,mark,action){
    const btn=el("button",{type:"button",class:klass,"aria-label":label,title:label,onclick:action});
    btn.innerHTML=mark;return btn;
  }
  const read=button(t("hive.listen"),"film-speak",soundMark,()=>{
    listen=!listen;read.setAttribute("aria-pressed",String(listen));
    if(listen)say();else speech.stop();
  });
  read.append(el("span",{text:t("hive.listen")}));
  read.setAttribute("aria-pressed","false");
  function available(){
    read.hidden=!speech.voice()||!!ctx.bus.audio?.()?.muted;
    if(read.hidden){speech.stop();listen=false;read.setAttribute("aria-pressed","false");}
  }
  if(window.speechSynthesis)on(window.speechSynthesis,"voiceschanged",available);
  available();bar.append(read);
  const count=el("span",{class:"film-count","aria-hidden":"true"});
  const head=el("h2"),caption=el("p");
  const text=el("div",{class:"film-words",role:"status","aria-atomic":"true"},[head,caption]);
  const prev=button(t("gw.prev"),"film-back",icon("left"),()=>shift(-1));
  const play=button(t("history.pause"),"film-toggle",icon("pause"),toggle);
  const next=button(t("gw.next"),"film-next",icon("right"),()=>shift(1));
  const chapters=durations.map((_,i)=>{
    const b=button(t(id+"."+i+".title"),"film-chapter","",()=>seek(i));
    b.append(el("i"));return b;
  });
  const book=el("div",{class:"film-caption"},[
    el("div",{class:"film-track"},chapters),
    el("div",{class:"film-story"},[count,text]),
    el("div",{class:"film-controls"},[prev,play,next])]);
  dialog.append(bar,book);
  const activeLine=()=>t(id+"."+current+".text");
  function say(){
    speech.stop();
    if(listen)speech.speak(activeLine(),1.02);
  }
  function controls(){
    const label=t(ended?"gw.again":paused?"hive.resume":"history.pause");
    play.innerHTML=ended?replayMark:icon(paused?"play":"pause");
    play.title=label;play.setAttribute("aria-label",label);
    prev.disabled=current===0;next.disabled=current===n-1;
    dialog.dataset.playback=ended?"end":paused?"paused":"playing";
  }
  function chapter(){
    head.textContent=t(id+"."+current+".title");caption.textContent=activeLine();
    count.textContent=(current+1)+" / "+n;
    chapters.forEach((b,i)=>{
      b.setAttribute("aria-current",String(i===current));
      b.firstChild.style.transform="scaleX("+(i<current?1:0)+")";
    });
    controls();say();
    dirty=true;
    book.scrollTop=0;
  }
  function seek(i,u=paused?.52:0){
    current=max(0,min(n-1,Math.trunc(i)));
    elapsed=durations[current]*clamp(u);
    ended=false;extra=0;
    last=-1;chapter();request();
  }
  function shift(amount){if(current+amount>=0&&current+amount<n)seek(current+amount);}
  function toggle(){
    if(ended){paused=false;seek(0,0);return;}
    paused=!paused;
    if(paused)speech.stop();else say();
    controls();request();
  }
  on(dialog,"keydown",e=>{
    if(e.altKey||e.metaKey||e.ctrlKey)return;
    if(e.key==="ArrowLeft"){e.preventDefault();shift(-1);}
    if(e.key==="ArrowRight"){e.preventDefault();shift(1);}
    if(e.key===" "&&e.target===dialog){e.preventDefault();toggle();}
  });
  on(document,"visibilitychange",()=>{
    if(document.hidden){if(!paused)toggle();speech.stop();}
  });
  let aspect=1,visible=1;
  const ro=new ResizeObserver(()=>{dirty=true;request();});
  ro.observe(dialog);ro.observe(book);ro.observe(bar);
  // Leave a safe strip above and below the optical centre. This keeps
  // faces and close actions in frame even with multi-line translations.
  function fit(){
    const width=max(1,dialog.clientWidth),height=max(1,dialog.clientHeight);
    const top=bar.getBoundingClientRect().bottom+4,base=book.getBoundingClientRect().top-5;
    aspect=width/height;visible=max(.21,(base-top)/height);
    camera.setViewOffset(width,height,0,(height-base-top)/2,width,height);
    dirty=false;
  }
  function aim(x,y,z,width,height,yaw,pitch,fov=32){
    const v=max(width/aspect,height/visible),d=v/(2*Math.tan(fov*PI/360));
    camera.fov=fov;
    camera.position.set(x+sin(yaw)*cos(pitch)*d,y+sin(pitch)*d,z+cos(yaw)*cos(pitch)*d);
    camera.lookAt(x,y,z);camera.updateProjectionMatrix();
  }
  let last=-1;
  function update(dt){
    if(!paused){
      elapsed+=dt;
      if(elapsed>=durations[current]){
        if(speech.busy&&extra<4){elapsed=durations[current];extra+=dt;}
        else if(current<n-1){elapsed-=durations[current];current++;extra=0;last=-1;chapter();}
        else{elapsed=durations[current];ended=paused=true;controls();}
      }
    }
    if(dirty)fit();
    const u=elapsed/durations[current],step=Math.round(u*450);
    if(last!==step){chapters[current].firstChild.style.transform="scaleX("+u+")";last=step;}
    render(current,u,offsets[current]+elapsed,aim);
    return !paused;
  }
  chapter();
  play.focus({preventScroll:true});
  return {scene,camera,update,seek,toggle,durations,
    get chapter(){return current;},get paused(){return paused;},get time(){return elapsed;},
    dispose(){ro.disconnect();speech.stop();dispose();}};
}
