var K=[.905,.925,1],w=Math.PI*2,ne=[-.4556,.7594,.4641],ve=`#version 300 es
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
  }`,oe=`
  uniform vec3 uEye;uniform vec4 uVeil;
  vec3 veil(vec3 c,vec3 p){
    float d=length(p-uEye);
    float k=smoothstep(uVeil.x,uVeil.y,d);
    c*=mix(vec3(1.),vec3(.60,.56,.86),k*uVeil.z);
    return mix(c,vec3(${K.map(o=>(o**2).toFixed(4))}),smoothstep(uVeil.y,uVeil.y*1.9,d)*uVeil.w);
  }`,de=`#version 300 es
  precision highp float;precision highp int;
  in vec3 vN;in vec3 vC;in vec3 vP;out vec4 o;${oe}
  const vec3 dark=vec3(.535,.490,.760),half_=vec3(.845,.830,.945),lit=vec3(1.045,1.025,.975);
  void main(){
    vec3 n=normalize(vN);if(!gl_FrontFacing)n=-n;
    float l=dot(n,vec3(${ne})),a=clamp(fwidth(l)*.75,.012,.2);
    vec3 c=vC*mix(mix(dark,half_,smoothstep(.05-a,.05+a,l)),lit,smoothstep(.56-a,.56+a,l));
    vec3 eye=normalize(uEye-vP),s=fwidth(n);
    float round_=smoothstep(.0006,.0032,s.x+s.y+s.z),shine=dot(n,normalize(eye+vec3(${ne})));
    c=mix(c,vec3(1.,.965,.90),smoothstep(.972,.980,shine)*round_*.5);
    o=vec4(sqrt(clamp(veil(c,vP),0.,1.)),1.);
  }`,he=`#version 300 es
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
  }`,xe=`#version 300 es
  precision highp float;precision highp int;
  in vec2 vT;in vec3 vP;flat in float vTile;out vec4 o;${oe}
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
  }`,Re=`#version 300 es
  void main(){vec2 p=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);gl_Position=vec4(p,0.,1.);}`,Ae=`#version 300 es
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
    float a=atan(q.y,q.x)/${w.toFixed(6)}+turn,cell=floor(a*n),d=r-length(q);
    for(int i=-1;i<=1;i++){
      float h=hash(mod(cell+float(i),n)+n),b=((cell+float(i)+.5+.4*(h-.5))/n-turn)*${w.toFixed(6)};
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
      float a=atan(q.y,q.x)/${w.toFixed(6)},n=74.,cell=floor(a*n),r=length(q),h=hash(cell+.5);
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
  }`;function be(o,r,c){let u=o.createProgram();for(let[m,T]of[[o.VERTEX_SHADER,r],[o.FRAGMENT_SHADER,c]]){let e=o.createShader(m);o.shaderSource(e,T),o.compileShader(e),o.attachShader(u,e)}return o.linkProgram(u),u}function _e(o,r){if(!o.getProgramParameter(r,o.LINK_STATUS)&&!o.isContextLost())throw Error([o.getProgramInfoLog(r),...o.getAttachedShaders(r).map(m=>o.getShaderInfoLog(m))].filter(Boolean).join(`
`));let c={},u=o.getProgramParameter(r,o.ACTIVE_UNIFORMS);for(let m=0;m<u;m++){let T=o.getActiveUniform(r,m).name;c[T]=o.getUniformLocation(r,T)}return{p:r,u:c}}var j=o=>Uint8Array.from(atob(o),r=>r.charCodeAt(0));function re(o,{data:r,windows:c,floor:u,treasure:m,lines:T=!0}){let e=o.getContext("webgl2",{alpha:!0,antialias:!1,depth:!1,stencil:!1,premultipliedAlpha:!0,failIfMajorPerformanceCaveat:!0});if(!e)return null;let b=[[ve,de],[he,xe],[Re,Ae]].map(t=>be(e,...t)),[x,l,_]=b.map(t=>_e(e,t)),I=(t,n,i=e.STATIC_DRAW)=>{let a=e.createBuffer();return e.bindBuffer(t,a),e.bufferData(t,n,i),a},g=()=>{let t=e.createBuffer();return{b:t,put(n){e.bindBuffer(e.ARRAY_BUFFER,t),e.bufferData(e.ARRAY_BUFFER,n,e.DYNAMIC_DRAW)}}},s={};for(let[t,n]of Object.entries(r.parts)){let i=e.createVertexArray();e.bindVertexArray(i),I(e.ARRAY_BUFFER,j(n.v));for(let[R,F,A,E]of[[0,3,e.SHORT,0],[1,3,e.BYTE,6],[2,1,e.UNSIGNED_BYTE,9]])e.enableVertexAttribArray(R),e.vertexAttribPointer(R,F,A,!0,10,E);let a=j(n.i);I(e.ELEMENT_ARRAY_BUFFER,a);let y=g();y.put(new Float32Array(3)),e.enableVertexAttribArray(3),e.vertexAttribPointer(3,3,e.FLOAT,!1,12,0),e.vertexAttribDivisor(3,1),s[t]={vao:i,where:y,count:a.length/2,copies:0}}function C(t,n){let i=e.createVertexArray();e.bindVertexArray(i);let a=new Float32Array(t.length*5);t.forEach((R,F)=>a.set([...R,...n(R)],F*5)),I(e.ARRAY_BUFFER,a),e.enableVertexAttribArray(0),e.vertexAttribPointer(0,3,e.FLOAT,!1,20,0),e.enableVertexAttribArray(1),e.vertexAttribPointer(1,2,e.FLOAT,!1,20,12);let y=g();return y.put(new Float32Array(4)),e.enableVertexAttribArray(3),e.vertexAttribPointer(3,4,e.FLOAT,!1,16,0),e.vertexAttribDivisor(3,1),{vao:i,where:y,count:t.length,copies:0}}let{w:M,r:S,base:N}=r.window,L=[[0,.6*M+N,-S],[-.5*M,N,-S],[.5*M,N,-S]];for(let t=0;t<=14;t++){let n=t*Math.PI/14;L.push([.5*M*Math.cos(n),N+M*(.9+.5*Math.sin(n)),-S])}L.push([-.5*M,N,-S]);let B=C(L,([t,n])=>[.5+t/M,1-(n-N)/(1.4*M)]),O=[[0,-24.25,0]];for(let t=0;t<=48;t++){let n=t*w/48;O.push([10*Math.sin(n),-24.25,-10*Math.cos(n)])}let X=C(O,([t,,n])=>[.5+t/20,.5+n/20]),k=C([[-.5,-.5,0],[.5,-.5,0],[.5,.5,0],[-.5,.5,0]],([t,n])=>[t+.5,.5-n]);function v(t,n=!0){let i=e.createTexture();e.bindTexture(e.TEXTURE_2D,i),t.length?e.texImage2D(e.TEXTURE_2D,0,e.RGBA8,256,t.length/1024,0,e.RGBA,e.UNSIGNED_BYTE,t):e.texImage2D(e.TEXTURE_2D,0,e.RGBA8,e.RGBA,e.UNSIGNED_BYTE,t),n&&e.generateMipmap(e.TEXTURE_2D),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MIN_FILTER,n?e.LINEAR_MIPMAP_LINEAR:e.NEAREST),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MAG_FILTER,n?e.LINEAR:e.NEAREST),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_S,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_T,e.CLAMP_TO_EDGE);let a=e.getExtension("EXT_texture_filter_anisotropic");return n&&a&&e.texParameterf(e.TEXTURE_2D,a.TEXTURE_MAX_ANISOTROPY_EXT,4),i}e.pixelStorei(e.UNPACK_ALIGNMENT,1);let z=v(j(r.paint),!1),q=v(c),p=u&&v(u),U=m&&v(m),h=null,D=0,P=0,f=null;function fe(){let t=Math.max(1,o.width),n=Math.max(1,o.height);if(f&&t===D&&n===P)return;Q(),D=t,P=n;let i=Math.min(4,e.getParameter(e.MAX_SAMPLES)),a=R=>{let F=e.createRenderbuffer();return e.bindRenderbuffer(e.RENDERBUFFER,F),e.renderbufferStorageMultisample(e.RENDERBUFFER,i,R,t,n),F},y=(R,F,A)=>{let E=e.createTexture();e.bindTexture(e.TEXTURE_2D,E),e.texImage2D(e.TEXTURE_2D,0,R,t,n,0,F,A,null);for(let d of[e.TEXTURE_MIN_FILTER,e.TEXTURE_MAG_FILTER])e.texParameteri(e.TEXTURE_2D,d,e.NEAREST);for(let d of[e.TEXTURE_WRAP_S,e.TEXTURE_WRAP_T])e.texParameteri(e.TEXTURE_2D,d,e.CLAMP_TO_EDGE);return E};f={many:e.createFramebuffer(),one:e.createFramebuffer(),colour:a(e.RGBA8),deep:a(e.DEPTH_COMPONENT24),paint:y(e.RGBA8,e.RGBA,e.UNSIGNED_BYTE),far:y(e.DEPTH_COMPONENT24,e.DEPTH_COMPONENT,e.UNSIGNED_INT)},e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.framebufferRenderbuffer(e.FRAMEBUFFER,e.COLOR_ATTACHMENT0,e.RENDERBUFFER,f.colour),e.framebufferRenderbuffer(e.FRAMEBUFFER,e.DEPTH_ATTACHMENT,e.RENDERBUFFER,f.deep),e.bindFramebuffer(e.FRAMEBUFFER,f.one),e.framebufferTexture2D(e.FRAMEBUFFER,e.COLOR_ATTACHMENT0,e.TEXTURE_2D,f.paint,0),e.framebufferTexture2D(e.FRAMEBUFFER,e.DEPTH_ATTACHMENT,e.TEXTURE_2D,f.far,0)}function Q(){if(f){for(let t of[f.many,f.one])e.deleteFramebuffer(t);for(let t of[f.colour,f.deep])e.deleteRenderbuffer(t);for(let t of[f.paint,f.far])e.deleteTexture(t);f=null}}let Z="",me=(t,n)=>((t*7+n*5+t*n%3)%r.tiles+r.tiles)%r.tiles;function pe(t,n,i){let a=[t,n,i].join();if(a===Z)return;Z=a;let y=[],R=[],F=[],A=[];for(let E=t;E<n;E++){let d=3.69-E*3.24;for(let G=0;G<12;G++){let W=G*w/12,te=E+i;y.push(W+w/24,d,0),R.push(W,d,(G+te*2+200)%5),F.push(W,d,0),A.push(W,d,me(te,G),0)}}for(let[E,d]of[[s.post,y],[s.book,R],[s.ring,F]])E.where.put(new Float32Array(d)),E.copies=d.length/3;B.where.put(new Float32Array(A)),B.copies=A.length/4}{let t=[];for(let n=0;n<4;n++)for(let i=0;i<22;i++)t.push((i+n*.5+.5)*w/22,-14.27+n*.54,(i*7+n*3)%5);s.stone.where.put(new Float32Array(t)),s.stone.copies=t.length/3}for(let t of["end","cup"])s[t].copies=1;let V=(t,n)=>{s[t].where.put(new Float32Array(n.flat())),s[t].copies=n.length},$=t=>Array.from({length:t},(n,i)=>i);V("coping",$(20).map(t=>[t*w/20,0,t%3])),V("brick",[6.62,5.42,4.4].flatMap((t,n)=>$(20).map(i=>[(i+n%2*.5)*w/20,t,(i*3+n*2)%5]))),V("band",[[0,6.02,0]]),V("ivy",[.62,2.45,3.6,5.5].map(t=>[t,0,0])),V("puff",$(17).map(t=>[t*w/17,3.62+.2*Math.cos(t*2.2),t%5]));let Ee=([t,n,i,a])=>[t,n,i,a];function Te(t){if(fe(),t.only){ee(t,.1,100);return}let[n,i]=t.clip,a=t.eye,y=[-(i+n)/(i-n)*1,-2*i*n/(i-n)];pe(...t.rows,t.shift||0),e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.viewport(0,0,D,P),e.enable(e.DEPTH_TEST),e.depthMask(!0),e.disable(e.BLEND),e.enable(e.CULL_FACE),e.cullFace(e.BACK),t.page?e.clearColor(0,0,0,0):e.clearColor(...K,1),e.clear(e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT);let R=t.veil||[8,34,.8,0],F=({p:E,u:d})=>{e.useProgram(E),e.uniformMatrix3fv(d.uTurn,!0,t.turn),e.uniform3fv(d.uEye,a),e.uniform4fv(d.uLens,Ee(t.lens)),e.uniform2fv(d.uDepth,y),e.uniform4fv(d.uVeil,R)};F(x),e.uniform1f(x.u.uScale,r.scale),e.uniform1i(x.u.uPaint,0),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,z);let A=E=>{E.copies&&(e.bindVertexArray(E.vao),e.drawElementsInstanced(e.TRIANGLES,E.count,e.UNSIGNED_SHORT,0,E.copies))};if(t.mouth){e.colorMask(!1,!1,!1,!1),A(s.cup),e.colorMask(!0,!0,!0,!0);for(let E of["coping","brick","band","ivy","puff"])A(s[E])}A(s.ring),A(s.post),A(s.book),t.bottom&&(A(s.stone),A(s.end)),F(l),e.disable(e.CULL_FACE),e.uniform1i(l.u.uSheet,0),e.uniform1i(l.u.uGame,1),e.uniform1i(l.u.uKind,0),e.uniform2fv(l.u.uTiles,r.grid),e.uniform1f(l.u.uOwn,h?t.own??-1:-1),e.activeTexture(e.TEXTURE1),e.bindTexture(e.TEXTURE_2D,h||q),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,q),e.bindVertexArray(B.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,B.count,B.copies),t.bottom&&p&&(e.uniform1i(l.u.uKind,1),e.bindTexture(e.TEXTURE_2D,p),e.uniform4fv(l.u.uVeil,[8,34,.12,R[3]]),e.bindVertexArray(X.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,X.count,1)),t.rise?.length&&U&&(e.uniform1i(l.u.uKind,2),e.bindTexture(e.TEXTURE_2D,U),k.where.put(new Float32Array(t.rise)),e.bindVertexArray(k.vao),e.drawArraysInstanced(e.TRIANGLE_FAN,0,4,t.rise.length/4)),ee(t,n,i)}function ee(t,n,i){t.only&&(e.bindFramebuffer(e.FRAMEBUFFER,f.many),e.clearColor(0,0,0,0),e.clear(e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT)),e.bindFramebuffer(e.READ_FRAMEBUFFER,f.many),e.bindFramebuffer(e.DRAW_FRAMEBUFFER,f.one),e.blitFramebuffer(0,0,D,P,0,0,D,P,e.COLOR_BUFFER_BIT|e.DEPTH_BUFFER_BIT,e.NEAREST),e.bindFramebuffer(e.FRAMEBUFFER,null),e.viewport(0,0,D,P),e.disable(e.DEPTH_TEST);let a=_.u;e.useProgram(_.p),e.activeTexture(e.TEXTURE1),e.bindTexture(e.TEXTURE_2D,f.far),e.activeTexture(e.TEXTURE0),e.bindTexture(e.TEXTURE_2D,f.paint),e.uniform1i(a.uPaint,0),e.uniform1i(a.uFar,1),e.uniform2f(a.uSize,D,P),e.uniform2f(a.uClip,n,i),e.uniform1f(a.uWide,t.line||1),e.uniform1f(a.uInk,T?1:0),e.uniform1f(a.uMist,t.mist||0),e.uniform1f(a.uSpeed,t.speed||0),e.uniform1f(a.uTime,t.time||0),e.uniform2f(a.uMiddle,(t.middle?.[0]??.5)*D,(t.middle?.[1]??.5)*P),e.bindVertexArray(null),e.drawArrays(e.TRIANGLES,0,3)}return{gl:e,draw:Te,show(t){h&&e.deleteTexture(h),h=t?v(t):null},set lines(t){T=t},dispose(){Q(),e.getExtension("WEBGL_lose_context")?.loseContext()}}}function ie(o,r,c){let u=Math.cos(o),m=Math.sin(o),T=Math.cos(r),e=Math.sin(r),b=Math.cos(c),x=Math.sin(c),l=[u,0,-m],_=[m*e,T,u*e],I=[m*T,-e,u*T];return[...l.map((g,s)=>g*b+_[s]*x),..._.map((g,s)=>g*b-l[s]*x),...I]}var ce=11.5,we=Math.PI*2,{sin:H,cos:ue,tan:Fe,min:ye,max:ge,exp:Se,log:Ne,floor:Me}=Math,Y=(o,r=0,c=1)=>ye(c,ge(r,o)),J=o=>{let r=Y(o);return r*r*(3-2*r)},Ue=(o,r,c)=>o+(r-o)*c;var se=o=>1/Fe(o*Math.PI/360);function De(o,{from:r=-13,to:c=13.5,count:u=11,size:m=1.75}={}){let T=[];for(let e=0;e<u;e++){let b=(o*.085+e/u)%1,x=e*2.4+o*.45+b*2.2,l=1.5+1.5*(.5+.5*H(e*1.7)),_=Y(b*9)*(1-J((b-.8)/.17));T.push(l*H(x),Ue(r,c,b),l*ue(x),m*_)}return T}function le(o,{w:r,h:c,fallen:u,mist:m=0,speed:T=.55,turn:e=0}){let b=Me(u/3.24),x=3.2-(u-b*3.24),l=r<c?se(76):se(78),_=r<c?[l,l*r/c,0,0]:[l*c/r,l,0,0],I=.55*H(o*.7),g=.45*ue(o*.53),s=e+o*.16;return{eye:[I,x,g],yaw:s,pitch:-1.5707+.05*H(o*.6),turn:ie(s,-1.5707+.05*H(o*.6),0),lens:_,clip:[.3,64],rows:[-2,13],shift:b,mouth:!1,bottom:!1,page:!1,veil:[7,22,.7,1],rise:De(o,{from:x-24,to:x+2,count:9}),time:o,speed:T,mist:m}}async function Ce(o,{assets:r,w:c,h:u,ratio:m=1},T){let e=async(p,U)=>{let h=await fetch(r+p);if(!h.ok)throw Error(p);return createImageBitmap(await h.blob(),U?{premultiplyAlpha:"none"}:void 0)},[b,x,l]=await Promise.all([fetch(r+"portal/well.json").then(p=>{if(!p.ok)throw Error("well.json");return p.json()}),e("portal/windows.webp"),e("portal/things.webp",!0)]),_=15e5,I=1,g=()=>{let p=Math.min(m,Math.sqrt(_/(c*u)));I=p,o.width=Math.max(1,Math.round(c*p)),o.height=Math.max(1,Math.round(u*p))};g();let s=re(o,{data:b,windows:x,treasure:l});if(!s)throw Error("no fast WebGL");let C=typeof requestAnimationFrame=="function"?requestAnimationFrame.bind(globalThis):p=>setTimeout(()=>p(performance.now()),16),M=0,S=0,N=0,L=0,B=!1,O=!0,X=!1,k=1,v=null;function z(p,U,h){v={from:k,to:p,span:U,t:0,say:h}}function q(p){if(B)return;let U=M?p-M:16;M=p;let h=Math.min(.05,U/1e3);S+=h,N+=ce*h,U>30&&U<400&&!O?++L>4&&_>3e5&&(L=0,_*=.5,g(),_<5e5&&(s.lines=!1)):L=Math.max(0,L-.2);let D=null;if(v){v.t+=h;let P=Y(v.t/v.span);k=v.from+(v.to-v.from)*(v.to>v.from?P**1.25:1-(1-P)**1.5),P===1&&(D=v.say,v=null)}s.draw(X?{only:!0,mist:k,time:S}:{...le(S,{w:c,h:u,fallen:N,mist:k,speed:.5*(1-J(k*2))}),line:Math.max(1,I)}),O&&(O=!1,T("drawn"),z(0,.6,"falling")),D&&T(D),C(q)}return C(q),{close(){z(1,.36,"closed")},part(){X=!0,k=1,z(0,.62,"parted")},size(p,U,h){c=p,u=U,m=h,g()},stop(){B=!0,s.dispose()}}}export{Ce as startFall};
