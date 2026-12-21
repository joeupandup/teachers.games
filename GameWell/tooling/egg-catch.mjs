// Catch Eggs in a Basket. A hen lifts her wings before each release.
import {cabinet} from "./cabinet.mjs";
import {INK,GOLD,MILK,themes} from "./pixels.mjs";
const {PI,sin,cos,abs,round,min,max}=Math;
const beak=GOLD,red="#e73a2b",white="#fff8dc";
const henRows=[
 "........rr.r.....",
 ".......rrrrrx....",
 "......xxxxxxx....",
 "..xx.xwwwwwwwx...",
 ".xwwxxwwoowwwx...",
 "xwwwxwwwwwwxwx...",
 "xwwwwwwwwwwxwxxx.",
 ".xowwwwwwwwwxyyx.",
 "xxwwwwwwwwwoxxx..",
 ".xwwwoooowwxr....",
 ".xwowwooxwwxr....",
 "..xowwwxwox......",
 "...xxoooxx.......",
 "....xxxxx........",
 ".....y.y........."];
function chicken(p,x,y,colour,active,flip){
  const pal={x:INK,r:red,w:colour?"#ffbe69":white,o:colour?"#d77b42":"#dfaf83",y:beak};
  p.sprite(x-8,y-7,henRows,pal,flip);
  if(active){
    p.box(x-6,y-5,6,6,INK);p.box(x-5,y-5,4,6,white);p.box(x-4,y-6,2,6,pal.o);
    p.box(x-5,y-10,2,3,MILK);p.box(x+5,y-11,2,3,MILK);
  }
}
function egg(p,x,y,onGround=false){
  p.sprite(round(x)-5,round(y)-6,
    ["....xx....","...xwwx...","..xwwwwx..","..xwhwwx..",".xwhhwwwx.",".xwhwwwwx.",
     "xwwwwwwwox","xwwwwwwwox","xwwwwwwvox",".xwwwwvox.",".xovvvox..","..xxxxx..."],
    {x:INK,w:white,h:"#ffffff",o:"#e79959",v:onGround?"#f59741":"#ffca74"});
}
function basket(p,x,y,count){
  const {box,oval}=p;
  box(x-13,y-4,27,2,INK);box(x-11,y-6,23,2,INK);
  box(x-9,y-8,19,2,INK);box(x-8,y-7,17,1,"#d78336");
  for(let s=-1;s<=1;s+=2){
    box(x+s*11-1,y-5,3,5,"#f39d44");box(x+s*12-1,y-3,3,6,INK);
  }
  oval(x,y+4,16,4,INK);oval(x,y+3,15,3,"#692f22");
  for(let j=0;j<min(3,count);j++)egg(p,x+[-7,6,0][j],y-(j===2?3:0),true);
  for(let j=0;j<4;j++){
    const d=15-j*2;box(x-d,y+4+j*3,2*d+1,4,INK);
    box(x-d+1,y+4+j*3,2*d-1,2,j%2?"#e98d32":"#f5a939");
    for(let k=-d+3;k<d-2;k+=6)box(x+k+j%2,y+4+j*3,3,2,j%2?"#ffca4a":"#bd5a27");
  }
  box(x-17,y+1,35,5,INK);box(x-16,y+2,33,2,"#ffdf68");box(x-16,y+4,33,1,"#c87624");
  box(x-3,y+6,7,7,"#863924");box(x-2,y+7,5,5,GOLD);box(x-1,y+8,3,3,MILK);
}
function farm(p,stage,t){
  const {W,H,box,oval,sky,shrub,spark}=p,a=themes[stage];
  sky(stage,t,110);
  const night=stage===2;
  oval(W*.68,76,13,12,night?"#fff7ba":"#fff8bd");
  if(night)oval(W*.68+4,73,11,10,a[2]);
  for(let j=0;j<7;j++){
    const x=round((j-1)*W/4),y=93+round(7*sin(j*4));
    oval(x,y+22,50,35,night?"#53467f":stage?"#e39053":"#68ae76");
    oval(x+12,y+27,60,29,night?"#3c456f":stage?"#b77953":"#469075");
  }
  const x=W-56,y=115;
  box(x-24,y-17,48,22,"#75373a");box(x-23,y-16,46,21,night?"#8b3d4b":"#d54a34");
  for(let j=-21;j<=22;j+=4)box(x+j,y-15,1,19,"#9d3334");
  for(let j=0;j<13;j++){
    const s=j*2+1;
    box(x-s-1,y-30+j,2*s+2,2,INK);box(x-s+2,y-28+j,2*s-4,1,"#a63832");
  }
  box(x-5,y-10,10,13,white);box(x-4,y-9,8,12,"#522b38");
  box(x-3,y-21,6,6,MILK);box(x-2,y-20,4,4,night?GOLD:"#467899");
  for(const s of [-1,1]){box(x+s*14-3,y-10,7,7,MILK);box(x+s*14-2,y-9,5,5,"#693332");}
  box(0,119,W,H-119,night?"#437867":stage?"#b1ab45":"#8dc951");
  for(let j=0;j<W;j+=15)shrub(j,121,j%3===0&&!night);
  for(let j=0;j<8;j++){
    box(0,123+5*j,W,1,night?"#34635d":stage?"#c19a44":"#78ad36");
    for(let k=0;k<W;k+=9)box(k+j%3,121+j*5,3,1,night?"#736c6c":"#a8cf48");
  }
  // A windmill, a henhouse, a white fence and distant planted rows.
  box(32,94,15,25,"#b57245");box(34,93,12,26,"#f5cb85");box(37,112,5,7,INK);
  for(let j=0;j<7;j++)box(39-j,86+j,2*j+2,1,red);
  for(let j=0;j<4;j++){
    const a=t*.88+j*PI/2;
    for(let i=0;i<15;i++){
      box(39+cos(a)*i,94+sin(a)*i,2,2,"#723f38");
      if(i>4)box(39+cos(a)*i-2*sin(a),94+sin(a)*i+2*cos(a),3,3,"#ffeab2");
    }
  }
  oval(40,95,2,2,INK);
  for(let j=0;j<W;j+=18){
    const y=143+j%5;
    box(j,y,3,19,"#b27142");box(j,y,2,17,MILK);box(j+1,y-1,1,2,white);
  }
  for(const y of [149,156]){box(0,y,W,4,"#9a5c3b");box(0,y,W,2,MILK);}
  for(let j=0;j<W;j+=12){shrub(j,169,!night);shrub(j+6,174,false);}
  box(0,177,W,30,night?"#352850":"#9f542e");
  for(let j=0;j<W;j+=9){
    box(j,176,8,28,night?"#603963":"#d37738");
    box(j,178,2,23,night?"#7f4d67":"#e3914b");
  }
  box(0,173,W,4,INK);box(0,173,W,2,"#ffe684");
  for(let j=0;j<W;j+=8){box(j,202,6,2,GOLD);box(j+3,204,5,2,"#f69a2b");}
  // Front edge of the henhouse.
  box(0,0,W,47,"#632f32");box(0,3,W,39,"#843531");
  for(let j=0;j<W;j+=9){
    box(j,0,1,42,"#582736");box(j+2,0,1,42,"#9e4030");
  }
  box(0,0,W,5,INK);box(0,1,W,2,"#ec7d35");box(0,43,W,5,INK);box(0,44,W,2,"#de893b");
  for(const x of [0,W-9]){
    box(x,0,9,H,INK);box(x+1,0,7,H,"#743739");box(x+3,0,3,H,"#a4563c");
    for(const y of [8,58,111,172])box(x+3,y,3,3,"#efb352");
  }
  if(night)for(let i=0;i<12;i++)spark(12+i*19,62+i%3*6,1);
}
function catchEggs({art,fx,score,hurt,finish,held,reduced}){
  const {box,W,oval}=art;
  const spots=Array.from({length:5},(_,j)=>round(27+(W-54)*j/4));
  const orders=[[2,0,3,1,4,2,1,3],[3,1,2,4,1,3,0,2,4,0],[1,3,0,2,4,1,2,0,3,2,4,1]];
  let stage,goal,x,destination,caught,idx,next,gravity,interval,elapsed,eggs,sparks,flash;
  function level(i){
    stage=i;goal=5+2*i;gravity=[89,127,173][stage];interval=[1.546,1.314,1.111][stage];
    x=W/2;destination=null;idx=caught=0;eggs=[];sparks=[];flash=0;
    next=.928;elapsed=0;return goal;
  }
  const key=k=>{destination=null;x=max(22,min(W-22,x+(k==="left"?-10:10)));};
  function target(pos){destination=max(22,min(W-22,pos));}
  function tick(dt,t){
    const speed=189+stage*22;
    elapsed=t;flash=max(0,flash-dt);
    const dir=(held("right")?1:0)-(held("left")?1:0);
    if(dir)x+=dir*speed*dt;
    else if(destination!==null)x+=max(-speed*dt,min(destination-x,speed*dt));
    x=max(22,min(W-22,x));
    if(t>=next&&eggs.length+caught<goal){
      const j=orders[stage][idx%orders[stage].length];idx++;next=t+interval;
      const v=stage===0?0:(j===0?1:j===4?-1:idx%2?1:-1)*stage*4;
      eggs.push({x:spots[j],y:46,v,fall:13});
      fx.note(439+j*46,.067,0,"triangle");
    }
    for(let j=eggs.length-1;j>=0;j--){
      const e=eggs[j];
      e.fall+=gravity*dt;e.y+=e.fall*dt;e.x+=e.v*dt;
      if(e.y>=179&&e.y<194&&abs(x-e.x)<=18){
        eggs.splice(j,1);caught++;score(10);fx.tune([619,784+27*caught],.072);
        sparks.push({x:e.x,y:176,t,colour:GOLD});flash=.163;
        if(caught===goal){finish();return;}
      }else if(e.y>197){
        eggs.splice(j,1);sparks.push({x:e.x,y:194,t,colour:"#fc675e"});
        hurt();return;
      }
    }
    while(sparks.length&&t-sparks[0].t>.754)sparks.shift();
  }
  function draw(t){
    farm(art,stage,reduced?0:t);
    const pick=orders[stage][idx%orders[stage].length];
    for(let j=0;j<5;j++){
      const c=spots[j],warning=pick===j&&next-t<.901&&eggs.length+caught<goal;
      box(c-15,8,30,33,INK);box(c-13,9,26,29,warning?"#e28b22":"#442442");
      box(c-14,7,28,2,"#e59743");
      if(warning){box(c-11,9,22,2,"#ffef6c");art.spark(c-10,21,2);}
      const jump=reduced?0:round(warning?-2*abs(sin(12*t)):sin(3*t+j));
      chicken(art,c,27+jump,j%2,warning,j>=3);
      for(let i=0;i<5;i++){
        box(c-13+i*5,33+(i+j)%3,7,4,i%2?"#bf6833":"#f5ae26");
        box(c-13+i*5,33+(i+j)%3,6,1,"#ffea66");
      }
      box(c-12,38,25,2,"#d58428");box(c-14,40,29,2,"#ffdf69");
      if(warning){
        for(let k=0;k<4;k++){
          box(c-4+k,50+k,9-k*2,1,MILK);
        }
      }
    }
    for(const e of eggs){
      if(!reduced){
        art.spark(e.x-6,e.y-11,1,"#ffe97b");art.spark(e.x+4,e.y-9,1);
      }
      egg(art,e.x,e.y);
    }
    if(!reduced)for(const p of sparks)art.burst(p.x,p.y,t-p.t,p.colour);
    oval(round(x),200,19,2,"#783838");
    basket(art,round(x),184-(!reduced&&flash>0?2:0),caught);
  }
  return {level,draw,tick,key,target,cancel(){destination=null;},logo:p=>chicken(p,11,11,false,false,false),
    snapshot:()=>({x,eggs,gravity,spots,next:spots[orders[stage][idx%orders[stage].length]],until:next-elapsed})};
}
export const start=ctx=>cabinet(ctx,"eggs",catchEggs);
