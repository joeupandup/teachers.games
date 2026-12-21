// The sources are immutable and individually pinned. Change only the player
// action. Teacher corrections, Undo, the launch button and win logic stay native.
const tap = {
  1: ["const food = pickFood();",
      "if (feeding && !window.wellTurn(team.number,()=>addFood(team,true))) return;"],
  2: ["t.vent=true;",
      "if (!window.wellTurn(i+1,()=>tapVolcano(i))) return;"],
  3: ["const changed = setFuel(index, state.fuel[index] + 1);",
      "if (!window.wellTurn(index+1,()=>handleRocketPress(index))) return;"],
  4: ["const next=Math.max(0,Math.min(state.target,team.progress+d));",
      "if (player && !window.wellTurn(team.idx+1,()=>scoreCrack(team,d,true))) return;"],
  5: ["if(clientX!=null) fxTapRing(t.plot,clientX,clientY);",
      "if (!window.wellTurn(team+1,()=>tryWater(team,clientX,clientY))) return;"],
  8: ["if(canBuild(lane)&&!lane.cooling){ audio.ensure(); addCar(lane); }",
      "if(canBuild(lane)&&!lane.cooling&&!window.wellTurn(teamLetter(lane.i),()=>onLaneTap(lane))) return;"],
  9: ["lane.cooldownUntil = now + CONFIG.cooldownMs;",
      "if (!window.wellTurn(index+1,()=>dropSandbag(index))) return;"],
  10:["State.cooldownUntil[ti]=gameNow()+State.cfg.cooldownMs;",
      "if (!window.wellTurn(ti+1,()=>onStationTap(ti))) return;"]
};
const instructions={
  1:["Earn food in class. Tap your monster to feed it. Fill your tray to win!",
     "Tap your monster and answer a question to feed it. Fill your tray to win!",
     "Wait for your teacher, then tap your monster.","Tap your monster to answer a question."],
  2:["Earn a turn, then tap your team’s volcano. Fill it with lava to make it erupt!",
     "Tap your volcano. Each correct answer adds lava until it erupts!",
     "Tap your volcano to add lava.","Tap your volcano and answer to add lava."],
  3:["Answer your teacher, then tap your team’s rocket to add fuel. Tap again once the tank is full to launch.",
     "Tap your rocket and answer to earn fuel. Tap again when the tank is full to launch!",
     "After a correct answer, tap your team’s rocket.","Tap your rocket to answer a question."],
  4:["Earn a turn, then tap your team’s egg. Keep cracking the shell to hatch a baby dinosaur!",
     "Tap your egg and answer to crack the shell. Which dinosaur will hatch first?",
     "After your teacher says go, tap your team’s egg.","Tap your egg to answer a question."],
  5:["Earn a turn, then water your team’s plant. Count each watering as your seed grows into a flower.",
     "Tap your plant. Each correct answer earns water and brings your flower closer to blooming!",
     "After your teacher says go, tap your team’s plant.","Tap your plant to answer a question."],
  8:["Add carriages to your team’s train. The first to reach the target leaves the station.",
     "Tap your train. Each correct answer adds a carriage. Fill the train to leave the station!"],
  9:["Drop sandbags to lift your team’s balloon. The first to reach the target wins.",
     "Tap your balloon and answer to drop a sandbag. Race to the top!"],
  10:["Drop scoops to build your team’s tower. Watch it wobble as it grows.",
      "Tap your cone and answer to add a scoop. Watch the tower wobble as it grows!"]
};
function once(source,needle,replacement){
  if(source.split(needle).length!==2)throw Error("Check game source for "+needle);
  return source.replace(needle,()=>replacement);
}

export function adapt(source,id,quiz){
  // Retain the embedded font licences as provided, including their legal text.
  let html=source.replace(/<title>(.*?) · Felt Style 1\.0 · Revision 2\.4<\/title>/,"<title>$1</title>")
    // Browsers block autofocus attributes in opaque frames. Native dialogs
    // still use their normal focus rules when opened from a button.
    .replace(/\sautofocus(?=[\s>])/g,"")
    .replace(/<meta name="cartridge-(?:edition|style|revision)"[^>]*>/g,"");
  if(/felt style|revision 2\.4/i.test(html)||!html.includes("<title>"))throw Error("Review title "+id);
  if(!tap[id])return html;
  const [old,copy,hint,note]=instructions[id];
  html=once(html,old,copy);
  if(hint){
    // Live instructions can be redrawn on every point. Leave voice-bank keys intact.
    const split=html.indexOf("<body");
    if(!html.slice(split).includes(hint))throw Error("Review prompt "+id);
    html=html.slice(0,split)+html.slice(split).replaceAll(hint,note);
  }
  const [anchor,gate]=tap[id];
  html=once(html,anchor,gate+"\n    "+anchor);
  return once(html,"</body>","<script>"+quiz+"</script></body>");
}
