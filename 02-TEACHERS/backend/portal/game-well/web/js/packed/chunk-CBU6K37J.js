import{a as L,b as w}from"./chunk-DBOI5AZ2.js";var M="fx-look-v1",te=M,y={rim:{value:.1},rimColor:{value:[.78,.86,1]},ao:{value:.12},sat:{value:.1}},B="gw-cel-lights",U=`
#ifndef GW_CAST
{
	// ${B}
	const vec3 celWeight = vec3( 0.2126, 0.7152, 0.0722 );
	float celBase = max( dot( diffuseColor.rgb, celWeight ), 0.004 );
	float celL = dot( reflectedLight.directDiffuse + reflectedLight.indirectDiffuse, celWeight ) / celBase;
	float celAA = clamp( fwidth( celL ) * 0.8, 0.012, 0.16 );
	vec3 celTone = mix( mix( vec3( 0.33, 0.30, 0.46 ), vec3( 0.63, 0.62, 0.70 ), smoothstep( 0.37 - celAA, 0.37 + celAA, celL ) ),
		vec3( 0.96, 0.94, 0.90 ), smoothstep( 0.66 - celAA, 0.66 + celAA, celL ) );
	reflectedLight.directDiffuse = diffuseColor.rgb * celTone;
	reflectedLight.indirectDiffuse = vec3( 0.0 );
	float celSpec = dot( reflectedLight.directSpecular, celWeight );
	float celEdge = max( fwidth( celSpec ), 0.012 );
	reflectedLight.directSpecular = vec3( 0.62 ) * smoothstep( 0.10 - celEdge, 0.10 + celEdge, celSpec );
}
#endif`,j=`
#if defined( GW_SIGNED ) && defined( OPAQUE )
	gl_FragColor.a = 0.98;
#endif`;function oe(e){let o=e.ShaderChunk;return!o||typeof o.lights_fragment_end!="string"||o.lights_fragment_end.includes(B)?!1:(o.lights_fragment_end+=U,typeof o.opaque_fragment=="string"&&(o.opaque_fragment+=j),!0)}var x={on:!0,broken:!1,defaultKey:null};function b(e){let o=typeof e=="string"?e:e&&e.name;return o==="low"||o==="high"?o:"medium"}function ne(e){return x.on=!x.broken&&b(e)!=="low",x.on}function A(){return x.on}function re(){x.broken=!0,x.on=!1}function C(e){return!!e&&!!(e.isMeshLambertMaterial||e.isMeshPhongMaterial||e.isMeshStandardMaterial||e.isMeshToonMaterial)}var N=`#include <common>
varying float vFxHeight; // ${M}`,O=`#include <project_vertex>
	{
		vec4 fxWorld = vec4( transformed, 1.0 );
		#ifdef USE_BATCHING
			fxWorld = batchingMatrix * fxWorld;
		#endif
		#ifdef USE_INSTANCING
			fxWorld = instanceMatrix * fxWorld;
		#endif
		fxWorld = modelMatrix * fxWorld;
		vFxHeight = fxWorld.y;
	}`,$=`#include <common>
varying float vFxHeight; // ${M}
uniform vec3 fxRimColor;
uniform float fxRim;
uniform float fxAO;
uniform float fxSat;
uniform float fxRimMul;
uniform float fxAOMul;`,G=`	{
		vec3 fxN = normalize( geometryNormal );
		float fxUp = ( vec4( fxN, 0.0 ) * viewMatrix ).y;
		float fxFacing = 1.0 - clamp( dot( fxN, geometryViewDir ), 0.0, 1.0 );
		float fxFres = fxFacing * fxFacing * fxFacing;
		float fxLow = 1.0 - smoothstep( 0.0, 1.3, vFxHeight );
		float fxSide = 1.0 - clamp( fxUp, 0.0, 1.0 );
		outgoingLight *= 1.0 - fxAO * fxAOMul * fxLow * fxSide;
		float fxLuma = dot( outgoingLight, vec3( 0.2126, 0.7152, 0.0722 ) );
		outgoingLight = max( mix( vec3( fxLuma ), outgoingLight, 1.0 + fxSat ), vec3( 0.0 ) );
		float fxRimW = 1.0 - smoothstep( 0.5, 1.0, fxUp );
		vec3 fxRimTint = mix( fxRimColor, diffuseColor.rgb, 0.35 );
		outgoingLight += fxRimTint * ( fxRim * fxRimMul * fxFres * fxRimW );
	}
#include <opaque_fragment>`,ae=Object.freeze({VERT_DECL:N,VERT_BODY:O,FRAG_DECL:$,FRAG_BODY:G}),v={vertex:["#include <common>","#include <project_vertex>"],fragment:["#include <common>","#include <opaque_fragment>","#include <lights_fragment_begin>"]};function _(e,o){let r=e.indexOf(o);return r>=0&&r===e.lastIndexOf(o)}function T(e){if(!e)return!1;let o=e.vertexShader,r=e.fragmentShader;if(typeof o!="string"||typeof r!="string"||o.includes(M)||r.includes(M))return!1;for(let a of v.vertex)if(!_(o,a))return!1;for(let a of v.fragment)if(!_(r,a))return!1;return e.vertexShader=o.replace(v.vertex[0],()=>N).replace(v.vertex[1],()=>O),e.fragmentShader=r.replace(v.fragment[0],()=>$).replace(v.fragment[1],()=>G),!0}function z(e){let o=this&&this.userData&&this.userData.fxLook,r=e.uniforms;r&&(r.fxRim=y.rim,r.fxRimColor=y.rimColor,r.fxAO=y.ao,r.fxSat=y.sat,r.fxRimMul=o&&o.rimMul?o.rimMul:{value:1},r.fxAOMul=o&&o.aoMul?o.aoMul:{value:1}),x.on&&T(e)}function R(){return x.on?M:x.defaultKey}function k(e,o,{rim:r=1,ao:a=1,override:d=!1}={}){if(!C(o))return!1;if(w(o)&&(r*=1.4,a*=L),o.onBeforeCompile===z){let u=o.userData.fxLook;return u&&u.rimMul&&u.aoMul?d&&(u.rimMul.value=r,u.aoMul.value=a):(o.userData.fxLook={rimMul:{value:r},aoMul:{value:a}},o.needsUpdate=!0),!0}let c=e&&e.Material&&e.Material.prototype;return!c||o.onBeforeCompile!==c.onBeforeCompile||o.customProgramCacheKey!==c.customProgramCacheKey?!1:(x.defaultKey===null&&(x.defaultKey=c.onBeforeCompile.toString()),o.userData.fxLook={rimMul:{value:r},aoMul:{value:a}},o.onBeforeCompile=z,o.customProgramCacheKey=R,o.needsUpdate=!0,!0)}var V=/^(Plane|Circle|Ring|Shape)(Buffer)?Geometry$/;function q(e){if(!e||!e.isMesh||!e.geometry)return!1;let o=e.geometry;if(V.test(o.type||""))return!1;let r=Array.isArray(e.material)?e.material:[e.material];for(let t of r)if(!t||t.transparent&&t.opacity<.95||t.blending!==void 0&&t.blending!==1)return!1;if(!o.boundingBox)try{o.computeBoundingBox()}catch{return!1}let a=o.boundingBox;if(!a||!(a.max.x>=a.min.x))return!1;let d=e.scale,c=(a.max.x-a.min.x)*Math.abs(d.x),u=(a.max.y-a.min.y)*Math.abs(d.y),m=(a.max.z-a.min.z)*Math.abs(d.z);if(!(c>.01&&u>.01&&m>.01))return!1;let s=Math.max(c,m),h=Math.min(c,m);return!(u>=3.2&&h<=.8&&s>=3||u<=.2&&s>=3||Math.max(c,u,m)>=18)}function W(e,o,{cast:r=!1}={}){return!e||!e.isMesh||b(o)==="low"||!(Array.isArray(e.material)?e.material.some(C):C(e.material))?!1:(e.receiveShadow=!0,r&&q(e)&&(e.castShadow=!0),!0)}function ie(e,o,r,{cast:a=()=>!1,skip:d=()=>!1,ao:c=1,rim:u=1,onCast:m=null}={}){let s={meshes:0,looks:0,receive:0,cast:0};if(!o||!Array.isArray(o.children)||b(r)==="low")return s;let h=new Set,t=[o];for(;t.length;){let n=t.pop();if(d(n))continue;for(let l=0;l<n.children.length;l++)t.push(n.children[l]);if(!n.isMesh)continue;s.meshes++;let f=Array.isArray(n.material)?n.material:[n.material];for(let l of f)!l||h.has(l)||(h.add(l),k(e,l,{rim:u,ao:c})&&s.looks++);let i=n.castShadow;W(n,r,{cast:!!a(n)})&&s.receive++,n.castShadow&&!i&&(s.cast++,m&&m(n))}return s}function le(e,o){let r=new Map,a=new Map,d=new Map,c=b(o),u=c!=="low";function m(t,n,f={}){let i=`${t}|${n}|${JSON.stringify(f)}`;if(!r.has(i)){let l=t==="basic"?e.MeshBasicMaterial:c==="high"&&t==="standard"?e.MeshStandardMaterial:e.MeshLambertMaterial,p={color:new e.Color(n),...f};(l===e.MeshLambertMaterial||l===e.MeshBasicMaterial)&&(delete p.roughness,delete p.metalness),l===e.MeshBasicMaterial&&delete p.emissive;let g=new l(p);u&&l!==e.MeshBasicMaterial&&k(e,g),r.set(i,g)}return r.get(i)}function s(t,n){return a.has(t)||a.set(t,n()),a.get(t)}function h(t,n,f){return s(`wall-panel|${t}|${n}|${f}`,()=>{let i=new e.BoxGeometry(t,n,f),l=f>t?0:4,p=i.groups[l],g=i.groups[l+1],F=i.getIndex().array.slice(p.start,g.start+g.count);return i.setIndex(new e.BufferAttribute(F,1)),i.clearGroups(),i.addGroup(0,p.count,p.materialIndex),i.addGroup(p.count,g.count,g.materialIndex),i})}return{THREE:e,wallPanel:h,painted(t,n){return r.has(t)||r.set(t,new e.MeshBasicMaterial({map:n(),toneMapped:!1})),r.get(t)},model(t,n){if(!d.has(t)){let f=n();d.set(t,f),a.set("model|"+t,f.geometry)}return d.get(t).clone()},mappedPanel(t,n){return s("panel|"+t,n)},lambert:(t,n)=>m("lambert",t,n),standard:(t,n)=>m("standard",t,n),basic:(t,n)=>m("basic",t,n),box:(t,n,f)=>s(`box|${t}|${n}|${f}`,()=>new e.BoxGeometry(t,n,f)),plane:(t,n)=>s(`plane|${t}|${n}`,()=>new e.PlaneGeometry(t,n)),cylinder:(t,n,f,i=16)=>s(`cyl|${t}|${n}|${f}|${i}`,()=>new e.CylinderGeometry(t,n,f,i)),sphere:(t,n=16,f=12)=>s(`sph|${t}|${n}|${f}`,()=>new e.SphereGeometry(t,n,f)),cone:(t,n,f=12)=>s(`cone|${t}|${n}|${f}`,()=>new e.ConeGeometry(t,n,f)),mesh(t,n,f=[0,0,0],i={}){let l=new e.Mesh(t,n);return l.position.set(f[0],f[1],f[2]),i.ry&&(l.rotation.y=i.ry),i.rx&&(l.rotation.x=i.rx),i.rz&&(l.rotation.z=i.rz),i.scale&&(typeof i.scale=="number"?l.scale.setScalar(i.scale):l.scale.set(...i.scale)),l.matrixAutoUpdate=i.dynamic===!0,l.matrixAutoUpdate||l.updateMatrix(),u&&W(l,c,{cast:c==="high"}),l},dispose(){for(let t of r.values())t.map?.dispose(),t.dispose();for(let t of a.values())t.dispose();r.clear(),a.clear(),d.clear()}}}var S=Object.freeze({ink:"#38335f",blueberry:"#575286",twilight:"#7667b5",violet:"#a78bfa",lavender:"#c4b5fd",periwinkle:"#a5b4fc",powder:"#bfdbfe",sky:"#7dd3fc",mint:"#a7f3d0",pistachio:"#c5e8a5",sea:"#67e8d5",butter:"#fde68a",cream:"#fff4d6",peach:"#fdba8c",pink:"#f9a8d4",rose:"#fda4af",coral:"#fb8f83"}),Q={nature:"#59baa1",space:"#8684df",world:"#f59376",numbers:"#64b9dc",words:"#bd89d8"},me=e=>Q[e.id]||e.color,xe=["#995b77","#cc796e","#ef9b6b","#ffca72",S.butter,S.cream],pe=["#735e96","#ab80a6","#da9f9f","#ffcca2","#ffe3b9","#fff7df"],ge=[S.ink,"#514784","#7568ae","#9d94da","#b4bef7","#d7e6ff"],he=["#385884","#537eb3","#69a8d7","#65cec8",S.sea,"#d7fff7"],Y="vec3(-.4556,.7594,.4641)",J={value:0},X=`
  const vec3 celShade=vec3(.535,.490,.760),celHalf=vec3(.845,.830,.945),celLit=vec3(1.045,1.025,.975);
  vec3 celTone(float l,float aa){
    return mix(mix(celShade,celHalf,smoothstep(.05-aa,.05+aa,l)),celLit,smoothstep(.56-aa,.56+aa,l));
  }`,Z=`
  vec3 objectN=normal;
  #ifdef USE_INSTANCING
    // Inverse transpose for rotated instances with independent scale.
    mat3 m=mat3(instanceMatrix);
    objectN=m*(objectN/vec3(dot(m[0],m[0]),dot(m[1],m[1]),dot(m[2],m[2])));
  #endif
  vChisel=normalMatrix*objectN;vCelEye=-mvPosition.xyz;
  vCelSun=${Y};
  if(celWings>0.){
    vec4 celAt=vec4(position,1.);
    #ifdef USE_INSTANCING
      celAt=instanceMatrix*celAt;
    #endif
    celAt=modelMatrix*celAt;
    float celTurn=6.2831853/celWings;
    celTurn*=step(210.,dot(celAt.xz,celAt.xz))*floor(atan(celAt.x,-celAt.z)/celTurn+.5);
    float celC=cos(celTurn),celS=sin(celTurn);
    vCelSun=vec3(vCelSun.x*celC-vCelSun.z*celS,vCelSun.y,vCelSun.x*celS+vCelSun.z*celC);
  }`,H=`
  vec3 n=normalize(vChisel);
  if(!gl_FrontFacing)n=-n;
  float light=dot(normalize((vec4(n,0.)*viewMatrix).xyz),vCelSun);
  float aa=clamp(fwidth(light)*.75,.012,.2);
  vec3 eye=normalize(vCelEye);
  vec3 spread=fwidth(n);
  float turning=smoothstep(.0006,.0032,spread.x+spread.y+spread.z);
  vec3 painted=outgoingLight*celTone(light,aa);
  float facing=1.-dot(n,eye);
  float rim=smoothstep(.70,.75,facing)*smoothstep(.0,.06,light)*turning;
  painted+=(painted*.42+vec3(.052,.066,.095))*rim*.72;
  float shine=dot(n,normalize(eye+(viewMatrix*vec4(vCelSun,0.)).xyz));
  painted=mix(painted,vec3(1.,.965,.90),smoothstep(.978-aa*.12,.983+aa*.12,shine)*turning*.42*celGloss);
  outgoingLight=painted;`,E=`
  vec3 n=normalize(vChisel);
  if(!gl_FrontFacing)n=-n;
  vec3 worldN=normalize((vec4(n,0.)*viewMatrix).xyz);
  float light=dot(worldN,vCelSun);
  float edge=(1.-smoothstep(.06,.14,n.z))*(1.-smoothstep(.78,.95,abs(worldN.y)));
  outgoingLight=mix(outgoingLight*celTone(light,max(.03,fwidth(light)*.8)),
    vec3(.0395,.0331,.114)+outgoingLight*.10,edge*.62);`;function ve(e,{gloss:o=1,...r}={}){let a=new e.MeshBasicMaterial({vertexColors:!0,side:e.DoubleSide,toneMapped:!1,...r});a.name="Game Well • storybook",a.userData.storybook=!0;let d={value:o};return a.onBeforeCompile=c=>{c.uniforms.celGloss=d,c.uniforms.celWings=J,c.vertexShader=`varying vec3 vChisel,vCelEye,vCelSun;uniform float celWings;
`+c.vertexShader.replace("#include <project_vertex>",`#include <project_vertex>
`+Z),c.fragmentShader=`varying vec3 vChisel,vCelEye,vCelSun;uniform float celGloss;
`+X+c.fragmentShader.replace("#include <opaque_fragment>",(A()?H:E)+`
#include <opaque_fragment>`)},a.customProgramCacheKey=()=>"cel-v2/"+(A()?"full":"lite"),a}export{te as a,oe as b,b as c,ne as d,re as e,k as f,ie as g,le as h,S as i,Q as j,me as k,xe as l,pe as m,ge as n,he as o,J as p,ve as q};
