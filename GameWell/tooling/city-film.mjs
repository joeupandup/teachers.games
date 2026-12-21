// A miniature apiary above a city street. The lesson follows one flight
// path in profile, then moves down to a drinking station at bee height.
import {rng,TAU} from "well-src/core/util.js";
import {sunlight,clouds,shade} from "./studio.mjs";
import {guide} from "./guide.mjs";
import {cinema,ease,lerp} from "./film.mjs";
import {apiaryCast} from "./colony.mjs";
import {makeFlower} from "./meadow.mjs";
const {PI,sin,cos,max,min}=Math;
const ink="#332538",roof="#426277",grain="#c98148",wood="#eca653",cream="#fff4ce";
const leaf="#75af56",teal="#288978",soil="#64422c",orange="#f18933";
const sides=[-1,1];
function neighbourhood(kit){
  const {root,model,low}=kit,r=rng("Six blocks south");
  model("Painted shopfronts and flats",b=>{
    const colours=["#cd7368","#dda35a","#6a91ad","#5fbaba","#bb84a6","#f9bc87","#e79a95"];
    for(let i=0;i<(low?26:38);i++){
      const a=TAU*i/(low?26:38),d=(i%2?10.8:15.2)+r()*1.8;
      const x=d*sin(a),z=d*cos(a);
      const top=-2.2+5.62*r()+(i%2?0:1.24);
      const c=colours[i%colours.length];
      b.start([x,top,z],[0,a,0]);
      b.box([0,-4.609,0],[2.63,9.214,2.94],c);
      b.box([0,0,0],[2.76,.16,3.012],cream);
      b.box([.44,.352,.231],[.98,.623,.96],roof);
      if(i%4===1){
        for(const s of sides)for(const j of sides)b.box([s*.39,.386,j*.39],[.11,.659,.11],roof);
        b.roll([0,1.111,0],.739,.735,1.019,"#bf7646",undefined,16);
        b.roll([0,1.773,0],.048,.791,.42,roof,undefined,16);
        for(const y of [.777,1.413])b.roll([0,y,0],.752,.753,.07,ink,undefined,16);
      }else if(i%3===1){
        b.roll([-.56,.831,-.112],.026,.042,1.74,roof);
        b.puff([-.56,1.747,-.112],.081,"#fb4b39");
      }
      for(const side of [-1,0,1]){
        b.start([0,0,0],[0,side*PI*.5,0]);
        const f=side===0?1.49:1.34;
        for(let j=0;j<(low?3:6);j++)for(let k=-1;k<=1;k++){
          const u=k*.757,v=-.689-j*1.065;
          b.box([u,v,-f],[.453,.658,.061],r()<.19?"#ffdc73":"#426184");
          b.box([u,v+.217,-f-.022],[.379,.123,.037],"#96cad6");
          b.box([u,v-.359,-f],[.571,.065,.147],cream);
        }
        b.end();
      }
      b.end();
    }
    b.box([0,-6.05,0],[37,.182,37],"#71677b");
    for(const s of sides){
      b.box([0,-5.897,8.1+s*.62],[20,.024,.107],"#fff4cc");
      for(let k=-6;k<7;k++)b.box([k*1.35,-5.891,s*6.1],[.801,.02,.077],cream);
    }
    for(let i=0;i<28;i++){
      const a=TAU*i/28,x=sin(a)*8,z=cos(a)*8;
      b.roll([x,-4.93,z],.087,.169,2.171,"#764132");
      b.puff([x,-3.472,z],[.89,1.14,.97],i%2?"#8bbf5d":"#69ab76");
      b.puff([x-.538,-3.817,z+.261],[.616,.713,.586],"#98c454");
    }
  });
  const cars=Array.from({length:3},(_,i)=>model("Street traffic",b=>{
    b.pad([0,.2,0],[1.34,.367,.66],.111,["#ef7450","#5db9d4","#ffc654"][i]);
    b.pad([-.04,.416,0],[.916,.354,.58],.137,roof);
    for(const s of sides)for(const u of sides)b.roll([s*.38,.12,u*.3],.137,.137,.115,ink,[PI/2,0,0]);
  },[0,-5.84,6+i*.78],root));
  const wind=clouds(kit);
  return t=>{wind(t);cars.forEach((car,i)=>{car.position.x=((t*(1.45+i*.21)+7.73*i)%19-9.5)*(i%2?1:-1);});};
}
function deck(kit){
  const {model}=kit;
  model("Sunlit terrace",b=>{
    b.box([0,-3.126,0],[11.98,6.081,8.03],"#d58867");
    for(let i=0;i<23;i++){
      b.box([0,-.059,-3.848+i*.353],[12,.111,.34],["#d39965","#dc9f71","#e7ae78","#da9860"][i%4]);
      for(let j=0;j<3;j++)b.box([-4+i%4*.68+j*3.37,-.002,-3.848+i*.353],[.023,.003,.34],"#a8714f");
    }
    for(const s of [-1,0,1]){
      b.start([0,0,0],[0,s*PI*.5,0]);
      const len=s?8.2:12,x=s?-5.844:-3.84;
      b.box([0,.262,x],[len,.543,.324],"#e6926e");
      b.box([0,.538,x],[len+.06,.093,.384],cream);
      b.box([0,.977,x],[len,.074,.091],roof);
      for(let j=0;j<=16;j++)b.box([(j/16-.5)*len,.761,x],[.068,.49,.069],roof);
      b.end();
    }
    shade(b,-1.38,.008,-.44,.74,.437,"#814633","#c88956");
    shade(b,.321,.008,-1,1.284,1.102,"#764536","#c88956");
    for(const [x,z,h] of [[-4.84,-2,1.8],[4.289,-1.76,2.41],[-3.961,-2.91,1.164],[4.941,-.613,1.52]]){
      b.start([x,0,z]);
      shade(b,0,.008,0,.76,.536,"#884936","#c88956");
      b.roll([0,.335,0],.441,.315,.627,"#c25742",undefined,16);
      b.roll([0,.644,0],.493,.485,.133,"#ff9154",undefined,16);
      b.roll([0,.719,0],.427,.414,.047,soil,undefined,16);
      b.roll([0,.793,0],.057,.094,h*.632,"#8a5535");
      b.puff([0,h*.81+.446,0],[.645,h*.416,.655],leaf);
      b.puff([-.29,h*.735+.436,.201],[.566,h*.343,.576],"#55a269");
      for(let i=0;i<9;i++)b.puff([.59*sin(i*2.39),h*.81+.45+.33*cos(i),.59*cos(i*2.39)],.133,orange);
      b.end();
    }
  });
}
function broodBox(kit){
  const {model,root,paint}=kit;
  model("Garden hive",b=>{
    for(const s of sides)for(const t of sides)b.pad([s*.534,.29,t*.49],[.159,.571,.176],.028,grain);
    b.pad([0,.524,0],[1.667,.15,1.566],.055,"#8d502a");
    b.pad([0,.598,.666],[1.676,.063,.69],.02,"#ffc16a");
    for(let j=0;j<3;j++){
      const y=.808+j*.372;
      b.pad([0,y,0],[1.408,.357,1.329],.041,["#ffb732","#ffd55f","#e89338"][j]);
      b.pad([0,y-.138,0],[1.418,.051,1.343],.015,wood);
      for(const s of sides){
        for(let k=0;k<3;k++)b.box([s*.656,y-.106+k*.104,0],[.128,.077,1.366],j%2?wood:"#ffdb75");
        b.pad([s*.713,y+.021,0],[.04,.082,.574],.021,grain);
        b.pad([s*.722,y+.061,0],[.065,.048,.605],.022,cream);
      }
    }
    b.pad([0,.671,.675],[.937,.081,.045],.014,ink);
    b.pad([0,1.797,0],[1.578,.147,1.468],.045,cream);
    b.pad([0,1.914,0],[1.742,.165,1.626],.051,roof);
    b.pad([0,2.006,0],[1.729,.048,1.637],.023,"#74b8c9");
    b.roll([0,1.245,.692],.281,.281,.067,grain,[PI/2,0,0],6);
    b.roll([0,1.245,.729],.246,.246,.043,cream,[PI/2,0,0],6);
    for(const s of sides)b.puff([s*.072,1.31,.768],[.052,.1,.021],"#91cfe5",[0,0,-s*.47]);
    b.puff([0,1.217,.774],[.142,.073,.054],ink);
    for(const s of sides)b.roll([s*.049,1.217,.774],.079,.079,.051,"#ffc245",[0,0,PI/2]);
  },[.342,0,-1.12],root,paint,1);
}
function barrier(kit){
  return kit.model("Tall flight screen",b=>{
    for(let i=0;i<=17;i++){
      const x=-1.34+i*.227;
      b.pad([x,1.171,0],[.221,2.34,.083],.037,i%2?"#bb673c":"#d87c45");
      b.pad([x,2.242,.027],[.237,.103,.155],.026,"#edac5e");
    }
    for(const i of [-1,1])b.box([.606,1.179+i*.761,-.102],[4.151,.127,.147],"#9f5433");
    for(const i of [-1.42,.56,2.563]){
      b.box([i,1.189,.062],[.143,2.377,.168],grain);
      b.roll([i,2.428,.062],.028,.156,.142,cream,[0,PI/4,0],4);
    }
  },[0,0,2.939]);
}
function planting(kit){
  const {model,root,paint,low,scatter}=kit;
  const seeds=rng("A roof full of nectar"),species=Array.from({length:6},()=>[]);
  const plant=(x,z,len,w,h)=>{
    model("Flower box",b=>{
      shade(b,0,.006,0,len*.664,w*.679,"#7a4a29","#cb9060");
      b.pad([0,h*.467,0],[len,h*.916,w],.068,"#bd5942");
      b.pad([0,h*.958,0],[len+.094,h*.173,w+.111],.049,"#f98250");
      b.pad([0,h*1.037,0],[len-.086,.057,w-.055],.038,soil);
      for(let s=-1;s<=1;s+=2)b.box([s*(len*.5-.121),h*.464,0],[.093,h*.877,w+.043],"#df774c");
      for(let j=0;j<Math.floor(len*6);j++)
        b.puff([seeds()*len-len*.5,h*1.029,seeds()*.33-.165],[.217,.105,.23],j%2?leaf:"#508c40");
    },[x,0,z]);
    for(let j=0;j<len*(low?5:9);j++){
      const a=seeds(),b=seeds(),r=.315+.655*seeds();
      species[j%6].push([x+(a-.5)*(len-.119),h*1.021,z+(b-.5)*w*.881,r,seeds()*TAU,.125*b,(seeds()-.5)*.54]);
    }
  };
  plant(-3.25,1.175,3.614,.947,.531);plant(2.98,-2.3,2.718,.83,.747);
  plant(-1.59,-2.71,2.45,.72,.65);plant(4.32,2.923,1.86,1.328,.614);
  species.forEach((items,i)=>scatter("Seasonal flowers",makeFlower(kit.T,i),items));
  const positions=[[-4.15,1.56,1.151,0],[-3.18,1.723,1.268,2],[-2.29,1.574,1.171,1]];
  const flowers=positions.map(([x,y,h,k])=>model("A flower opens",makeFlower(kit.T,k,true),[x,.6,y],root,paint));
  function bloom(active,u,t){
    flowers.forEach((flower,i)=>{
      const f=active?ease((u+.145-i*.245)*3.126):.59;
      flower.scale.setScalar(positions[i][2]*(.097+f*.903));
      flower.rotation.set(.189+.036*sin(t*2+i),.188+i*.21,.119*cos(t*1.713+i)-.092);
    });
  }
  return bloom;
}
function fountain(kit){
  const {T,model,group,own}=kit;
  const water=group("The drinking station",[2.47,0,.797]);
  model("Terracotta saucer",b=>{
    shade(b,0,.017,0,1,.886,"#7c4227","#c28554");
    b.roll([0,.222,0],.296,.577,.401,grain,undefined,24);
    b.roll([0,.451,0],.808,.329,.152,"#de7048",undefined,36);
    b.roll([0,.546,0],.853,.774,.142,"#fd995d",undefined,48);
    b.roll([0,.593,0],.875,.875,.114,"#b7593f",undefined,48);
    b.roll([0,.625,0],.824,.796,.074,"#ffa87a",undefined,48);
    b.roll([0,.661,0],.765,.735,.035,"#4ab8bc",undefined,48);
    b.roll([0,.677,0],.748,.74,.014,"#76dceb",undefined,48);
    for(let j=0;j<36;j++){
      const a=j*TAU/36;
      b.start([.875*sin(a),.58,.875*cos(a)],[0,a,0]);
      b.puff([0,0,0],[.028,.031,.018],cream);b.end();
    }
    for(let j=0;j<5;j++)b.puff([.35-j*.12,.689,.423+.091*sin(j)],[.053,.004,.017],"#e7ffff");
  },[0,0,0],water);
  const corks=[[-.19,.089],[.379,-.275],[-.39,-.373]].map(([x,z],i)=>{
    const roll=group("Floating cork",[x,.698,z],water);
    roll.rotation.y=i*2.382+.18;
    model("Cork grain",b=>{
      b.roll([0,0,0],.089,.096,.31,"#c37a38",[0,0,PI/2],16);
      b.roll([0,0,0],.092,.098,.283,"#fdc375",[0,0,PI/2],16);
      for(const s of sides)b.roll([s*.16,0,0],.074,.074,.021,"#ffcd97",[0,0,PI/2],16);
      for(let k=0;k<6;k++)b.puff([-.109+k*.046,.087,.029*sin(k)],[.011,.008,.009],grain);
    },[0,0,0],roll);
    return roll;
  });
  const rings=Array.from({length:2},()=>model("Ripples",new T.RingGeometry(.981,1,48),
    [-.19,.687,.089],water,own(new T.MeshBasicMaterial({side:T.DoubleSide,transparent:true,
      opacity:.73,color:0xd0ffff,toneMapped:false,depthWrite:false}))));
  function ripple(t){
    corks.forEach((o,i)=>{o.position.y=.704+.012*sin(t*3+i);o.rotation.z=.058*cos(t*2+i);});
    rings.forEach((o,i)=>{
      const a=(t*.591+.5*i)%1;
      o.rotation.x=-PI/2;o.scale.setScalar(.132+.382*a);o.material.opacity=sin(PI*a)*.893;
    });
  }
  return {ripple,water};
}
function paperwork(kit){
  const {model,group}=kit,clip=group("Neighbourhood plan",[.193,1.296,.511]);
  clip.rotation.x=-.133;
  model("Bee club checklist",b=>{
    b.pad([0,0,0],[1.654,1.517,.092],.081,"#217476");
    b.pad([0,0,.053],[1.498,1.393,.038],.053,"#fffae6");
    b.pad([0,.681,.084],[.597,.185,.063],.038,roof);
    b.pad([0,.742,.109],[.215,.126,.063],.062,"#8dbcc7");
    for(let i=0;i<3;i++){
      const y=.365-.4*i;
      b.pad([.467,y,.085],[.262,.263,.038],.038,"#9fd6c2");
      b.pad([.467,y,.102],[.214,.214,.036],.037,"#fcf9e6");
      b.pad([-.047,y+.046,.084],[.485,.051,.023],.028,i===2?grain:"#bfb0a0");
      b.pad([-.123,y-.036,.084],[.337,.042,.022],.02,i===2?wood:"#d7ccb5");
    }
    for(const j of [-1,0,1])b.roll([-.507+j*.085,.356,.102],.01,.031,.137,teal);
    b.box([-.505,.273,.108],[.281,.031,.031],teal);
    b.roll([-.508,.452,.109],.019,.154,.095,teal,[0,PI/4,0],4);
    b.roll([-.51,-.024,.139],.093,.093,.04,"#f69f22",[PI/2,0,0],16);
    for(const s of sides)b.box([-.51+s*.052,-.126,.111],[.044,.108,.027],"#ee6837",[0,0,s*.55]);
    for(const s of sides){
      b.puff([-.51+s*.063,-.412,.14],.049,s>0?teal:grain);
      b.puff([-.51+s*.063,-.521,.14],[.068,.048,.03],s>0?teal:grain);
    }
    b.box([0,-1.128,-.048],[.112,.819,.086],wood);
  },[0,0,0],clip);
  const ticks=[0,1,2].map(i=>model("Done",b=>b.line([[-.109,0,0],[-.03,-.078,0],[.145,.136,0]],.034,"#178455",7),
    [.467,.365-.4*i,.165],clip));
  const pencil=model("Carpenter’s pencil",b=>{
    b.roll([0,.366,0],.044,.046,.576,"#ffa32f",undefined,6);
    b.roll([0,.067,0],.046,0,.123,"#f0bf84",undefined,6);
    b.roll([0,.022,0],.019,0,.047,ink);b.roll([0,.669,0],.046,.046,.039,roof);
    b.roll([0,.718,0],.043,.043,.064,"#f88f76");
  },[.24,.015,.19],clip);
  pencil.rotation.set(.791,.1,-.947);
  function animate(i,u,t){
    clip.visible=i===1||i===5;
    const last=i===5;
    clip.position.set(last?-1.012:.193,last?1.166:1.296,last?.601:.511);
    clip.rotation.set(last?-.477:-.115,last?.318:-.162+.24*u,.015*cos(t*2));
    clip.scale.setScalar(last?.59:1);
    pencil.visible=last;
    pencil.position.set(-.241+.432*((u*6)%1),.394-.4*Math.floor(u*2.99)+.013*cos(59*t),.129);
    ticks.forEach((o,j)=>o.scale.setScalar(.0001+ease((u*3-.275-j)*2.88)));
  }
  return animate;
}
export function start(ctx){
  const kit=sunlight(ctx,["#58c2eb","#b9e9f6","#fff5d6"],13);
  const {T,scene,own,low}=kit;
  try{
    const town=neighbourhood(kit);
    deck(kit);broodBox(kit);
    const screen=barrier(kit),bloom=planting(kit),tap=fountain(kit);
    const mentor=guide(kit,scene,[-1.364,0,-.459]);
    const list=paperwork(kit);
    const flight=apiaryCast(T,scene,own,low,21);
    function render(i,u,t,aim){
      const f=ease(u);
      town(t);bloom(i===4,u,t);tap.ripple(t);list(i,u,t);
      screen.visible=i===2;tap.water.visible=i!==2;
      mentor.root.visible=[0,1,5].includes(i);
      mentor.root.rotation.y=i===1?.395:i===5?.459:.18;
      mentor.pose(t,{wave:i===0?ease(u*4)*ease((.729-u)*4):0,
        nod:i===5?.286+.13*sin(t*3.12):i===1?.125:.073*cos(t*3),
        yaw:i===5?.275*sin(t*1.411):i===1?.295:.229*cos(t*1.454),tilt:i===5?.151:0,
        reach:i===1?.64+.29*sin(t*2.14):0,work:i===5?.622+.153*sin(t*3.93):0});
      flight.begin();
      const n=low?8:14;
      // Start in the entrance, climb before reaching the screen, disperse
      // above the pavement. Reverse each alternate trip for incoming bees.
      if(i!==1&&i!==4)for(let j=0;j<n;j++){
        let v=(t*(.142+(j%4)*.031)+j*.638)%1;
        const back=j%3===2;
        if(back)v=1-v;
        const x=.34+.185*sin(18*v+j)+sin(j*2.767)*v*1.277;
        const y=.707+ease(v*1.69)*(2.17+.37*sin(j*5))+.37*v+.12*sin(v*17);
        const z=-.476+v*5.55;
        if(i===3&&x>1.135)continue;
        flight.bee(j%3?"bee":"pollen",x,y,z,(i===2?.185:.108)*(.853+.35*Math.abs(cos(j))),
          (back?PI:0)+.18*sin(j*9+v*23),(back?.48:-.48)*sin(PI*v),.152*sin(j+v*25),t,.87,j);
      }
      if(i===3){
        const settle=ease(u*3.02)*ease((1-u)*4.263);
        const x=2.211-.389*(1-settle)+.253*ease((u-.779)*4.521);
        const y=.933+.615*(1-settle)+.013*sin(t*3);
        flight.bee("hero",x,y,.899+.021*cos(t*2.113),.326,1.23-.163*cos(t*1.2),.29+.075*settle,.057*sin(t*4),t,1-.832*settle,4);
      }
      if(i===4||i===0){
        for(let j=0;j<4;j++){
          const a=t*.75+j*2.411;
          const v=i===4?ease((u-.181)*2.72):.8;
          flight.bee(j===0?"hero":"bee",-4.21+v*1.939+.673*sin(a),1.998+.309*cos(2*a)+.149*j,
            2.154+.202*cos(a),j===0?.334:.186,1.35*cos(a),.15+.192*sin(3*a),.19*sin(a*3),t,.99,j);
        }
      }
      flight.end();
      if(i===0)aim(-.416,1.413,-.508,5.14,lerp(4.222,3.467,f),-.036+.222*f,.18-.096*f,38);
      if(i===1)aim(-.363,1.374,.437,3.31,2.251,-.08+.14*f,.02);
      if(i===2)aim(.271,1.733,1.495,7.091,4.063,1.098+.292*f,.287+.137*f,36);
      if(i===3)aim(2.442,.948,.819,1.991,1.654-.431*sin(PI*u),.42-.297*f,.448+.142*sin(PI*u),26);
      if(i===4)aim(-3.531+.727*f,1.398,1.391,3.403,2.116,-.36+.551*f,.26-.199*f,31);
      if(i===5)aim(-.547,1.366,-.419,4.622,3.091+.606*f,.259-.479*f,.273-.156*f,37);
    }
    return cinema(ctx,{id:"city",scene,durations:[9,9,8,8,8,9],render,dispose:kit.dispose});
  }catch(e){kit.dispose();throw e;}
}
