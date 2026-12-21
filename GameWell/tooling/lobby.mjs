// The sky openings in rotunda.js are flat chords, well inside the
// circular outer wall. Measurements are in the local frame of a bay.
// Local +z on each window points into the lobby. No Three dependency.
export const bay=Object.freeze({
  distance:14.245, floor:1.28, width:8.94, height:7.68, trim:.66,
  railY:.803, railZ:.12, railWidth:8.981, railHeight:.15, railDepth:.32,
  plinth:14.581, plinthTop:1.26, clearance:.07,
  potDistance:14.227, potRadius:.53, potTop:1.57, potAngle:21*Math.PI/180,
});

// The dragon sits in the fourth bay. The first-person walker and the
// jumping explorer need the same footprint for its plinth.
const angle=Math.PI*1.4;
export const keeperSite=Object.freeze({
  angle, center:[Math.sin(angle)*12.72,-Math.cos(angle)*12.72], radius:1.47,
});

// The top strip on the sill in arches.surround is the nearest point.
// Fill the recess down to floor level so it can't be stepped under from
// the bench or entered from the side. The rail and glass recede above it.
export function lobbyEdges(corridors){
  const parts=[];
  const {distance,floor,width,height,trim,railY,railZ,railHeight,railDepth}=bay;
  const face=distance-(.02+1.41/2)*trim;
  const rail=distance-railZ-railDepth/2;
  const railTop=floor+railY+railHeight/2;
  const half=width/2+1.2*trim;
  const back=distance+2.3; // overlap the round outer wall into the corners
  const at=(a,r,u=0)=>[r*Math.sin(a)+u*Math.cos(a),-r*Math.cos(a)+u*Math.sin(a)];
  const next=i=>corridors[i+1]?.theta??corridors[0].theta+Math.PI*2;
  const roomy=corridors.every(({theta},i)=>next(i)-theta>Math.PI/3);
  for(const [i,c] of corridors.entries()){
    const theta=(c.theta+next(i))*.5;
    function slab(front,base,top,halfAcross){
      parts.push({type:"rect",theta,center:at(theta,(front+back)*.5),
        halfAcross,halfAlong:(back-front)*.5,base,top,zone:"atrium"});
    }
    slab(face,0,floor,half);
    slab(rail,floor,railTop,bay.railWidth/2);
    slab(distance,railTop,floor+height,width/2);
    for(const sign of [-1,1]){
      // Outer columns and pots keep a round footprint when sliding past.
      parts.push({type:"circle",center:at(theta,distance,sign*(width+trim)/2),
        r:.54*trim*1.26,base:floor,top:floor+height-width/2+.06,zone:"atrium"});
      if(roomy)parts.push({type:"circle",center:at(c.theta+sign*bay.potAngle,bay.potDistance),
        r:bay.potRadius,base:0,top:bay.potTop,zone:"atrium"});
    }
  }
  return parts;
}

export function addLobbyEdges(parts,box,cylinder){
  for(const p of parts){
    const [x,z]=p.center,y=(p.base+p.top)/2,h=(p.top-p.base)/2;
    if(p.type==="circle")cylinder(x,y,z,p.r,h,"facility:lobby");
    else box(x,y,z,p.halfAcross,h,p.halfAlong,-p.theta,"facility:lobby");
  }
}

// An old turn or map target can be inside a ledge. Looking for the highest
// ground there first would put the explorer on the rail, behind a moving
// book. Check before teleporting, never in the per-frame movement loop.
export function lobbyLanding(plan,world,[x,z],height,body){
  const r=Math.hypot(x,z),radius=plan.atrium.radius;
  if(r<radius-3||r>radius+1)return null;
  const fit={radius:body.radius+bay.clearance,height:body.height};
  const blocked=world.overlapping([x,height??0,z],fit);
  if(!blocked.some(part=>part.tag==="facility:lobby"))return null;
  // Keep the same direction from the globe. A lower stair or the keeper
  // can occupy the first clear spot in front of the masonry.
  for(let d=r-.125;d>6;d-=.125){
    const a=d*x/r,b=d*z/r;
    if(!world.overlapping([a,0,b],fit).length)return [a,b];
  }
  return plan.atrium.spawn;
}
