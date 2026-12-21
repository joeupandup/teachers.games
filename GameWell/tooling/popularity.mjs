// A sorted snapshot of the public Teachers.games catalogue. Ties keep the
// server's publication and ID order. Extras never acquire a teacher ranking.
const teacher = game => !game.quick && !game.practice && Number.isSafeInteger(game.version) && game.version > 0;
const score = game => teacher(game) ? Math.max(0, Number.isSafeInteger(game.playCount) ? game.playCount : 0) : -1;

export function createPopularity() {
  function order(games) {
    return {games:games.slice().sort((a,b)=>score(b)-score(a)),ranked:true};
  }

  function top(games,limit=5) {
    const seen=new Set();
    return order(games).games
      .filter(game=>teacher(game) && !seen.has(game.slug) && seen.add(game.slug))
      .slice(0,limit).map(game=>({game,plays:score(game)}));
  }

  async function record(game) {
    if(!teacher(game))return false;
    const abort=new AbortController(), timer=setTimeout(()=>abort.abort(),8000);
    const opts={signal:abort.signal,cache:"no-store",credentials:"same-origin",mode:"same-origin",redirect:"error"};
    try {
      const token=await fetch("/api/game-well/token",{...opts,headers:{"X-Game-Well":"1"}});
      if(!token.ok)return false;
      const {csrf}=await token.json();
      if(!csrf)return false;
      const opened=await fetch("/api/game-well/open/"+encodeURIComponent(game.slug),{
        ...opts,method:"POST",headers:{"X-CSRF-Token":csrf},
        body:new URLSearchParams({version:String(game.version)})
      });
      if(!opened.ok)return false;
      const {play_count}=await opened.json();
      if(!Number.isSafeInteger(play_count)||play_count<=score(game))return false;
      game.playCount=play_count;
      return true;
    } catch {
      // Private browsing, offline play or an expired cookie must never block the game.
      return false;
    } finally {
      clearTimeout(timer);
    }
  }
  return {order,top,record};
}
