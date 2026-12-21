import {keeperRoutine} from "./keeper.mjs";
import {fieldStage,fieldDock,fieldButton} from "well-src/game/field-stage.js";

const symbols={
  food:'<path d="M12 22V9"/><path fill="#a0d65c" d="M12 16C5 17 3 12 3 7q10 0 9 9Zm0-5C11 4 16 2 21 2q1 9-9 9Z"/>',
  history:'<path fill="#fff3c2" d="M3 4h5q3 0 4 3 1-3 4-3h5v15h-5q-3 0-4 2-1-2-4-2H3z"/><path d="M12 7v14M6 9h3m-3 4h3m6-4h3m-3 4h3"/>',
  honey:'<path fill="#fff0ad" d="M12 1.8 21 7v10l-9 5.2L3 17V7Z"/><path fill="#ffac24" d="M12 6.5c-4.6 6-5.2 7.7-2.8 10.1 3 2.4 8.3-.8 5.8-5.6Z"/>',
  city:'<path fill="#fff" d="M3 6h18v14H3z"/><path d="M3 10h18M3 6l17-4 1 4L3 10M6 5l4 3m3-5 4 3"/><path d="m10 13 4 2-4 2Z"/>',
  arcade:'<path fill="#ffdc79" d="M7 8V4h3v4h4V4h3v4h3v3h2v8h-5v-3H7v3H2v-8h2V8Z"/><path d="M7 12h2m6 0h2"/>'
};
const svg=name=>'<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round">'+symbols[name]+'</svg>';
export function installField(opts){
  const {engine,bus,nav,i18n,world,settings,play}=opts;
  const keeper=world.parts.find(p=>p.keeper)?.keeper;
  const dragon=keeper&&keeperRoutine(opts,keeper);
  const rooms=new Map();
  let changed=performance.now(),loading="";
  const wake=()=>{changed=performance.now();engine.requestRender();};
  function add(module,prefix,loaders){
    const place=world.parts.find(p=>p.room?.module===module)?.place;
    if(!place?.roomFrame)return;
    const zone="place:"+module;
    const dock=fieldDock("honey-dock "+prefix+"-dock"),buttons=[];
    const title=id=>i18n.t(prefix+"."+id);
    function blocked(){
      return engine.view||engine.paused||play.isOpen||bus.tourActive||nav.zone!==zone||
        !!document.querySelector(".sheet,dialog[open],.door-card");
    }
    async function open(id,at){
      if(loading||blocked())return;
      nav.cancel();wake();loading=id;
      dock.setAttribute("aria-busy","true");
      try{
        const activity=await loaders[id]();
        if(!blocked())fieldStage(opts,"meadow-activity "+id+"-activity",title(id),
          ctx=>activity.start({...ctx,title:title(id),at},place));
      }catch(err){
        console.warn("[well] Unable to open field activity",err);
        bus.emit("announce",i18n.t("gw.unavailable"));
      }finally{loading="";dock.removeAttribute("aria-busy");wake();}
    }
    for(const [i,id] of Object.keys(loaders).entries()){
      const b=fieldButton(title(id),()=>open(id),svg(id==="eggs"?"arcade":id),i===0?"gold":i===1?"mint":"");
      b.dataset.activity=id;
      dock.append(b);buttons.push(b);
      bus.on(prefix+":"+id,at=>open(id,at));
    }
    function labels(){
      dock.setAttribute("aria-label",i18n.t("place."+module+".name"));
      for(const b of buttons)b.lastChild.textContent=title(b.dataset.activity);
    }
    labels();i18n.onChange(labels);
    rooms.set(zone,{place,dock,buttons});
    // An optional local or classroom link opens only a named activity
    // inside its own room. Unknown ids or chapters fall back to browsing.
    bus.on("ready",()=>{
      const q=new URLSearchParams(location.search),id=q.get("activity");
      if(q.get("at")!==zone||!Object.hasOwn(loaders,id))return;
      const chapter=Number(q.get("chapter"));
      requestAnimationFrame(()=>open(id,Number.isInteger(chapter)&&chapter>0?chapter-1:undefined));
    });
  }
  add("beehive","hive",{
    honey:()=>import("./honey-film.mjs"),
    city:()=>import("./city-film.mjs"),
    arcade:()=>import("./urban-bee.mjs"),
  });
  add("sunflowers","farm",{
    history:()=>import("./origins.mjs"),
    food:()=>import("./food.mjs"),
    eggs:()=>import("./egg-catch.mjs"),
  });
  bus.exhibitHit=(ray,limit)=>{
    if(engine.view||bus.tourActive||engine.paused)return;
    const z=nav.zone;
    if(z==="atrium")return dragon?.pick(ray,limit);
    const room=rooms.get(z);
    if(room?.buttons.length)return room.place.pick(ray,limit);
  };
  const canvas=opts.canvas,hint=document.createElement("span");
  hint.className="exhibit-name";hint.hidden=true;hint.setAttribute("aria-hidden","true");
  document.body.append(hint);
  let timer=0,latest;
  function clear(){
    clearTimeout(timer);timer=0;latest=null;hint.hidden=true;canvas.classList.remove("exhibit-cursor");
  }
  function inspect(){
    const e=latest;
    timer=0;latest=null;
    if(!e)return;
    if(!rooms.has(nav.zone)&&nav.zone!=="atrium"||engine.view||engine.paused||bus.tourActive||e.buttons){clear();return;}
    const r=canvas.getBoundingClientRect(),x=e.clientX,y=e.clientY;
    const h=world.pick((x-r.left)*2/r.width-1,1-(y-r.top)*2/r.height);
    const label=h?.route==="farm:food"?"food."+h.bay+".title":
      ({"farm:history":"farm.history","hive:honey":"hive.honey","keeper:hello":"npc.greet"})[h?.route];
    if(!label){clear();return;}
    hint.textContent=i18n.t(label);hint.hidden=false;
    hint.style.left=Math.min(innerWidth-hint.offsetWidth-10,x+13)+"px";
    hint.style.top=Math.max(8,Math.min(innerHeight-hint.offsetHeight-8,y+18))+"px";
    canvas.classList.add("exhibit-cursor");
  }
  canvas.addEventListener("pointermove",e=>{
    if(e.pointerType!=="mouse"||e.buttons||(!rooms.has(nav.zone)&&nav.zone!=="atrium"))return;
    latest=e;
    if(!timer)timer=setTimeout(inspect,80);
  });
  for(const event of ["pointerdown","pointerleave"])canvas.addEventListener(event,clear);
  window.addEventListener("keydown",clear);
  for(const event of ["moved","zone","settings:motion","game:closed"])bus.on(event,()=>{wake();clear();});
  for(const event of ["pointerdown","keydown"])window.addEventListener(event,()=>{if(!engine.view)wake();},{passive:true});
  engine.addTicker(dt=>{
    const low=engine.quality.name==="low";
    const fresh=performance.now()-changed<(low?10500:50000);
    const busy=dragon?.update(dt,fresh);
    const active=rooms.get(nav.zone);
    for(const room of rooms.values()){
      const hide=room!==active||bus.tourActive||!room.buttons.length;
      if(room.dock.hidden!==!!hide)room.dock.hidden=!!hide;
    }
    if(!active||!settings.motion||!fresh)return busy;
    active.place.roomFrame(dt,engine.quality.name);
    return true;
  });
}
