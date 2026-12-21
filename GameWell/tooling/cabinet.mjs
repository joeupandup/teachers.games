import {el} from "well-src/core/util.js";
import {icon} from "well-src/well/interface.js";
import {chip,pixels} from "./pixels.mjs";
const directions={ArrowUp:"up",ArrowDown:"down",ArrowLeft:"left",ArrowRight:"right",KeyW:"up",KeyS:"down",KeyA:"left",KeyD:"right"};
const sound='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"><path d="M3 9h4l5-5v16l-5-5H3Zm13-1q4 4 0 8m3-11q6 7 0 14"/></svg>';
const heart='<svg viewBox="0 0 11 10" aria-hidden="true"><path fill="currentColor" d="M1 1h3v1h1v1h1V2h1V1h3v1h1v4h-1v1H9v1H8v1H7v1H4V9H3V8H2V7H1V6H0V2h1Z"/><path fill="#fff5aa" d="M2 2h2v1H3v1H2Z"/></svg>';
function button(cls,title,art){
  const node=el("button",{type:"button",class:cls,"aria-label":title,title});
  if(art)node.innerHTML=art;
  return node;
}
export function cabinet(ctx,kind,make){
  const {dialog,on,t,T,title}=ctx;
  const bee=kind==="bee",label=k=>t("buzz."+k);
  const slim=window.innerWidth<560&&window.innerHeight>window.innerWidth;
  const canvas=el("canvas",{width:slim?198:270,height:207,role:"img","aria-label":title,tabindex:0});
  const art=pixels(canvas),fx=chip(ctx.bus),reduced=ctx.settings.motion===false;
  const panel=el("section",{class:"pixel-cabinet "+(bee?"city-board":"egg-board")});
  const mark=el("canvas",{width:22,height:21,"aria-hidden":"true"});
  const command=el("div",{class:"pixel-head"});
  const quiet=button("pixel-audio",t("gw.sound"),sound);
  const slow=button("pixel-slow",label("slow"));slow.textContent=label("slow");
  const pause=button("pixel-pause",t("history.pause"),icon("pause"));
  const titleEl=el("h1",{text:title});
  command.append(mark,titleEl,quiet,slow,pause);
  const reading=el("div",{class:"pixel-readings"});
  function field(id){
    const val=el("strong");
    reading.append(el("span",{class:"pixel-value "+id},[el("span",{text:label(id)}),val]));
    return val;
  }
  const lap=field("level"),progress=field(bee?"nectar":"eggs"),points=field("score");
  const lives=el("span",{role:"img",class:"pixel-health"});lives.innerHTML=heart.repeat(3);reading.append(lives);
  const frame=el("div",{class:"pixel-frame"},[canvas]);
  const overlay=el("section",{class:"pixel-overlay"});
  const banner=el("h2"),instructions=el("p"),prompt=el("button",{type:"button",class:"pixel-go"});
  overlay.append(banner,instructions,prompt);
  const screen=el("div",{class:"pixel-screen"},[frame,overlay]);
  const dock=el("div",{class:"pixel-pad"}),status=el("div",{class:"pixel-tip",role:"status"});
  const held=new Map();
  let phase="ready",pace=reduced,stage=0,hearts=3,score=0,count=0,limit=0,time=0,raf=0,previous=0;
  const rows=bee?["left","up","down","right"]:["left","right"];
  const controls={};
  for(const key of rows){
    const b=button("pixel-key "+key,label(key),icon(key==="left"||key==="right"?key:"right"));
    controls[key]=b;
    on(b,"pointerdown",ev=>{
      if(ev.button!==0)return;
      ev.preventDefault();b.setPointerCapture?.(ev.pointerId);press(ev.pointerId,key);
    });
    for(const action of ["pointercancel","lostpointercapture","pointerup"])on(b,action,ev=>release(ev.pointerId));
    on(b,"click",ev=>{if(ev.detail===0&&phase==="play")game.key(key);});
    dock.append(b);
  }
  panel.append(command,reading,screen,el("div",{class:"pixel-footer"},[status,dock]));
  dialog.append(panel);
  const game=make({art,fx,reduced,score:gain,hurt,finish,tip,label,held:key=>[...held.values()].includes(key)});
  // Paint the live mascot in the header with transparent surroundings.
  const logo=pixels(mark);logo.box(0,0,22,21,"#2c224d");game.logo(logo);
  function press(code,key){
    if(!controls[key]||held.has(code)||phase!=="play")return;
    held.set(code,key);controls[key].classList.add("pressed");game.key(key);
  }
  function release(code){
    const k=held.get(code);held.delete(code);
    if(k&&![...held.values()].includes(k))controls[k].classList.remove("pressed");
  }
  function clear(){for(const k of held.keys())release(k);game.cancel?.();}
  function tip(key){status.textContent=label(key);}
  function read(){
    lap.textContent=stage+1+" / 3";progress.textContent=count+" / "+limit;
    points.textContent=String(score).padStart(4,"0");
    lives.setAttribute("aria-label",label("lives")+" "+hearts);
    [...lives.children].forEach((item,j)=>item.classList.toggle("lost",j>=hearts));
    slow.setAttribute("aria-pressed",String(pace));
    quiet.setAttribute("aria-pressed",String(fx.enabled));
    quiet.disabled=!!ctx.bus.audio?.()?.muted;
  }
  function gain(n){score+=n;count++;read();}
  function hurt(){
    if(phase!=="play")return;
    hearts--;fx.tune([305,196,144],.087);read();clear();
    if(hearts<=0)set("lost");
  }
  function finish(){
    if(phase!=="play")return;
    score+=hearts*10;fx.tune([440,554,659,880,1109],.085);
    set(stage===2?"win":"clear");
  }
  function reset(){
    clear();time=0;count=0;
    limit=game.level(stage);
    status.textContent=label(bee?"watch":"basket");read();
  }
  function set(value){
    phase=value;panel.dataset.state=phase;clear();read();
    cancelAnimationFrame(raf);raf=0;
    const playing=phase==="play";
    pause.disabled=!playing;overlay.hidden=playing;
    for(const b of Object.values(controls))b.disabled=!playing;
    if(playing){
      previous=performance.now();canvas.focus({preventScroll:true});raf=requestAnimationFrame(loop);
    }else{
      const ended=value==="lost"||value==="win";
      banner.textContent=value==="ready"?title:value==="pause"?t("history.pause"):
        label(value==="lost"?"over":value);
      instructions.textContent=value==="ready"||value==="pause"?label(bee?"intro":"eggIntro"):
        label("score")+" "+score+"   ·   "+label("level")+" "+(stage+1)+" / 3";
      prompt.textContent=ended?t("gw.again"):value==="clear"?t("gw.next"):value==="pause"?t("hive.resume"):t("studio.start");
      prompt.focus({preventScroll:true});
    }
    game.draw(time);fit();
  }
  function start(){
    if(phase==="play")return;
    fx.wake();
    if(phase==="clear"){stage++;hearts=Math.min(3,hearts+1);reset();}
    if(phase==="lost"||phase==="win"){hearts=3;score=stage=0;reset();}
    fx.tune([523,659],.064);set("play");
  }
  function stop(){if(phase==="play")set("pause");}
  function loop(now){
    if(phase!=="play")return;
    // Limit the catch-up after a pause and use short substeps so a fast
    // car or an egg cannot tunnel through a hit box on slow hardware.
    let left=Math.min(.086,Math.max(0,(now-previous)*.001))*(pace?.67:1);previous=now;
    while(left>0&&phase==="play"){
      const step=Math.min(left,1/90);time+=step;left-=step;game.tick(step,time);
    }
    game.draw(time);
    if(phase==="play")raf=requestAnimationFrame(loop);
  }
  function fit(){
    const scale=Math.min((screen.clientWidth-12)/art.W,(screen.clientHeight-12)/art.H);
    frame.style.width=Math.max(1,Math.floor(scale*art.W))+"px";
    frame.style.height=Math.max(1,Math.floor(scale*art.H))+"px";
    if(phase!=="play")game.draw(time);
  }
  on(prompt,"click",start);on(pause,"click",stop);
  on(quiet,"click",()=>{fx.toggle();read();});
  on(slow,"click",()=>{pace=!pace;read();if(phase==="play")canvas.focus({preventScroll:true});});
  on(dialog,"keydown",e=>{
    if(e.metaKey||e.altKey||e.ctrlKey)return;
    if(e.code==="KeyP"||(e.key===" "&&e.target===canvas)){
      e.preventDefault();if(!e.repeat){if(phase==="play")stop();else if(phase==="pause")start();}return;
    }
    if(phase==="play"&&directions[e.code]){
      e.preventDefault();if(!e.repeat)press(e.code,directions[e.code]);
    }
  });
  on(dialog,"keyup",e=>release(e.code));
  on(window,"blur",stop);on(document,"visibilitychange",()=>{if(document.hidden)stop();});
  const point=e=>{
    const box=canvas.getBoundingClientRect();
    return [(e.clientX-box.left)*art.W/box.width,(e.clientY-box.top)*art.H/box.height];
  };
  let finger=null,origin;
  on(canvas,"pointerdown",e=>{
    if(finger!==null||phase!=="play"||e.button!==0)return;
    e.preventDefault();finger=e.pointerId;canvas.setPointerCapture?.(finger);
    origin=point(e);if(!bee)game.target(origin[0]);
  });
  on(canvas,"pointermove",e=>{
    if(phase!=="play"||finger!==e.pointerId)return;
    if(!bee)game.target(point(e)[0]);
  });
  on(canvas,"pointerup",e=>{
    if(finger!==e.pointerId)return;
    finger=null;
    if(bee&&phase==="play"){
      const [x,y]=point(e),dx=x-origin[0],dy=y-origin[1];
      if(Math.max(Math.abs(dx),Math.abs(dy))>4)
        game.key(Math.abs(dx)>Math.abs(dy)?dx<0?"left":"right":dy<0?"up":"down");
      else game.target(x,y);
    }
  });
  for(const k of ["pointercancel","lostpointercapture"])on(canvas,k,e=>{if(e.pointerId===finger)finger=null;});
  const observer=new ResizeObserver(fit);observer.observe(screen);
  reset();set("ready");
  // The walking engine renders a blank stage once. Only the tiny 2D
  // bitmap animates while playing. Paused cabinets have no frame loop.
  const scene=new T.Scene();scene.background=new T.Color(0x17112d);
  return {scene,camera:new T.PerspectiveCamera(),update:()=>false,
    get state(){return {kind,phase,stage,hearts,count,limit,score,time,slow:pace,...game.snapshot()};},
    dispose(){cancelAnimationFrame(raf);observer.disconnect();clear();fx.dispose();}};
}
