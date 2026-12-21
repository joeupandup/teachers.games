// Patches are checked against the preserved 1.0.13 release at build time.
// Keep all 3D code behind world/entry. List-only clients never need it.
export function exhibits(name,source,edit,between){
  switch(name){
    case "js/well/interface.js":
      between("    '<section class=\"gw-game\"", "    '<div class=\"gw-realms\"",`    '<section class="gw-game window-choice" role="dialog" aria-labelledby="gw-choice-title" aria-live="polite" hidden>'+
    '<img class="window-image" alt="" decoding="async" hidden><div class="choice-caption"><h2 id="gw-choice-title"></h2><p></p></div>'+
    '<div class="actions"><button class="gw-play" type="button">'+icon("play")+'<span></span></button>'+
    '<button class="gw-close" type="button" data-text="door.close"></button></div></section>'+
`);
      break;
    case "js/well/hub.js":
      edit('    $(".gw-game").hidden=!g;\n    if(!g)return;',`    const card=$(".gw-game"), image=card.querySelector("img");
    card.hidden=!g;
    if(!g){
      image.hidden=true; image.removeAttribute("src");
      return;
    }
    const photo=(engine.delivery?.mode==="save" && g.smallPicture)||g.picture;
    card.classList.toggle("has-artwork",!!g.practice);
    if(photo&&image.getAttribute("src")!==photo){
      image.hidden=false;
      image.onerror=()=>{image.hidden=true;};
      image.src=photo;
    }else if(!photo){
      image.removeAttribute("src");image.hidden=true;
    }`);
      edit('selected=-1;panes.illuminate(-1);showCard();',`if($(".gw-game").contains(document.activeElement))canvas.focus({preventScroll:true});
    selected=-1;panes.illuminate(-1);showCard();`);
      break;
    case "js/ui/poster.js":
      edit('src:"assets/atlas/"+scene+".webp"', 'src:"assets/atlas/"+(scene==="sunflowers"?"farm-orchard":scene)+".webp"');
      break;
    case "js/ui/hud.js":
      edit('}else where.append(i18n.t(corr.nameKey),el("span",{class:"sep",text:"›"}),name);',
        '}else where.append(el("span",{class:"corridor-label",text:i18n.t(corr.nameKey)}),el("span",{class:"sep",text:"›"}),name);');
      break;
    case "js/ui/play.js":
      edit('engine.delivery?.mode==="normal"?null:g.smallPicture','engine.delivery?.mode==="save"?g.smallPicture:null');
      edit('class: "card door-card"','class: "card door-card window-choice"');
      edit('    panelLayer.append(card);',`    img.className="window-image";
    card.querySelector("h2").parentElement.className="choice-caption";
    card.append(card.querySelector(".actions"));
    panelLayer.append(card);`);
      edit('    if (card) card.remove();',`    if (card?.contains(document.activeElement)) engine.renderer?.domElement?.focus?.({preventScroll:true});
    if (card) card.remove();`);
      break;
    case "js/game/boot-game.js":
      edit('import {keeperAt} from "../world/rotunda.js";',`import {keeperAt} from "../world/rotunda.js";
import {bookBody} from "./climbing.js";
import {lobbyLanding,keeperSite} from "well-field/lobby.mjs";`);
      edit('r:1.47,hy:1.95,tag:"keeper"', 'r:keeperSite.radius,hy:1.95,tag:"keeper"');
      edit("    physics.teleport([p2[0],",`    const landing=lobbyLanding(plan,physics,p2,height,bookBody);
    if(landing){p2=landing;height=0;}
    physics.teleport([p2[0],`);
      // Let a nearer jumping platform take a tap before the model behind
      // it. The physics ray is shared with the existing navigation logic.
      edit('  function tapToWorld(tap) {',`  bus.nearerStep=({ray:{origin:o,direction:d}},limit)=>{
    const hit=physics.raycast([o.x,o.y,o.z],[d.x,d.y,d.z],limit);
    return hit&&hit.dist<limit&&treadTaps.has(hit.id);
  };
  function tapToWorld(tap) {`);
      break;
    case "js/data/planner.js":
      edit('import {startsHigh} from "./window-layout.js";',
        'import {startsHigh} from "./window-layout.js";\nimport {passage as P} from "./passage.js";\nimport {bay,lobbyEdges,keeperSite} from "well-field/lobby.mjs";');
      edit("boardHall,boardRail,boardSky,exitPortal","boardHall,exitPortal");
      edit("  if(corridors.length===5){",`  plan.lobbyEdges=lobbyEdges(plan.corridors);
  // In walk mode the player is the camera. Give it the same clearance
  // as the avatar, including along a route selected on the floor.
  for(const p of plan.lobbyEdges)if(p.base===0)plan.blockers.push({...p,minPad:P.caseRadius+bay.clearance});
  plan.blockers.push({type:"circle",center:keeperSite.center,r:keeperSite.radius,minPad:P.caseRadius+bay.clearance,zone:"atrium"});
  if(corridors.length===5){`);
      edit("inside(b, x, z, -pad)", "inside(b, x, z, -Math.max(pad,b.minPad??pad))");
      edit("    plan.blockers.push(boardRail,boardSky);\n","");
      break;
    case "js/data/window-layout.js":
      edit('import {passage} from "./passage.js";',
        'import {passage} from "./passage.js";\nimport {bay} from "well-field/lobby.mjs";');
      edit("r=14.245-(high?", "r=bay.distance-(high?");
      break;
    case "js/world/rotunda.js":
      edit('import {TAU} from "../core/util.js";',
        'import {TAU} from "../core/util.js";\nimport {bay as profile,keeperSite} from "well-field/lobby.mjs";');
      edit("export const keeperAngle=TAU*.7;","export const keeperAngle=keeperSite.angle;");
      edit("export const keeperAt=[Math.sin(keeperAngle)*12.72,-Math.cos(keeperAngle)*12.72];",
        "export const keeperAt=keeperSite.center;");
      edit("[14.581,1.22,I[5]],[14.87,1.26,B[3]]","[profile.plinth,1.22,I[5]],[14.87,profile.plinthTop,B[3]]");
      edit("bearing(t,14.245,1.28)","bearing(t,profile.distance,profile.floor)");
      edit("archPlane(T,8.94,7.68)","archPlane(T,profile.width,profile.height)");
      edit("surround(b,8.94,7.68,.66,B[1])","surround(b,profile.width,profile.height,profile.trim,B[1])");
      edit("b.box([0,.803,.12],[8.981,.15,.32],I[4]);",
        "b.box([0,profile.railY,profile.railZ],[profile.railWidth,profile.railHeight,profile.railDepth],I[4]);");
      edit("bearing(t,14.227)","bearing(t,profile.potDistance)");
      break;
    case "js/game/facility-colliders.js":
      edit('import {passage as P} from "../data/passage.js";',
        'import {passage as P} from "../data/passage.js";\nimport {bay,addLobbyEdges,lobbyEdges} from "well-field/lobby.mjs";');
      edit("boardPodium,boardRail,boardSky,portalPosts","boardPodium,portalPosts");
      edit("const clearance = tag => ", 'const clearance = tag => tag==="facility:lobby" ? P.caseRadius+bay.clearance : ');
      edit("  addHall(G, plan, box, cylinder);",`  addHall(G, plan, box, cylinder);
  addLobbyEdges(plan.lobbyEdges??lobbyEdges(plan.corridors),box,cylinder);`);
      between("    // The balustrade behind the opening", "    const {center:[cx,cz],size:[w,d]", "");
      edit('    arc(t + gap, next - gap, R, R + WALL, -SLAB, H + SLAB, "facility:wall");',
        `    arc(t + gap, next - gap, R, R + WALL, -SLAB, H + SLAB, "facility:wall");
    // The curved plinth is visible between each chord and corridor jamb.
    arc(t + gap, next - gap, bay.plinth-.01, R+.2, 0, bay.plinthTop, "facility:lobby");`);
      // The old seat, plant and door proxies all sat behind these bays.
      between("  // Benches, planters and the grand door,", "  for(const s of galleryLayout(plan)){", "");
      break;
    case "js/world/guardian.js":
      // Author each joint in the original coordinates, including both LODs.
      edit('  const b=carver(T);',`  const cast={}, part=id=>cast[id]??=carver(T);
  let b=part("feet");`);
      edit('  rod([[0,1.44,-.24]', '  b=part("tail");\n  rod([[0,1.44,-.24]');
      edit('  ball([0,1.83,0]', '  b=part("chest");\n  ball([0,1.83,0]');
      edit('    const wing=new T.Shape();','    b=part(side<0?"left":"right");\n    const wing=new T.Shape();');
      edit('    // Seated haunches','    b=part("feet");\n    // Seated haunches');
      edit('    ball([side*.746,2.006,.436]','    b=part("arms");\n    ball([side*.746,2.006,.436]');
      edit('  b.start([0,2.948,.09],[.046,-.09,.055]);','  b=part("head");');
      edit('    b.start([s*.512,.102,.742]', '    b=part("eyes");\n    b.start([s*.512,.102,.742]');
      edit('    ball([s*.55,.491,.622]','    b=part("head");\n    ball([s*.55,.491,.622]');
      edit('  ball([0,-.44,.727]', '  b=part("jaw");\n  ball([0,-.44,.727]');
      edit('  ball([0,-.24,.844]', '  b=part("head");\n  ball([0,-.24,.844]');
      edit('  b.end();b.end();','  b.end();b=part("arms");');
      between('  const sculpture=b.mesh("Crowned cloud dragon")', '\n}',`  const root=new T.Group(), joints={};
  root.name="Crowned cloud dragon";
  function hinge(name,pivot=[0,0,0],parent=root){
    const part=new T.Group(), shell=cast[name].mesh("Keeper • "+name);
    part.name="Joint • "+name;part.position.set(...pivot);
    shell.geometry.translate(-pivot[0],-pivot[1],-pivot[2]);
    if(name==="eyes"||name==="jaw")part.add(shell);
    else contour(T,part,shell,.016);
    parent.add(part);
    joints[name]=part;
    return part;
  }
  hinge("feet");
  hinge("chest",[0,1.25,0]);
  hinge("tail",[.55,1.2,-.53]);
  hinge("left",[-.68,1.96,-.46]);hinge("right",[.68,1.96,-.46]);
  hinge("arms");
  const head=hinge("head");
  head.position.set(0,2.948,.09);head.rotation.set(.046,-.09,.055,"YXZ");
  hinge("eyes",[0,.102,.742],head);hinge("jaw",[0,-.36,.59],head);
  root.joints=joints;
  return root;`);
      break;
    case "js/world/entry.js":
      return source+'\nexport {installField} from "well-field/field.mjs";\n';
    case "js/boot.js":
      edit("createMap,installHistory,installAnnex}=await", "createMap,installHistory,installAnnex,installField}=await");
      edit("  installAnnex({engine,bus,nav,i18n,world,archive,hud,plan});",`  installAnnex({engine,bus,nav,i18n,world,archive,hud,plan});
  installField({engine,bus,nav,i18n,world,settings,canvas,controls,play});`);
      // A stable link for reviewing the keeper without changing the lobby spawn.
      edit('    if(opts.at==="history"&&plan.archive)',`    if(opts.at==="keeper"){
      const k=world.parts.find(p=>p.keeper)?.keeper.group;
      if(k)nav.teleport([k.position.x*.53,k.position.z*.53],k.rotation.y);
    }else if(opts.at==="history"&&plan.archive)`);
      break;
    case "js/world/world.js":
      // The decorated neighbours share a corridor. Do not draw tiny
      // flowers and livestock through two rooms behind the display.
      edit('      if(visible)p.enter?.();',`      if(visible)p.enter?.();
      if(visible&&p.place?.setDetail)p.place.setDetail(d+p.radius<24||bus.playerZone?.()===p.room.id);`);
      edit('    projectors.mount(part);','    if(!["beehive","sunflowers"].includes(room.module))projectors.mount(part);');
      edit('    for (const h of hits) {',`    // Check only in the relevant room. Honour nearer floors and windows.
    const exhibit=bus.exhibitHit?.(ray,hits[0]?.distance??ray.far);
    if(exhibit&&!bus.nearerStep?.(ray,exhibit.distance))return exhibit;
    for (const h of hits) {`);
      break;
    case "js/world/rooms.js":
      edit('import { rotunda } from "./rotunda.js";',
        'import { rotunda } from "./rotunda.js";\nimport {bay as profile} from "well-field/lobby.mjs";');
      edit("  const SIDE = 21 * DEG;", "  const SIDE = profile.potAngle;");
      // Use the wall sign to show how to open a classroom activity
      // when this room has no teacher windows yet.
      edit('    const tex=signTexture(i18n.t("empty.doors"),',`    const message=room.module==="sunflowers"?"farm.pick":room.module==="beehive"?"hive.pick":"empty.doors";
    const tex=signTexture(i18n.t(message),`);
      edit('tex.userData.redraw(i18n.t("empty.doors"))','tex.userData.redraw(i18n.t(message))');
      break;
    case "js/world/panorama.js":
      edit('import {skies,skyFor,scenery}', 'import {horizon,turf,pasture} from "well-field/meadow.mjs";\nimport {skies,skyFor,scenery}');
      edit('  const [sky,,,,binding,base]=skies[id];',`  const farm=room.module==="sunflowers",meadow=room.module==="beehive"||farm;
  const [sky,,,,binding,base]=meadow?["#65c4eb",null,null,null,"#594424","#81ad38"]:skies[id];`);
      edit('const ground=terrain?.material', 'const ground=farm?kit.painted("sown:field",()=>pasture(T,low,false)):meadow?kit.painted("wildflower:turf",()=>turf(T,low)):terrain?.material');
      edit('const skyPaint=id==="market"', 'const skyPaint=meadow?kit.painted("wildflower:hills",()=>horizon(T,low)):id==="market"');
      edit('const material=id==="mountain"', 'const material=meadow||id==="mountain"');
      edit('  if(id==="market"){\n    const paving=',`  if(meadow){
    const meadowTop=farm?kit.painted("sown:pasture",()=>pasture(T,low,true)):kit.painted("wildflower:bank",()=>turf(T,low,true));
    island.add(kit.mesh(kit.plane(w-.12,d-.12),meadowTop,[0,.456,0],{rx:-Math.PI/2}));
  }
  if(id==="market"){
    const paving=`);
      break;
    case "js/places/sunflowers.js":
      return 'export {decorate} from "well-field/farm.mjs";';
    case "js/places/beehive.js":
      return 'export {decorate} from "well-field/hive.mjs";';
  }
}
