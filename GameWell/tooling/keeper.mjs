import {localSpeech} from "./voice.mjs";
// A fixed base, two matching levels of detail and absolute poses. None
// of the animation is added to the last frame's transforms.
const {sin,cos,PI,abs,max,min}=Math;
const clamp=x=>max(0,min(1,x));
function ease(s){s=clamp(s);return s*s*(3-2*s);}
function arch(t,a,b){return sin(PI*clamp((t-a)/(b-a)))**2;}
function pose(keeper,idle,at){
  const b=arch(idle,0,3.7)+arch(idle,3.7,8.4);
  const nod=arch(idle,2,4.3), lean=arch(idle,4.9,7.8);
  const greeting=ease(at/.45)*(1-ease((at-3.05)/1.02));
  const bow=arch(at,.12,1.12)+.78*arch(at,2.78,3.85);
  const rise=arch(at,.8,2.78);
  const wiggle=sin((at-.7)*4.65)*greeting;
  const blink=arch(idle,2.34,2.60)+arch(idle,6.26,6.5)+arch(at,.43,.69)+arch(at,3.28,3.52);
  const say=ease(at/.28)*(1-ease((at-1.99)/.55))*(.35+.65*abs(sin(at*10.4+.35*sin(at*7.5))));
  const swish=sin(idle*1.496)*arch(idle,0,8.4);
  const lift=.034*b+.104*rise-.047*bow;
  const reach=.04*b+.113*greeting-.06*bow+.029*wiggle;
  const tip=-.043*lean+.088*wiggle;
  for(const {object:{joints:j}} of keeper.sculpture.levels){
    j.head.position.set(-.057*lean+.115*wiggle,2.948+lift,.09+.128*bow);
    j.head.rotation.set(.046+.073*nod+.19*bow-.10*rise,
      -.09+.158*lean+.11*greeting+.105*wiggle,.055-.069*lean-.15*wiggle,"YXZ");
    j.eyes.scale.y=max(.065,1-blink);
    j.jaw.rotation.x=.17*say;
    j.chest.scale.y=1+lift*.44;
    j.tail.rotation.set(-.047*swish,.13*swish+.26*wiggle,.038*nod+.16*greeting+.08*wiggle);
    j.arms.position.set(.015*wiggle,reach,.045*greeting);
    j.arms.rotation.z=tip*.34;
    const spread=.075*b+.422*greeting+.178*wiggle;
    j.left.rotation.set(.046*nod,-spread,.034*b+.096*greeting+.105*wiggle);
    j.right.rotation.set(.046*nod,spread,-.034*b-.096*greeting+.105*wiggle);
  }
  keeper.book.position.set(.015*wiggle-tip*.63,1.876+reach,1.036+.047*greeting);
  keeper.book.rotation.set(-.16-.116*rise,.04*wiggle,tip*.43);
}

