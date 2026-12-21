import {rng,TAU} from "well-src/core/util.js";
import {apiaryCast} from "./colony.mjs";
import {observationHive,brood,store} from "./comb.mjs";
import {wildflowers,nectarFlower} from "./meadow.mjs";

const {PI,cos,sin,max,min,atan2}=Math;
const clamp=x=>max(0,min(1,x));
const lerp=(a,b,f)=>a+(b-a)*f;
function ease(x){x=clamp(x);return x*x*(3-2*x);}

// Vary the height and duration as well as the destination. Each bee flies
// an outbound and a returning curve with short, still visits at each end.
function flightPaths(){
  const R=rng("The orchard is open");
  return Array.from({length:34},(_,i)=>{
    const side=i%2?1:-1,tall=i%5===0;
    const x=side*(3.7+R()*5),y=1.04+R()*1.12,z=-4.4+R()*9.64;
    const p=[x,y,z], q=tall?[side*(5.7+R()*2.9),4+R()*2.2,-6.6+R()*12]:
      i%4===1||i%7===0?[side*(4.2+R()),1.4+R()*2.1,2.4+R()*2.7]:
      [(R()-.5)*5,1.2+R()*3.36,-2.38];
    if(i<4){
      p[0]=side*(3.02+R()*1.36);p[1]=1.68+R();p[2]=2.43+R()*.92;
      q[0]=-side*(2.37+R());q[1]=2.4+R();q[2]=-.92;
    }
    return {p,q,side,at:R(),period:5.4+R()*7.94,
      lift:.67+R()*1.17,depth:1.04+R()*.91,lean:R()*2.3-1.1,
      size:i<4?.5+R()*.16:.219+R()*.282,seed:i};
  });
}
function visit(cast,f,t){
  const a=(t/f.period+f.at)%1,back=a>.5;
  const leg=(a%.5)*2,v=clamp((leg-.075)*1.16),s=ease(v),m=back?1-s:s;
  const bank=sin(v*PI),curve=(back?-1:1)*bank;
  const phase=t*4.12+f.seed*7.1;
  const x=lerp(f.p[0],f.q[0],m)+curve*f.lean+sin(phase)*.087;
  const z=lerp(f.p[2],f.q[2],m)+curve*f.depth+.067*cos(phase);
  const y=lerp(f.p[1],f.q[1],m)+bank*f.lift+.124*sin(phase*.48)+.034*sin(phase*2.27);
  const speed=6*v*(1-v)*(back?-1:1),d=cos(v*PI)*(back?-1:1)*PI;
  const dx=(f.q[0]-f.p[0])*speed+f.lean*d,dz=(f.q[2]-f.p[2])*speed+f.depth*d;
  const k=atan2(dx,dz), yaw=atan2(sin(k)*bank,cos(k)*bank+.83*(1-bank))+.195*sin(phase*.86);
  const pitch=.22-bank*.32-.175*cos(PI*v)+.098*cos(phase);
  cast.bee(f.seed%3?"bee":"pollen",x,y,z,f.size,yaw,pitch,.29*curve*f.side+.071*sin(phase*1.27),t,.95,f.seed);
}

