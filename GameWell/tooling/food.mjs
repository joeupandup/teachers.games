// Food close-ups. An animal remains alive in the farmyard, while a
// separate serving board illustrates the name of the prepared food.
import {cinema,ease} from "./film.mjs";
import {sunlight,shade,fence,clouds} from "./studio.mjs";
import {maize,cob,cabbage,apple,orchard,pineapple,ananas,nest,egg,leaf} from "./crops.mjs";
import {animal,animalShadow} from "./livestock.mjs";
import {apiaryCast} from "./colony.mjs";
import {barn} from "./farm.mjs";
import {rng,TAU} from "well-src/core/util.js";
const {PI,cos,sin,max}=Math;
const cream="#fff9db",blue="#326b88",gold="#ffba16",green="#80b538",leafy="#428330",nut="#935928";
function scenery(kit){
  const {model,scatter}=kit;
  const breeze=clouds(kit),r=rng("An orchard in July");
  model("Orchard and pasture",b=>{
    b.box([0,-.308,1],[55,.612,43],"#a8c551");
    fence(b,-12,12,0,-3.165,1.086,"#bc763b","#ffde87");
    for(let i=0;i<15;i++){
      const x=(i-7)*2.51;
      b.puff([x,-1.4,-10-r()*8],[6,3.4+r()*3.4,5.11],i%3?"#7aaf59":"#99c15b");
    }
    for(let j=0;j<192;j++){
      const x=(r()-.5)*18,z=r()*7.246-3.264;
      if(Math.abs(x)<2.78)continue;
      const a=r()*.3+.112;
      b.face([[x-.069,0,z],[x+.047,0,z],[x-.123,a,z+.069]],j%3?"#61a431":"#85aa2d");
      b.face([[x-.073,0,z],[x+.046,0,z],[x+.109,a*.826,z-.099]],"#68a538");
      if(j%3===1)b.puff([x-.093,a*.93,z+.094],[.093,.051,.085],j%2?gold:cream);
    }
  });
  scatter("Distant orchard",b=>orchard(b,false),[[-4.392,0,-5.56,1.11,.1],[-8.83,0,-6.99,1.515,.5],
    [-6.654,0,-1.363,1.473,-.31],[6.716,0,-6.317,1.226,1.74],[6.67,0,-.995,1.17,.45]]);
  const house=model("A red barn",barn,[3.624,0,-8.769]);house.rotation.y=-.485;
  return breeze;
}
function table(kit){
  const {root,model}=kit;
  const stand=kit.group("Farm table",[1.151,0,.266],root);
  model("Round maple chopping block",b=>{
    shade(b,0,.012,0,1.406,.958,"#69672f","#abc153");
    for(const s of [-1,1])for(const k of [-1,1]){
      b.roll([s*.466,.38,k*.456],.074,.1,.761,nut,[k*-.142,0,s*.142]);
    }
    b.roll([0,.718,0],1.086,1.067,.165,nut,undefined,40);
    b.roll([0,.83,0],1.104,1.091,.116,"#f4b863",undefined,40);
    b.roll([0,.899,0],.965,.975,.046,"#ffe19c",undefined,40);
  },[0,0,0],stand);
  return stand;
}
function plate(b){
  b.roll([0,.062,0],.901,.684,.123,blue,undefined,46);
  b.roll([0,.119,0],.886,.856,.077,cream,undefined,46);
  b.roll([0,.162,0],.817,.828,.022,"#6cbbc3",undefined,46);
  b.roll([0,.176,0],.736,.731,.021,cream,undefined,46);
  for(let i=0;i<39;i++){
    const a=TAU*i/39;b.puff([.772*sin(a),.177,.772*cos(a)],[.017,.004,.017],cream);
  }
}
function lunch(b,index){
  plate(b);
  // Carrot slices, green vegetables and cherry tomatoes.
  for(let j=0;j<4;j++)b.roll([-.569+j*.086,.22+j*.015,-.142+.13*j],.113,.101,.067,"#fc8325",[0,0,-.127]);
  for(let j=0;j<11;j++){
    const a=.454*j;
    b.puff([.46+.106*cos(a),.223+.081*sin(j*29),-.231+.093*sin(a)],[.108,.098,.115],j%2?leafy:green);
  }
  for(let i=0;i<3;i++){
    const x=.156*i-.31,z=-.436+.061*sin(i*2.5);
    b.puff([x,.263,z],.104,"#e3411d");b.puff([x-.043,.33,z+.044],.023,cream);
    for(let j=0;j<3;j++)leaf(b,[x,.352,z],j*2.094,.095,.028,.012,.017,leafy,leafy,3);
  }
  if(index===4)for(let i=-1;i<=1;i++){
    b.start([.018+i*.239,.283+.02*i,.144-.024*i],[.037,-.375,.103]);
    b.puff([0,0,0],[.195,.076,.381],"#a6532c");
    b.puff([0,.036,.006],[.169,.058,.346],"#f09d79");
    b.puff([.016,.049,.002],[.136,.051,.334],"#e88b6e");b.end();
  }
  if(index===5){
    b.start([.012,.257,.105],[.01,.572,0]);
    b.puff([0,0,0],[.481,.135,.354],"#803818");
    b.puff([-.316,.03,.078],[.221,.119,.229],"#92431e");
    for(let i=-2;i<=2;i++)b.puff([i*.142,.125-.012*i*i,0],[.019,.014,.255-.03*i*i],"#5e2a16");
    b.end();
  }
  if(index===6){
    b.start([-.009,.319,.085],[0,.922,0]);
    b.roll([0,.013,.373],.057,.068,.395,"#f8cf93",[PI/2,0,0]);
    for(const s of [-1,1])b.puff([.045*s,.012,.583],[.068,.071,.054],cream);
    b.puff([0,.055,-.126],[.257,.239,.369],"#c76525");
    b.puff([0,.013,.116],[.167,.132,.238],"#cd702d");
    b.puff([-.069,.227,-.099],[.103,.074,.196],"#e28b32");b.end();
  }
  if(index===8){
    for(const i of [-1,1]){
      b.start([i*.225,.29,.075],[.16,i*.362,-i*.167]);
      b.puff([0,0,0],[.209,.123,.306],"#fffdf4");
      b.puff([0,.104,.033],[.126,.047,.138],"#ffa411");b.end();
    }
  }
}
function cut(b,index){
  if(index===0){
    b.start([0,.016,0],[.24,-.686,-.285],[1.885,1.885,1.885]);cob(b,true);b.end();
  }
  if(index===1){
    b.start([0,.519,0],[-.301,0,0]);
    b.puff([0,0,-.107],[.579,.514,.221],"#71ae4c");
    for(let j=0;j<9;j++){
      const s=1-j*.097;
      b.puff([.015*sin(j),-.022*j*.47,.066+j*.036],[.554*s,.497*s,.047],j%2?"#e3ee9d":"#9dce5b");
    }
    b.puff([0,-.267,.284],[.094,.216,.052],"#f5f0b5");
    b.end();
  }
  if(index===2){b.start([0,.446,.03],[0,-.16,-.164],[2.2,2.2,2.2]);apple(b);b.end();}
  if(index===3){
    b.start([-.121,.51,0],[0,.254,.225],[1.128,1.128,1.128]);ananas(b,true);b.end();
    for(let i=0;i<3;i++){
      b.roll([.417,.062+.119*i,.369],.264,.244,.147,"#d99425",undefined,13);
      b.roll([.417,.14+.119*i,.369],.232,.232,.013,"#ffdf52",undefined,13);
    }
  }
  if(index===7){
    for(const i of [-1,0,1]){
      b.roll([i*.54,.052,0],.223,.139,.114,blue,undefined,25);
      b.roll([i*.54,.112,0],.226,.226,.037,"#9bddd7",undefined,25);
      b.roll([i*.54,.136,0],.183,.183,.015,"#4d837e",undefined,25);
    }
  }
  if((index>=4&&index<=6)||index===8)lunch(b,index);
}
function blossom(kit,tree){
  const {model,T,own,low}=kit;
  const flowers=model("Apple blossom",b=>{
    for(let j=0;j<43;j++){
      const a=j*2.4,h=1.96+.527*(1+sin(j*5.73))+.42*sin(j*1.333);
      const x=1.38*sin(a),z=1.183*cos(a);
      b.start([x,h,z],[0,a,.357]);
      for(let i=0;i<5;i++)b.puff([.096*sin(TAU*i/5),.096*cos(TAU*i/5),0],[.074,.084,.029],i%2?cream:"#fea9aa");
      b.puff([0,0,.036],.059,gold);b.end();
    }
  },[0,0,0],tree);
  const fruit=model("Fruit sets",b=>{
    for(let j=0;j<15;j++){
      const a=2.4*j;
      b.start([1.31*sin(a),2.472+.481*cos(2*j),1.273*cos(a)],[0,a,0]);apple(b);b.end();
    }
  },[0,0,0],tree);
  const cast=apiaryCast(T,tree,own,low,6);
  return (u,t)=>{
    const v=ease((u-.426)*4.17);
    flowers.visible=v<.93;fruit.visible=v>.37;
    cast.begin();
    for(let i=0;i<3;i++){
      const a=t*.957+i*2.73;
      cast.bee(i?"pollen":"hero",1.95*sin(a),2.496+.662*sin(t*2+i),1.734*cos(a),
        .404-.038*i,1.571+a,.116*sin(t*1.227),.194*cos(t*2),t,.978,i);
    }
    cast.end();
  };
}
export function start(ctx){
  const kit=sunlight(ctx,["#6fc6f5","#cfecf4","#ffeca2"],12.15);
  try{
    const {model,group,root,paint}=kit;
    const wind=scenery(kit),stand=table(kit);
    const examples=Array.from({length:9},(_,i)=>group("Food source "+i));
    const items=examples.map((o,i)=>model("On the table "+i,b=>cut(b,i),[0,.934,0],stand,paint,1));
    const growing=[
      [b=>maize(b,true),.94],[b=>cabbage(b,true),1.843],[b=>orchard(b,false),.677],[b=>pineapple(b,true),1.143]
    ].map(([fn,s],i)=>{
      const tree=model("Growing crop",fn,[-1.177,.164,-.09],examples[i],paint,1);
      model("Soil",b=>{
        b.puff([-1.179,.016,-.07],[1.14,.186,.868],"#926035");
        for(let j=0;j<18;j++){
          const a=TAU*j/18;
          b.puff([-1.177+.926*cos(a),.093,.671*sin(a)],[.107,.091,.122],j%2?"#b9814c":"#885733");
        }
      },[0,0,0],examples[i]);
      return {tree,s};
    });
    const pollinate=blossom(kit,growing[2].tree);
    const animals=["pig","cow","hen","hen"].map((kind,j)=>{
      const i=j+4,x=i===7?-1.577:-1.296,size=[1.195,1.024,1.833,1.44][j];
      const a=animal(kit,kind,[x,0,-.18],size,i===7?.411:-.224,i*1.72,examples[i]);
      model("Pasture",b=>animalShadow(b,x,.004,-.18,size,j>1),[0,0,0],examples[i]);
      return a;
    });
    model("A nest in the straw",b=>nest(b,0),[-1.116,.026,1.064],examples[7]).scale.setScalar(1.456);
    // Count the same three eggs all the way from the nest to their cups.
    // Positions use absolute chapter time so that stepping or replaying a
    // chapter never leaves an egg in the wrong place.
    const clutch=[1,0,-1].map(k=>model("Egg "+(2-k),b=>egg(b,k===0?"#d78d46":cream),
      [0,0,0],examples[7],paint,1));
    function collect(u){
      clutch.forEach((o,j)=>{
        const k=1-j,flight=ease((u-.13-.226*j)/.192);
        const x=-1.116+k*.358,z=k===0?.913:1.184;
        o.position.set(x+(1.151+.54*k-x)*flight,
          .486+.787*flight+.877*sin(PI*flight),z+(.266-z)*flight);
        o.rotation.set(-.156*(1-flight),k*.395,-.347*k*(1-flight)+.174*sin(PI*flight));
        o.scale.setScalar(.811+.189*flight);
      });
    }
    const inside=model("A boiled egg in section",b=>{
      b.puff([0,0,-.079],[.673,.868,.38],"#ce8544");
      b.puff([0,0,.034],[.636,.833,.312],"#fffef6");
      b.puff([0,-.132,.271],[.376,.391,.147],"#ffac0e");
    },[-1.153,1.115,0],examples[8],paint,2);
    model("Egg cup",b=>{
      shade(b,-1.16,.021,0,.84,.518,"#714a21","#a3b946");
      b.roll([-1.166,.177,0],.203,.49,.31,blue);
      b.roll([-1.166,.334,0],.447,.23,.184,"#6ab1bc");
    },[0,0,0],examples[8]);
    const heights=[2.947,2.528,3.183,3.063,2.861,3.019,2.992,2.776,2.732];
    function render(i,u,t,aim){
      wind(t);
      for(let j=0;j<examples.length;j++)examples[j].visible=items[j].visible=i===j;
      const s=ease(u);
      if(i<4){
        const {tree,s:size}=growing[i];
        tree.scale.setScalar(size*(.411+.589*ease(u*3.99)));
        tree.rotation.z=.018*sin(t*2.369);
        tree.rotation.y=.295*sin(u*3.14);
        if(i===2)pollinate(u,t);
      }else if(i<8)animals[i-4].update(t);
      else inside.rotation.y=.403*sin(TAU*(u-.311));
      if(i===7)collect(u);
      const reveal=i===7?1:ease((u-(i===2?.409:.146))*3.16);
      const food=items[i];
      food.visible=reveal>.01;
      food.scale.setScalar(.028+.972*reveal);
      food.rotation.y=i===7?0:i<4?-.625+.998*s:-.443+.599*s;
      const pitch=(i>=4&&i!==7?.191+.342*s:i===7?.241+.286*s:.154+.132*s);
      const x=i>=4&&i!==7?-.104+.246*s:-.072+.203*s;
      const h=heights[i]+(i===7?.295:.064);
      aim(x,i===1?.913:i===2?1.299:1.079,.064,5.23-.297*s,h+.323*s,-.163+.385*s,pitch,32);
    }
    return cinema(ctx,{id:"food",scene:kit.scene,durations:[8,8,9,8,7,7,7,8,11],render,dispose:kit.dispose});
  }catch(e){kit.dispose();throw e;}
}