export function keeperRoutine(options,keeper){
  const {engine,bus,canvas,i18n,nav,settings}=options;
  const {THREE:T,camera}=engine;
  const point=new T.Vector3(), crown=point.clone(), base=keeper.group.position;
  const say=localSpeech(options);
  const bubble=document.createElement("div");
  bubble.className="keeper-greeting";bubble.hidden=true;
  bubble.setAttribute("role","status");bubble.setAttribute("aria-live","polite");
  const message=document.createElement("span");bubble.append(message);
  const call=document.createElement("button");
  call.type="button";call.className="keeper-hello";call.hidden=true;
  call.innerHTML='<svg viewBox="0 0 26 24" fill="none" stroke="currentColor" stroke-width="2.1" aria-hidden="true"><path d="M5 16C0 11 2 3 13 3s15 13 2 15c-3 .5-4 .6-5 .1l-6 3Z"/><path d="M7 11h2m3 0h2m3 0h2"/></svg><span></span>';
  document.body.append(bubble,call);
  let elapsed=-1,clock=0,inView=false,w=0,h=0,deadline=0,timer;
  function label(){
    call.lastChild.textContent=i18n.t("npc.greet");
    message.textContent=i18n.t("keeper.greeting");
  }
  label();i18n.onChange(label);
  function reset(){
    clearTimeout(timer);say.stop();elapsed=-1;clock=0;
    bubble.hidden=true;pose(keeper,0,0);engine.requestRender();
  }
  function hello(){
    if(nav.zone!=="atrium"||engine.view||engine.paused||bus.tourActive||document.querySelector(".sheet,dialog[open]")||elapsed>=0)return;
    nav.cancel();options.world.noteInput();
    elapsed=0;clock=0;call.hidden=true;
    bubble.hidden=false;w=bubble.offsetWidth;h=bubble.offsetHeight;
    say.speak(message.textContent);
    // A single tap always resolves to the carved rest pose, including after
    // a tab has gone into the background or a low-power renderer sleeps.
    deadline=performance.now()+4370;
    timer=setTimeout(reset,4450);engine.requestRender();
  }
  bus.on("keeper:hello",hello);
  call.addEventListener("click",()=>{canvas.focus({preventScroll:true});hello();});
  for(const event of ["game:opened","quick:open","history:open","go:home","go:well","panel:map","panel:search","turn:wait"])
    bus.on(event,()=>{if(elapsed>=0)reset();});
  document.addEventListener("visibilitychange",()=>{if(document.hidden&&elapsed>=0)reset();});
  function update(dt,recent){
    if(nav.zone!=="atrium"||bus.tourActive||!keeper.group.visible){
      if(elapsed>=0||inView)reset();
      call.hidden=true;inView=false;return false;
    }
    camera.updateMatrixWorld();
    point.copy(base);point.y=2.63;point.project(camera);
    const visible=point.z<1&&point.z>0&&abs(point.x)<1.15&&abs(point.y)<1.1;
    if(!visible){
      if(inView||elapsed>=0)reset();
      inView=false;call.hidden=true;return false;
    }
    inView=true;
    const width=canvas.clientWidth,height=canvas.clientHeight;
    const x=(1+point.x)*width/2,y=(1-point.y)*height/2;
    crown.copy(base);crown.y=4.48;crown.project(camera);
    const top=(1-crown.y)*height/2;
    const near=Math.hypot(nav.pos[0]-base.x,nav.pos[1]-base.z)<10.8;
    const speaking=elapsed>=0;
    call.hidden=speaking||!near||abs(point.x)>.78||point.y<-.43;
    if(!call.hidden||speaking){
      const el=speaking?bubble:call;
      const half=(speaking?w:el.offsetWidth)*.5,hh=speaking?h:el.offsetHeight;
      const pad=12;
      const span=max(36,(y-top)*.8);
      const side=x+span+2*half+30<width?1:x-span-2*half-30>0?-1:0;
      el.dataset.side=side>0?"right":side<0?"left":"under";
      const sx=side?x+side*(span+half+6):x;
      const sy=side?y-(y-top)*.44:top>hh+76?top-hh*.5-12:y+span*.99+hh*.5;
      const px=max(pad+half,min(sx,width-pad-half));
      const py=max(71+hh*.5,min(sy,height-104-hh*.5));
      el.style.left=Math.round(px)+"px";el.style.top=Math.round(py)+"px";
    }
    if(speaking){
      if(performance.now()>=deadline||document.querySelector("dialog[open],.sheet")){reset();return false;}
      if(bus.audio?.()?.muted)say.stop();
      elapsed=min(4.1,elapsed+dt);
      pose(keeper,0,settings.motion?elapsed:0);
      return settings.motion;
    }
    if(!settings.motion){if(clock)reset();return false;}
    const live=near&&recent&&(engine.quality.name!=="low"||clock>0);
    if(live||clock>0){
      clock+=dt;
      if(clock>=8.4)clock=0;
      pose(keeper,clock,0);
      return clock>0||live;
    }
    return false;
  }
  const hits=[];
  function pick(ray,limit){
    if(!keeper.group.visible)return;
    hits.length=0;
    // A LOD contains the inactive version too. Only hit the pose on screen.
    keeper.group.traverseVisible(o=>{if(o.isMesh&&o.name!=="Keeper • dais"&&o.name!=="Cloud dragon • ink")hits.push(o);});
    const hit=ray.intersectObjects(hits,false)[0];
    if(hit&&hit.distance<limit)return {type:"route",route:"keeper:hello",point:hit.point,distance:hit.distance};
  }
  return {update,pick,reset};
}
