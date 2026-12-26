var o=`varying vec3 vN,vP,vC;void main(){
  mat4 m=modelMatrix;
  #ifdef USE_INSTANCING
    m=m*instanceMatrix;
  #endif
  vec4 p=m*vec4(position,1.);mat3 b=mat3(m);vP=p.xyz;
  vN=b*(normal/vec3(dot(b[0],b[0]),dot(b[1],b[1]),dot(b[2],b[2])));
  vC=vec3(1.);
  #ifdef USE_COLOR
    vC=color;
  #endif
  gl_Position=projectionMatrix*viewMatrix*p;
}`,t=`varying vec3 vN,vP,vC;uniform vec3 uSun;uniform float uTime;
void main(){
  vec3 n=normalize(vN),e=normalize(cameraPosition-vP),sun=uSun;
  #ifdef INDOORS
    sun=normalize((vec4(-.46,.74,.49,0.)*viewMatrix).xyz);
  #endif
  float f=1.-abs(dot(n,e)),w=fwidth(f)*.8+.012,rim=smoothstep(.55-w,.55+w,f),line=smoothstep(.86-w,.86+w,f);
  vec3 c=mix(vC,vec3(.93,.98,1.),.45);float a=mix(.08,.24,rim);
  #ifdef SOAP
    float h=f*1.15+.16*sin(n.y*5.+uTime*.7+vP.x*.3)+.10*sin(n.x*7.-uTime*.5);
    c=.72+.28*cos(6.2832*(h+vec3(.0,.36,.70)));a=mix(.13,.46,rim);
  #endif
  c=mix(c,vec3(1.),line*.75);a=mix(a,.74,line);
  // A bar of light beside the middle, as long as the side is upright, and a spot on round shoulders.
  vec2 side=normalize(normalize(e.xz)+.62*normalize(sun.xz)),q=normalize(n.xz+1e-4);
  float s=dot(q,side),ws=fwidth(s)*.8+.002,bar=smoothstep(.972-ws,.972+ws,s)*(1.-smoothstep(.996-ws,.996+ws,s))*step(abs(n.y),.55);
  float g=dot(reflect(-e,n),sun),wg=fwidth(g)*.8+.003,spot=smoothstep(.93-wg,.93+wg,g);
  float shine=max(bar*.62,spot*.95);
  c=mix(c,vec3(1.),shine);a=max(a,shine*.86);
  gl_FragColor=vec4(c,a);
  #include <colorspace_fragment>
}`;function m(e,{soap:i=!1,light:a=null}={}){let n={};return i&&(n.SOAP=1),a||(n.INDOORS=1),new e.ShaderMaterial({name:i?"Soap bubbles":"Clear glass",defines:n,vertexColors:!i,vertexShader:o,fragmentShader:t,transparent:!0,depthWrite:!1,toneMapped:!1,fog:!1,blending:e.CustomBlending,blendSrc:e.SrcAlphaFactor,blendDst:e.OneMinusSrcAlphaFactor,blendSrcAlpha:e.ZeroFactor,blendDstAlpha:e.OneFactor,uniforms:{uSun:a?.uSun||{value:new e.Vector3(0,1,0)},uTime:a?.uTime||{value:0}}})}export{m as a};