export function decorate(room,kit){
  const {THREE:T}=kit,low=kit.quality.name==="low";
  const assets=new Set(),own=item=>{assets.add(item);return item;};
  const root=new T.Group();root.name="Clover meadow";root.userData.dynamic=true;
  const grass=new T.Group(),frame=new T.Group(),flowers=new T.Group();
  const bed=wildflowers(T,grass,own,low),box=observationHive(T,frame,own,low);
  flowers.add(bed.focal,bed.heads);
  root.add(grass,frame,flowers);
  const cast=apiaryCast(T,root,own,low,50,true),paths=flightPaths();
  kit.group.add(root);

  function royal(t,u){
    const lay=ease(u/.26)*(1-ease((u-.46)/.32));
    const peel=ease((u-.43)/.42);
    const x=brood[0]+.78+.61*peel-.18*lay;
    const y=brood[1]+.43+.41*peel-.13*lay;
    const z=brood[2]+.746-.235*lay+.029*sin(t*4);
    cast.bee("queen",x,y,z,.714,1.15-.352*lay+.076*cos(t*2.84),
      -.38+.064*sin(t*3),-.172+.078*sin(t*2.55),t,.12+.18*peel,3);
    for(let i=0;i<3;i++){
      const s=i===1?1:-1, a=t*1.18+i*2;
      cast.bee("bee",brood[0]+(i===2?.71:s*.95)+.108*sin(a),
        brood[1]+(i===2?-.58:i===0?.039:.921)+.073*cos(a),-2.48+.049*sin(a*1.52),
        i===2?.288:.343,-s*1.24-.25*sin(a),i===2?-.72:.16,s*.13,t,.32,i);
    }
  }
  function sip(t,u){
    const meet=ease(u/.35)*(1-ease((u-.69)/.31));
    const leave=ease((u-.7)/.3);
    const x=nectarFlower[0]-.49-.47*(1-meet)+leave*.92;
    const y=nectarFlower[1]+.583+.66*(1-meet)+.017*sin(t*5);
    const z=nectarFlower[2]+.124+.04*sin(t*1.9);
    cast.bee("hero",x,y,z,.713,1.136+.305*meet-.43*leave,.18+.435*meet-.48*leave,.1*cos(t*4.17),t,1-meet*.87,2);
    if(meet>.68){
      box.drop.visible=true;
      box.drop.position.set(x+.434,y-.386,z+.092);
      box.drop.scale.setScalar(.075*max(.02,1-ease((u-.38)*3.48)));
    }
  }
  function storeHoney(t,u,stage){
    const [x,y,z]=store;
    if(stage===2){
      const arrive=ease(u/.36), retreat=ease((u-.48)/.38), feed=ease((u-.49)/.37);
      const r=.531;
      cast.bee("hero",x-r-1.02*(1-arrive)-.55*retreat,
        y+.044+.41*(1-arrive)+retreat*.64,z+.963+.064*sin(t*3),.555,1.362-1.06*retreat,.15-.42*retreat,.051*sin(t*7),t,.88,3);
      cast.bee("bee",x+r+.07*feed,y+.036+.092*feed,z+.941-.622*feed,.548,-1.362-1.011*feed,.156+.16*feed,-.028,t,.84,6);
      const cycle=ease((u-.274)*3.8)*(1-ease((u-.724)*4.3));
      box.drop.visible=cycle>0;
      box.drop.position.set(x+.068*sin(PI*feed),y-.092+.081*feed,z+1.095-1.076*feed);
      box.drop.scale.setScalar(.116*cycle);
    }else if(stage===3){
      for(const i of [-1,1]){
        const v=t*3+i;
        cast.bee("bee",x+i*.725,y-.138+.067*sin(v),z+.444,.49,-i*1.21,.117,-i*.19+.117*cos(v),t,1,5+i);
      }
    }else if(stage===4){
      const a=TAU*ease((u-.095)/.661),leave=ease((u-.716)/.28);
      const dist=.481+.717*leave;
      cast.bee("bee",x+cos(a)*dist,y+sin(a)*dist+.337*leave,z+.399+.257*leave,
        .47,atan2(-.9*cos(a),-.433+1.15*leave),Math.asin(.9*sin(a))-.16*leave,-.08,t,.35+.55*leave,1);
    }
  }
  function oneFrame(t,chapter,u,close,quality){
    grass.visible=!close;frame.visible=!close||chapter!==1;flowers.visible=!close||chapter===1;
    bed.wind(t);
    cast.begin();box.update(t,u,chapter);
    if(chapter===0||!close)royal(t,chapter===0?u:(t*.074)%1);
    if(chapter===1||!close)sip(t,chapter===1?u:(t*.15)%1);
    if(chapter>=2)storeHoney(t,u,chapter);
    if(!close){
      const active=quality==="low"?12:quality==="high"?32:24;
      for(let i=0;i<active;i++)visit(cast,paths[i],t);
      // Attendants walk along the faces of different cells. Flight paths
      // stay below the ceiling and out of the narrow entry and exit.
      for(let i=0;i<(quality==="low"?4:8);i++){
        const a=t*.73+i*4.138,s=i%2?1:-1;
        const x=s*(i===0||i===1?1.7:2.82)+.349*cos(a);
        const y=1.407+(i>>1)*1.034+.184*sin(a);
        cast.bee("bee",x,y,-2.626,.278+i*.019,s*(1.89+.37*cos(a)),.42*sin(a),-.19*s,t,.21+.18*sin(2*a),i*3.2);
      }
    }
    cast.end();
  }
  let time=1.79;
  function roomFrame(dt,quality){
    time+=dt;const pos=(time*.16)%5;
    oneFrame(time,Math.floor(pos),pos%1,false,quality);
  }
  roomFrame(0,kit.quality.name);
  const inv=new T.Matrix4(),local=new T.Ray(),dummy=new T.Vector3();
  function pick(ray,limit){
    if(!root.visible||!kit.group.visible)return;
    local.copy(ray.ray).applyMatrix4(inv.copy(root.matrixWorld).invert());
    let dist=cast.distance(local);
    // Use the comb's actual front plane instead of raycasting through the
    // thousands of individual cell and stem triangles on a phone.
    if(local.direction.z<-.015){
      const d=(-2.9-local.origin.z)/local.direction.z;
      if(d>0&&d<dist){
        local.at(d,dummy);
        if(Math.abs(dummy.x)<4.06&&dummy.y>.79&&dummy.y<5.59)dist=d;
      }
    }
    const hit=ray.intersectObjects([bed.focal,bed.heads],false)[0];
    if(hit)dist=min(dist,hit.distance);
    if(dist<limit)return {type:"route",route:"hive:honey",distance:dist,point:ray.ray.at(dist,new T.Vector3())};
  }
  function closeup(scene){
    const parent=root.parent;
    scene.add(root);root.visible=true;
    return {draw(t,chapter,u){oneFrame(t,chapter,u,true,kit.quality.name);},
      dispose(){parent.add(root);roomFrame(0,kit.quality.name);}};
  }
  return {pick,roomFrame,closeup,setDetail(near){kit.group.visible=near;},get population(){return cast.count;},dispose(){
    for(const item of assets)item.dispose?.();
    assets.clear();
  }};
}
