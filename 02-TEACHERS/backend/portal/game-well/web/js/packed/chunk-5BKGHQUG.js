import{a as ae}from"./chunk-VGKHPNNG.js";import{d as R,f as se}from"./chunk-IAONKLWM.js";var ce=`
  uniform float uTime;uniform vec3 uSun,uShade,uHalf,uLit,uHaze,uHazeHigh;uniform vec3 uAir;
  // SOLID: without the ink pass the picture goes straight to the page, and alpha is plain alpha.
  #ifdef SOLID
    float near5(float d){return 1.;}
  #else
    float near5(float d){return clamp(.5-.5*log(max(d,1.5)*.6667)/7.6,.008,.496);}
  #endif
  vec3 air(vec3 c,vec3 p,float d){
    // uAir: distance at which two thirds is haze, its limit, the height it reaches
    float k=uAir.y*(1.-exp(-d/uAir.x))*(1.-.55*smoothstep(0.,uAir.z,p.y));
    return mix(c,mix(uHaze,uHazeHigh,smoothstep(0.,uAir.z*1.6,p.y)),k);
  }`,Y=`
  float hash(vec2 p){p=fract(p*vec2(.1031,.1130));p+=dot(p,p.yx+33.33);return fract((p.x+p.y)*p.x);}
  float cell(vec2 p){
    vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
    return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+1.),f.x),f.y);
  }
  float blot(vec2 p){return cell(p)*.62+cell(p*2.17+7.3)*.38;}`,Ue=`
  uniform vec4 uGrid;uniform vec3 uGridInk;
  float rule(vec2 p,float w){
    vec2 e=fwidth(p)+.0001,l=abs(fract(p-.5)-.5),k=1.-smoothstep(w-e*.5,w+e*.8,l);
    return max(k.x,k.y)*(1.-smoothstep(.10,.30,max(e.x,e.y)));
  }
  vec3 squared(vec3 c,vec2 at){
    vec2 q=at/uGrid.x;
    float k=max(max(rule(q,uGrid.y)*uGrid.z,rule(q*.2,uGrid.y*.42)*uGrid.w),rule(q*.04,uGrid.y*.16)*uGrid.w*.8);
    return mix(c,uGridInk,k);
  }`,Re=`
  uniform vec3 uWood; // width of a board, half the width of a seam, how strong the grain is
  vec3 wood(vec3 c,vec2 at){
    float u=at.y/uWood.x+.5,i=floor(u),k=hash(vec2(i,3.7)),e=fwidth(at.y)+.0001;
    vec2 q=vec2(at.x*.060+k*37.,at.y*1.15+.42*sin(at.x*.13+k*9.)+.16*sin(at.x*.31+k*5.));
    float g=blot(q),w=fwidth(g)*.8+.004,near=1.-smoothstep(.10,.30,w);
    c*=mix(vec3(.93,.90,.88),vec3(1.04,1.03,1.),k);
    c=mix(c,c*vec3(.88,.80,.72),uWood.z*near*smoothstep(.545-w,.545+w,g));
    c=mix(c,c*vec3(1.07,1.06,1.04),uWood.z*near*(1.-smoothstep(.375-w,.375+w,g)));
    float seam=1.-smoothstep(uWood.y-e*.5,uWood.y+e,(.5-abs(fract(u)-.5))*uWood.x);
    return mix(c,c*vec3(.60,.46,.46),seam*(1.-smoothstep(.5,2.4,e)));
  }`,H=`
  varying vec3 vP,vN,vC;varying float vH;uniform float uTime,uSway,uBeat;
  void main(){
    mat4 m=modelMatrix;
    #ifdef USE_INSTANCING
      m=m*instanceMatrix;
    #endif
    vec4 p=m*vec4(position,1.);
    mat3 b=mat3(m);
    vN=b*(normal/vec3(dot(b[0],b[0]),dot(b[1],b[1]),dot(b[2],b[2])));
    vH=position.y;
    #ifdef SWAY
      float swing=uSway*max(0.,position.y)*length(b[1]);
      p.x+=swing*sin(uTime*1.1+p.x*.21+p.z*.17+position.y*.35);
      p.z+=swing*.6*cos(uTime*.83+p.x*.13+p.z*.23);
    #endif
    #ifdef FLAP
      p.xyz+=b[1]*abs(position.x)*uSway*sin(uTime*uBeat+m[3].x*.7+m[3].z*.3);
    #endif
    #ifdef SWIM
      p.xyz+=b[0]*uSway*sin(uTime*uBeat+position.z*2.2+m[3].x)*(position.z+.35);
    #endif
    vC=vec3(1.);
    #ifdef USE_COLOR
      vC=color;
    #endif
    #ifdef USE_INSTANCING_COLOR
      vC*=instanceColor;
    #endif
    vP=p.xyz;gl_Position=projectionMatrix*viewMatrix*p;
  }`,ue=`
  varying vec3 vP,vN,vC;varying float vH;
  ${ce}${Y}
  uniform vec3 uPatch,uPatch2;uniform vec4 uGrain;uniform float uGlow;
  ${Ue}
  #ifdef PLANKS
    ${Re}
  #endif
  void main(){
    #ifdef FLAT
      vec3 n=normalize(cross(dFdx(vP),dFdy(vP)));
    #else
      vec3 n=normalize(vN);
      if(!gl_FrontFacing)n=-n;
    #endif
    vec3 c=vC;float d=distance(vP,cameraPosition);
    #ifdef GROUND
      // Painted patches with a crisp brush edge. They melt before they shimmer.
      vec2 q=vP.xz*uGrain.x;
      float g=blot(q),wide=fwidth(g)*.8+.004,keep=1.-smoothstep(.10,.30,wide);
      c=mix(c,c*uPatch,keep*smoothstep(uGrain.y-wide,uGrain.y+wide,g));
      float g2=blot(q*3.1+19.);wide=fwidth(g2)*.8+.004;keep=1.-smoothstep(.10,.30,wide);
      c=mix(c,c*uPatch2,keep*smoothstep(uGrain.z-wide,uGrain.z+wide,g2));
    #endif
    #ifdef SQUARED
      c=squared(c,vP.xz);
    #endif
    #ifdef PLANKS
      c=wood(c,vP.xz);
    #endif
    #ifdef STRATA
      #ifdef BANDS
        float y=vH*uGrain.x+uGrain.w*(.6*sin(vP.x*.016+vH*.008)+.4*sin(vP.z*.027+1.));
      #else
        float y=vP.y*uGrain.x+.35*sin(vP.x*.05)+.3*cos(vP.z*.043);
      #endif
      float s=fract(y),w=fwidth(y)*.8+.004,keepS=1.-smoothstep(.18,.5,w);
      c=mix(c,c*uPatch,keepS*(smoothstep(.0,w,s)-smoothstep(uGrain.y-w,uGrain.y+w,s)));
      s=fract(y*2.7+.4);w*=2.7;keepS=1.-smoothstep(.18,.5,w);
      c=mix(c,c*uPatch2,keepS*(smoothstep(.0,w,s)-smoothstep(uGrain.z-w,uGrain.z+w,s)));
    #endif
    #ifdef WINDOWS
      vec3 lamp=uPatch;float lampOn=0.;
      if(abs(n.y)<.5){
        vec2 qw=vec2(abs(n.x)>abs(n.z)?vP.z:vP.x,vP.y)/uGrain.xy,iw=floor(qw),fw=fract(qw),ww=fwidth(qw)+.001;
        float distant=smoothstep(.20,.62,max(ww.x,ww.y)),rnd=hash(iw+floor(n.xz*2.+.5)*31.);
        vec2 pane=smoothstep(.20-ww,.20+ww,fw)*(1.-smoothstep(.80-ww,.80+ww,fw));
        float glass=pane.x*pane.y,on=step(1.-uGrain.z,rnd);
        lamp=mix(uPatch,uPatch2,step(.70,fract(rnd*57.31)));
        lampOn=mix(glass*on,uGrain.z*.34,distant);
        c*=1.-.30*glass*(1.-on)*(1.-distant);
      }
    #endif
    float l=dot(n,uSun),aa=clamp(fwidth(l)*.75,.01,.2);
    #ifdef FLAT
      aa=.01;
    #endif
    vec3 tone=mix(mix(uShade,uHalf,smoothstep(.04-aa,.04+aa,l)),uLit,smoothstep(.55-aa,.55+aa,l));
    c=mix(c*tone,c,uGlow);
    #ifdef WINDOWS
      c=mix(c,lamp,lampOn);
    #endif
    c=air(c,vP,d);
    gl_FragColor=vec4(c,1.);
    #include <colorspace_fragment>
    gl_FragColor.a=near5(d);
  }`,Ve=`
  varying vec3 vP,vN,vC;varying float vH;
  ${ce}${Y}
  uniform vec3 uDeep,uShallow,uFoam,uGlint;uniform vec4 uRipple;
  void main(){
    float d=distance(vP,cameraPosition);
    vec3 eye=normalize(cameraPosition-vP);
    float shore=vC.r;
    vec2 q=vP.xz*uRipple.x;
    float a=blot(q+vec2(uTime*.05,uTime*.035)*uRipple.y),b=blot(q*vec2(.55,1.9)-vec2(uTime*.07,0.)*uRipple.y+4.);
    float w=fwidth(a)+.006,keep=1.-smoothstep(.12,.34,w);
    vec3 c=mix(uDeep,uShallow,smoothstep(.25,.75,shore));
    c=mix(c,mix(c,uShallow,.55),keep*smoothstep(.56-w,.56+w,a));
    float wb=fwidth(b)+.006,line=smoothstep(.615-wb,.615+wb,b)-smoothstep(.655-wb,.655+wb,b);
    c=mix(c,uGlint,(1.-smoothstep(.12,.34,wb))*line*.75);
    // The sun lies on the water as a ragged, stepped path of light.
    float shine=max(0.,dot(normalize(vec3(uSun.x,0.,uSun.z)),-normalize(vec3(eye.x,0.,eye.z))));
    float road=smoothstep(.955,.995,shine+.03*(a-.5))*smoothstep(.02,.4,uSun.y+.35);
    c=mix(c,uGlint,road*uRipple.w*smoothstep(.42,.5,a+.25*road));
    float lap=shore+.10*(a-.5)+.035*sin(uTime*.9+vP.x*.35+vP.z*.21);
    float wl=fwidth(lap)+.01;
    c=mix(c,uFoam,uRipple.z*(smoothstep(.80-wl,.80+wl,lap)*(1.-smoothstep(.885-wl,.885+wl,lap))+smoothstep(.95-wl,.95+wl,lap)));
    c=air(c,vP,d);
    gl_FragColor=vec4(c,1.);
    #include <colorspace_fragment>
    gl_FragColor.a=near5(d);
  }`,fe="varying vec3 vDir;void main(){vDir=position;vec4 p=projectionMatrix*mat4(mat3(viewMatrix))*vec4(position,1.);gl_Position=p.xyww;gl_Position.z=p.w*.9999995;}",Ne=`
  varying vec3 vDir;uniform float uTime;
  uniform vec3 uTop,uMid,uLow,uSunDir,uSunColour,uGlow,uCloud,uCloudShade,uAurora;uniform vec4 uVeil;uniform vec3 uDisc;
  ${Y}
  void main(){
    vec3 d=normalize(vDir);float y=d.y;
    float t=smoothstep(-.02,.30,y),u=smoothstep(.22,.86,y);
    float step5=floor(t*6.+.5)/6.;t=mix(t,step5,.42);
    vec3 c=mix(mix(uLow,uMid,t),uTop,u);
    float s=dot(d,uSunDir);
    // Light is added to the sky, never mixed into it: blue and gold would turn grey.
    float warm=smoothstep(uDisc.y,1.,s),ring=smoothstep(mix(uDisc.x,uDisc.y,.16)-.0006,mix(uDisc.x,uDisc.y,.16)+.0006,s);
    c=1.-(1.-c)*(1.-uGlow*(.42*warm*warm+.13*ring)*min(1.,uDisc.z+.4));
    #ifdef RAYS
      // Rays that turn slowly, and a golden rim: a Sun to look for.
      vec3 r=normalize(cross(vec3(0.,1.,0.),uSunDir)),q=cross(uSunDir,r);
      float around=atan(dot(d,q),dot(d,r)),a=acos(clamp(s,-1.,1.)),o=acos(uDisc.x),e=fwidth(a)+.0004;
      c=1.-(1.-c)*(1.-uGlow*.62*smoothstep(-.10,.10,sin(around*9.+uTime*.05))*exp(-(a-o)*8.)*smoothstep(o*1.16,o*1.42,a));
      c=mix(c,uGlow,smoothstep(o*1.15+e,o*1.15-e,a));
    #endif
    float edge=fwidth(s)+.00002;
    c=mix(c,mix(uSunColour,vec3(1.),.45),smoothstep(uDisc.x-edge,uDisc.x+edge,s)*uDisc.z);
    #ifdef STARS
      vec3 g=d*110.;vec3 i=floor(g);float h=hash(i.xy+i.z*17.13);
      vec3 f=fract(g)-.5;float star=smoothstep(.30*h,.0,length(f))*step(.955,h)*smoothstep(.04,.30,y);
      c+=vec3(1.,.96,.84)*star*(.55+.45*sin(uTime*1.3+h*90.));
    #endif
    #ifdef AURORA
      float x=atan(d.z,d.x);
      for(int k=0;k<3;k++){
        float o=float(k);
        float base=.20+.11*o+.055*sin(x*2.+o*2.1+uTime*.05)+.03*sin(x*5.+o+uTime*.08);
        float band=smoothstep(base-.012,base+.004,y)*(1.-smoothstep(base+.02,base+.24,y));
        float rays=.55+.45*cell(vec2(x*26.+o*9.,uTime*.12+o));
        c=mix(c,uAurora*(1.-.18*o)+vec3(.12*o,0.,.16*o),band*rays*.62*smoothstep(-.35,.3,sin(x+o*.7+.4)));
      }
    #endif
    if(uVeil.x>0.&&y>.015){
      vec2 p=d.xz/(y+.16)*uVeil.y+vec2(uTime*.0035,0.);
      float n=blot(p)*.72+cell(p*4.7+3.)*.28,m=blot(p+uSunDir.xz*.11)*.72+cell((p+uSunDir.xz*.11)*4.7+3.)*.28;
      float w=fwidth(n)+.008,open=1.-smoothstep(.10,.30,w);
      float body=smoothstep(uVeil.z-w,uVeil.z+w,n)*open*smoothstep(.015,.10,y)*uVeil.x;
      float lit=smoothstep(-.012,.012,n-m+.015);
      c=mix(c,mix(uCloudShade,uCloud,lit),body*(1.-.45*smoothstep(.55,.95,y)));
    }
    gl_FragColor=vec4(c,1.);
    #include <colorspace_fragment>
    #ifndef SOLID
      gl_FragColor.a=.004;
    #endif
  }`,Oe=`
  varying vec3 vP,vN,vC;varying float vH;uniform float uTime;uniform vec3 uTint;uniform vec4 uFlow;
  varying vec2 vU;${Y}
  void main(){
    float a=1.;
    #ifdef FALLS
      float run=vU.y*uFlow.x+uTime*uFlow.y,strand=cell(vec2(vU.x*uFlow.z,run*.55)),fine=cell(vec2(vU.x*uFlow.z*3.1+5.,run*1.7));
      float g=strand*.65+fine*.35,w=fwidth(g)+.02;
      a=mix(.62,1.,smoothstep(.47-w,.47+w,g))*smoothstep(0.,.06,vU.x)*smoothstep(1.,.94,vU.x);
    #else
      a=smoothstep(0.,.35,vU.x)*smoothstep(1.,.65,vU.x)*smoothstep(0.,uFlow.x,vU.y)*smoothstep(1.,uFlow.y,vU.y);
      a*=1.-uFlow.z*(.5+.5*sin(uTime*.4+vP.x*.3+vP.z*.2));
    #endif
    gl_FragColor=vec4(uTint*vC,a*uFlow.w);
    #include <colorspace_fragment>
  }`,Ie=(t,[F,D,L,j,$])=>({uGrid:{value:new t.Vector4(F,D,L,j)},uGridInk:{value:new t.Color($)}}),_e=(t,F)=>({uWood:{value:new t.Vector3(...F)}});function Ke(t,F,{detail:D=1,sun:L=[-.46,.62,.4],shade:j=[.5,.47,.74],half:$=[.84,.83,.94],lit:le=[1.05,1.02,.96],haze:ne="#cfe4ff",hazeHigh:me=null,air:de=[260,.86,90]}={}){let y=se(F),q=new t.Scene,K=new Set,Z=[];q.name="Landscape • "+F,q.matrixAutoUpdate=!1;let S=e=>new t.Color(e),N=e=>new t.Vector3(...e),U={uTime:{value:0},uSun:{value:N(L).normalize()},uShade:{value:N(j)},uHalf:{value:N($)},uLit:{value:N(le)},uHaze:{value:S(ne)},uHazeHigh:{value:S(me||ne)},uAir:{value:N(de)}},C=e=>(K.add(e),e),Q=new Map;function I(e={}){let o=JSON.stringify(e);if(Q.has(o))return Q.get(o);let n={};e.flat&&(n.FLAT=1),e.ground&&(n.GROUND=1),(e.strata||e.bands)&&(n.STRATA=1),e.bands&&(n.BANDS=1),e.windows&&(n.WINDOWS=1),e.grid&&(n.SQUARED=1),e.wood&&(n.PLANKS=1),e.sway&&(n.SWAY=1),e.flap&&(n.FLAP=1),e.swim&&(n.SWIM=1);let[u=1,r=.5,i=.5,a="#ffffff",f="#ffffff",d=1]=e.ground||e.strata||e.bands||e.windows||[],c=C(new t.ShaderMaterial({name:"Landscape paint",defines:n,vertexColors:!0,side:e.side??t.DoubleSide,vertexShader:H,fragmentShader:ue,toneMapped:!1,fog:!1,uniforms:{...U,uSway:{value:e.sway||e.flap||e.swim||0},uBeat:{value:e.beat||6},uGlow:{value:e.glow||0},...e.grid?Ie(t,e.grid):{},...e.wood?_e(t,e.wood):{},uGrain:{value:new t.Vector4(u,r,i,d)},uPatch:{value:S(a)},uPatch2:{value:S(f)}}}));return Q.set(o,c),c}function pe(e,{sway:o=0}={}){let n={LEAF:1};return o&&(n.SWAY=1),C(new t.ShaderMaterial({name:"Landscape leaves",defines:n,vertexColors:!0,side:t.DoubleSide,toneMapped:!1,fog:!1,vertexShader:H.replace("void main(){","varying vec2 vU;void main(){vU=uv;"),fragmentShader:ue.replace("void main(){","varying vec2 vU;uniform sampler2D uMap;void main(){vec4 leaf=texture2D(uMap,vU);if(leaf.a<.38)discard;").replace("if(!gl_FrontFacing)n=-n;","").replace("vec3 c=vC;","vec3 c=vC*leaf.rgb;"),uniforms:{...U,uMap:{value:e},uSway:{value:o},uBeat:{value:1},uGlow:{value:0},uGrain:{value:new t.Vector4},uPatch:{value:S("#ffffff")},uPatch2:{value:S("#ffffff")}}}))}function ve(e,o=I(),{name:n="",dynamic:u=!1,order:r=0}={}){let i=new t.Mesh(C(e),o);return i.name=n,i.matrixAutoUpdate=u,i.updateMatrix(),i.renderOrder=r,q.add(i),i}function X(e,o,n=I(),{name:u="",order:r=0,cull:i=!0}={}){let a=new t.InstancedMesh(C(e),n,Math.max(1,o.length)),f=new t.Matrix4,d=new t.Quaternion,c=new t.Euler,x=new t.Vector3,p=new t.Vector3,m=new t.Color,s=o.some(l=>l[5]);return o.forEach(([l,w,v,h=1,b=0,g,M=0,G=0],A)=>{typeof h=="number"?x.setScalar(h):x.set(...h),a.setMatrixAt(A,f.compose(p.set(l,w,v),d.setFromEuler(c.set(M,b,G,"YXZ")),x)),s&&a.setColorAt(A,m.set(g||"#ffffff"))}),a.count=o.length,a.name=u,a.matrixAutoUpdate=!1,a.renderOrder=r,i?a.computeBoundingSphere():a.frustumCulled=!1,C(a),q.add(a),a}function he({top:e,mid:o,low:n,sun:u=L,sunColour:r="#fff3c4",glow:i=r,disc:a=.9993,halo:f=.9,discOn:d=1,clouds:c=null,cloud:x="#ffffff",cloudShade:p="#c9cdf0",stars:m=!1,aurora:s=null,rays:l=!1}){let w={};l&&(w.RAYS=1),m&&(w.STARS=1),s&&(w.AURORA=1);let v=C(new t.ShaderMaterial({name:"Landscape sky",defines:w,vertexShader:fe,fragmentShader:Ne,side:t.BackSide,depthWrite:!1,toneMapped:!1,fog:!1,uniforms:{uTime:U.uTime,uTop:{value:S(e)},uMid:{value:S(o)},uLow:{value:S(n)},uSunDir:{value:N(u).normalize()},uSunColour:{value:S(r)},uGlow:{value:S(i)},uDisc:{value:new t.Vector3(a,f,d)},uCloud:{value:S(x)},uCloudShade:{value:S(p)},uAurora:{value:S(s||"#000000")},uVeil:{value:c?new t.Vector4(...c,0):new t.Vector4}}})),h=new t.Mesh(C(new t.SphereGeometry(10,24,14)),v);return h.frustumCulled=!1,h.renderOrder=900,h.name="Sky",h.matrixAutoUpdate=!1,q.add(h),h}function we(e,{low:o="#2b2f63",glow:n=.3}={}){let u=C(new t.ShaderMaterial({name:"Landscape stars",vertexShader:fe,side:t.BackSide,depthWrite:!1,toneMapped:!1,fog:!1,uniforms:{uTime:U.uTime,uMap:{value:C(e)},uLow:{value:S(o)},uRise:{value:n}},fragmentShader:`
      varying vec3 vDir;uniform sampler2D uMap;uniform vec3 uLow;uniform float uRise;
      void main(){
        vec3 d=normalize(vDir);
        vec2 q=vec2(.5+atan(d.z,d.x)*.159154943,.5+asin(clamp(d.y,-1.,1.))*.318309886),ax=dFdx(q),ay=dFdy(q);
        ax.x-=floor(ax.x+.5);ay.x-=floor(ay.x+.5);
        vec3 c=textureGrad(uMap,q,ax,ay).rgb;
        gl_FragColor=vec4(mix(c,uLow,uRise*smoothstep(.34,-.05,d.y)),1.);
        #include <colorspace_fragment>
        #ifndef SOLID
          gl_FragColor.a=.004;
        #endif
      }`})),r=new t.Mesh(C(new t.SphereGeometry(10,32,20)),u);return r.frustumCulled=!1,r.renderOrder=900,r.name="Stars",r.matrixAutoUpdate=!1,q.add(r),r}function xe({deep:e,shallow:o,foam:n="#ffffff",glint:u="#ffffff",ripple:r=[.09,1,1,1]}){return C(new t.ShaderMaterial({name:"Landscape water",vertexColors:!0,vertexShader:H,fragmentShader:Ve,toneMapped:!1,fog:!1,uniforms:{...U,uSway:{value:0},uBeat:{value:1},uDeep:{value:S(e)},uShallow:{value:S(o)},uFoam:{value:S(n)},uGlint:{value:S(u)},uRipple:{value:new t.Vector4(...r)}}}))}function ye({tint:e="#ffffff",flow:o=[.2,.6,.2,.4],falls:n=!1,additive:u=!1}){return C(new t.ShaderMaterial({name:"Landscape veil",defines:n?{FALLS:1}:{},vertexColors:!1,vertexShader:H.replace("void main(){","varying vec2 vU;void main(){vU=uv;"),fragmentShader:Oe,side:t.DoubleSide,transparent:!0,depthWrite:!1,toneMapped:!1,fog:!1,blending:t.CustomBlending,blendSrc:t.SrcAlphaFactor,blendDst:u?t.OneFactor:t.OneMinusSrcAlphaFactor,blendSrcAlpha:t.ZeroFactor,blendDstAlpha:t.OneFactor,uniforms:{uTime:U.uTime,uSway:{value:0},uBeat:{value:1},uTint:{value:S(e)},uFlow:{value:new t.Vector4(...o)}}}))}function J(){let e=[],o=[],n=[],u=[],r=new t.Matrix4,i=new t.Matrix3,a=new t.Vector3,f=new t.Quaternion,d=new t.Euler,c=new Map,x=w=>{let v=c.get(w);return v||c.set(w,v=S(w)),v};function p(w,v,h=[0,0,0],b=[0,0,0],g=1){r.compose(new t.Vector3(...h),f.setFromEuler(d.set(...b,"YXZ")),typeof g=="number"?new t.Vector3(g,g,g):new t.Vector3(...g)),i.getNormalMatrix(r);let M=e.length/3,{position:G,normal:A,color:k}=w.attributes;for(let z=0;z<G.count;z++){a.fromBufferAttribute(G,z);let te=a.x,B=a.y,E=a.z;a.applyMatrix4(r),e.push(a.x,a.y,a.z);let ke=a.x,Le=a.y,qe=a.z;if(a.fromBufferAttribute(A,z).applyMatrix3(i).normalize(),o.push(a.x,a.y,a.z),v){let oe=x(typeof v=="function"?v(te,B,E,a.x,a.y,a.z,ke,Le,qe):v);n.push(oe.r,oe.g,oe.b)}else n.push(k.getX(z),k.getY(z),k.getZ(z))}let P=w.index?.array,O=P?P.length:G.count,V=r.determinant()<0;for(let z=0;z<O;z+=3){let te=P?P[z]:z,B=P?P[z+1]:z+1,E=P?P[z+2]:z+2;u.push(M+te,M+(V?E:B),M+(V?B:E))}return l}function m(w,v){let[h,b,g]=w.map(A=>new t.Vector3(...A)),M=b.clone().sub(h).cross(g.clone().sub(h)).normalize(),G=e.length/3;w.forEach((A,k)=>{e.push(...A),o.push(M.x,M.y,M.z);let P=x(Array.isArray(v)?v[k]:v);n.push(P.r,P.g,P.b)});for(let A=2;A<w.length;A++)u.push(G,G+A-1,G+A);return l}function s(){let w=ae(t,{position:e,normal:o,color:n,index:u});return w.computeBoundingSphere(),w}let l={put:p,quad:m,done:s,get size(){return e.length/3}};return l}let _=new Map,W=(e,o)=>(_.has(e)||_.set(e,o()),_.get(e)),T=(e=8,o=6)=>W("b"+e+"/"+o,()=>new t.SphereGeometry(1,e,o)),ge=()=>W("c",()=>new t.BoxGeometry(1,1,1)),Se=(e=1,o=1,n=8,u=!1)=>W(["t",e,o,n,u].join(),()=>new t.CylinderGeometry(e,o,1,n,1,u).translate(0,.5,0)),be=(e=8)=>W("k"+e,()=>new t.ConeGeometry(1,1,e).translate(0,.5,0));function Me(e=.28,o=1,n=0){let u=new t.IcosahedronGeometry(1,o),r=u.attributes.position,i=new t.Vector3,a=new Map;for(let f=0;f<r.count;f++){i.fromBufferAttribute(r,f);let d=i.toArray().map(c=>c.toFixed(3)).join();a.has(d)||a.set(d,1-e*y()),i.multiplyScalar(a.get(d)),n&&i.y<-n&&(i.y=-n),r.setXYZ(f,i.x,i.y,i.z)}return u.computeVertexNormals(),u}function ie({height:e,fill:o,inner:n=8,outer:u=1100,rings:r=34,spokes:i=84,grow:a=1.9}){r=Math.round(r*(.55+.45*D)),i=Math.round(i*(.6+.4*D));let f=[],d=[],c=[],x=[],p=new t.Color;for(let m=0;m<=r;m++){let s=n+(u-n)*Math.pow(m/r,a*1.6);for(let l=0;l<=i;l++){let w=l%i/i*R+(m%2?.5:0)*R/i,v=Math.cos(w)*s,h=Math.sin(w)*s,b=e(v,h,s);f.push(v,b,h);let g=Math.max(.4,s*.02),M=e(v+g,h,s)-e(v-g,h,s),G=e(v,h+g,s)-e(v,h-g,s),A=Math.hypot(M,2*g,G);if(x.push(-M/A,2*g/A,-G/A),p.set(o(v,h,b,s)),d.push(p.r,p.g,p.b),m&&l){let k=i+1,P=(m-1)*k+l-1,O=P+1,V=m*k+l-1,z=V+1;m%2?c.push(P,O,V,O,z,V):c.push(P,z,V,P,O,z)}}}return ae(t,{position:f,normal:x,color:d,index:c})}let ze=e=>ie({...e,height:()=>e.level??0,fill:(o,n,u,r)=>{let i=Math.max(0,Math.min(1,e.shore?.(o,n,r)??0));return"rgb("+[i,i,i].map(a=>Math.round(255*(a<=.0031308?a*12.92:1.055*a**(1/2.4)-.055))).join()+")"}});function re(e,o,n){let u=[],r=[],i=new t.Color,a=(d,c,x,p,m)=>{u.push(...d,...c,...x),i.set(n(p,m,(d[1]+c[1]+x[1])/3));for(let s=0;s<3;s++)r.push(i.r,i.g,i.b)};for(let d=1;d<e.length;d++)for(let c=0;c<o;c++){let x=(c+1)%o,p=e[d-1][c],m=e[d-1][x],s=e[d][c],l=e[d][x];a(p,s,m,d,c),(s[0]!==l[0]||s[2]!==l[2])&&a(m,s,l,d,c)}let f=new t.BufferGeometry;return f.setAttribute("position",new t.Float32BufferAttribute(u,3)),f.setAttribute("color",new t.Float32BufferAttribute(r,3)),f.computeVertexNormals(),f}function Ae(e,o,{sides:n=12,steps:u=6,rough:r=.24,sharp:i=1.25,bands:a,snow:f=null,squash:d=1,lean:c=0}={}){n+=n%2;let x=y()*9,p=[],m=Array.from({length:n},(s,l)=>l%2?1-r*(1.1+.7*y()):1+r*.5*y());for(let s=0;s<=u;s++){let l=s/u,w=(1-l)**i,v=[];for(let h=0;h<n;h++){let b=(h+.35*(y()-.5))/n*R+x,g=o*w*(m[h]*(1-.3*l)+.3*l)*(1+r*.45*(y()-.5)),M=s===u?e:s?e*(l+r*(.16*(y()-.5)+(h%2?-.05:.06)*Math.sin(l*Math.PI))):0;v.push(s===u?[c*o,e,0]:[Math.cos(b)*g+c*l*o,M,Math.sin(b)*g*d])}p.push(v)}return re(p,n,(s,l,w)=>{let v=w/e+.07*Math.sin(l*2.4+x)+.06*(y()-.5)-(l%2?.05:0);if(f&&v>f[0])return f[1];let h=a[0][1];for(let[b,g]of a)v>=b&&(h=g);return h})}function Pe(e,o,{sides:n=14,rough:u=.22,fill:r,profile:i=[[1.62,0],[1.26,.2],[1.04,.34],[.985,.62],[.97,.9],[.9,1]],squash:a=1}={}){let f=y()*9,d=Array.from({length:n},(p,m)=>1-u*y()-(m%3===1?u*.45:0)),c=[...i,[0,i.at(-1)[1]]],x=c.map(([p,m],s)=>d.map((l,w)=>{if(!p)return[0,o*m,0];let v=w/n*R+f,h=e*p*(l+(y()-.5)*u*.22);return[Math.cos(v)*h,o*m+(s?o*.018*(y()-.5):0),Math.sin(v)*h*a]}));return re(x,n,(p,m)=>{let[s,l]=c[p],[w,v]=c[p-1];return r((v+l)/2,s?(w+s)/2:0,m,p)})}function Ge(e,o,n,u,r="Flock"){let i=X(e,Array.from({length:o},(p,m)=>n(m,0)).map(([p,m,s,l,w,v,h])=>[p,m,s,w,l,null,v,h]),u,{name:r,cull:!1}),a=new t.Matrix4,f=new t.Quaternion,d=new t.Euler,c=new t.Vector3,x=new t.Vector3;return i.instanceMatrix.setUsage(t.DynamicDrawUsage),Z.push((p,m)=>{for(let s=0;s<o;s++){let[l,w,v,h,b,g=0,M=0]=n(s,m);i.setMatrixAt(s,a.compose(x.set(l,w,v),f.setFromEuler(d.set(g,h,M,"YXZ")),c.setScalar(b)))}i.instanceMatrix.needsUpdate=!0}),i}function Ce({body:e="#ffffff",wing:o="#ffffff",tip:n=null,span:u=1,chord:r=.34,length:i=.8,tail:a=.35}={}){let f=J();f.put(T(6,5),e,[0,0,0],[0,0,0],[.11,.1,i*.5]);for(let d of[-1,1]){let c=[0,.02,-r*.6],x=[d*u*.55,.05,-r*.72],p=[d*u*.55,.05,r*.3],m=[0,.02,r*.55],s=[d*u,.02,r*.02];f.quad(d>0?[c,x,p,m]:[c,m,p,x],o),f.quad(d>0?[x,s,p]:[x,p,s],n||o)}return a&&f.quad([[0,.01,i*.38],[a*.4,.01,i*.5+a],[-a*.4,.01,i*.5+a]],n||o),f.done()}function ee(e=7,o=8,n=6,u=["#ffffff","#ffffff"]){let r=J();for(let f=0;f<e;f++){let d=e>1?f/(e-1)*2-1:0,c=(1-.62*d*d)*(.78+.4*y());r.put(T(o,n),(x,p)=>p<-.28?u[1]:u[0],[d*1.55+(y()-.5)*.2,c*.4+.05*y(),(y()-.5)*.7],[0,0,0],[c*.74,c*(.62+.22*y()),c*.64])}let i=r.done(),a=i.attributes.position;for(let f=0;f<a.count;f++)a.getY(f)<0&&a.setY(f,a.getY(f)*.16);return i}function De(e,{near:o=160,far:n=620,low:u=40,high:r=130,size:i=[26,60],colours:a,sector:f=null,tint:d=null}={}){let c=[ee(7,13,9,a),ee(5,13,9,a)],x=[[],[]];for(let p=0;p<e;p++){let m=f?f[0]+y()*(f[1]-f[0]):(p+.7*y())/e*R,s=o+y()*(n-o),l=i[0]+y()*(i[1]-i[0]);x[p%2].push([Math.cos(m)*s,u+y()*(r-u)+s*.05,Math.sin(m)*s,[l,l*.72,l*.8],-m+Math.PI/2+(y()-.5)*.6,d])}return x.map((p,m)=>X(c[m],p,I({glow:.55}),{name:"Clouds "+m}))}function Fe(e,{from:o=14,to:n=90,power:u=1.4,gap:r=2.4,skip:i=()=>!1,sector:a=null}={}){let f=[],d=new Map,c=r;for(let x=0;f.length<e&&x<e*14;x++){let p=a?a[0]+y()*(a[1]-a[0]):y()*R,m=o+(n-o)*y()**u,s=Math.cos(p)*m,l=Math.sin(p)*m;if(Math.abs(s)<13.3&&Math.abs(l)<12.3||i(s,l,m))continue;let w=Math.floor(s/c),v=Math.floor(l/c),h=r*(1+m*.012),b=!0;for(let M=-1;M<=1&&b;M++)for(let G=-1;G<=1&&b;G++)for(let[A,k]of d.get(w+M+","+(v+G))||[])if((A-s)**2+(k-l)**2<Math.min(h*h,c*c)){b=!1;break}if(!b)continue;let g=w+","+v;d.has(g)||d.set(g,[]),d.get(g).push([s,l]),f.push([s,l,m])}return f}return{T:t,R:y,TAU:R,scene:q,detail:D,light:U,paint:I,leaves:pe,add:ve,many:X,sky:he,starlight:we,water:xe,veil:ye,bag:J,ball:T,cube:ge,tube:Se,cone:be,rock:Me,land:ie,sea:ze,peak:Ae,mesa:Pe,flock:Ge,wings:Ce,cloud:ee,clouds:De,scatter:Fe,pick:e=>e[Math.floor(y()*e.length)],between:(e,o)=>e+(o-e)*y(),own:C,colour:S,ticker:e=>Z.push(e),n:e=>Math.max(1,Math.round(e*D)),finish(e={}){for(let o of _.values())C(o);return{scene:q,update(o,n){U.uTime.value=n;for(let u of Z)u(o,n)},dispose(){for(let o of K)o.dispose?.();K.clear()},...e}}}}var Ze=(t,F,D)=>{let L=Math.max(0,Math.min(1,(D-t)/(F-t)));return L*L*(3-2*L)},Qe=(t,F,D=1)=>Math.sin(t*.021*D+1.3)*Math.cos(F*.017*D-.4)*.6+Math.sin((t+F)*.043*D)*.26+Math.cos((t-F*1.3)*.031*D+2)*.3;export{ce as a,Y as b,Ue as c,Re as d,Ie as e,_e as f,Ke as g,Ze as h,Qe as i};
