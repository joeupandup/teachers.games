var K=[.905,.925,1],I=Math.PI*2,oe=[-.4556,.7594,.4641],de=`#version 300 es
  layout(location=0)in vec3 p;layout(location=1)in vec3 n;layout(location=2)in float c;layout(location=3)in vec3 at;
  uniform mat3 uTurn;uniform vec3 uEye;uniform vec4 uLens;uniform vec2 uDepth;uniform float uScale;uniform sampler2D uPaint;
  out vec3 vN;out vec3 vC;out vec3 vP;
  void main(){
    float s=sin(at.x),k=cos(at.x);
    vec3 q=p*uScale;q=vec3(q.x*k-q.z*s,q.y+at.y,q.x*s+q.z*k);
    vN=vec3(n.x*k-n.z*s,n.y,n.x*s+n.z*k);vP=q;
    vC=texelFetch(uPaint,ivec2(int(c*255.+.5),int(at.z)),0).rgb;vC*=vC;
    vec3 v=uTurn*(q-uEye);
    gl_Position=vec4(v.x*uLens.x-v.z*uLens.z,v.y*uLens.y-v.z*uLens.w,v.z*uDepth.x+uDepth.y,-v.z);
  }`,re=`
  uniform vec3 uEye;uniform vec4 uVeil;
  vec3 veil(vec3 c,vec3 p){
    float d=length(p-uEye);
    float k=smoothstep(uVeil.x,uVeil.y,d);
    c*=mix(vec3(1.),vec3(.60,.56,.86),k*uVeil.z);
    return mix(c,vec3(${K.map(n=>(n**2).toFixed(4))}),smoothstep(uVeil.y,uVeil.y*1.9,d)*uVeil.w);
  }`,xe=`#version 300 es
  precision highp float;precision highp int;
  in vec3 vN;in vec3 vC;in vec3 vP;out vec4 o;${re}
  const vec3 dark=vec3(.535,.490,.760),half_=vec3(.845,.830,.945),lit=vec3(1.045,1.025,.975);
  void main(){
    vec3 n=normalize(vN);if(!gl_FrontFacing)n=-n;
    float l=dot(n,vec3(${oe})),a=clamp(fwidth(l)*.75,.012,.2);
    vec3 c=vC*mix(mix(dark,half_,smoothstep(.05-a,.05+a,l)),lit,smoothstep(.56-a,.56+a,l));
    vec3 eye=normalize(uEye-vP),s=fwidth(n);
    float round_=smoothstep(.0006,.0032,s.x+s.y+s.z),shine=dot(n,normalize(eye+vec3(${oe})));
    c=mix(c,vec3(1.,.965,.90),smoothstep(.972,.980,shine)*round_*.5);
    o=vec4(sqrt(clamp(veil(c,vP),0.,1.)),1.);
  }`,Re=`#version 300 es
  layout(location=0)in vec3 p;layout(location=1)in vec2 t;layout(location=3)in vec4 at;
  uniform mat3 uTurn;uniform vec3 uEye;uniform vec4 uLens;uniform vec2 uDepth;uniform int uKind;
  out vec2 vT;out vec3 vP;flat out float vTile;
  void main(){
    vec3 q;vT=t;vTile=at.z;
    if(uKind==2){
      // Always towards the eye. at: position and size in one instance.
      vec2 r=p.xy*at.w;q=vec3(at.xyz)+transpose(uTurn)*vec3(r,0.);vTile=0.;vT.x=(t.x+float(gl_InstanceID%4))*.25;
    }else{
      float s=sin(at.x),k=cos(at.x);
      q=vec3(p.x*k-p.z*s,p.y+at.y,p.x*s+p.z*k);
    }
    vP=q;vec3 v=uTurn*(q-uEye);
    gl_Position=vec4(v.x*uLens.x-v.z*uLens.z,v.y*uLens.y-v.z*uLens.w,v.z*uDepth.x+uDepth.y,-v.z);
  }`,Ae=`#version 300 es
  precision highp float;precision highp int;
  in vec2 vT;in vec3 vP;flat in float vTile;out vec4 o;${re}
  uniform sampler2D uSheet,uGame;uniform int uKind;uniform vec2 uTiles;uniform float uOwn;
  void main(){
    vec4 c;
    if(uKind==0){
      vec2 cell=vec2(mod(vTile,uTiles.x),floor(vTile/uTiles.x));
      c=vTile==uOwn?texture(uGame,vT):texture(uSheet,(cell+clamp(vT,.008,.992))/uTiles);
    }else c=texture(uSheet,vT);
    if(c.a<.5)discard;
    c.rgb*=c.rgb;
    o=vec4(sqrt(clamp(uKind==2?c.rgb:veil(c.rgb,vP),0.,1.)),1.);
  }`,be=`#version 300 es
  void main(){vec2 p=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);gl_Position=vec4(p,0.,1.);}`,Fe=`#version 300 es
  precision highp float;precision highp int;
  uniform sampler2D uPaint,uFar;uniform vec2 uSize;uniform vec2 uClip;uniform float uWide,uInk,uMist,uSpeed,uTime;uniform vec2 uMiddle;
  out vec4 o;
  // What only hides something (the mask below the page) leaves no line.
  float inv(ivec2 p){return texelFetch(uPaint,p,0).a<.02?0.:1.-texelFetch(uFar,p,0).r;}
  float metres(float i){return uClip.x*uClip.y/(uClip.x+i*(uClip.y-uClip.x));}
  float hash(float n){return fract(sin(n*91.17)*4375.85);}
  // How far a point is from a ring of round clouds that closes on the middle.
  // Less than nothing: inside the cloud.
  float ring(vec2 q,float r,float n,float turn,float big){
    float a=atan(q.y,q.x)/${I.toFixed(6)}+turn,cell=floor(a*n),d=r-length(q);
    for(int i=-1;i<=1;i++){
      float h=hash(mod(cell+float(i),n)+n),b=((cell+float(i)+.5+.4*(h-.5))/n-turn)*${I.toFixed(6)};
      d=min(d,length(q-vec2(cos(b),sin(b))*(r+.03*h))-big*(.72+.62*h));
    }
    return d;
  }
  // past: how far outside the ring. Its rim is only drawn on the inner side,
  // or the corners between two round clouds would show as specks.
  vec4 cloud(float d,float past,vec3 body,float px,float line){
    float rim=1.-smoothstep(0.,.012,past);
    vec3 c=mix(body,vec3(1.),smoothstep(-.052-px,-.052,d)*rim);
    c=mix(c,vec3(.44,.40,.70),smoothstep(-.0085-px,-.0085+px,d)*line*rim);
    return vec4(c,smoothstep(px,-px,d));
  }
  void main(){
    ivec2 at=ivec2(gl_FragCoord.xy),top=ivec2(uSize)-1;
    vec4 paint=texelFetch(uPaint,at,0);vec3 c=paint.a>0.?paint.rgb/paint.a:vec3(0.);float cover=paint.a;
    if(uInk>0.){
      int w=int(max(1.,floor(uWide+.5)));
      ivec2 l=clamp(at-ivec2(w,0),ivec2(0),top),r=clamp(at+ivec2(w,0),ivec2(0),top),d=clamp(at-ivec2(0,w),ivec2(0),top),u=clamp(at+ivec2(0,w),ivec2(0),top);
      float k=inv(at);vec4 i=vec4(inv(l),inv(r),inv(d),inv(u));
      float z=metres(k);
      vec4 gap=(i-k)/max(vec4(1e-6),max(i,vec4(k)));
      float near=max(max(gap.x,gap.y),max(gap.z,gap.w)),bend=max(abs(i.x+i.y-2.*k),abs(i.z+i.w-2.*k))/max(k,1e-5);
      float ink=k<=0.?step(1e-5,max(max(i.x,i.y),max(i.z,i.w))):max(smoothstep(.010,.030,min(near,bend)),.62*smoothstep(.0045,.0125,bend)*(1.-smoothstep(26.,44.,z)));
      vec4 own=texelFetch(uPaint,gap.x==near?l:gap.y==near?r:gap.z==near?d:u,0);
      vec3 tone=own.a>0.?own.rgb/own.a:c;
      vec3 line=mix(vec3(.128,.098,.262),(k<=0.||near>.01?tone:c)*vec3(.36,.29,.46),.55);
      c=mix(c,line,k<=0.?1.:ink*.86*uInk);cover=max(cover,ink*uInk);
    }
    vec2 q=(gl_FragCoord.xy-uMiddle)/length(uSize)*2.;
    if(uSpeed>0.){
      // Streaks of light, as in a comic.
      float a=atan(q.y,q.x)/${I.toFixed(6)},n=74.,cell=floor(a*n),r=length(q),h=hash(cell+.5);
      float wedge=abs(fract(a*n)-.5)*2.,run=fract(h*7.+uTime*(1.1+h*1.3));
      float from=.20+run*1.1,len=.22+.30*h;
      float on=step(.52,hash(cell+floor(h*7.+uTime*(1.1+h*1.3))*3.7))*step(from,r)*step(r,from+len);
      float taper=.55*sin(3.14159*clamp((r-from)/len,0.,1.));
      c=mix(c,vec3(1.,.985,.93),on*smoothstep(taper+.08,taper-.08,wedge)*uSpeed*.78*step(.01,cover));
    }
    if(uMist>0.){
      float r=mix(1.34,-.34,uMist),px=2.2/length(uSize),line=1.-smoothstep(.80,.95,uMist);
      float wide=.055*smoothstep(.55,.95,r),l=length(q);
      vec4 far=cloud(ring(q,r-.085,13.,.31+uTime*.012,.165),l-r+.085-wide,vec3(.795,.825,.985),px,line),close=cloud(ring(q,r+.03,17.,-uTime*.01,.150),l-r-.03-wide,vec3(${K.join()}),px,line);
      close.a=max(close.a,smoothstep(.965,.995,uMist));close.rgb=mix(close.rgb,vec3(${K.join()}),smoothstep(.90,.99,uMist));
      c=mix(c,far.rgb,far.a);c=mix(c,close.rgb,close.a);cover=max(cover,max(far.a,close.a));
    }
    o=vec4(c*cover,cover);
  }`;function _e(n,r,c){let l=n.createProgram();for(let[m,T]of[[n.VERTEX_SHADER,r],[n.FRAGMENT_SHADER,c]]){let e=n.createShader(m);n.shaderSource(e,T),n.compileShader(e),n.attachShader(l,e)}return n.linkProgram(l),l}function ye(n,r){if(!n.getProgramParameter(r,n.LINK_STATUS)&&!n.isContextLost())throw Error([n.getProgramInfoLog(r),...n.getAttachedShaders(r).map(m=>n.getShaderInfoLog(m))].filter(Boolean).join(`
`));let c={},l=n.getProgramParameter(r,n.ACTIVE_UNIFORMS);for(let m=0;m<l;m++){let T=n.getActiveUniform(r,m).name;c[T]=n.getUniformLocation(r,T)}return{p:r,u:c}}var J=n=>Uint8Array.from(atob(n),r=>r.charCodeAt(0));function ie(n,{data:r,windows:c,floor:l,treasure:m,lines:T=!0}){let e=n.getContext("webgl2",{alpha:!0,antialias:!1,depth:!1,stencil:!1,premultipliedAlpha:!0,failIfMajorPerformanceCaveat:!0});if(!e)return null;let b=[[de,xe],[Re,Ae],[be,Fe]].map(t=>_e(e,...t)),[x,u,F]=b.map(t=>ye(e,t)),w=(t,o,i=e.STATIC_DRAW)=>{let a=e.createBuffer();return e.bindBuffer(t,a),e.bufferData(t,o,i),a},g=()=>{let t=e.createBuffer();return{b:t,put(o){e.bindBuffer(e.ARRAY_BUFFER,t),e.bufferData(e.ARRAY_BUFFER,o,e.DYNAMIC_DRAW)}}},s={};for(let[t,o]of Object.entries(r.parts)){let i=e.createVertexArray();e.bindVertexArray(i),w(e.ARRAY_BUFFER,J(o.v));for(let[R,_,A,E]of[[0,3,e.SHORT,0],[1,3,e.BYTE,6],[2,1,e.UNSIGNED_BYTE,9]])e.enableVertexAttribArray(R),e.vertexAttribPointer(R,_,A,!0,10,E);let a=J(o.i);w(e.ELEMENT_ARRAY_BUFFER,a);let y=g();y.put(new Float32Array(3)),e.enableVertexAttribArray(3),e.vertexAttribPointer(3,3,e.FLOAT,!1,12,0),e.vertexAttribDivisor(3,1),s[t]={vao:i,where:y,count:a.length/2,copies:0}}function C(t,o){let i=e.createVertexArray();e.bindVertexArray(i);let a=new Float32Array(t.length*5);t.forEach((R,_)=>a.set([...R,...o(R)],_*5)),w(e.ARRAY_BUFFER,a),e.enableVertexAttribArray(0),e.vertexAttribPointer(0,3,e.FLOAT,!1,20,0),e.enableVertexAttribArray(1),e.vertexAttribPointer(1,2,e.FLOAT,!1,20,12);let y=g();return y.put(new Float32Array(4)),e.enableVertexAttribArray(3),e.vertexAttribPointer(3,4,e.FLOAT,!1,16,0),e.vertexAttribDivisor(3,1),{vao:i,where:y,count:t.length,copies:0}}let{w:M,r:S,base:N}=r.window,L=[[0,.6*M+N,-S],[-.5*M,N,-S],[.5*M,N,-S]];for(let t=0;t<=14;t++){let o=t*Math.PI/14;L.push([.5*M*Math.cos(o),N+M*(.9+.5*Math.sin(o)),-S])}L.push([-.5*M,N,-S]);let B=C(L,([t,o])=>[.5+t/M,1-(o-N)/(1.4*M)]),z=[[0,-24.25,0]];for(let t=0;t<=48;t++){let o=t*I/48;z.push([10*Math.sin(o),-24.25,-10*Math.cos(o)])}let O=C(z,([t,,o])=>[.5+t/20,.5+o/20]),k=C([[-.5,-.5,0],[.5,-.5,0],[.5,.5,0],[-.5,.5,0]],([t,o])=>[t+.5,.5-o]);function v(t,o=!0){let i=e.createTexture();e.bindTexture(e.TEXTURE_2D,i),t.length?e.texImage2D(e.TEXTURE_2D,0,e.RGBA8,256,t.length/1024,0,e.RGBA,e.UNSIGNED_BYTE,t):e.texImage2D(e.TEXTURE_2D,0,e.RGBA8,e.RGBA,e.UNSIGNED_BYTE,t),o&&e.generateMipmap(e.TEXTURE_2D),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MIN_FILTER,o?e.LINEAR_MIPMAP_LINEAR:e.NEAREST),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MAG_FILTER,o?e.LINEAR:e.NEAREST),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_S,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_T,e.CLAMP_TO_EDGE);let a=e.getExtension("EXT_texture_filter_anisotropic");return o&&a&&e.texParameterf(e.TEXTURE_2D,a.TEXTURE_MAX_ANISOTROPY_EXT,4),i}e.pixelStorei(e.UNPACK_ALIGNMENT,1);let X=v(J(r.paint),!1),q=v(c),p=l&&v(l),U=m&&v(m),d=null,D=0,P=0,f=null;function pe(){let t=Math.max(1,n.width),o=Math.max(1,n.height);if(f&&t===D&&o===P)return;Z(),D=t,P=o;let i=Math.min(4,e.getParameter(e.MAX_SAMPLES)),a=R=>{let _=e.createRenderbuffer();return e.bindRenderbuffer(e.RENDERBUFFER,_),e.renderbufferStorageMultisample(e.RENDERBUFFER,i,R,t,o),_},y=(R,_,A)=>{let E=e.createTexture();e.bindTexture(e.TEXTURE_2D,E),e.texImage2D(e.TEXTURE_2D,0,R,t,o,0,_,A,null);for(let h of[e.TEXTURE_MIN_FILTER,e.TEXTURE_MAG_FILTER])e.texParameteri(e.TEXTURE_2D,h,e.NEAREST);for(let h of[e.TEXTURE_WRAP_S,e.TEXTURE_WRAP_T])e.texParameteri(e.TEXTURE_2D,h,e.CLAMP_TO_EDGE);return E};f={many:e.createFramebuffer(),one:e.createFramebuffer(),colour:a(e.RGBA8),deep:a(e.DEPTH_COMPONENT24),paint:y(e.RGBA8,e.RGBA,e.UNSIGNED_BYTE),far:y(e.DEPTH_COMPONENT24,e.DEPTH_COMPONENT,e.UNSIGNED_INT)},e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.framebufferRenderbuffer(e.FRAMEBUFFER,e.COLOR_ATTACHMENT0,e.RENDERBUFFER,f.colour),e.framebufferRenderbuffer(e.FRAMEBUFFER,e.DEPTH_ATTACHMENT,e.RENDERBUFFER,f.deep),e.bindFramebuffer(e.FRAMEBUFFER,f.one),e.framebufferTexture2D(e.FRAMEBUFFER,e.COLOR_ATTACHMENT0,e.TEXTURE_2D,f.paint,0),e.framebufferTexture2D(e.FRAMEBUFFER,e.DEPTH_ATTACHMENT,e.TEXTURE_2D,f.far,0)}function Z(){if(f){for(let t of[f.many,f.one])e.deleteFramebuffer(t);for(let t of[f.colour,f.deep])e.deleteRenderbuffer(t);for(let t of[f.paint,f.far])e.deleteTexture(t);f=null}}let ee="",Ee=(t,o)=>((t*7+o*5+t*o%3)%r.tiles+r.tiles)%r.tiles;function Te(t,o,i){let a=[t,o,i].join();if(a===ee)return;ee=a;let y=[],R=[],_=[],A=[];for(let E=t;E<o;E++){let h=3.69-E*3.24;for(let G=0;G<12;G++){let W=G*I/12,ne=E+i;y.push(W+I/24,h,0),R.push(W,h,(G+ne*2+200)%5),_.push(W,h,0),A.push(W,h,Ee(ne,G),0)}}for(let[E,h]of[[s.post,y],[s.book,R],[s.ring,_]])E.where.put(new Float32Array(h)),E.copies=h.length/3;B.where.put(new Float32Array(A)),B.copies=A.length/4}{let t=[];for(let o=0;o<4;o++)for(let i=0;i<22;i++)t.push((i+o*.5+.5)*I/22,-14.27+o*.54,(i*7+o*3)%5);s.stone.where.put(new Float32Array(t)),s.stone.copies=t.length/3}for(let t of["end","cup"])s[t].copies=1;let V=(t,o)=>{s[t].where.put(new Float32Array(o.flat())),s[t].copies=o.length},j=t=>Array.from({length:t},(o,i)=>i);V("coping",j(20).map(t=>[t*I/20,0,t%3])),V("brick",[6.62,5.42,4.4].flatMap((t,o)=>j(20).map(i=>[(i+o%2*.5)*I/20,t,(i*3+o*2)%5]))),V("band",[[0,6.02,0]]),V("ivy",[.62,2.45,3.6,5.5].map(t=>[t,0,0])),V("puff",j(17).map(t=>[t*I/17,3.62+.2*Math.cos(t*2.2),t%5]));let ve=([t,o,i,a])=>[t,o,i,a];function he(t){if(pe(),t.only){te(t,.1,100);return}let[o,i]=t.clip,a=t.eye,y=[-(i+o)/(i-o)*1,-2*i*o/(i-o)];Te(...t.rows,t.shift||0),e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.viewport(0,0,D,P),e.enable(e.DEPTH_TEST),e.depthMask(!0),e.disable(e.BLEND),e.enable(e.CULL_FACE),e.cullFace(e.BACK),t.page?e.clearColor(0,0,0,0):e.clearColor(...K,1),e.clear(e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT);let R=t.veil||[8,34,.8,0],_=({p:E,u:h})=>{e.useProgram(E),e.uniformMatrix3fv(h.uTurn,!0,t.turn),e.uniform3fv(h.uEye,a),e.uniform4fv(h.uLens,ve(t.lens)),e.uniform2fv(h.uDepth,y),e.uniform4fv(h.uVeil,R)};_(x),e.uniform1f(x.u.uScale,r.scale),e.uniform1i(x.u.uPaint,0),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,X);let A=E=>{E.copies&&(e.bindVertexArray(E.vao),e.drawElementsInstanced(e.TRIANGLES,E.count,e.UNSIGNED_SHORT,0,E.copies))};if(t.mouth){e.colorMask(!1,!1,!1,!1),A(s.cup),e.colorMask(!0,!0,!0,!0);for(let E of["coping","brick","band","ivy","puff"])A(s[E])}A(s.ring),A(s.post),A(s.book),t.bottom&&(A(s.stone),A(s.end)),_(u),e.disable(e.CULL_FACE),e.uniform1i(u.u.uSheet,0),e.uniform1i(u.u.uGame,1),e.uniform1i(u.u.uKind,0),e.uniform2fv(u.u.uTiles,r.grid),e.uniform1f(u.u.uOwn,d?t.own??-1:-1),e.activeTexture(e.TEXTURE1),e.bindTexture(e.TEXTURE_2D,d||q),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,q),e.bindVertexArray(B.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,B.count,B.copies),t.bottom&&p&&(e.uniform1i(u.u.uKind,1),e.bindTexture(e.TEXTURE_2D,p),e.uniform4fv(u.u.uVeil,[8,34,.12,R[3]]),e.bindVertexArray(O.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,O.count,1)),t.rise?.length&&U&&(e.uniform1i(u.u.uKind,2),e.bindTexture(e.TEXTURE_2D,U),k.where.put(new Float32Array(t.rise)),e.bindVertexArray(k.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,4,t.rise.length/4)),te(t,o,i)}function te(t,o,i){t.only&&(e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.clearColor(0,0,0,0),e.clear(e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT)),e.bindFramebuffer(e.READ_FRAMEBUFFER,f.many),e.bindFramebuffer(e.DRAW_FRAMEBUFFER,f.one),e.blitFramebuffer(0,0,D,P,0,0,D,P,e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT,e.NEAREST),e.bindFramebuffer(e.FRAMEBUFFER,null),e.viewport(0,0,D,P),e.disable(e.DEPTH_TEST);let a=F.u;e.useProgram(F.p),e.activeTexture(e.TEXTURE1),e.bindTexture(e.TEXTURE_2D,f.far),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,f.paint),e.uniform1i(a.uPaint,0),e.uniform1i(a.uFar,1),e.uniform2f(a.uSize,D,P),e.uniform2f(a.uClip,o,i),e.uniform1f(a.uWide,t.line||1),e.uniform1f(a.uInk,T?1:0),e.uniform1f(a.uMist,t.mist||0),e.uniform1f(a.uSpeed,t.speed||0),e.uniform1f(a.uTime,t.time||0),e.uniform2f(a.uMiddle,(t.middle?.[0]??.5)*D,(t.middle?.[1]??.5)*P),e.bindVertexArray(null),e.drawArrays(e.TRIANGLES,0,3)}return{gl:e,draw:he,show(t){d&&e.deleteTexture(d),d=t?v(t):null},set lines(t){T=t},dispose(){Z(),e.getExtension("WEBGL_lose_context")?.loseContext()}}}function ae(n,r,c){let l=Math.cos(n),m=Math.sin(n),T=Math.cos(r),e=Math.sin(r),b=Math.cos(c),x=Math.sin(c),u=[l,0,-m],F=[m*e,T,l*e],w=[m*T,-e,l*T];return[...u.map((g,s)=>g*b+F[s]*x),...F.map((g,s)=>g*b-u[s]*x),...w]}var le=11.5,Ne=Math.PI*2,{sin:H,cos:ue,tan:ge,min:Me,max:Ue,exp:ke,log:Le,floor:De}=Math,Y=(n,r=0,c=1)=>Me(c,Ue(r,n)),Q=n=>{let r=Y(n);return r*r*(3-2*r)},Pe=(n,r,c)=>n+(r-n)*c;var ce=n=>1/ge(n*Math.PI/360);function we(n,{from:r=-13,to:c=13.5,count:l=11,size:m=1.75}={}){let T=[];for(let e=0;e<l;e++){let b=(n*.085+e/l)%1,x=e*2.4+n*.45+b*2.2,u=1.5+1.5*(.5+.5*H(e*1.7)),F=Y(b*9)*(1-Q((b-.8)/.17));T.push(u*H(x),Pe(r,c,b),u*ue(x),m*F)}return T}function fe(n,{w:r,h:c,fallen:l,mist:m=0,speed:T=.55,turn:e=0}){let b=De(l/3.24),x=3.2-(l-b*3.24),u=r<c?ce(76):ce(78),F=r<c?[u,u*r/c,0,0]:[u*c/r,u,0,0],w=.55*H(n*.7),g=.45*ue(n*.53),s=e+n*.16;return{eye:[w,x,g],yaw:s,pitch:-1.5707+.05*H(n*.6),turn:ae(s,-1.5707+.05*H(n*.6),0),lens:F,clip:[.3,64],rows:[-2,13],shift:b,mouth:!1,bottom:!1,page:!1,veil:[7,22,.7,1],rise:we(n,{from:x-24,to:x+2,count:9}),time:n,speed:T,mist:m}}async function me(n,{assets:r,w:c,h:l,ratio:m=1},T){let e=async(p,U)=>{let d=await fetch(r+p);if(!d.ok)throw Error(p);return createImageBitmap(await d.blob(),U?{premultiplyAlpha:"none"}:void 0)},[b,x,u]=await Promise.all([fetch(r+"portal/well.json").then(p=>{if(!p.ok)throw Error("well.json");return p.json()}),e("portal/windows.webp"),e("portal/things.webp",!0)]),F=15e5,w=1,g=()=>{let p=Math.min(m,Math.sqrt(F/(c*l)));w=p,n.width=Math.max(1,Math.round(c*p)),n.height=Math.max(1,Math.round(l*p))};g();let s=ie(n,{data:b,windows:x,treasure:u});if(!s)throw Error("no fast WebGL");let C=typeof requestAnimationFrame=="function"?requestAnimationFrame.bind(globalThis):p=>setTimeout(()=>p(performance.now()),16),M=0,S=0,N=0,L=0,B=!1,z=!0,O=!1,k=1,v=null;function X(p,U,d){v={from:k,to:p,span:U,t:0,say:d}}function q(p){if(B)return;let U=M?p-M:16;M=p;let d=Math.min(.05,U/1e3);S+=d,N+=le*d,U>30&&U<400&&!z?++L>4&&F>3e5&&(L=0,F*=.5,g(),F<5e5&&(s.lines=!1)):L=Math.max(0,L-.2);let D=null;if(v){v.t+=d;let P=Y(v.t/v.span);k=v.from+(v.to-v.from)*(v.to>v.from?P**1.25:1-(1-P)**1.5),P===1&&(D=v.say,v=null)}s.draw(O?{only:!0,mist:k,time:S}:{...fe(S,{w:c,h:l,fallen:N,mist:k,speed:.5*(1-Q(k*2))}),line:Math.max(1,w)}),z&&(z=!1,T("drawn"),X(0,.6,"falling")),D&&T(D),C(q)}return C(q),{close(){X(1,.36,"closed")},part(){O=!0,k=1,X(0,.62,"parted")},size(p,U,d){c=p,l=U,m=d,g()},stop(){B=!0,s.dispose()}}}var $=null;onmessage=async({data:n})=>{if(n.canvas)try{$=await me(n.canvas,n,r=>postMessage(r))}catch(r){postMessage("failed: "+(r?.message||r))}else n.size?$?.size(...n.size):n.stop?($?.stop(),close()):$?.[n.what]?.()};
