// Stylised livestock with fixed feet, hinged necks and offset grazing,
// breathing, ear and tail cycles. Separate bodies from the prepared foods.
import {shade} from "./studio.mjs";
const {PI,sin,cos,pow,max}=Math;
const white="#fff6dc",ink="#312132",rose="#ed8371",comb="#cc3131",yolk="#ffad13",pink="#f89388";
const sides=[-1,1];
function eyes(b,x,z,r){
  for(const s of sides){
    b.puff([x*s,0,z],[r,r*1.29,r*.87],ink);
    b.puff([x*s+.213*r,.541*r,z+r*.733],r*.346,"#ffffff");
  }
}
function mammal(kit,kind,root){
  const {model,group,paint}=kit,pig=kind==="pig",cow=kind==="cow",wild=kind==="deer";
  const colour=pig?"#ffa896":cow?white:wild?"#a7502e":"#c18550";
  const mark=cow?"#413039":pig?"#db6a62":"#673922";
  const tall=pig?.731:cow?1.052:1.01;
  const back=group("Back",[0,tall,0],root);
  const neck=group("Grazing",[0,pig?.083:.213,.626],back);
  const face=group("Muzzle",[0,pig?.025:cow?.113:.32,.326],neck);
  const tail=group("Tail",[0,.181,-.756],back);
  const ear=group("Ears",[0,.296,0],face);
  const blink=group("Blink",[0,.081,.004],face);
  const girth=pig?.53:cow?.542:.358,h=pig?.527:cow?.559:.402;
  model("Hooves",b=>{
    for(const s of sides)for(const k of sides){
      const x=s*(pig?.285:cow?.332:.223),z=k*.536;
      const r=pig?.141:cow?.116:.082;
      b.roll([x,tall*.499,z],r*1.13,r*.746,tall*.821,colour,[.047*k,0,.041*s]);
      b.puff([x,tall*.348,z-.029*k],[r*1.045,r*1.233,r],colour);
      b.pad([x,.093,z+.036],[r*1.926,.187,r*2.271],.073,mark);
      if(cow)b.roll([x,tall*.641,z],r*1.183,r*1.026,.213,mark);
    }
  },[0,0,0],root);
  model("Warm coat",b=>{
    b.puff([0,0,0],[girth,h,.916],colour);
    b.puff([0,.025,.415],[girth*.86,h*.934,.531],colour);
    b.puff([0,0,-.419],[girth*.939,h*.94,.529],colour);
    if(cow)for(const s of sides){
      b.puff([s*.45,.023,-.202],[.092,.324,.357],mark);
      b.puff([s*.413,.143,.228],[.098,.243,.211],mark);
      b.puff([s*.203,.442,-.12],[.258,.105,.324],mark);
      b.puff([s*.246,.084,-.708],[.173,.303,.122],mark,[0,-s*.51,.133]);
    }
    if(wild)for(const s of sides)for(let j=0;j<9;j++)
      b.puff([s*.318,.128+.054*sin(j*13),-.552+j*.107],[.04,.038,.031],white);
  },[0,0,0],back,paint,2);
  model("Neck",b=>{
    b.puff([0,.074,.112],[girth*.676,h*.762,.469],colour,[-.453,0,0]);
    if(cow){
      b.roll([0,.068,.148],.361,.374,.165,"#a52d28",[1.056,0,0],18);
      b.roll([0,-.261,.282],.087,.122,.171,"#fcaa26");
      b.puff([0,-.357,.291],.052,"#985025");
    }
  },[0,0,0],neck);
  model("Head",b=>{
    b.puff([0,0,.006],[pig?.492:cow?.439:.317,pig?.422:.444,pig?.421:.38],colour);
    if(pig){
      b.puff([0,-.102,.368],[.262,.186,.118],"#ef766d");
      b.puff([0,-.094,.426],[.24,.142,.065],"#ff968b");
      for(const s of sides){
        b.puff([s*.088,-.085,.488],[.038,.059,.019],"#963f49");
        b.puff([s*.297,-.074,.343],[.078,.031,.034],rose,[0,.663*s,0]);
      }
      b.line([[-.105,-.26,.308],[0,-.293,.317],[.103,-.26,.313]],.012,"#953c3f",6);
    }else{
      if(cow)b.puff([-.212,.133,.263],[.181,.237,.112],mark,[0,-.45,.35]);
      b.puff([0,-.166,.314],[cow?.37:.225,.235,.21],cow?"#f6ab95":"#e4c091");
      for(const s of sides)b.puff([s*(cow?.141:.072),-.114,.506],[.037,.037,.02],"#683c38");
      b.line([[-.109,-.26,.482],[0,-.284,.495],[.1,-.26,.484]],.011,"#7d443d",6);
      if(!wild)for(const s of sides){
        b.start([s*.217,.329,.023],[0,0,-s*.343]);
        b.roll([0,.145,0],.021,.099,cow?.329:.433,cow?"#ffe6a1":"#50373b",[-.346,0,0],12);
        b.end();
      }
    }
  },[0,0,0],face,paint,2);
  model("Ear tips",b=>{
    for(const s of sides){
      if(pig){
        b.start([s*.326,.073,.017],[.282,.365*s,-.561*s]);
        b.roll([0,0,0],.02,.21,.349,"#ff9285",undefined,6);
        b.puff([0,-.026,.112],[.099,.121,.032],"#ed6768",[.476,0,0]);b.end();
      }else{
        b.puff([s*.416,.018,0],[.229,.109,.085],mark,[0,s*.073,s*(cow?.273:.81)]);
        b.puff([s*.45,.016,.06],[.132,.057,.023],pig?rose:"#efa881",[0,s*.168,s*(cow?.273:.81)]);
      }
    }
  },[0,0,0],ear);
  model("Eyes",b=>eyes(b,pig?.205:cow?.201:.159,pig?.368:cow?.355:.327,pig?.056:.061),[0,0,0],blink);
  model("Twitching tail",b=>{
    if(pig)b.line(Array.from({length:17},(_,i)=>[.081*sin(.644*i),.086*cos(.644*i),-.026*i]),.026,pink,20);
    else if(cow){
      b.line([[0,.09,0],[0,.048,-.116],[.052,-.174,-.222],[.022,-.629,-.278]],.035,white,10);
      b.puff([.033,-.704,-.286],[.069,.142,.074],mark);
    }else b.puff([0,.111,-.155],[.088,.192,.098],white,[-.728,0,0]);
  },[0,0,0],tail);
  return t=>{
    const graze=pow(max(0,sin(.846*t+.358)),3);
    neck.rotation.set((pig?.82:1.438)*graze+.048*sin(2.01*t),.295*sin(t*.867),.056*cos(t*1.733),"YXZ");
    face.rotation.x=(pig?.236:.175)+.09*sin(t*2.114);
    ear.rotation.z=.116*sin(t*7.33)*pow(max(0,sin(t*1.538)),2);
    back.position.y=tall+.018*sin(t*2.122)-.066*graze;
    tail.rotation.set(.103*cos(t*3.16),pig?.46*sin(t*5.5):.133,.586*sin(t*3.43));
    blink.scale.y=max(.073,1-pow(max(0,cos(1.889*t)),195));
  };
}
function fowl(kit,root,young){
  const {group,model,paint}=kit;
  const tint=young?"#ffe065":"#fff7d8",edge=young?"#f6ac28":"#db8a49";
  const body=group("Plumage",[0,.462,0],root);
  const pivot=group("Peck",[0,-.046,.174],body);
  const head=group("Hen",[0,.321,.166],pivot);
  const blink=group("Eyes",[0,.031,.182],head);
  const wings=[];
  model("Feet",b=>{
    for(const s of sides){
      b.roll([s*.132,.129,0],.03,.034,.253,"#e68920",undefined,7);
      for(let j=-1;j<=1;j++)b.puff([s*.133+j*.038,.034,.063],[.023,.027,.109],yolk,[0,j*.484,0]);
    }
  },[0,0,0],root);
  model("Feathers",b=>{
    b.puff([0,0,0],[.34,.354,.484],tint);
    b.puff([0,-.017,.212],[.303,.284,.339],tint);
    if(!young)for(let i=-2;i<=2;i++)
      b.puff([i*.062,.225,-.388],[.093,.262,.095],i%2?"#f5bb74":edge,[-.679,0,-.247*i]);
  },[0,0,0],body,paint,1);
  for(const s of sides){
    const w=group("Wing",[.258*s,.066,.055],body);wings.push(w);
    model("Flank",b=>{
      b.puff([.022*s,-.031,-.055],[.107,.179,.313],edge,[-.285,0,0]);
      for(let j=-1;j<=1;j++)b.puff([.055*s,j*.061,-.078],[.082,.086,.23],tint,[-.301+.088*j,0,0]);
    },[0,0,0],w);
  }
  model("Comb and beak",b=>{
    b.puff([0,0,0],[.246,.27,.251],tint);
    if(!young){
      for(let j=-1;j<=1;j++)b.puff([0,.254,.109*j],[.058,.137-.029*Math.abs(j),.08],comb);
      b.puff([0,-.146,.227],[.051,.108,.055],comb);
    }
    b.roll([0,-.034,.283],.012,.103,.158,yolk,[PI/2,0,0],6);
  },[0,0,0],head,paint,1);
  model("Eyes",b=>eyes(b,.146,.016,.042),[0,0,0],blink);
  return t=>{
    const peck=pow(max(0,sin(1.7*t+.33)),2)*(.47+.53*pow(sin(t*6.428),2));
    body.rotation.x=.073*sin(3*t)+.606*peck;
    pivot.rotation.set(1.168*peck-.081*cos(t*3),.518*sin(t*1.774),.069*sin(t*3));
    head.rotation.z=.139*cos(2*t);
    wings.forEach((w,i)=>w.rotation.z=(i===0?-1:1)*(.089+.644*pow(max(0,cos(.951*t)),13)*pow(sin(13*t),2)));
    blink.scale.y=max(.094,1-pow(max(0,cos(2.16*t)),143));
  };
}
export function animal(kit,kind,pos,scale,yaw=0,phase=0,parent=kit.root){
  const root=kit.group(kind,pos,parent);
  root.scale.setScalar(scale);root.rotation.y=yaw;
  const bird=kind==="hen"||kind==="chick";
  const pose=bird?fowl(kit,root,kind==="chick"):mammal(kit,kind,root);
  const update=t=>pose(t+phase);
  update(0);
  return {root,update};
}
export function animalShadow(b,x,y,z,size,small=false){
  shade(b,x,y+.011,z,size*(small?.502:1.071),size*(small?.587:.701),"#50602d","#94ad49");
}
