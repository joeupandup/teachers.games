var m=2.3333333333333335,f=e=>e?.defines?.GW_CAST!==void 0;function d(e){e.vertexShader=`varying vec3 vChisel;
`+e.vertexShader.replace("#include <project_vertex>",`
    #include <project_vertex>
    vec3 objectN=normal;
    #ifdef USE_INSTANCING
      // Inverse transpose for rotated instances with independent scale.
      mat3 m=mat3(instanceMatrix);
      objectN=m*(objectN/vec3(dot(m[0],m[0]),dot(m[1],m[1]),dot(m[2],m[2])));
    #endif
    vChisel=normalMatrix*objectN;
  `),e.fragmentShader=`varying vec3 vChisel;
`+e.fragmentShader.replace("#include <opaque_fragment>",`
    vec3 n=normalize(vChisel);
    if(!gl_FrontFacing)n=-n;
    vec3 worldN=normalize((vec4(n,0.)*viewMatrix).xyz);
    float light=dot(worldN,normalize(vec3(-.54,.90,.55)));
    float aa=max(.038,fwidth(light)*.8);
    vec3 k=mix(vec3(.74,.74,.91),vec3(.98,.98,1.),smoothstep(.01-aa,.01+aa,light));
    k+=vec3(.052,.038,.017)*smoothstep(.25,1.,light);
    float edge=(1.-smoothstep(.06,.14,n.z))*(1.-smoothstep(.78,.95,abs(worldN.y)));
    vec3 ink=vec3(.0395,.0331,.114)+outgoingLight*.10;
    outgoingLight=mix(outgoingLight*k+vec3(.006,.003,.013)*(1.-light),ink,edge*.68);
    #include <opaque_fragment>
  `)}var o=!1,u=()=>o;function l(e){let t=o;o=!0;try{return e()}finally{o=t}}var r=!0,i=new WeakMap,a=new Set;function c(e){r?e.defines.GW_SIGNED="":delete e.defines.GW_SIGNED,e.needsUpdate=!0}function h(e){if(r!==e){r=e;for(let t of a){let n=t.deref();n?c(n):a.delete(t)}}}function s(e){if(!e||f(e))return e;if(!i.has(e)){let t=e.clone(),n=e.userData.storybook;t.defines={...e.defines,GW_CAST:""},c(t),a.add(new WeakRef(t)),n?(t.onBeforeCompile=d,t.customProgramCacheKey=()=>"storybook-light-v2"):(t.onBeforeCompile=e.onBeforeCompile,t.customProgramCacheKey=e.customProgramCacheKey),e.addEventListener("dispose",()=>t.dispose()),i.set(e,t)}return i.get(e)}function x(e){return typeof e=="function"&&(e=l(e)),e.traverse(t=>{t.material&&(t.material=Array.isArray(t.material)?t.material.map(s):s(t.material))}),e}export{m as a,f as b,d as c,u as d,l as e,h as f,s as g,x as h};
