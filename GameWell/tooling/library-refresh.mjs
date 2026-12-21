// Refresh only the lightweight card list. Keep the same objects for unchanged
// games so that loaded textures and a student's current selection survive.
export function mergeLibrary(catalogue,next) {
  if (next.partial || next.shown !== next.total) return "";
  const old=new Map(catalogue.games.map(g=>[g.slug,g]));
  const previous=catalogue.games;
  let changed=!!catalogue.error || catalogue.partial || previous.length!==next.games.length;
  let counts=false;
  const games=next.games.map(game=>{
    const prior=old.get(game.slug);
    if(prior){
      if(prior.playCount!==game.playCount)counts=true;
      prior.playCount=game.playCount;
      if(JSON.stringify(prior)===JSON.stringify(game))return prior;
    }
    changed=true;
    return game;
  });
  if(!changed)return counts?"ranking:changed":"";
  Object.assign(catalogue,next,{games,error:null,partial:false});
  return "catalogue:changed";
}

export function teacherQuery(search){
  const handle=(new URLSearchParams(search).get("teacher")||"").trim().replace(/^@/,"");
  return /^[a-zA-Z0-9_.-]{1,80}$/.test(handle)?"@"+handle:"";
}

export function watchLibrary({catalogue,load,bus,updateList}) {
  let last=Date.now(), busy=false;
  async function refresh(){
    if(document.hidden || busy || Date.now()-last<10000 || !navigator.onLine)return;
    busy=true;last=Date.now();
    const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),15000);
    try{
      const next=await load(controller.signal);
      const event=mergeLibrary(catalogue,next);
      if(event==="catalogue:changed")updateList();
      if(event)bus.emit(event);
    } catch {
      // A transient network failure must never empty a room already on screen.
    } finally {
      clearTimeout(timeout); busy=false;
    }
  }
  setInterval(refresh,60000);
  document.addEventListener("visibilitychange",refresh);
  window.addEventListener("pageshow",refresh);
  window.addEventListener("online",refresh);
  window.addEventListener("focus",refresh);
}
