// Bees face local +Z. Bodies and wing pairs are shared GPU instances,
// including in the close-up. No individual character needs a render loop.
import {forms} from "well-src/world/forms.js";
import {rng,TAU} from "well-src/core/util.js";
const {PI,sin,cos,max,min,sqrt}=Math;
const sides=[-1,1], fur="#ffb82c",sun="#ffcf45",cream="#fff3b1",ink="#362338",coffee="#533023";
function twig(T,b,a,c,r,s,color,seg=5){
  const v=new T.Vector3().subVectors(new T.Vector3(...c),new T.Vector3(...a));
  const rot=new T.Euler().setFromQuaternion(new T.Quaternion().setFromUnitVectors(
    new T.Vector3(0,1,0),v.clone().normalize()),"YXZ");
  b.roll(a.map((n,i)=>(n+c[i])*.5),s,r,v.length(),color,[rot.x,rot.y,rot.z],seg);
}

function beeShape(T,royal,close,pollen){
  const b=forms(T,!close,!close),R=rng("Velvet "+royal);
  // The queen's abdomen extends well past the ends of her folded wings.
  const length=royal?1.56:1;
  b.start([0,.016,-.11],[PI/2+.08,0,0],[1,length,1]);
  b.lathe([[0,-.838,coffee],[.103,-.806,ink],[.211,-.732,coffee],
    [.276,-.660,fur],[.304,-.603,sun],[.349,-.511,coffee],
    [.366,-.428,ink],[.373,-.39,ink],[.373,-.367,"#d97512"],[.378,-.268,sun],
    [.365,-.211,sun],[.354,-.18,coffee],[.326,-.102,ink],[.263,-.028,ink],
    [.18,.032,fur],[0,.066,fur]],close?32:13);
  b.end();
  // Rounded amber thorax with short guard hairs.
  b.puff([0,0,.036],[.367,.353,.37],royal?"#e87723":"#f89919");
  if(close){
    for(let i=0;i<330;i++){
      const a=R()*TAU,t=R()*2-1,r=sqrt(1-t*t),f=r*cos(a),z=r*sin(a);
      const p=[.354*f,.337*t,.037+.359*z],q=p.map((x,k)=>x*1.113+(k===2?-.019:0));
      const col=i%3?fur:"#ffdb63";
      b.face([p,[p[0]+.019*sin(a),p[1]+.014,p[2]-.019*cos(a)],q],["#d57117",col,cream]);
    }
  }
  b.puff([0,.034,.407],[.436,.397,.359],royal?"#ffb53a":"#ffd253");
  b.puff([0,-.038,.591],[.363,.272,.193],"#ffdc75");
  for(const s of sides){
    // Three jointed legs on each side, and pollen baskets only on foragers.
    for(let j=0;j<3;j++){
      const z=.245-.228*j,a=[s*.165,-.147,z];
      const knee=[s*(.384+.043*j),-.235,z-.04*j];
      const foot=[s*(.427+.061*j),-.406,z+.14-.155*j];
      twig(T,b,a,knee,.045,.031,coffee);
      twig(T,b,knee,foot,.037,.021,ink);
      b.puff(foot,[.044,.032,.071],ink);
      if(j===2&&pollen){
        b.puff([s*.54,-.293,-.356],[.122,.128,.145],"#ec7b08");
        if(close)for(let i=0;i<16;i++){
          const u=R()*2-1,angle=R()*TAU;
          b.pearl([s*(.54+.102*sqrt(1-u*u)*cos(angle)),-.293+.109*u,
            -.356+.119*sqrt(1-u*u)*sin(angle)],.032,i%3?fur:"#ffeb55");
        }
      }
    }
    b.puff([s*.207,.046,.713],[.076,.099,.054],ink,[0,s*.45,-.055*s]);
    b.puff([s*.207-.019,.086,.764],.024,"#ffffff");
    b.puff([s*.28,-.051,.704],[.068,.034,.022],"#ff897e",[0,s*.61,0]);
    const a=[s*.119,.321,.46],m=[s*.151,.485,.492],tip=[s*.264,.561,.513];
    twig(T,b,a,m,.021,.016,ink);twig(T,b,m,tip,.016,.017,ink);
    b.puff(tip,[.045,.046,.037],ink);
  }
  if(close)b.line([[-.078,-.032,.78],[0,-.076,.781],[.078,-.032,.78]],.014,ink,6);
  else b.puff([0,-.07,.779],[.047,.017,.014],ink);
  if(royal){
    // Small storybook coronet. The identifying anatomical cue is the long body.
    b.start([0,.409,.373],[.07,0,-.12]);
    b.roll([0,.029,0],.177,.152,.093,"#b9571c",undefined,18);
    b.roll([0,.077,0],.181,.184,.047,"#ffdc50",undefined,18);
    for(let i=0;i<6;i++){
      const a=i*TAU/6;
      b.roll([.165*sin(a),.147,.165*cos(a)],.018,.09,.156,sun,undefined,6);
      b.puff([.165*sin(a),.231,.165*cos(a)],.032,cream);
    }
    b.puff([0,.074,.191],[.041,.052,.034],"#bd2e57");
    b.end();
  }
  return b.geometry();
}

