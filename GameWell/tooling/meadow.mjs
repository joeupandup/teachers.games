// A continuous 360 degree sky, and a separate patch of turf under the
// playable trail. Everything is drawn at the target size from a stable seed.
import {rng, TAU} from "well-src/core/util.js";
import {forms} from "well-src/world/forms.js";

const {sin,cos,min,max,PI,sqrt}=Math;
const green=["#2a754e","#478549","#5f9844","#76ab47","#92bb49","#b1cd55"];
const blooms=["#fff7d1","#ffe45c","#fffdf4","#ffad43","#f77453","#e895b7","#b39aef"];
function paint(T,w,h,fn){
  const cn=document.createElement("canvas");cn.width=w;cn.height=h;
  fn(cn.getContext("2d"),w,h);
  const map=new T.CanvasTexture(cn);map.colorSpace=T.SRGBColorSpace;map.anisotropy=4;
  return map;
}
function fade(c,x,y,rx,ry,color){
  c.save();c.translate(x,y);c.scale(rx,ry);
  const sh=c.createRadialGradient(0,0,0,0,0,1);
  sh.addColorStop(0,color);sh.addColorStop(1,color.slice(0,7)+"00");
  c.fillStyle=sh;c.fillRect(-1,-1,2,2);c.restore();
}
function ellipse(c,x,y,r,h,ink,theta=0){
  c.beginPath();c.ellipse(x,y,r,h,theta,0,TAU);c.fillStyle=ink;c.fill();
}
export function horizon(T,low){
  const rand=rng("Late morning in the clover"),W=low?2048:4096,H=W/8;
  const map=paint(T,W,H,(c,w,h)=>{
    c.scale(w/4096,h/512);
    const sky=c.createLinearGradient(0,0,0,365);
    for(const [x,color] of [[0,"#65c4eb"],[.34,"#94daef"],[.74,"#fff4cb"],[1,"#fff1ae"]])sky.addColorStop(x,color);
    c.fillStyle=sky;c.fillRect(0,0,4096,512);
    fade(c,330,147,310,238,"#fffbc9ed");ellipse(c,330,147,23,23,"#fffde2");
    for(let i=0;i<22;i++){
      const x=120+rand()*3856,y=59+rand()*155,r=16+rand()*24;
      const grad=c.createLinearGradient(x,y-1.1*r,x,y+.65*r);
      grad.addColorStop(0,"#fffdf2e8");grad.addColorStop(1,"#fffdf21f");
      c.fillStyle=grad;c.beginPath();
      for(let j=-4;j<5;j++){
        const s=r*(1-Math.abs(j)*.16)*(.64+.45*rand());
        c.moveTo(x+j*r*.68+s*1.22,y);
        c.ellipse(x+j*r*.68,y,s*1.22,s,0,0,TAU);
      }
      c.fill();
    }
    function level(x,i){
      const a=x/4096*TAU;
      return 258+i*42 + (sin(7*a+i*2.3)*26+cos(10*a+i*2.1)*14+sin(16*a+6*i)*10)*(.96-.14*i);
    }
    for(let i=0;i<6;i++){
      const tone=["#aacdbe","#83b9a0","#74ac7e","#a7c761","#a5c84f","#6da742"][i];
      const grad=c.createLinearGradient(0,level(0,i)-25,0,500);
      grad.addColorStop(0,tone);grad.addColorStop(1,i>2?"#7eac3d":"#deeba8");
      c.beginPath();c.moveTo(0,513);
      for(let x=0;x<=4096;x+=3)c.lineTo(x,level(x,i));
      c.lineTo(4096,level(0,i));c.lineTo(4096,513);c.fillStyle=grad;c.fill();
      if(i===0||i===2){
        for(let t=0;t<290;t++){
          const x=30+rand()*4036, y=level(x,i)+2, r=(i===2?19:10)*(.3+rand());
          ellipse(c,x,y-r*.34,r*.45,r,tone);
        }
      }
      if(i>=3){
        for(let k=0;k<250;k++){
          const x=rand()*4096,y=level(x,i)+rand()*53;
          ellipse(c,x,y,7+rand()*49,1+rand()*3,k%2?"#eeeb813e":"#40864c32",-.035);
        }
      }
      if(i===3){
        for(let j=0;j<25;j++){
          const x=105+rand()*3880,y=level(x,i)+22,r=20+rand()*46;
          c.strokeStyle="#684e42";c.lineWidth=r*.117;c.beginPath();c.moveTo(x,y);c.lineTo(x-4,y-r);c.stroke();
          for(let k=0;k<17;k++){
            const m=x-1.3*r*rand()+.62*r,n=y-r*(1+rand()*.7),size=(.26+rand()*.28)*r;
            ellipse(c,m,n,size*1.13,size,k%2?"#38825b":"#4d9054");
            ellipse(c,m-3,n-size*.3,size*.96,size*.71,k%2?"#70a944":"#8cba49");
            for(let h=0;h<12;h++)ellipse(c,m+size*(rand()-.5)*1.74,n-size*rand(),size*.27,size*.18,"#dcee7c4b");
          }
        }
      }
    }
    // Short strokes become individual meadow plants in front of the horizon.
    for(let k=0;k<8500;k++){
      const x=rand()*4096,y=370+rand()*142;
      if(y<level(x,3)+6)continue;
      const r=(y-320)/168;
      if(k%2)ellipse(c,x,y,r*(1+rand()*2.5),r*1.35,blooms[k%7]);
      else ellipse(c,x,y,r*1.16,4+r*5,green[k%6]+"99",rand()-.5);
    }
  });
  map.wrapS=T.RepeatWrapping;return map;
}

