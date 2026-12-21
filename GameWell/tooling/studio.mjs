// Helpers shared by the rooftop and farming sets. Mesh construction is
// deterministic, down to each flower head. Dispose only our own buffers.
import {forms} from "well-src/world/forms.js";
import {rng,TAU} from "well-src/core/util.js";
const {sin,cos,PI}=Math;
export function studio(T,root,low){
  const all=new Set(),own=m=>{all.add(m);return m;};
  const paint=own(new T.MeshLambertMaterial({vertexColors:true,side:T.DoubleSide,emissive:0x211521,toneMapped:false}));
  const flat=own(new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,toneMapped:false}));
  function group(name,pos=[0,0,0],parent=root){
    const o=new T.Group();o.name=name;o.position.set(...pos);parent.add(o);return o;
  }
  function model(name,build,pos=[0,0,0],parent=root,material=paint,detail=0){
    const b=forms(T,detail===0||low,detail<2);
    if(typeof build==="function")build(b);
    const geo=own(typeof build==="function"?b.geometry():build);
    const o=new T.Mesh(geo,material);o.name=name;o.position.set(...pos);parent.add(o);return o;
  }
  function scatter(name,build,items,parent=root,material=paint){
    const b=forms(T,true,true);
    if(typeof build==="function")build(b);
    const geo=own(typeof build==="function"?b.geometry():build);
    const mesh=own(new T.InstancedMesh(geo,material,items.length)),part=new T.Object3D();
    mesh.name=name;parent.add(mesh);
    items.forEach(([x,y,z,scale=1,ry=0,rx=0,rz=0],i)=>{
      part.position.set(x,y,z);part.rotation.set(rx,ry,rz,"YXZ");
      if(typeof scale==="number")part.scale.setScalar(scale);else part.scale.set(...scale);
      part.updateMatrix();mesh.setMatrixAt(i,part.matrix);
    });
    mesh.computeBoundingSphere();return mesh;
  }
  function dispose(){for(const thing of all)thing.dispose();all.clear();}
  return {T,own,root,low,paint,flat,model,scatter,group,dispose};
}
export function sunlight(ctx,sky=["#65c3ed","#caefff","#ffebc7"],fog=19){
  const {T}=ctx,scene=new T.Scene();
  const kit=studio(T,scene,ctx.engine.quality.name==="low");
  const canvas=document.createElement("canvas");
  canvas.width=8;canvas.height=256;
  const g=canvas.getContext("2d"),c=g.createLinearGradient(0,0,0,256);
  c.addColorStop(0,sky[0]);c.addColorStop(.45,sky[1]);c.addColorStop(.81,sky[2]);
  g.fillStyle=c;g.fillRect(0,0,8,256);
  scene.background=kit.own(new T.CanvasTexture(canvas));scene.background.colorSpace=T.SRGBColorSpace;
  scene.fog=new T.Fog(sky[1],fog*.47,fog*2.68);
  const sun=new T.DirectionalLight(0xffe4c5,2.065),bounce=new T.DirectionalLight(0xfff3da,1.175);
  sun.position.set(-6,7,4);bounce.position.set(6,4,-6);
  const air=new T.HemisphereLight(0xfffcf7,0xffba94,1.875);
  scene.add(sun,bounce,air);
  return {...kit,scene,sun,bounce,air};
}
export function clouds(kit){
  const {model,flat}=kit,r=rng("Just a little breeze");
  const sky=model("Rolling clouds",b=>{
    for(let i=0;i<21;i++){
      const a=TAU*i/21;const x=sin(a)*21,z=cos(a)*21,y=3.5+r()*5;
      b.puff([x,y,z],[3.7,.52,1.55],"#fffaf3");
      for(let j=-1;j<2;j++){
        const s=1.45-r()*.54;
        b.puff([x+j*1.39,y+.5+.53*(1-Math.abs(j)),z+.25],[s,s*.74,s*.65],"#fffdfa");
      }
    }
  },[0,0,0],kit.root,flat);
  return t=>{sky.position.x=1.85*sin(.08*t);sky.position.z=1.55*cos(.09*t);};
}
// A flat patch of shadow with a soft painted edge. Inexpensive enough for
// a small town of trees and planters without a shadow pass for every light.
export function shade(b,x,y,z,w,h,col="#977651",edge="#ac8558"){
  const p=(j,r)=>[x+w*r*sin(TAU*j/20),y+.001*(1-r),z+h*r*cos(TAU*j/20)];
  for(let j=0;j<20;j++)b.face([[x,y+.001,z],p(j,1),p(j+1,1)],[col,edge,edge]);
}
export function fence(b,x1,x2,y,z,height=.78,wood="#de934e",tip="#ffd181"){
  for(const v of [.3,.776])b.box([(x1+x2)/2,y+height*v,z],[x2-x1,.136*height,.079],wood);
  const n=Math.ceil((x2-x1)/(.83*height));
  for(let j=0;j<=n;j++){
    const x=x1+(x2-x1)*(j/n);
    b.box([x,y+height*.5,z+.041],[.122,height,.136],wood);
    b.roll([x,y+height+.055,z+.041],.046,.105,.119,tip,[0,PI*.25,0],4);
    for(const v of [.3,.776])b.puff([x,y+height*v,z+.111],[.023,.024,.016],"#855442");
  }
}
