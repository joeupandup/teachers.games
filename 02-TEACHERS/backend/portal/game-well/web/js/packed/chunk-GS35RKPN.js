var o=Object.freeze({ink:"#38335f",blueberry:"#575286",twilight:"#7667b5",violet:"#a78bfa",lavender:"#c4b5fd",periwinkle:"#a5b4fc",powder:"#bfdbfe",sky:"#7dd3fc",mint:"#a7f3d0",pistachio:"#c5e8a5",sea:"#67e8d5",butter:"#fde68a",cream:"#fff4d6",peach:"#fdba8c",pink:"#f9a8d4",rose:"#fda4af",coral:"#fb8f83"}),c={nature:"#59baa1",space:"#8684df",world:"#f59376",numbers:"#64b9dc",words:"#bd89d8"},f=e=>c[e.id]||e.color,d=["#995b77","#cc796e","#ef9b6b","#ffca72",o.butter,o.cream],l=["#735e96","#ab80a6","#da9f9f","#ffcca2","#ffe3b9","#fff7df"],s=[o.ink,"#514784","#7568ae","#9d94da","#b4bef7","#d7e6ff"],m=["#385884","#537eb3","#69a8d7","#65cec8",o.sea,"#d7fff7"];function b(e,r={}){let t=new e.MeshBasicMaterial({vertexColors:!0,side:e.DoubleSide,toneMapped:!1,...r});return t.name="Game Well • storybook",t.onBeforeCompile=a=>{a.vertexShader=`varying vec3 vChisel;
`+a.vertexShader.replace("#include <project_vertex>",`
      #include <project_vertex>
      vec3 objectN=normal;
      #ifdef USE_INSTANCING
        // Inverse transpose for rotated instances with independent scale.
        mat3 m=mat3(instanceMatrix);
        objectN=m*(objectN/vec3(dot(m[0],m[0]),dot(m[1],m[1]),dot(m[2],m[2])));
      #endif
      vChisel=normalMatrix*objectN;
    `),a.fragmentShader=`varying vec3 vChisel;
`+a.fragmentShader.replace("#include <opaque_fragment>",`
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
    `)},t.customProgramCacheKey=()=>"storybook-light-v2",t}export{o as a,c as b,f as c,d,l as e,s as f,m as g,b as h};