export function turf(T,low,island=false){
  const rand=rng("Soft meadow earth "+island),N=low||island?512:1024;
  return paint(T,N,N,(c,w,h)=>{
    const X=island?11:24,Z=island?10:22;
    c.fillStyle=island?"#92bb4e":"#84b64d";c.fillRect(0,0,w,h);
    const dots=(x,z,rx,rz,color)=>fade(c,(x/X+.5)*w,(z/Z+.5)*h,rx*w/X,rz*h/Z,color);
    for(let i=0;i<(island?86:176);i++){
      const x=(rand()-.5)*X,z=(rand()-.5)*Z;
      dots(x,z,1+rand()*2,1+rand()*1.6,["#276f4669","#f1df6e96","#4e925785","#bef36787"][i%4]);
    }
    if(!island){
      for(const s of [-1,1]){
        for(let i=0;i<=54;i++){
          const z=5+i*.12;
          dots(s*sin(z*2)*.12,s*z,1.55+.12*cos(z*3),.47,"#edcb854a");
          dots(s*8.4,s*(i-27)*.4,1.05,.38,"#d5de714b");
        }
        for(const i of [1,2,3])dots(4.7*s,(i-2)*5,3.4,2.4,"#284a34c4");
      }
    }else{
      dots(.12,-3.1,5.3,2.5,"#24422bfa");
      dots(-.8,-2.5,4.42,1.8,"#2d4626b0");
      for(const s of [-1,1]){
        dots(4*s,.9,2.8,4.4,"#375522e5");
        dots(3.4*s,4.9,1.7,1.25,"#355331ba");
      }
    }
    for(let i=0;i<(island?5200:13800);i++){
      const x=rand()*w,y=rand()*h,r=(.6+rand())*w/X*.037;
      c.fillStyle=(i%3===0?"#325e30":i%3===1?"#fff9b1":"#66893c")+"4f";
      c.beginPath();c.moveTo(x,y);c.lineTo(x+r*1.45,y-r*1.55);c.lineTo(x+r*2.56,y-r*.22);c.fill();
    }
  });
}

