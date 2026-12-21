// Hinged figures for the field lessons. +Z is forward. Each pose is
// evaluated from the film time, so paused chapters can be scrubbed in order
// or out of order without accumulating offsets.
const {PI,cos,sin,max}=Math;
const turn=PI/2,ink="#372432",cream="#fff7e2",seam="#dcb987",blue="#326263";
export function guide(kit,parent,at,role="beekeeper",scale=1){
  const {T,own,group,model,paint}=kit,bee=role==="beekeeper";
  const farmer=role==="sower";
  const skin=bee?"#d28a5e":farmer?"#a35c3b":"#df9060",hair=bee?"#482e32":farmer?"#221f28":"#422536";
  const suit=bee?"#fff5d9":farmer?"#c4894d":"#b26444",trim=bee?seam:"#723726";
  const glove=bee?"#ffc15c":skin;
  const root=group(bee?"Bee club mentor":"Early grower",at,parent);
  root.scale.setScalar(scale);
  const torso=group("Torso",[0,1,0],root);
  const skull=group("Neck",[0,.805,0],torso);
  const blink=group("Eyes",[0,.263,.31],skull);
  const arms=[];
  model("Field boots and trousers",b=>{
    for(const s of [-1,1]){
      b.start([s*.176,0,0],[0,s*.19,0]);
      b.pad([0,.119,.059],[.285,.224,.44],.082,bee?blue:"#62392b");
      b.pad([0,.047,.072],[.299,.08,.47],.039,ink);
      b.roll([0,.283,-.045],.141,.115,.291,bee?blue:"#754530");
      b.roll([0,.405,-.045],.153,.139,.064,bee?"#60a699":"#c28c4d");
      b.puff([0,.552,-.021],[.147,.182,.157],bee?suit:skin);
      b.roll([0,.789,-.02],.174,.135,.617,bee?suit:skin);
      if(bee)b.roll([0,.479,-.021],.146,.153,.033,trim);
      b.end();
    }
  },[0,0,0],root);
  model("Work clothes",b=>{
    b.roll([0,.32,0],.312,.36,bee?.779:.656,suit,undefined,24);
    b.puff([0,.667,0],[.405,.218,.283],suit);
    b.roll([0,.042,0],.361,.367,.095,trim,undefined,22);
    b.roll([0,-.068,0],.346,bee?.371:.414,bee?.167:.381,suit,undefined,24);
    b.roll([0,.793,0],.218,.237,.156,skin);
    if(bee){
      b.line([[0,.067,.356],[0,.315,.345],[0,.613,.324],[0,.754,.264]],.014,trim);
      b.pad([-.166,.45,.288],[.189,.187,.047],.024,seam,[0,-.431,0]);
      b.pad([-.166,.463,.303],[.165,.141,.047],.022,cream,[0,-.431,0]);
      b.roll([-.178,.481,.334],.044,.048,.019,"#ed9f27",[turn,-.431,0],6);
      b.roll([0,.79,0],.383,.428,.121,trim,undefined,24);
    }else{
      b.roll([0,.1,0],.361,.371,.129,"#643626");
      b.line([[-.247,.799,.066],[-.136,.659,.301],[0,.395,.346],[.225,.135,.303]],.025,trim,10);
      b.pad([.234,-.03,.269],[.19,.234,.112],.045,"#643626",[0,.732,0]);
      b.pad([.248,.036,.312],[.192,.087,.103],.042,"#985931",[0,.732,0]);
    }
  },[0,0,0],torso,paint,1);
  model("Smile and hair",b=>{
    b.puff([0,.3,0],[.348,.383,.33],skin);
    b.puff([0,.449,-.077],[.376,.327,.34],hair);
    b.puff([-.142,.516,.206],[.195,.116,.128],hair,[0,-.261,.463]);
    b.puff([.124,.562,.192],[.224,.107,.153],hair,[0,.6,-.37]);
    b.puff([0,.195,.325],[.041,.034,.045],bee?"#b56b4a":"#98432e");
    b.line([[-.076,.12,.292],[0,.089,.29],[.076,.122,.292]],.013,ink,8);
    for(const s of [-1,1]){
      b.puff([s*.336,.236,0],[.064,.091,.049],skin);
      b.puff([s*.329,.366,.097],[.048,.131,.085],hair,[0,s*.425,0]);
      b.puff([s*.206,.173,.249],[.061,.028,.017],bee?"#e58165":"#c86145",[0,s*.629,0]);
      b.line([[s*.085,.378,.321],[s*.136,.395,.308],[s*.178,.377,.28]],.012,hair,7);
    }
    if(bee){
      b.roll([0,.646,0],.419,.555,.108,cream,undefined,32);
      b.roll([0,.713,0],.326,.39,.256,cream,undefined,32);
      b.roll([0,.658,0],.393,.413,.069,"#e79930",undefined,32);
      b.roll([0,.602,0],.553,.564,.051,trim,undefined,40);
      b.roll([0,-.013,0],.412,.43,.063,blue,undefined,30);
      for(const s of [-1,1])b.line([[.389*s,0,.168],[.438*s,.306,.195],[.48*s,.602,.219]],.014,blue);
    }else{
      b.puff([0,.595,-.303],[.218,.221,.215],hair);
      b.roll([0,.531,-.052],.365,.371,.073,farmer?"#dd9f56":"#964332",undefined,22);
      if(farmer){
        b.puff([0,.097,.035],[.316,.211,.231],hair);
        b.line([[-.2,.103,.235],[0,-.031,.211],[.201,.125,.237]],.059,hair);
      }
    }
  },[0,0,0],skull,paint,2);
  model("Bright eyes",b=>{
    for(const s of [-1,1]){
      b.puff([s*.144,0,-.006],[.035,.056,.028],ink,[0,s*.42,0]);
      b.puff([s*.148,.018,.021],.012,"#fffdf7");
    }
  },[0,0,0],blink,paint,1);
  if(bee){
    // The cloth is translucent from both sides. A repeated weave keeps
    // the face legible, including under strong classroom projectors.
    const c=document.createElement("canvas");c.width=c.height=32;
    const g=c.getContext("2d");
    g.fillStyle="#34485c21";g.fillRect(0,0,32,32);
    g.fillStyle="#263e5270";g.fillRect(0,0,32,3);g.fillRect(0,0,3,32);
    const tex=own(new T.CanvasTexture(c));tex.wrapS=tex.wrapT=T.RepeatWrapping;
    tex.repeat.set(104,21);tex.colorSpace=T.SRGBColorSpace;
    const veil=own(new T.MeshBasicMaterial({map:tex,transparent:true,side:T.DoubleSide,depthWrite:false,toneMapped:false}));
    model("Protective veil",new T.CylinderGeometry(.543,.412,.608,40,1,true),[0,.294,0],skull,veil);
  }
  for(const s of [-1,1]){
    const arm=group("Shoulder",[s*.341,.68,0],torso);
    const elbow=group("Elbow",[0,-.38,0],arm);
    model("Sleeve",b=>{
      b.puff([0,0,0],[.131,.145,.135],suit);
      b.roll([0,-.177,0],.127,.108,.368,suit);
      b.puff([0,-.372,0],.096,bee?suit:skin);
    },[0,0,0],arm,paint,1);
    model("Forearm",b=>{
      b.roll([0,-.152,0],.101,.083,.306,bee?suit:skin);
      b.roll([0,-.243,0],.11,.097,.118,bee?glove:trim);
      b.puff([0,-.374,0],[.095,.126,.09],glove);
      b.puff([-.06*s,-.345,.072],[.061,.059,.076],glove);
    },[0,0,0],elbow,paint,1);
    arms.push({s,arm,elbow});
  }
  function pose(t,{yaw=0,nod=0,tilt=0,wave=0,work=0,reach=0,look=0}={}){
    const breath=sin(t*2.84);
    torso.rotation.set(tilt+.013*breath,.033*sin(t*1.7),-.013*breath,"YXZ");
    skull.rotation.set(.048*breath+nod,yaw,.056*sin(t*1.83)+look,"YXZ");
    blink.scale.y=max(.045,1-Math.pow(max(0,cos(t*2.3)),142));
    for(const {s,arm,elbow} of arms){
      const a=s<0?wave:0,r=s>0?reach:0;
      arm.rotation.set(-.073-.039*breath-.92*work-r*1.34,s*.116,
        s*(.143+1.88*a+.37*r+.433*a*sin(t*6.177)),"YXZ");
      elbow.rotation.set(-.214-.636*work-.302*r-.46*a,0,s*(.026+.823*a-.147*work),"YXZ");
    }
  }
  return {root,pose,arms};
}
