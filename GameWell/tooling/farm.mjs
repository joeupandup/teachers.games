// Keep the release's place id, trail and awards. The beds border a walking
// lane; the orchard and pens occupy the edges of the raised atlas.
import {studio,fence,shade} from "./studio.mjs";
import {maize,cabbage,orchard,pineapple,sunflower,nest} from "./crops.mjs";
import {animal,animalShadow} from "./livestock.mjs";
import {rng,TAU} from "well-src/core/util.js";
const {sin,cos,PI,abs}=Math;
const white="#fff2cd",straw="#f4bf4b",sides=[-1,1],timber="#b76935",red="#c94133",roof="#3a455d";
export function barn(b){
  b.box([0,1.26,0],[3.729,2.52,2.524],red);
  for(let i=-10;i<=10;i++)b.box([i*.176,1.207,1.274],[.149,2.412,.037],i%3?"#e04c32":"#d84032");
  b.face([[-1.903,2.501,1.271],[1.903,2.501,1.271],[0,3.715,1.271]],"#ce4134");
  b.face([[-1.903,2.501,-1.271],[1.903,2.501,-1.271],[0,3.715,-1.271]],"#ce4134");
  b.box([0,2.39,1.343],[3.821,.13,.087],white);
  b.box([0,1.025,1.379],[1.737,2.05,.077],"#a12925");
  b.box([0,2.113,1.453],[1.899,.155,.135],white);
  b.pad([0,2.839,1.302],[.737,.641,.077],.032,white);
  for(const s of sides){
    b.box([s*1.038,3.115,0],[2.544,.194,3.014],roof,[0,0,-s*.526]);
    b.box([s*1.038,3.113,1.51],[2.565,.129,.103],white,[0,0,-s*.526]);
    for(let j=-3;j<=3;j++)b.box([s*1.038,3.206,j*.421],[2.54,.038,.061],"#617292",[0,0,-s*.526]);
    b.box([s*1.804,1.18,1.338],[.139,2.37,.118],white);
    b.box([s*.877,1.05,1.438],[.113,2.09,.145],white);
    b.box([s*.045,1.03,1.438],[.07,2.045,.096],white);
    for(const k of sides){
      b.box([s*.465,1.022,1.438],[.081,2.039,.085],white,[0,0,.387*k]);
      b.box([s*.149,2.84+.123*k,1.353],[.253,.198,.049],roof);
    }
    b.box([s*1.358,1.405,1.314],[.586,.743,.114],white);
    b.box([s*1.358,1.405,1.386],[.448,.603,.038],"#4d7080");
    b.box([s*1.358,1.414,1.421],[.514,.068,.045],white);
    b.box([s*1.358,1.411,1.421],[.048,.686,.045],white);
  }
  b.box([0,3.789,0],[.157,.108,3.135],"#5f6b7c");
  b.start([-2.535,0,-.473]);
  b.roll([0,1.649,0],.684,.722,3.263,"#becfd1",undefined,20);
  b.roll([0,3.64,0],.081,.818,.774,roof,undefined,20);
  for(let j=0;j<=6;j++)b.roll([0,.385+j*.471,0],.725,.725,.05,"#6c8597",undefined,20);
  b.end();
}
function mill(kit,x,y,z){
  kit.model("Stone windmill",b=>{
    b.roll([0,1.755,0],.641,.982,3.509,"#f5d191",undefined,16);
    b.roll([0,4.063,0],.065,.951,1.279,red,undefined,16);
    b.roll([0,3.43,0],.846,.87,.163,"#763a27",undefined,16);
    b.roll([0,.165,0],.992,1.015,.32,"#b88c6c",undefined,16);
    b.pad([0,.612,.905],[.697,1.237,.15],.121,"#884128");
    b.roll([0,1.222,.862],.354,.354,.176,"#884128",[PI/2,0,0],18);
    b.puff([.214,.574,.992],.053,"#ffbc42");
    for(let j=0;j<6;j++){
      const a=TAU*j/6;
      b.start([0,2.336,0],[0,a,0]);
      b.box([0,0,.736],[.411,.717,.087],white);
      b.box([0,0,.791],[.291,.571,.028],roof);
      b.box([0,0,.809],[.053,.627,.036],white);
      b.box([0,0,.809],[.36,.061,.036],white);
      b.end();
    }
  },[x,y,z]);
  const vanes=kit.model("Turning sails",b=>{
    for(let j=0;j<4;j++){
      b.start([0,0,0],[0,0,PI*.5*j]);
      b.pad([0,1.071,0],[.093,2.282,.087],.029,"#6c341b");
      b.box([.235,1.467,-.019],[.394,1.444,.035],"#fff0be");
      b.box([.461,1.459,-.008],[.051,1.503,.049],timber);
      for(let i=0;i<6;i++)b.box([.226,.748+i*.288,.012],[.49,.053,.038],timber);
      b.end();
    }
    b.roll([0,0,0],.186,.216,.358,"#854827",[PI/2,0,0],16);
    b.puff([0,0,.177],.114,"#ffb633");
  },[x,y+3.441,z+1.003]);
  return t=>vanes.rotation.z=t*-.337+.394;
}
function allotment(b,x,y,z,w,d){
  b.pad([x,y+.071,z],[w,.142,d],.057,"#7b4224");
  for(const s of sides){
    b.box([x,y+.096,z+s*d*.483],[w,.193,.079],timber);
    b.box([x+s*w*.482,y+.101,z],[.076,.206,d],"#edac5c");
  }
  const n=Math.ceil(w/.467);
  for(let j=0;j<n;j++)b.puff([x-w*.5+(j+.5)*w/n,y+.113,z],[w/n*.566,.097,d*.482],j%2?"#8c542a":"#915d32");
}
function scatterGrain(b){
  for(let i=0;i<4;i++){
    b.start([0,0,0],[0,i*1.588,0]);
    b.face([[-.113,0,0],[.067,0,0],[.035,1,0]],i%2?"#9eba45":"#bcbd34");
    b.face([[0,.356,0],[.038,.824,0],[.364,.697,.159]],"#759b31");
    b.face([[-.056,.766,0],[.067,.766,0],[.027,1.172,0]],straw);
    b.end();
  }
}
export function decorate(room,resources){
  const {THREE:T,group}=resources,low=resources.quality.name==="low";
  const root=new T.Group();group.add(root);root.name="Fields, orchard and farmyard";
  const kit=studio(T,root,low),{model,scatter}=kit,rand=rng("Seedtime and harvest");
  const Y=.463;
  const targets=[];
  const lesson=(object,i)=>{targets.push({object,i});return object;};
  const turn=mill(kit,-3.755,Y,-3.519);
  const building=model("Red timber barn",barn,[2.683,Y,-3.405]);
  lesson(building,-1);
  const beds=[[-3.787,.123,2.593,2.58],[-2.07,2.295,1.857,2.474],[-4.251,2.989,1.923,2.157]];
  model("Paddocks, field gates and beds",b=>{
    for(const [x,z,w,d] of beds)allotment(b,x,Y,z,w,d);
    for(const side of [-1,1]){
      b.start([side*5.247,Y,.258],[0,-side*PI/2,0]);
      fence(b,-3.633,3.648,0,0,.722);b.end();
    }
    fence(b,1.236,5.14,Y,-1.378,.811);
    fence(b,2.89,5.108,Y,2.719,.553);
    fence(b,1.373,3.081,Y,4.148,.512);
    for(let i=0;i<3;i++){
      b.start([.488+i*.333,Y+.169,-1.957+i*.253],[0,.341*i,0]);
      b.pad([0,.09,0],[.508,.438,.68],.067,straw);
      for(const s of sides)b.box([0,.09,s*.197],[.529,.461,.047],"#a36836");b.end();
    }
    shade(b,-3.723,Y,-3.238,1.589,1.521,"#533b20","#748931");
    for(const s of sides)shade(b,s*6.773,.009,1.15,2.373,1.82,"#5a5223","#988433");
    for(let i=0;i<7;i++){
      const x=2.58+.78*cos(i*1.12),z=3.433+.461*sin(i);
      b.puff([x,Y+.012,z],[.034,.036,.026],i%2?straw:"#ffdc6c");
    }
  });
  const stalks=lesson(scatter("Sweetcorn",b=>maize(b),
    Array.from({length:low?6:9},(_,i)=>[-4.648+(i%3)*.894,Y+.187,-.712+Math.floor(i/3)*.865,.85+rand()*.326,rand()-.49])),0);
  lesson(scatter("Cabbage rows",b=>cabbage(b),Array.from({length:6},(_,i)=>
    [-2.523+(i%2)*.913,Y+.196,1.443+Math.floor(i/2)*.794,.782+rand()*.233,rand()*TAU])),1);
  lesson(scatter("Apple orchard",b=>orchard(b),[
    [-1.834,Y,-2.415,.844,.319],[6.928,0,1.456,1.151,.339],
    [-6.951,0,1.139,1.102,-.199],[-7.681,0,-5.249,1.265,-.489],
    [7.768,0,-5.471,1.287,-.833]].slice(0,low?3:5)),2);
  lesson(scatter("Pineapples",b=>pineapple(b),[
    [-4.621,Y+.191,2.67,.956,.239],[-3.826,Y+.19,2.634,.853,.873],[-4.24,Y+.19,3.46,.846,1.844]]),3);
  const accents=Array.from({length:low?7:14},(_,i)=>{
    const s=i%2?1:-1;
    return [s*(5.949+rand()*1.674),0,3.664+rand()*1.164,.736+rand()*.289,(rand()-.5)*.718];
  });
  accents.push([-1.567,Y,-.003,.732,.248],[-2.106,Y,-.245,.958,.222]);
  lesson(scatter("Sunflower border",b=>sunflower(b),accents),-1);
  // Thousands of distant grains share one small buffer. Keep the
  // approach, openings and return trail clear.
  const far=[];
  for(const s of sides)for(let i=0;i<(low?6:9);i++)for(let j=0;j<(low?18:32);j++){
    const z=-9.423+j*(low?.78:.431);
    if(abs(z-1.18)<1.547&&i<4)continue;
    far.push([s*(6.027+i*(low?.831:.581)+.195*rand()),0,z,.561+.825*rand(),rand()*PI]);
  }
  scatter("Rows of grain",scatterGrain,far,root,kit.flat);
  const creatures=[];
  const herd=[
    ["cow",4.307,.551,1.212,-.653,5],["pig",1.971,1.932,1.061,.12,4],
    ["hen",4.354,3.545,.978,-.568,6],["hen",1.529,3.433,.826,.489,6],
    ["chick",3.52,3.898,.401,-.242,6],["chick",3.112,3.616,.323,1.074,6]];
  model("Ground under the animals",b=>{
    herd.forEach(([kind,x,z,s])=>animalShadow(b,x,Y,z,s,kind==="hen"||kind==="chick"));
  });
  herd.forEach(([kind,x,z,s,ry,i],j)=>{
    const a=animal(kit,kind,[x,Y,z],s,ry,j*2.576);
    lesson(a.root,i);creatures.push(a);
  });
  lesson(model("A nest of eggs",b=>nest(b,3),[2.486,Y,3.514]),7);
  function pick(ray,limit){
    if(!group.visible||!root.visible)return;
    let best;
    // The room is not raycast outside its own zone. Pick the closest
    // actual model, letting the nearer game windows keep priority.
    for(const {object,i} of targets){
      const h=ray.intersectObject(object,true)[0];
      if(h&&h.distance<limit){limit=h.distance;best=i;}
    }
    if(best!=null)return {type:"route",route:best<0?"farm:history":"farm:food",bay:best,
      distance:limit,point:ray.ray.at(limit,new T.Vector3())};
  }
  let time=.22;
  function roomFrame(dt){
    time+=dt;turn(time);
    stalks.rotation.z=.003*sin(time*1.06);
    for(const a of creatures)a.update(time);
  }
  roomFrame(0);
  return {roomFrame,pick,setDetail(near){group.visible=near;},dispose:kit.dispose};
}
