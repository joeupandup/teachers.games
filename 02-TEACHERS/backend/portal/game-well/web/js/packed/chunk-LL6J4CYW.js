import{b as D,c as K,d as F,e as j,f as A,g as N}from"./chunk-5BKGHQUG.js";import{a as C}from"./chunk-YAGXH4ZU.js";import{a as _}from"./chunk-ROGY3EIR.js";var P={amazon:()=>import("./amazon-XOBUJGJA.js"),reef:()=>import("./reef-QLMFPARZ.js"),antarctica:()=>import("./antarctica-JBXTZDHQ.js"),mars:()=>import("./mars-WKCQEQWE.js"),giza:()=>import("./giza-3HK4RRZE.js"),stonehenge:()=>import("./stonehenge-TMIOVIMF.js"),yushan:()=>import("./yushan-4F2PTZNW.js"),alexandria:()=>import("./alexandria-F6OISP3E.js"),nightmarket:()=>import("./nightmarket-YQOFFDN6.js"),lab:()=>import("./lab-LOYW4WTN.js"),beehive:()=>import("./beehive-FYP7TSMR.js"),sunflowers:()=>import("./sunflowers-INXB6U5G.js"),healthyfood:()=>import("./healthyfood-4YVMUL5R.js"),mathmarket:()=>import("./mathmarket-I2IB3TEL.js"),moon:()=>import("./moon-KNRFOZYX.js"),solar:()=>import("./solar-32X4RLH7.js"),gallery:()=>import("./gallery-7N6IV2VW.js"),lobby:()=>import("./lobby-QBW5FWPF.js"),japan:()=>import("./japan-VNZINIBH.js"),coast:()=>import("./coast-IQOE2TLW.js")},E={giza:["Khufu","Khafre","Sphinx","Valley temple","Obelisks","Feluccas","Caravan"],stonehenge:["Cottages","Farmhouses","Church","Red balloons","Blue balloons"],mars:["Base","Rocket","Rover"],moon:["Moon base","Rover","Command module","Falling stars"]},ie={moon:{Mountains:.26}},T={stonehenge:[-.014,.132,-.991]};function Y(e,m,n=!0){for(let t of m.children){E[e]?.includes(t.name)&&(t.visible=!n);let c=ie[e]?.[t.name];if(c&&(t.scale.y=n?c:1,t.updateMatrix(),t.matrixWorldNeedsUpdate=!0),T[e]&&t.name==="Sky"){let{uDisc:p,uSunDir:o}=t.material.uniforms,s=t.userData.day??={disc:p.value.x,sun:o.value.toArray()};p.value.x=n?2:s.disc,o.value.set(...n?T[e]:s.sun)}}}var G={value:0},ve=e=>!!C[e]?.trail,J=`
  varying vec2 vAt;
  uniform vec3 uFill,uPatch,uPatch2,uTrail,uEdge,uCast3;uniform vec4 uGrain,uMarks,uCast,uWay;uniform float uFloorTime;
  ${D}
  float slab(vec2 p,vec2 b,float r){vec2 q=abs(p)-b+r;return length(max(q,0.))+min(max(q.x,q.y),0.)-r;}
  float ink(float d,float w){return 1.-smoothstep(-w,w,d);}`,X=`
  vec2 at=vAt;float px=max(fwidth(at.x),fwidth(at.y))*.75+.0006,g=blot(at*uGrain.x),w=fwidth(g)*.8+.004;
  vec3 c=uFill;
  c=mix(c,c*uPatch,smoothstep(uGrain.y-w,uGrain.y+w,g));
  float wob=cell(at*.62+3.)-.5+.35*(cell(at*2.3+11.)-.5);
  #ifndef LITE
    float g2=blot(at*uGrain.x*3.1+19.);w=fwidth(g2)*.8+.004;
    c=mix(c,c*uPatch2,smoothstep(uGrain.z-w,uGrain.z+w,g2));
    if(uMarks.x>0.){
      // Ripples in sand and snow gather in the hollows.
      float r=sin(dot(at,vec2(1.3,6.1))+3.4*cell(at*.42+9.)+1.2*sin(at.x*.8)),wr=fwidth(r)*.8+.01;
      c=mix(c,c*uPatch,uMarks.x*.8*smoothstep(.84-wr,.84+wr,r)*smoothstep(.50,.53,cell(at*.31+31.))*(1.-smoothstep(.5,1.4,wr)));
    }
  #endif
`,se=X+`
  #ifdef SQUARED
    c=squared(c,at);
  #endif
  #ifdef PLANKS
    c=wood(c,at);
  #endif
  // The path round the exhibit, and one to each doorway.
  float ring=uWay.z>0.?abs(slab(at,vec2(8.2,7.34),3.2))-1.22:9.;
  float way=max(abs(at.x+uWay.w*sin(at.y*.854))-1.12,at.y>0.?uWay.x-at.y:uWay.y+at.y);
  #ifdef SQUARED
    wob*=.08; // drawn with a ruler
  #endif
  float d=min(ring,way)+wob*(uGrain.w>0.?.0:uMarks.w>0.?.10:.46);
  if(uMarks.y>0.){
    // Three sown rows along either fence, soil and green by turns.
    float x=(abs(at.x)-9.34)/.82,bed=max(max(9.34-abs(at.x),abs(at.x)-11.8),abs(at.y)-10.1);
    float i=floor(x),f=fract(x),wx=px/.82;
    vec3 row=mod(i,3.)<.5?uFill*uPatch*uPatch:uEdge;
    row=mix(row,row*vec3(1.55,1.5,1.35),smoothstep(.10-wx,.10+wx,f+.05*wob)*(1.-smoothstep(.42-wx,.42+wx,f+.05*wob)));
    row=mix(row*.62,row,smoothstep(.02,.02+wx*2.,f)*(1.-smoothstep(.98-wx*2.,.98,f)));
    c=mix(c,row,ink(bed+wob*.12,px));
  }
  vec3 walk=uTrail;
  if(uMarks.w>0.){
    vec2 s=at/uMarks.w;s.x+=.5*mod(floor(s.y),2.);
    vec2 i=floor(s),f=abs(fract(s)-.5);
    float seam=(.5-max(f.x,f.y))*uMarks.w,k=hash(i+3.),line=1.-smoothstep(.022,.022+px*1.5,seam);
    float far=smoothstep(.06,.02,px);
    vec3 stone=mix(vec3(1.),mix(vec3(.93,.91,.95),vec3(1.05,1.03,.98),step(.5,fract(k*17.))),step(.45,k)*far);
    walk=mix(walk*stone,uEdge,line*.72*far);
    if(uWay.z>1.)c=mix(c*stone,uEdge,line*.60*far);
  }
  if(uGrain.w>0.){
    // Warning tape: yellow and ink by turns, on a pale kerb.
    float turn=fract((at.x+at.y)*1.25),wt=px*1.25,far=smoothstep(.10,.03,px);
    vec3 tape=mix(uEdge,uFill*vec3(.10,.07,.20),far*smoothstep(.5-wt,.5+wt,turn)*(1.-smoothstep(1.-wt*2.,1.,turn)));
    c=mix(c,c*.72,ink(d-.33,px)*.5);c=mix(c,tape,ink(d-.26,px));
  }else c=mix(c,uEdge,ink(d-.085,px)*.82);
  c=mix(c,walk,ink(d,px));
  #ifdef LAMPS
    // Lantern light lies on the paving in flat pools: a wide one off each corner
    // of the market square, and small ones before the shops along the street.
    vec2 lane=abs(at);
    float pool=min(length(lane-vec2(5.16,4.89))-4.1,min(min(length(lane-vec2(5.54,10.9)),length(lane-vec2(9.46,10.9))),
      min(length(lane-vec2(12.,6.)),length(lane-vec2(12.,1.94))))-1.75)+wob*.30;
    c*=mix(vec3(1.),vec3(1.32,1.30,.86),ink(pool,px));
    c*=mix(vec3(1.),vec3(1.20,1.26,.84),ink(pool+.85,px));
  #endif
  #ifndef LITE
    // A brush stroke of light along the middle of the path.
    c=mix(c,walk*1.09,ink(abs(d+.62+.3*wob)-.10*smoothstep(.45,.62,cell(at*.8+5.)),px)*.75*step(uMarks.w,0.));
    if(uMarks.z>0.){
      // Sunlight through the waves draws a slow net on the sand.
      vec2 q=at*.85+vec2(uFloorTime*.10,uFloorTime*.07);
      float n=cell(q+.6*vec2(cell(q*1.3+4.),cell(q*1.3+9.)))-.5,m=cell(q*1.7-uFloorTime*.13+21.)-.5,wn=fwidth(n)+.004;
      c=mix(c,c*1.16+.05,.8*(1.-smoothstep(.030-wn,.030+wn,min(abs(n),abs(m)*1.2))));
    }
  #endif
  // Where the exhibit keeps the light off the ground.
  float dim=ink(slab(at-uCast.xy,uCast.zw,.12),px);
  float edge=min(12.-abs(at.x),11.-abs(at.y));
  c*=mix(vec3(1.),uCast3,max(dim,.55*ink(edge-.40+.22*wob,px)));
  diffuseColor.rgb=c;`;function Z(e,m){let{sun:n,half:t,lit:c}=m.light;return{tone:n[1]/Math.hypot(...n)>.55?c:t,colour:(o,s=[1,1,1])=>{let u=new e.Color(o);return u.setRGB(u.r*s[0],u.g*s[1],u.b*s[2])}}}function xe(e,m,n,{upright:t=!1,relief:c="",coded:p=!n}={}){let o=C[m],{tone:s,colour:u}=Z(e,o),f=o.marks?.wood,a=new e.MeshBasicMaterial({toneMapped:!1,fog:!1});return a.name="Open ground • "+m,a.onBeforeCompile=v=>{Object.assign(v.uniforms,{uFill:{value:u(o.fill,s)},uPatch:{value:u(o.patches[3])},uPatch2:{value:u(o.patches[4])},uGrain:{value:new e.Vector4(...o.patches.slice(0,3),0)},uMarks:{value:new e.Vector4(o.marks?.ripple||0,0,0,0)},...f?A(e,f):{}}),v.vertexShader=`varying vec2 vAt;varying float vUp;
`+v.vertexShader.replace("#include <begin_vertex>",`#include <begin_vertex>
`+(t?"vAt=position.xz;vUp=position.y;":"vAt=vec2(position.x,-position.y);vUp=0.;")),v.fragmentShader=(n?`#define LITE
`:"")+(f?`#define PLANKS
`:"")+"varying float vUp;"+J+(f?F:"")+v.fragmentShader.replace("#include <map_fragment>",X+(f?"c=wood(c,at);":"")+c+"diffuseColor.rgb=c;").replace("#include <dithering_fragment>",p?"gl_FragColor.a=clamp(.5-.5*log(max(distance(vec3(vAt.x,vUp,vAt.y),cameraPosition),1.5)*.6667)/7.6,.008,.496);":"")},a.customProgramCacheKey=()=>"open-ground-v2"+(n?"/lite":"")+(t?"/upright":"")+(p?"/coded":"")+(f?"/wood":"")+c.length,a}function we(e,m,n,t,c){let p=C[n],{sun:o,shade:s}=p.light,{tone:u,colour:f}=Z(e,p),a=p.marks,v=a.paved?2:1,b=h=>Math.max(-.85,Math.min(.85,-h/o[1]*.45)),d={uFill:{value:f(p.floor||p.fill,u)},uPatch:{value:f(p.patches[3])},uPatch2:{value:f(p.patches[4])},uTrail:{value:f(p.trail,u)},uEdge:{value:f(p.edge,u)},uCast3:{value:new e.Vector3(...s.map((h,k)=>h/u[k]))},uGrain:{value:new e.Vector4(...p.patches.slice(0,3),a.hazard||0)},uMarks:{value:new e.Vector4(a.ripple||0,a.beds||0,a.light||0,a.slabs||0)},uCast:{value:new e.Vector4(b(o[0]),b(o[2]),t.island.halfW,t.island.halfL)},uWay:{value:new e.Vector4(a.beds?0:7.2,a.beds?0:t.openings.far?7.2:99,v,a.beds?.196:0)},uFloorTime:G,...a.grid?j(e,[...a.grid.slice(0,4),"#"+f(a.grid[4],u).getHexString()]):{},...a.wood?A(e,a.wood):{}};return m.name="Room floor • "+n,m.map=null,m.onBeforeCompile=h=>{Object.assign(h.uniforms,d),h.vertexShader=`varying vec2 vAt;
`+h.vertexShader.replace("#include <begin_vertex>",`#include <begin_vertex>
vAt=vec2(position.x,-position.y);`),h.fragmentShader=(c?`#define LITE
`:"")+(a.lamps?`#define LAMPS
`:"")+(a.grid?`#define SQUARED
`+K:"")+(a.wood?`#define PLANKS
`:"")+J+(a.wood?F:"")+h.fragmentShader.replace("#include <map_fragment>",se)},m.customProgramCacheKey=()=>"room-floor-v3"+(c?"/lite":"")+(a.lamps?"/lamps":"")+(a.grid?"/grid":"")+(a.wood?"/wood":""),m}var le=2.4,R=-37,q=79,ze=Math.PI/180,ce=e=>Object.hasOwn(P,e),Le=e=>_("assets/vistas/"+e+".webp");function We(e,m,{radius:n=38}={}){let t=new e.MeshBasicMaterial({map:m,toneMapped:!1,fog:!1});return t.name="Landscape picture",t.onBeforeCompile=c=>{c.vertexShader=`varying vec3 vPane,vLens;
`+c.vertexShader.replace("#include <project_vertex>",`
      #include <project_vertex>
      vPane=transformed;vLens=transpose(mat3(modelMatrix))*(cameraPosition-modelMatrix[3].xyz);`),c.fragmentShader=`varying vec3 vPane,vLens;
`+c.fragmentShader.replace("#include <map_fragment>",`
      vec3 ray=vPane-vLens;
      float a=max(1e-5,dot(ray.xz,ray.xz)),b=dot(vLens.xz,ray.xz),c=dot(vLens.xz,vLens.xz)-${(n*n).toFixed(1)};
      float t=(-b+sqrt(max(0.,b*b-a*c)))/a;
      if(ray.y<-.0001)t=min(t,max(0.,vLens.y+.1)/-ray.y);
      vec3 to=normalize(vLens+ray*min(t,4000.)-vec3(0.,${le.toFixed(2)},0.));
      vec2 at=vec2(.5+atan(to.z,to.x)*.159154943,(asin(clamp(to.y,-1.,1.))*57.2957795-(${R}.))*${(1/(q-R)).toFixed(7)});
      // The pictures have no smaller copies, so the slope is of no interest.
      diffuseColor*=textureLod(map,vec2(at.x,clamp(at.y,.002,.998)),0.);`)},t.customProgramCacheKey=()=>"vista-picture/"+n,t}function Fe(e,m){let n=new e.Texture(m);return n.colorSpace=e.SRGBColorSpace,n.wrapS=e.RepeatWrapping,n.generateMipmaps=!1,n.minFilter=e.LinearFilter,n.needsUpdate=!0,n}function Ae(e,[m,n,t]){let c=document.createElement("canvas");c.width=8,c.height=128;let p=c.getContext("2d"),o=p.createLinearGradient(0,0,0,128),s=f=>(q-f)/(q-R);o.addColorStop(0,m),o.addColorStop(s(6),n),o.addColorStop(s(-.5),n),o.addColorStop(s(-3),t),o.addColorStop(1,t),p.fillStyle=o,p.fillRect(0,0,8,128);let u=new e.CanvasTexture(c);return u.colorSpace=e.SRGBColorSpace,u.wrapS=e.RepeatWrapping,u.generateMipmaps=!1,u.minFilter=e.LinearFilter,u}function Ee({engine:e,parts:m,onChange:n=()=>{}}){let{THREE:t,camera:c}=e,p=m.filter(i=>i.vista),o=new Map,s=new t.PerspectiveCamera;s.matrixAutoUpdate=s.matrixWorldAutoUpdate=!1;let u=new t.MeshBasicMaterial({colorWrite:!1,toneMapped:!1,fog:!1});u.name="Clear pane";let f=new t.Vector3,a=new t.Vector3,v=new t.Vector3,b=new t.Matrix4,d=null,h=null,k=!1,ee=0,y=c,te=()=>e.quality.name!=="low";function O(i){let r=o.get(i);return r||!ce(i)||(r={state:"loading",vista:null,used:0},o.set(i,r),(async()=>{let l=await P[i]();if(await new Promise(g=>setTimeout(g,30)),k)return;let x=e.quality.name==="high"?1:.62,w=await l.build((g,M)=>N(t,g,{detail:x,...M}),()=>new Promise(g=>setTimeout(g,0)));if(s.aspect=c.aspect,await e.renderer.compileAsync?.(w.scene,c).catch(()=>{}),k){w.dispose();return}r.vista=w,r.state="ready",n()})().catch(l=>{r.state="failed",console.warn("[vista] "+i+" keeps its picture",l)})),r}function B(i,r){for(let l of i.vista.panes)l.material=r?u:i.vista.picture,l.renderOrder=r?-1e3:0}function ae(){let i=[...o].filter(([,r])=>r.vista&&r.vista!==d?.entry.vista).sort((r,l)=>r[1].used-l[1].used);for(;i.length>3;){let[r,l]=i.shift();l.vista.dispose(),o.delete(r)}}function oe(){y.getWorldPosition(f),y.getWorldDirection(a);let i=null,r=1/0;for(let l of p){let{room:x}=l;if(!x){let U=Math.hypot(f.x,f.z),S=U-l.radius+4;if(S<.35)return l;S<9&&S<r&&-(a.x*f.x+a.z*f.z)/U>(l===d?.part?-.12:.12)&&(r=S,i=l);continue}v.set(f.x-x.center[0],0,f.z-x.center[1]);let w=Math.sin(x.theta),g=Math.cos(x.theta),M=v.x*g+v.z*w,L=v.x*w-v.z*g,[re,V]=x.size;if(Math.abs(M)<re/2+.35&&Math.abs(L)<V/2+.35)return l;if(Math.abs(M)>4)continue;let W=Math.abs(L)-V/2,ne=(a.x*w-a.z*g)*-Math.sign(L);W>9||ne<(l===d?.part?-.12:.12)||W<r&&(r=W,i=l)}return i}let I={scene:null,camera:s,sync(){let i=d.part.group;i.updateWorldMatrix(!0,!1),b.copy(i.matrixWorld).invert(),y.updateWorldMatrix(!0,!1),s.matrixWorld.multiplyMatrices(b,y.matrixWorld),s.matrixWorldInverse.copy(s.matrixWorld).invert(),s.fov=y.fov,s.aspect=y.aspect,s.view=y.view,s.near=.45,s.far=5e3,s.updateProjectionMatrix()}};function z(i,r){d?.part!==i&&(d&&B(d.part,!1),d=i?{part:i,entry:r}:null,d&&(B(i,!0),I.scene=r.vista.scene,r.used=++ee),e.backdrop=d?I:null,ae(),e.requestRender())}return{get active(){return d?.part.vista.module||null},prepare:O,ready:o,later:E,past:Y,names:Object.keys(P),update(i,r,l,x=c){if(y=x,l&&(G.value=r%900),!te())return d&&z(null),!1;h=oe();let w=h&&O(h.vista.module);return z(w?.state==="ready"?h:null,w),d&&(l||!d.entry.started)&&(d.entry.started=!0,d.entry.vista.update(l?i:0,l?r:d.entry.clock||0),l&&(d.entry.clock=r)),!!d&&l},dispose(){k=!0,z(null);for(let i of o.values())i.vista?.dispose();o.clear(),u.dispose()}}}export{E as a,Y as b,ve as c,xe as d,we as e,ce as f,Le as g,We as h,Fe as i,Ae as j,Ee as k};