function wingShape(T,s,low){
  const b=forms(T,true,true);
  function leaf(span,sweep,depth,n){
    const point=(t,r)=>[s*t*span,.047*sin(PI*t)+.043*r,sweep*t+r*depth*sqrt(max(0,1-(2*t-1)**2))*(.6+.6*t)];
    const strips=low?1:2;
    for(let i=0;i<n;i++)for(let j=0;j<strips;j++){
      const a=(i+.001)/n,c=(i+.9999)/n,d=j*2/strips-1,e=(j+1)*2/strips-1;
      b.face([point(a,d),point(a,e),point(c,e),point(c,d)],["#afd8fc","#fffefa","#f2fafa","#c8f3ff"]);
    }
    const vein="#7393b6";
    function spanLine(a,c,r){
      if(!low){twig(T,b,a,c,r,r*.84,vein,3);return;}
      // Wing veins are subpixel details on low. Keep a thin outline
      // without building dozens of 3D shafts on every distant worker.
      const dx=c[0]-a[0],dz=c[2]-a[2],s=r/Math.max(.001,Math.hypot(dx,dz));
      const v=(p,k)=>[p[0]-dz*s*k,p[1]+.002,p[2]+dx*s*k];
      b.face([v(a,1),v(c,1),v(c,-1),v(a,-1)],vein);
    }
    for(let i=0;i<n;i++){
      spanLine(point(i/n,1),point((i+1)/n,1),.011);
      if(!low)spanLine(point(i/n,-1),point((i+1)/n,-1),.006);
    }
    if(!low){
      spanLine(point(0,0),point(.7,.09),.006);
      spanLine(point(.48,.04),point(.69,-1),.005);
      spanLine(point(.67,.08),point(.81,.92),.005);
      spanLine(point(.7,.09),point(1,0),.005);
    }
  }
  leaf(.61,-.53,.149,low?5:8);leaf(.871,-.25,.196,low?7:11);
  return b.geometry();
}
// A single instanced contact pass on the open comb. Radii and offsets
// follow the real bodies. No per-light shadow maps on a classroom device.
function contacts(T,root,own,capacity){
  const cn=document.createElement("canvas");cn.width=cn.height=64;
  const c=cn.getContext("2d"),g=c.createRadialGradient(32,32,0,32,32,32);
  g.addColorStop(0,"#ffffffc4");g.addColorStop(.36,"#ffffff77");g.addColorStop(1,"#ffffff00");
  c.fillStyle=g;c.fillRect(0,0,64,64);
  const mat=own(new T.MeshBasicMaterial({map:own(new T.CanvasTexture(cn)),transparent:true,color:0x542008,
    depthWrite:false,opacity:.58,toneMapped:false}));
  const shadows=own(new T.InstancedMesh(own(new T.PlaneGeometry(1,1)),mat,capacity));
  shadows.name="Bee shadows on the comb";shadows.instanceMatrix.setUsage(T.DynamicDrawUsage);
  shadows.frustumCulled=false;shadows.userData.dynamic=true;root.add(shadows);
  const dummy=new T.Object3D();
  function trace(x,y,z,size){
    const d=z+2.92;
    if(Math.abs(x)>3.65||y<1.03||y>5.32||d>1.16||d<0)return;
    dummy.position.set(x+d*.119,y-d*.25,-2.829);
    dummy.scale.set(size*2.34+d*.27,size*1.72+d*.26,1);dummy.updateMatrix();
    shadows.setMatrixAt(shadows.count++,dummy.matrix);
  }
  return {trace,begin(){shadows.count=0;},end(){shadows.visible=!!shadows.count;shadows.instanceMatrix.needsUpdate=true;}};
}
export function apiaryCast(T,root,own,low,capacity,atComb=false){
  const shadow=atComb?contacts(T,root,own,capacity+2):null;
  const fill=own(new T.MeshPhongMaterial({vertexColors:true,shininess:16,specular:0x463424,
    side:T.DoubleSide,emissive:0x20110a,toneMapped:false}));
  const wing=own(new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,transparent:true,
    opacity:.76,depthWrite:false,toneMapped:false}));
  wing.forceSinglePass=true;
  const batches=[];
  function swarm(name,g,m,n){
    const mesh=own(new T.InstancedMesh(own(g),m,n));
    mesh.name=name;mesh.instanceMatrix.setUsage(T.DynamicDrawUsage);
    mesh.frustumCulled=false;mesh.count=0;mesh.userData.dynamic=true;
    mesh.boundingSphere=new T.Sphere(new T.Vector3(),28);
    root.add(mesh);batches.push(mesh);return mesh;
  }
  // One pool per distinct silhouette. Reserve extra detail for the hero cast.
  const queen=swarm("Queen",beeShape(T,true,true,false),fill,1);
  const hero=swarm("Nectar courier",beeShape(T,false,true,true),fill,2);
  const workers=swarm("Honey bees",beeShape(T,false,false,false),fill,capacity);
  const field=swarm("Foragers",beeShape(T,false,false,true),fill,capacity);
  const wings=sides.map(s=>swarm("Gossamer wings",wingShape(T,s,low),wing,capacity+2));
  const head=new T.Object3D(),joint=new T.Object3D(),matrix=new T.Matrix4();
  const hits=new Float32Array((capacity+2)*4),center=new T.Vector3(),hit=new T.Vector3();
  let count=0;
  function bee(type,x,y,z,size,yaw,pitch,roll,t,flap,seed=0){
    shadow?.trace(x,y,z,size);
    const m=type==="queen"?queen:type==="hero"?hero:type==="pollen"?field:workers;
    head.position.set(x,y,z);head.scale.setScalar(size);
    head.rotation.set(pitch,yaw,roll,"YXZ");head.updateMatrix();
    m.setMatrixAt(m.count++,head.matrix);
    const index=count++*4;
    hits[index]=x;hits[index+1]=y;hits[index+2]=z;hits[index+3]=size*(type==="queen"?.94:.73);
    // Independent beats, hinged at the thorax. In a rest pose the wings
    // fold towards the abdomen instead of oscillating in midair.
    for(let k=0;k<2;k++){
      const s=sides[k],angle=.56+flap*(.14+.54*sin(t*(32+seed%9)+seed*2.8));
      joint.position.set(s*.164,.225,-.012);
      joint.rotation.set(.21+.11*flap,s*(.90-.76*flap),s*angle,"YXZ");
      joint.updateMatrix();matrix.multiplyMatrices(head.matrix,joint.matrix);
      wings[k].setMatrixAt(wings[k].count++,matrix);
    }
  }
  function distance(ray){
    let best=Infinity;
    for(let i=0;i<count*4;i+=4){
      center.fromArray(hits,i);
      const r=hits[i+3];
      if(ray.distanceSqToPoint(center)<=r*r){
        ray.closestPointToPoint(center,hit);
        best=min(best,ray.origin.distanceTo(hit));
      }
    }
    return best;
  }
  return {bee,distance,begin(){shadow?.begin();for(const m of batches)m.count=0;count=0;},
    end(){shadow?.end();for(const m of batches){m.visible=!!m.count;m.instanceMatrix.needsUpdate=true;}},
    get count(){return count;}};
}
