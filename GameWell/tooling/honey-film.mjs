// A macro lens on exactly the same queen, brood, worker and flower the
// class can visit. Cut from the nursery to a different cell for honey.
import {cinema,ease,lerp} from "./film.mjs";
import {brood,store} from "./comb.mjs";
import {nectarFlower} from "./meadow.mjs";
import {rng} from "well-src/core/util.js";
const {PI,sin,cos}=Math;
function thicket(T){
  const c=document.createElement("canvas");c.width=720;c.height=480;
  const g=c.getContext("2d"),r=rng("A clearing in the hedge");
  const sky=g.createLinearGradient(0,0,0,480);
  for(const [a,col] of [[0,"#80cfec"],[.22,"#e3f2cc"],[.49,"#adc84e"],[1,"#245a3d"]])sky.addColorStop(a,col);
  g.fillStyle=sky;g.fillRect(0,0,720,480);
  for(let i=0;i<173;i++){
    const x=r()*720,y=r()*410+71,s=12+r()*57;
    const hue=["#ffe997","#fa8762","#4e9a40","#678f45","#fffbd1","#f0f8b1","#8e79ce"][i%7];
    const a=g.createRadialGradient(x,y,0,x,y,s);
    a.addColorStop(0,hue+"86");a.addColorStop(.52,hue+"62");a.addColorStop(1,hue+"00");
    g.fillStyle=a;g.fillRect(x-s,y-s,2*s,2*s);
  }
  const m=new T.CanvasTexture(c);m.colorSpace=T.SRGBColorSpace;return m;
}
export function start(ctx,hive){
  const T=ctx.T,scene=new T.Scene(),hedge=thicket(T);
  scene.background=hedge;
  const sun=new T.DirectionalLight(0xffedce,1.84),rim=new T.DirectionalLight(0xfff4cf,1.32);
  sun.position.set(-4,6,5);rim.position.set(4,3,-3);
  scene.add(sun,rim,new T.HemisphereLight(0xfff6eb,0xe6985f,1.63));
  const model=hive.closeup(scene);
  function render(i,u,t,aim){
    const s=ease(u),d=2*s-1;
    model.draw(t,i,u);
    if(i===0){
      const [x,y,z]=brood;
      aim(x+.466,y+.38,z+.53,3.79,lerp(2.76,2.39,s),-.058+.151*s,.04+.021*d);
    }else if(i===1){
      const [x,y,z]=nectarFlower;
      aim(x-.277,y+.508+.125*cos(2*PI*u),z+.32,2.79,2.58-.35*sin(PI*u),.48-.27*s,.193+.041*sin(PI*u),30);
    }else{
      const [x,y,z]=store;
      if(i===2)aim(x-.209+.186*s,y+.275,z+.53,3.4,2.065+.09*sin(PI*u),.096-.216*s,.091-.087*s);
      if(i===3)aim(x,y+.14,z+.28,2.93,1.96-.126*s,-.114+.21*s,.11-.048*s);
      if(i===4)aim(x+.176*s,y+.093,z+.24,3.21,1.995+.65*s,.14-.25*s,.063+.038*s);
    }
  }
  function dispose(){model.dispose();hedge.dispose();scene.clear();}
  try{return cinema(ctx,{id:"honey",scene,durations:[8,8,9,9,8],render,dispose});}
  catch(e){dispose();throw e;}
}
