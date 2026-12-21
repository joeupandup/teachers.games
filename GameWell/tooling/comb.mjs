// A section through the rear of a wooden observation hive. Its brood
// and honey cells occupy different parts of the same continuous comb.
import {forms} from "well-src/world/forms.js";
import {rng,TAU} from "well-src/core/util.js";
const {sin,cos,sqrt,PI,abs,max,min}=Math;
const R=.336,S=R*sqrt(3),H=3.05,F=-2.92;
export const brood=[-2*S,H,F], store=[3*S,H+R*3,F];
const cream="#ffebb0",gold="#ffbe36",dark="#623117";
const clamp=n=>max(0,min(1,n));
function soft(t){const x=clamp(t);return x*x*(3-2*x);}
export function observationHive(T,root,own,low){
  const rng1=rng("Basswood and beeswax");
  const timber=forms(T,true,true), wax=forms(T,true,true), pools=forms(T,true,true),haze=forms(T,true,true);
  const two={side:T.DoubleSide,toneMapped:false};
  const wall=own(new T.MeshBasicMaterial({...two,vertexColors:true}));
  const brass=own(new T.MeshPhongMaterial({...two,vertexColors:true,shininess:64,
    specular:0xffd289,emissive:0x351400}));
  const holder=own(new T.MeshLambertMaterial({...two,vertexColors:true,emissive:0x30170a}));
  function model(name,g,m){
    const o=new T.Mesh(own(g),m);o.name=name;root.add(o);return o;
  }
  const beam=(p,size,c,angle)=>{
    timber.pad(p,size,.061,c,angle);
    const vert=size[1]>size[0];
    timber.start(p,angle);
    const count=low?3:6;
    for(let i=0;i<count;i++){
      const u=rng1()*.62-.31;
      let a,b;
      for(let j=0;j<=9;j++){
        const v=(j/9-.5)*.93,off=u+.025*sin(20*v+i)+.025*cos(15*v-6*i);
        const pos=d=>[(vert?off+d:v)*size[0],(vert?v:off+d)*size[1],size[2]*.5+.002];
        const p=pos(0),q=pos(.006+.006*sin(j*.47)**2);
        if(j)timber.face([a,b,q,p],i%2?"#a65223":"#e8903d");
        a=p;b=q;
      }
    }
    timber.end();
  };
  // A pitched rain roof, wood grain, pegs and an open landing board.
  timber.box([0,3,-3.57],[7.87,4.88,.31],"#502816");
  timber.face([[-4.25,5.42,-3.18],[4.25,5.42,-3.18],[0,6.69,-3.18]],["#d47327","#f9af3a","#fece64"]);
  for(const s of [-1,1]){
    beam([3.94*s,2.99,-3.28],[.43,5.1,.91],"#e5903d");
    beam([s*3.36,.658,-3.35],[.48,.52,1.04],"#93542d");
    beam([2.13*s,6.11,-3.34],[4.59,.238,1.69],"#8e4526",[0,0,-.283*s]);
    beam([2.13*s,6.218,-3.35],[4.56,.163,1.78],"#e6762e",[0,0,-.283*s]);
    for(const y of [.94,5.16]){
      timber.roll([s*3.95,y,-2.809],.074,.079,.04,"#7e4126",[PI/2,0,0],12);
      timber.roll([s*3.95,y,-2.78],.041,.046,.023,"#ffbc67",[PI/2,0,0],8);
    }
  }
  beam([0,5.52,-3.209],[8.21,.317,.89],"#ffbd57");
  beam([0,.828,-3.37],[7.98,.384,1.018],"#b76a30");
  beam([0,.758,-2.92],[8.31,.167,1.36],"#f7aa4a");
  timber.pad([0,.953,-2.861],[2.3,.199,.082],.06,"#422332");
  timber.pad([0,.825,-2.622],[2.682,.112,1.234],.045,"#efa950");
  timber.roll([0,5.982,-3.12],.261,.261,.19,dark,[PI/2,0,0],18);
  timber.roll([0,5.982,-3.014],.205,.205,.042,"#39202a",[PI/2,0,0],18);

  const ring=(x,y,r,z)=>Array.from({length:6},(_,j)=>[x+sin(TAU*j/6)*r,y+cos(TAU*j/6)*r,z]);
  function fillet(b,A,B,ca,cb){
    for(let i=0;i<6;i++){
      const a=A[i],c=A[(i+1)%6],d=B[(i+1)%6],e=B[i];
      b.face([a,c,d,e],[ca,ca,cb,cb]);
    }
  }
  function fill(b,x,y,r,z,inner,edge){
    const rim=ring(x,y,r,z);
    for(let i=0;i<6;i++)b.face([[x,y,z+.015],rim[(i+1)%6],rim[i]],[inner,edge,edge]);
  }
  function bead(b,x,y,z,u){
    b.puff([x-.131*u,y+.134*u,z+.011],[.069*u,.017*u,.013*u],"#fff8c9",[0,0,.505]);
    b.puff([x-.202*u,y+.066*u,z+.01],.014*u,"#fff7bf");
  }
  for(let i=-4;i<=4;i++)for(let j=-6;j<=(i%2?5:6);j++){
    const x=(j+(i%2?.5:0))*S,y=H+i*1.5*R,z=F+.048*rng1();
    const queen=i===0&&j===-2, target=i===2&&j===3;
    const nursery=((x+1.07)**2+(y-H)**2)<1.81;
    const rim=ring(x,y,.997*R,z-.032);
    const lip=ring(x,y,.921*R,z+.008);
    const inner=ring(x,y,.846*R,z-.028);
    const bottom=ring(x,y,.787*R,z-.26);
    const hue=["#ffd36c","#ffbb36","#ffe392","#ffc14a"][Math.floor(rng1()*4)];
    fillet(wax,rim,lip,"#d9811a",cream);
    fillet(wax,lip,inner,hue,"#ef8817");
    fillet(wax,inner,bottom,nursery?"#994314":"#b95813","#5d2610");
    fill(wax,x,y,.81*R,z-.26,"#7e3613","#4c2011");
    if(queen||target)continue;
    const t=rng1();
    if(nursery){
      if(t<.4){
        const a=rng1()-.5;
        wax.puff([x,y,z-.215],[.035,.092,.031],"#fff5d4",[.6,a,a]);
      }else if(t<.81){
        // Small curled cream larvae in a few of the neighbouring brood cells.
        for(let j=0;j<8;j++){
          const a=j*.685;
          wax.puff([x+.11*sin(a),y+.11*cos(a),z-.17],[.059,.063,.062],j%2?"#e6b681":"#fff5d4");
        }
      }
    }else if(t<.27+.11*max(i,0)){
      const cap=ring(x,y,.898*R,z+.019);
      fillet(wax,inner,cap,"#c17a1b","#ffec9f");
      fill(wax,x,y,.898*R,z+.019,["#ffdf85","#f7bf58","#ffdf8b"][Math.floor(rng1()*3)],"#ffedac");
      for(let j=0;j<5;j++){
        const a=rng1()*TAU,r=rng1()*.18;
        const x1=x+r*sin(a),y1=y+r*cos(a);
        wax.face([[x1-.017,y1,z+.036],[x1,y1+.01,z+.037],[x1+.023,y1-.01,z+.038]],j%2?"#f5b84d":"#fff6d7");
      }
    }else if(t>.36){
      const zf=z-.045-.117*rng1();
      fill(pools,x,y,.85*R,zf,t>.7?"#ffce13":"#ff9706",t>.7?"#e78603":"#c45e02");
      if(t>.55)bead(haze,x,y,zf+.014,.74+.29*rng1());
    }
  }
  const frame=model("Observation hive • wood",timber.geometry(),holder);
  const comb=model("Hexagonal wax rims • brood and storage",wax.geometry(),wall);
  model("Honey • menisci",pools.geometry(),brass);
  model("Honey • reflected sky",haze.geometry(),wall);
  const solid=(name,geometry,color,shine=false)=>{
    const m=shine?new T.MeshPhongMaterial({...two,color,emissive:0x481903,shininess:75,specular:0xffda8c}):
      new T.MeshBasicMaterial({...two,color});
    return model(name,geometry,own(m));
  };
  const dot=(name,col)=>solid(name,new T.SphereGeometry(1,12,9),col,true);
  const egg=dot("A single egg","#fff8eb"),drop=dot("Nectar droplet","#ffbd1a");
  egg.rotation.x=.68;egg.rotation.z=-.18;
  const honey=solid("Liquid nectar",new T.CylinderGeometry(.279,.252,.112,6),"#ff9a00",true);
  honey.rotation.x=PI/2;
  const cap=solid("Wax seal",new T.CylinderGeometry(.307,.309,.053,6),"#ffe79b");
  cap.rotation.x=PI/2;
  const glint=solid("Spark of light",new T.SphereGeometry(1,10,6),"#fffbd0");
  glint.rotation.z=.443;
  const particles=Array.from({length:low?4:7},()=>dot("Moisture","#d5faff"));
  const tintA=new T.Color("#fff177"),tintB=new T.Color("#ff9600");
  function update(t,u,chapter){
    const [x,y,z]=store;
    const progress=chapter===0?soft((u-.32)*6):1;
    egg.visible=progress>.01;
    egg.position.set(brood[0],brood[1],F-.153);
    egg.scale.set(.046,.128,.042).multiplyScalar(progress);
    const pour=chapter===2?soft((u-.58)*3.35):chapter>2?1:0;
    const thick=chapter===3?soft(u):chapter>3?1:0;
    const cover=chapter===4?soft((u-.22)*2.09):0;
    honey.position.set(x,y,z-.252+pour*.173);
    honey.material.color.copy(tintA).lerp(tintB,thick);
    honey.scale.set(pour,1,pour);honey.visible=pour>.001&&cover<1;
    glint.position.set(x-.135*pour,y+.129*pour,honey.position.z+.06);
    glint.scale.set(.065,.018,.009).multiplyScalar(pour);glint.visible=honey.visible;
    cap.visible=cover>.001;cap.position.set(x,y+.248*(1-cover),z+.039);
    cap.scale.set(cover,1,cover);
    particles.forEach((o,i)=>{
      o.visible=chapter===3&&u>.04&&u<.95;
      if(!o.visible)return;
      const a=(u*3.6+i*.618)%1;
      o.position.set(x+.17*sin(i*53)+.17*a,y+a*.915-.059,z+.09+sin(a*PI)*.22);
      o.scale.setScalar(sin(PI*a)*.039*(1-.71*u));
    });
    drop.visible=false;
  }
  return {frame,comb,drop,update};
}