// Thin ribbons for the leaves, cupped petals built in rings, a seed head
// and a curved stem. Each species shares one piece of geometry in the lawn.
const species=[
  [13,"#fffef2","#ffdf80","#ef9b18","#fff168"], // ox-eye daisy
  [6,"#ff5937","#cb2927","#4e242c","#fbd358"], // poppy
  [9,"#ff9dc7","#ba357f","#ff931c","#ffea65"],
  [12,"#ffdc32","#ff8428","#733529","#fbac2c"],
  [8,"#a2a7ff","#5856cd","#433576","#ffdf69"]
];
function stem(b,H,R){
  const leaf=(u,dir,x,z,k)=>{
    let back=[x,u,z],tip=back;
    for(let j=1;j<=4;j++){
      const a=j/4,l=.37*H*a, lift=H*(.11*a+.09*sin(a*PI));
      const w=H*.054*sin(a*PI),dx=cos(dir),dz=sin(dir);
      const e=[x+dx*l-dz*w,u+lift,z+dz*l+dx*w],f=[x+dx*l+dz*w,u+lift,z+dz*l-dx*w];
      const tint=[green[k%3],green[k%3+1],green[k%3+3],green[k%3+2]];
      if(j===1)b.face([tip,e,f],tint);else if(j===4)b.face([back,e,tip],tint);
      else b.face([back,e,f,tip],tint);
      tip=f;back=e;
    }
  };
  b.roll([0,H*.5,0],R,R*1.5,H,"#4d8031",undefined,5);
  for(let j=0;j<4;j++)leaf(H*(.07+j*.155),j*2.4,0,0,j);
}
function blossom(b,type,r,detailed){
  const [n,light,shade,disk,seed]=species[type];
  const breadth=type===1?.72:type===4?.4:type===2?.43:.236;
  const steps=detailed?6:3;
  for(let i=0;i<n;i++){
    const a=i*TAU/n,angle=.1*sin(7.1*i),cup=(type===1?.53:type===4?.34:.1)+angle;
    b.start([0,0,0],[0,a,0],[r,r,r]);
    let p0,p1,p2;
    for(let j=0;j<=steps;j++){
      const u=j/steps, dist=.08+.93*u*(.97+.055*sin(4*i));
      const w=breadth*Math.pow(max(.018,sin(.93*PI*u)),.56)*(.47+u*.84);
      const y=.018+.086*sin(u*PI)+cup*u*u-.047*(i%2);
      const A=[-w,y+w*.22,dist],B=[0,y,dist+.073],C=[w,y+w*.23,dist];
      const base=j===1?shade:light;
      if(j){
        if(detailed){
          b.face([p0,A,B,p1],[base,light,light,base]);b.face([p1,B,C,p2],[base,light,light,base]);
        }else b.face([p0,A,C,p2],[base,light,light,base]);
      }
      p0=A;p1=B;p2=C;
    }
    b.end();
  }
  b.puff([0,r*.107,0],[r*.32,r*.195,r*.32],disk);
  if(detailed){
    for(let j=0;j<39;j++){
      const a=2.39996*j,v=sqrt((j+1)/39)*.296,x=cos(a)*v,z=sin(a)*v;
      b.pearl([x*r,(.327-.14*(v/.3)**2)*r,z*r],[.035*r,.043*r,.034*r],j%3===0?disk:seed);
    }
  }
}
export const nectarFlower=[-3.39,1.98,1.90];
export function makeFlower(T,type,hero=false){
  const b=forms(T,true,true);
  stem(b,1,hero?.017:.012);
  if(type===5){
    for(let j=0;j<18;j++){
      const a=2.40*j,r=.038*(1-j*.026);
      b.start([0,.58+j*.024,0],[.32,a,0]);
      b.face([[-r,.01,r],[0,.066,r*2.56],[r,.01,r],[0,-.034,r*1.282]],
        ["#674ab1",j>13?"#dfbefc":"#bfa3ff","#9864e7","#7751bc"]);
      b.end();
    }
  }else{
    b.start([0,1,0],[hero?.48:.24,-.139,.045]);
    blossom(b,type,hero?.385:type===1?.26:.255,hero);
    b.end();
  }
  return b.geometry();
}
function tuft(T,kind,low){
  const b=forms(T,true,true),rand=rng("Wild grasses"+kind);
  for(let j=0;j<(low?(kind?6:5):(kind?11:8));j++){
    const tilt=rand()*TAU,h=.31+rand()*.7,x=rand()-.5,z=rand()-.5;
    const rim=.04+rand()*.068,c=Math.floor(rand()*3);
    b.start([x,0,z],[0,tilt,0]);
    const l=[-rim,0,0],r=[rim,0,0],a=[-rim*.49,h*.7,.12],d=[rim*.49,h*.7,.12];
    b.face([l,r,d,a],[green[0],green[1],green[c+2],green[c+2]]);
    b.face([a,d,[rand()*.12,h,.18+rand()*.3]],[green[c+2],green[c+2],green[c+3]]);
    if(kind===1&&j%4===0){
      b.face([[-.038,h*.91,.24],[0,h+.177,.296],[.038,h*.92,.224]],["#abb33e","#fff1ad","#e7b14d"]);
    }
    b.end();
  }
  return b.geometry();
}
export function wildflowers(T,root,own,low){
  const rand=rng("Winding meadow"), tmp=new T.Object3D();
  const breeze={value:0};
  const paint=own(new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,toneMapped:false}));
  paint.onBeforeCompile=s=>{
    s.uniforms.wildWind=breeze;
    s.vertexShader="uniform float wildWind;\n"+s.vertexShader.replace("#include <begin_vertex>",`
      #include <begin_vertex>
      vec3 p=instanceMatrix[3].xyz;
      float a=wildWind*1.68+p.x*.89+p.z*.57;
      float v=position.y*position.y;
      transformed.x+=v*(sin(a)*.034+sin(a*1.74+p.z)*.027);
      transformed.z+=v*.032*cos(.81*a+p.x);
    `);
  };
  paint.customProgramCacheKey=()=>"stem-in-wind-v1";
  const batch=(name,geo,items,mat=paint)=>{
    const mesh=own(new T.InstancedMesh(own(geo),mat,items.length));
    mesh.name=name;mesh.userData.dynamic=true;
    items.forEach(([x,y,z,s,ry,rx,rz,mix],i)=>{
      tmp.position.set(x,y,z);tmp.scale.setScalar(s);
      tmp.rotation.set(rx,ry,rz,"YXZ");tmp.updateMatrix();mesh.setMatrixAt(i,tmp.matrix);
      if(mix)mesh.setColorAt(i,new T.Color().setScalar(mix));
    });
    mesh.computeBoundingSphere();mesh.boundingSphere.radius+=.24;root.add(mesh);
    return mesh;
  };
  const flowers=Array.from({length:6},()=>[]), blades=[[],[]];
  function growth(x,z,kind,H,turn,slant=0){
    const bank=Math.abs(x)<5.47&&Math.abs(z)<4.95;
    const p=[x,bank?.445:-.012,z,H,turn,slant,(rand()-.5)*.27,.76+rand()*.33];
    if(kind===-1)blades[rand()>.34?0:1].push(p);else flowers[kind].push(p);
  }
  // Keep the walkable approaches, plaques, spawns and gems clear.
  function clear(x,z){
    if(Math.abs(x)>11.82||Math.abs(z)>10.78)return true;
    if(Math.abs(x)<2.9&&z>3.1||Math.abs(x)<3.18&&z<-4.3)return true;
    if(Math.abs(z-5.11)<1.08&&Math.abs(Math.abs(x)-3.6)<1.37)return true;
    if(Math.hypot(x+3.39,z-1.9)<.71)return true;
    return false;
  }
  const beds=[];
  for(const side of [-1,1]){
    for(const [x,z,h,r] of [[4.47,2.4,1.21,1.35],[4,.45,.76,1.42],[4.4,-2.3,1.6,1.65],
      [6.8,4.5,.85,2.04],[6.7,-5,1.1,2.24],[9.66,-8,.83,2.84],
      [8.26,8.66,.98,2.15],[3.98,8.5,.85,1.3],[3.29,10.37,.77,1.04],[10,.4,.78,1.25],[7,-1,1.1,1.77]]){
      beds.push([x*side,z,h,r]);
    }
    for(let i=0;i<14;i++)beds.push([side*(4+rand()*7),-9.88+rand()*19.76,.48+rand()*.59,1.16]);
  }
  for(const [cx,cz,h,r] of beds){
    const group=Math.floor(rand()*6);
    for(let j=0;j<(low?11:24);j++){
      const a=rand()*TAU,d=sqrt(rand())*r,x=cx+d*cos(a),z=cz+d*sin(a);
      if(clear(x,z))continue;
      const height=h*(.4+.65*rand())*(1-.2*d/r);
      growth(x,z,-1,height*(.51+rand()*.46),rand()*TAU);
      if(j%3===0)growth(x,z,j%2?group:Math.floor(rand()*6),height,rand()*TAU,(rand()-.5)*.5);
    }
  }
  for(let i=0;i<(low?115:316);i++){
    const x=(rand()-.5)*23.7,z=(rand()-.5)*21.7;
    if(clear(x,z)||Math.abs(x)<1.55&&Math.abs(z)<4)continue;
    growth(x,z,-1,.093+rand()*.247,rand()*TAU);
    if(i%4===1)growth(x,z,i%5,.17+rand()*.27,rand()*TAU);
  }
  // Shaggy grass edging softens the edge of the raised atlas.
  for(let i=0;i<(low?41:82);i++){
    const x=(i%2===0?1:-1)*(1.65+3.79*rand());
    for(const side of [-1,1])growth(x,side*(4.55+rand()*.39),-1,.13+rand()*.25,rand()*TAU);
  }
  blades.forEach((items,i)=>batch(["Fine grass","Golden seed heads"][i],tuft(T,i,low),items));
  flowers.forEach((items,i)=>batch(["Daisies","Poppies","Cosmos","Black-eyed Susans","Cornflowers","Lupins"][i],makeFlower(T,i,false),items));
  const principal=own(new T.MeshLambertMaterial({vertexColors:true,toneMapped:false,side:T.DoubleSide,emissive:0x292016}));
  const focal=batch("Nectar daisies",makeFlower(T,0,true),[[-3.39,.454,1.90,1.52,0,0,0,1],[3.86,.453,2.02,1.8,.32,0,.035,.99],[4.26,.453,-.644,1.07,-.852,0,.25,1]],principal);
  const heads=batch("Tall field poppies",makeFlower(T,1,true),[[3.21,.453,1.68,1.33,-.29,0,-.07,1],[-4.71,.454,-.068,1.26,1.1,0,-.17,1]],principal);
  return {focal,heads,wind:t=>breeze.value=t};
}
// Textures shared only when the room calls for the same paint.
export function pasture(T,low,raised){
  const r=rng("Paths to the barn"),N=low||raised?512:1024;
  return paint(T,N,N,(c,w,h)=>{
    const X=raised?11:24,Z=raised?10:22;
    c.scale(w/X,h/Z);c.translate(X/2,Z/2);
    c.fillStyle=raised?"#99c54f":"#85b444";c.fillRect(-X/2,-Z/2,X,Z);
    for(let j=0;j<87;j++){
      const x=(r()-.5)*X,z=(r()-.5)*Z;
      fade(c,x,z,.769+r()*2.339,.537+r()*2.34,j%2?"#4883317e":"#ebee6475");
    }
    if(raised){
      for(const [x,z,rx,rz] of [[-3.342,1.717,2.441,4.36],[2.724,-3.338,3.67,2.145],[-2.739,-2.915,3.471,2.852]])
        fade(c,x,z,rx,rz,"#435a2ec1");
    }else{
      for(const s of [-1,1])for(let j=0;j<7;j++){
        const x=s*(6.24+j*.852);
        c.fillStyle=j%3===0?"#7f8534":j%3===1?"#9b773c":"#979238";
        c.fillRect(x-.389,-9.65,.777,16.776);
        c.fillStyle="#e9ba475e";c.fillRect(x-.377,-9.65,.237,16.776);
      }
    }
    for(let i=0;i<222;i++){
      const z=(i/221-.5)*Z,x=-sin(z*.854)*.196;
      const y=raised?.639:.789;
      fade(c,x,z,y*1.656,.355,"#eac56b9d");
      for(const s of [-1,1])fade(c,x+s*.326,z,y*.348,.276,"#bb743952");
    }
    for(let j=0;j<(raised?1057:3594);j++){
      const x=(r()-.5)*X,z=(r()-.5)*Z,d=Math.abs(x)<.771;
      ellipse(c,x,z,.021+.046*r(),.01+.03*r(),d?j%2?"#995b3560":"#fff395a5":j%2?"#4670365c":"#fff9897a",r()*.899);
    }
  });
}
