// A time-compressed story, not a reconstruction of a single prehistoric
// location. Changes of scene separate wild foods, sowing and herding.
import {rng,TAU} from "well-src/core/util.js";
import {cinema,ease} from "./film.mjs";
import {guide} from "./guide.mjs";
import {sunlight,clouds,shade,fence} from "./studio.mjs";
import {animal,animalShadow} from "./livestock.mjs";
import {ear,orchard,leaf} from "./crops.mjs";
const {PI,sin,cos,max}=Math;
const soil="#a16336",gold="#f5b834",cream="#fff0b0",earth="#9cb74b",sand="#ffd686";
function valley(kit){
  const {model,scatter,low,root}=kit,r=rng("The river valley");
  const drift=clouds(kit);
  model("River valley",b=>{
    b.box([0,-.278,1],[44,.552,38],earth);
    b.box([0,-.118,-3.63],[34,.271,3.832],"#54b6c0");
    for(let i=0;i<20;i++){
      const x=(i-10)*1.9;
      b.puff([x,-.56,-10-r()*5],[5,2.18+r()*3.191,3.964],["#739f52","#698d76","#9aba49"][i%3]);
      for(const z of [-5.812,-1.534])b.puff([x,.004,z],[1.232,.059,.391+r()*.423],"#acba52");
    }
    for(let i=0;i<51;i++){
      const x=(r()-.5)*24,z=i%2?-1.718:-5.572;
      const s=.11+r()*.227;
      b.puff([x,.049,z+(r()-.5)*.71],[s,.582*s,.859*s],i%4?"#887154":"#d5ab6d");
    }
    for(let j=0;j<157;j++){
      const x=(r()-.5)*22,z=r()*10-1.471;
      if(Math.abs(x)<3.41&&z<3.481)continue;
      b.face([[x-.074,0,z],[x+.062,0,z],[x+.083,.273,z]],j%2?"#667d22":"#b8cd41");
      b.face([[x-.034,0,z],[x+.105,0,z],[x-.134,.213,z+.16]],"#527b2b");
    }
  });
  scatter("Riverside trees",b=>orchard(b,false),[
    [-6.8,0,.14,1.2,.4],[5.68,0,-1.05,1.08,.591],[8.93,0,2.37,1.68,1.38],
    [-5.454,0,-7.66,.931,1.451],[5.55,0,-8.144,1.165,1.328],[1.711,0,-8.349,.825,.18],
    [10.59,0,-8.065,1.428,0],[-9.624,0,-6.761,1.57,.82]].slice(0,low?5:8));
  const glints=model("Flowing water",b=>{
    for(let i=0;i<74;i++)b.puff([(r()-.5)*24,.025,-2.218-r()*2.751],[.098+r()*.382,.009,.043],
      i%3?"#94e7d8":"#fff9d9");
  });
  const shoal=Array.from({length:3},(_,i)=>model("Fish",b=>{
    b.puff([0,0,0],[.291,.1,.108],i%2?"#3c6473":"#e98c30");
    b.face([[-.184,0,0],[-.364,.149,0],[-.346,-.078,0]],"#fd9559");
    b.puff([.156,.027,.083],.024,"#28202e");
  },[0,0,-2.3-i*.686],root));
  return t=>{
    drift(t);
    glints.position.x=.535*sin(.442*t);
    shoal.forEach((o,i)=>{const p=t*.97+i*1.574;
      o.position.x=(p%13)-6.5;o.position.y=.028+.341*max(0,sin(p*3.652))**5;
      o.rotation.z=.528*sin(p*7.304);o.rotation.y=.184*sin(p*8);
    });
  };
}
function grainJar(b){
  b.lathe([[0,0,soil],[.214,0,"#914428"],[.365,.345,"#c16c38"],[.246,.729,"#ed9351"],
    [.223,.744,"#9f5428"],[.232,.796,"#c26839"],[.278,.815,"#e89c5a"],[.222,.853,"#8c5134"],
    [.204,.786,"#703d28"],[0,.772,"#452519"]],23);
  for(let j=0;j<12;j++){
    const a=TAU*j/12;b.start([.343*sin(a),.433,.343*cos(a)],[0,a,0]);
    b.face([[-.063,0,.014],[0,.085,.002],[.063,0,.014],[0,-.081,.018]],cream);b.end();
  }
  for(let j=0;j<28;j++)b.puff([.162*sin(j*4.711),.851+.035*sin(j*7.1),.12*cos(j*2.4)],[.051,.043,.04],j%3?gold:cream);
}
function shelter(b){
  b.roll([0,.824,0],1.487,1.576,1.657,"#e1ab67",undefined,15);
  b.roll([0,2.012,0],.424,1.936,1.081,"#b17531",undefined,16);
  b.roll([0,2.452,0],.122,1.211,.784,"#eab54c",undefined,16);
  b.roll([0,2.795,0],.176,.136,.245,soil);
  for(let j=0;j<30;j++){
    b.start([0,0,0],[0,j*TAU/30,0]);
    b.face([[-.073,1.47,1.938],[.092,1.35+.118*sin(j),1.998],[0,2.11,1.159]],j%3?gold:"#bd833d");
    b.end();
  }
  b.pad([0,.637,1.541],[.764,1.264,.206],.093,"#442624");
  for(const x of [-.404,.404])b.roll([x,.698,1.577],.068,.079,1.396,"#654021",undefined,6);
  b.roll([0,1.28,1.644],.074,.078,1.107,"#744126",[0,0,PI/2],6);
}
function hunting(kit){
  const {model,group}=kit;
  const set=group("Gathering, fishing and hunting");
  const person=guide(kit,set,[-1.317,0,-.202],"gatherer",.918);
  person.root.rotation.y=.502;
  const deer=animal(kit,"deer",[1.726,0,-.595],.962,-.937,1.07,set);
  model("Wild berries and wooden spear",b=>{
    shade(b,-1.296,.017,-.145,.794,.448,"#6b6933",earth);
    animalShadow(b,1.709,.008,-.551,.927);
    b.roll([-1.928,1.088,.064],.022,.027,2.192,"#704529",[0,0,-.084]);
    b.roll([-1.818,2.193,.064],.006,.052,.226,"#403643",[0,0,.084],6);
    for(const [x,z] of [[-.561,.691],[2.861,.318],[-3.28,.039]]){
      b.start([x,0,z]);
      for(let i=0;i<14;i++){
        const a=i*2.4;
        leaf(b,[0,.062,0],a,.679,.163,.407+.272*sin(a),.241,"#337738","#7fa933",4,true);
        b.puff([.483*sin(a),.612+.234*sin(a),.51*cos(a)],.078,i%2?"#8f2351":"#e73841");
      }
      b.end();
    }
    b.roll([-.097,.163,1.276],.349,.26,.315,soil);
    for(let j=0;j<6;j++)b.roll([-.097,.031+.057*j,1.276],.281+.016*j,.275+.016*j,.027,sand);
    for(let j=0;j<22;j++)b.puff([-.097+.221*sin(j*2.24),.339+.022*cos(j*7),1.276+.18*cos(j*1.63)],.066,j%2?"#df3a38":"#992451");
  },[0,0,0],set);
  return {set,update(t,u){
    person.pose(t,{tilt:.233+.176*sin(t*3.01),nod:.124+.136*sin(t*3),reach:.619-.312*sin(t*3.01)});
    deer.update(t);deer.root.rotation.y=-1.189+.24*sin(u*5.26);
  }};
}
function sow(kit){
  const {group,model,low,scatter}=kit,root=group("Sow, tend, harvest");
  const person=guide(kit,root,[-1.351,0,-.165],"sower",1.03);
  person.root.rotation.y=.727;
  model("Soft earth",b=>{
    shade(b,-1.396,.016,-.149,.744,.435,"#725031",earth);
    for(let i=0;i<5;i++){
      const z=-1.054+.73*i;
      b.puff([1.116,.021,z],[2.011,.162,.368],i%2?"#9c5f36":"#af7144");
      for(let j=0;j<12;j++){
        const x=-.377+.253*j;
        b.puff([x,.137+.021*sin(j*2+i),z+.182*sin(i+j*15)],[.077,.081,.069],j%2?soil:"#bb7941");
      }
    }
  },[0,0,0],root);
  const seeds=Array.from({length:8},(_,i)=>model("Saved seed",b=>{
    b.puff([0,0,0],[.058,.038,.094],i%3?gold:cream);
  },[0,0,0],root));
  const rows=Array.from({length:5},(_,j)=>scatter("Ears of grain",ear,Array.from({length:low?6:9},(_,i)=>
    [-.39+i*(low?.561:.399),.105,-1.081+j*.73+.052*sin(i*43),.9+.152*cos(j*7+i),i*.722,0,.163*sin(i*7)]),root));
  return {root,update(t,u,harvest){
    const k=sin(t*2.14);
    person.pose(t,{tilt:harvest?.054:.327+.075*k,nod:.217+.16*k,yaw:.211*cos(t*1.64),reach:harvest?.51:.697+.219*k});
    seeds.forEach((p,i)=>{
      const v=ease((u-i*.069)*3.617);
      p.visible=!harvest&&v>.003;
      p.position.set(-.701+v*(.578+i*.28),1.19+.468*sin(v*PI)-.988*v,.267+v*(i%2===0?.195:.85));
      p.rotation.set(v*3+i*13,0,2.42*v);
    });
    rows.forEach((row,j)=>{
      const v=harvest?ease((u+.027-j*.075)*2.203):ease((u-.607-j*.062)*4)*.165;
      row.visible=v>.004;
      row.scale.set(.681+.392*v,v*(1.071+.015*j),.78+.302*v);
      row.rotation.z=.052*sin(t*2.36-j*.76)*v;
    });
  }};
}
function herd(kit){
  const {group,model}=kit;
  const set=group("Taking care of a herd");
  const animals=[animal(kit,"cow",[.949,0,-.463],1.086,-.604,3.51,set),
    animal(kit,"goat",[-1.065,0,.674],.681,.554,2.33,set),animal(kit,"goat",[2.601,0,.627],.742,-.426,.521,set)];
  const keeper=guide(kit,set,[-2.42,0,-.226],"gatherer");
  keeper.root.rotation.y=.557;
  model("A watering trough",b=>{
    fence(b,-3.429,3.695,.014,-1.389,.881,"#985930","#ca9a60");
    for(const a of animals){const p=a.root.position;animalShadow(b,p.x,.008,p.z,a.root.scale.x);}
    shade(b,-2.441,.016,-.19,.642,.38,"#716a31",earth);
    b.pad([.326,.217,1.356],[1.776,.454,.583],.092,soil);
    b.pad([.326,.433,1.356],[1.563,.08,.449],.036,"#70cdda");
    for(const s of [-1,1])b.box([.326+s*.65,.232,1.357],[.109,.434,.611],"#714526");
  },[0,0,0],set);
  return {set,update(t){
    keeper.pose(t,{yaw:.33*sin(t*1.321),nod:.16+.096*sin(t*2.4),reach:.399+.227*sin(t*2)});
    for(const a of animals)a.update(t);
  }};
}
function village(kit){
  const {group,model,scatter}=kit,root=group("Stored food and village life");
  const foreground=group("Jars",undefined,root);
  const huts=group("Dwellings",undefined,root);
  scatter("Woven roofs",shelter,[[0,0,-.442,.831,-.36],[-3.384,0,-.166,.771,.86],[3.221,0,.151,.831,-.611]],huts);
  scatter("Grain ready for later",grainJar,[[-.514,0,2.087,1.074,.71],[.457,0,2.071,.864,.81],[.064,0,1.515,1.184,1.12]],foreground);
  const grower=guide(kit,foreground,[-1.612,0,1.773],"sower",.946);
  const neighbour=guide(kit,foreground,[1.844,0,1.664],"gatherer",.888);
  model("Hearth and shade",b=>{
    for(const x of [-3.312,0,3.154])shade(b,x,.016,-.129,1.78,1.27,"#726431",earth);
    shade(b,0,.025,1.971,1.47,.717,"#745834",earth);
    for(const x of [-1.597,1.775])shade(b,x,.037,1.741,.616,.492,"#7c7334",earth);
  },[0,0,0],foreground);
  return {root,foreground,update(t,first){
    huts.position.z=first?-6.336:0;
    grower.root.rotation.y=.716;neighbour.root.rotation.y=-.75;
    grower.pose(t,{tilt:.082+.21*(.5+.5*cos(t*2)),work:.66,nod:.27+.188*sin(2*t)});
    neighbour.pose(t,{wave:.818*max(0,sin(t*.962)),yaw:.194*sin(t),nod:.066+.151*cos(t*2)});
  }};
}
export function start(ctx){
  const kit=sunlight(ctx,["#71c9eb","#c9effa","#ffdda0"],14);
  try{
    const wind=valley(kit),wild=hunting(kit),plants=sow(kit),pen=herd(kit),homes=village(kit);
    function render(i,u,t,aim){
      const s=ease(u);
      wind(t);
      wild.set.visible=i===0;
      plants.root.visible=i===1||i===2;
      pen.set.visible=i===3;
      homes.root.visible=i>0;homes.foreground.visible=i===4;
      if(i>0)homes.update(t,i!==4);
      if(i===0){wild.update(t,u);aim(.159,1.066,-.124,5.464,3.511-.56*s,-.39+.632*s,.344-.147*s,37);}
      if(i===1||i===2){
        plants.update(t,u,i===2);
        if(i===1)aim(-.266+.511*s,1.033-.083*s,.411,5.12-.449*s,3.263+.082*s,.338-.144*s,.313+.12*s,34);
        else aim(.535+.219*s,1.13+.091*s,.351,4.638+.294*s,3.547+.112*s,-.129+.537*s,.347-.18*s,37);
      }
      if(i===3){pen.update(t);aim(.062,1.127,.35,6.928,3.361+.256*s,-.169+.346*s,.223+.099*s,38);}
      if(i===4)aim(.011,1.103+.273*s,1.716,4.82+4.629*s,3.466+1.331*s,.396-.578*s,.268+.122*s,34);
    }
    return cinema(ctx,{id:"origins",scene:kit.scene,durations:[9,9,10,9,11],render,dispose:kit.dispose});
  }catch(e){kit.dispose();throw e;}
}
