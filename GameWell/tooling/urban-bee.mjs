// Urban Bee • a tiny original street crossing in three palettes.
import {cabinet} from "./cabinet.mjs";
import {INK,MILK,GOLD,themes} from "./pixels.mjs";
const {sin,cos,abs,min,max,round,PI}=Math;
const paint={x:INK,c:"#7fdcff",w:"#fffddd",y:"#ffe656",b:"#7b362b",o:"#f99727",r:"#ff7972"};
const courier=[
 "....xxx..x...x...",
 "...xwwcx.x..x....",
 "..xwwwcxxxxxx....",
 "..xwccyxoyyyyx...",
 ".xxxxxyxoywywyx..",
 "xxybxybyyyxyxyx..",
 "xyybxybyyyxyxyx..",
 "xoybxybyyryyyrx..",
 ".xobxoboooyxoyx..",
 "..xxxxxxxxxxxx...",
 "....xx...xx......"];
function bee(a,x,y,t,reverse=false,fast=true){
  const up=!fast||sin(t*31)>.041;
  if(up){
    a.box(x-4,y-9,5,4,INK);a.box(x-3,y-8,3,5,"#b0f5ff");
    a.box(x-8,y-9,3,5,INK);a.box(x-7,y-8,2,4,MILK);
  }
  a.sprite(x-8,y-5,courier,paint,reverse);
  if(!up){a.box(x+(reverse?3:-10),y-1,8,3,INK);a.box(x+(reverse?4:-9),y-1,6,2,"#c8fbff");}
}
function skyline(p,t,stage){
  const {W,box,sky}=p,a=themes[stage];
  sky(stage,t);
  for(let i=0;i<W/12+1;i++){
    const x=i*12,y=14+(i*79+stage*9)%17;
    box(x,y,13,38-y,a[4]);box(x+1,y-2,7,2,a[4]);
    for(let k=0;k<3;k++)box(x+2+3*k,y+2,2,14,a[7]);
  }
  for(let i=0;i<W/24+1;i++){
    const x=i*24-4,y=18+(i*78+stage*13)%14;
    box(x,y,23,41-y,a[5]);box(x+17,y,6,37-y,a[6]);box(x-1,y-2,25,2,a[6]);
    for(let j=0;j<4;j++)for(let k=y+2;k<37;k+=5)box(x+2+j*4,k,2,3,stage===2&&j%2?GOLD:a[3]);
    if(i%4===1){
      box(x+4,y-11,9,8,"#8a4a47");box(x+6,y-11,2,8,"#cf834d");
      box(x+3,y-11,11,2,INK);box(x+5,y-13,7,2,INK);
      for(const n of [4,11])box(x+n,y-3,1,3,INK);
    }else box(x+5,y-8,1,7,a[6]);
  }
}
function city(p,stage,t){
  const {box,W,H,shrub}=p;
  skyline(p,t,stage);
  // Roof garden, planted median and flower park are the three safe bands.
  box(0,37,W,34,"#794343");box(0,37,W,2,INK);
  box(0,39,W,2,"#f6b478");box(0,41,W,1,"#9d4843");
  box(0,42,W,21,stage===2?"#509162":"#99c548");
  box(0,63,W,6,"#df8359");box(0,64,W,2,"#ffbe77");
  for(let i=0;i<W;i+=15)box(i,64,1,5,"#8e4057");
  box(0,109,W,14,"#6fbe56");box(0,109,W,2,"#adf36a");
  box(0,161,W,H-161,stage===2?"#389467":"#8cd157");
  box(0,183,W,12,"#ddad5e");box(0,183,W,2,"#f7ca69");box(0,194,W,2,"#b97c49");
  for(let i=0;i<W;i+=5){
    let y=166+(i*3)%16;
    box(i,y,1,3,"#3c8859");box(i-1,y-1,1,2,"#94f461");box(i+1,y,1,1,"#caed51");
    y=50+(i*7)%10;box(i,y,1,2,"#579347");box(i+1,y+1,2,1,"#81aa42");
    if(i%10===0){box(i+3,186+(i%7),4,1,"#c68b56");box(i,186,2,1,"#f5e08a");}
  }
  for(const y of [71,125]){
    box(0,y-2,W,40,INK);
    box(0,y,W,36,stage===2?"#302d59":"#505276");
    box(0,y+2,W,1,"#726e8b");box(0,y+33,W,1,"#73708b");
    for(let x=3;x<W;x+=15){
      box(x,y+17,8,2,"#ffe49a");
      if(x%2)box(x,y+7,6,1,"#656588");else box(x,y+24,7,1,"#686484");
    }
    for(const x of [4,W-12])for(let j=0;j<9;j++)box(x,y+1+4*j,8,2,"#c8c4c8");
    for(const x of [20,W-24]){
      box(x,y-14,2,12,INK);box(x-2,y-15,6,10,INK);
      box(x-1,y-13,3,3,sin(t*1.24)>.1?"#ff5251":"#713d55");
      box(x-1,y-9,3,3,sin(t*1.24)>.1?"#296652":"#6eff8e");
    }
  }
  for(let i=0;i<W;i+=13){
    shrub(i,202);shrub(i+4,206,false);
    if(abs(i-W*.5)>21)shrub(i,43,!!(i%2));
    for(const j of [0,1]){
      const col=["#ff6969","#fff2bf","#c187e7","#fed84d"][(i+j)%4];
      box(i+j*6,198-i%3,3,2,col);box(i+j*6+1,197-i%3,1,4,col);
    }
  }
}
function hive(a,x,y,t,on){
  const {box,spark}=a;
  box(x-11,y+6,23,3,INK);box(x-9,y-6,19,14,INK);
  for(let j=0;j<3;j++){
    box(x-8,y-5+j*4,17,3,on?"#fff16b":GOLD);
    box(x-7,y-4+j*4,15,1,"#ee8627");
  }
  box(x-11,y-9,23,5,INK);box(x-10,y-8,21,2,"#f06738");
  box(x-2,y+1,5,6,INK);box(x-1,y,3,2,INK);
  if(on)for(let i=0;i<5;i++)spark(x+15*cos(t*3+i*1.256),y-1+11*sin(t*3+i*1.256),i%2+1);
}
function flower(a,x,y,index,t,reduced){
  const {box,oval,spark}=a,colour=["#ff5651","#e763cb","#ff9029"][index];
  const b=y-(reduced?0:round(1.32*sin(t*3+index)));
  oval(x,y+6,7,2,"#36734d");box(x-1,b+1,3,5,"#21573f");
  for(let k=0;k<6;k++){
    const px=x+round(cos(k*PI/3)*4),py=b-2+round(sin(k*PI/3)*4);
    oval(px,py,4,4,INK);oval(px,py,3,3,colour);
  }
  oval(x,b-2,3,3,"#fff64c");box(x-2,b-4,3,2,MILK);
  if(reduced||sin(t*4)>.1)spark(x+7,b-7,2);
}
function vehicle(a,car,stage){
  const {box}=a,{x,y,w,k,dir}=car;
  const left=round(x-w*.5),right=left+w;
  const colors=[["#fa5d44","#ffb25a"],["#56cbec","#aafff8"],["#ffaa22","#ffee72"],["#b47afe","#f3bbff"],["#73df84","#baff9a"]];
  const [body,shine]=colors[k];
  box(left-1,y,w+2,6,"#292544");box(left,y-3,w,8,INK);box(left+1,y-2,w-2,5,body);
  const bus=w>25;
  const roof=bus?left+1:left+4,span=bus?w-2:w-8;
  box(roof,y-7,span,6,INK);box(roof+1,y-6,span-2,1,shine);
  for(let j=roof+1;j<roof+span-3;j+=5){
    box(j,y-5,4,3,"#3476a2");box(j,y-5,2,2,"#c4f8ff");
  }
  box(left+2,y-1,w-4,1,shine);box(left+1,y+2,w-2,1,bus?"#f1d393":"#262046");
  for(const wheel of [left+4,right-6]){
    box(wheel-1,y+1,5,5,INK);box(wheel,y+2,3,3,"#8c8aa8");box(wheel+1,y+3,1,1,INK);
  }
  box(dir>0?left:right-2,y,2,2,"#fd3d4e");box(dir>0?right-2:left,y-1,2,2,MILK);
  if(stage===2)box(dir>0?right:left-6,y+1,6,1,"#facb54");
}
function crossing({art,fx,score,hurt,finish,tip,held,reduced}){
  const {W}=art,n=W/18,mid=(n-1)/2;
  const X=c=>c*18+9,Y=r=>44+18*r;
  let stage,cars,flowers,col,row,fromX,fromY,x,y,step,left,queued,checkpoint,shield,trail;
  const dirs={up:[0,-1],down:[0,1],left:[-1,0],right:[1,0]};
  function level(i){
    stage=i;cars=[];trail=[];shield=step=0;left=false;queued="";
    row=8;col=mid;x=fromX=X(col);y=fromY=Y(row);
    checkpoint=[mid,8];
    const spots=[[2,n-3,mid-1],[n-2,2,n-4],[1,n-2,2]][i];
    flowers=spots.map((c,j)=>({x:X(c),y:Y(7-j*3),taken:false}));
    for(const [r,dir,speed,k] of [[6,1,28,2],[5,-1,37,0],[3,1,39,3],[2,-1,27,1]]){
      const total=n===11?2:3;
      for(let j=0;j<total;j++){
        const w=(j+k+i)%3===0?31:21;
        cars.push({x:(W+42)*(j+(k*.221+.167*i)%1)/total-21,y:Y(r),w,dir,k:(k+j+i)%5,speed:(speed+stage*9)*dir});
      }
    }
    return 3;
  }
  function move(key){
    const [dx,dy]=dirs[key];
    if(col+dx<0||col+dx>=n||row+dy<0||row+dy>8)return;
    if(dx)left=dx<0;
    fromX=x;fromY=y;col+=dx;row+=dy;step=.153;fx.note(316+(8-row)*23,.042,0,"triangle");
  }
  function key(name){if(step>0)queued=name;else move(name);}
  function target(px,py){
    const dx=px-x,dy=py-y;
    if(max(abs(dx),abs(dy))>3)key(abs(dx)>abs(dy)?dx<0?"left":"right":dy<0?"up":"down");
  }
  function tick(dt,t){
    shield=max(0,shield-dt);
    if(step<=0){
      const input=queued||Object.keys(dirs).find(held);queued="";
      if(input)move(input);
    }
    if(step>0){
      step=max(0,step-dt);
      const f=1-step/.153,s=f*f*(3-2*f);
      x=fromX+(X(col)-fromX)*s;y=fromY+(Y(row)-fromY)*s;
    }
    for(const car of cars){
      car.x+=car.speed*dt;
      if(car.x< -21)car.x+=W+42;
      if(car.x>W+21)car.x-=W+42;
      if(!shield&&abs(y-car.y)<8.22&&abs(x-car.x)<car.w*.5+3.01){
        trail.push({x,y,t,tone:"#ff5d61"});
        [col,row]=checkpoint;x=X(col);y=Y(row);step=0;shield=.884;queued="";
        hurt();return;
      }
    }
    if(step<=0){
      const f=flowers.find(a=>!a.taken&&a.x===x&&a.y===y);
      if(f){
        f.taken=true;checkpoint=[col,row];score(25);
        fx.tune([659,831,987],.064);trail.push({x,y,t,tone:GOLD});
        if(flowers.every(a=>a.taken))tip("home");
      }
      if(row===0&&col===mid&&flowers.every(a=>a.taken)){finish();return;}
    }
    while(trail.length&&t-trail[0].t>.797)trail.shift();
  }
  function draw(t){
    city(art,stage,reduced?0:t);
    const ready=flowers.every(a=>a.taken);
    hive(art,X(mid),Y(0),reduced?0:t,ready);
    for(const car of cars)vehicle(art,car,stage);
    flowers.forEach((f,j)=>{
      if(!f.taken)flower(art,f.x,f.y,j,t,reduced);
      else{art.box(f.x-3,f.y,3,3,MILK);for(let i=0;i<5;i++)art.box(f.x-1+i,f.y+2-i,2,2,MILK);}
    });
    if(!reduced)for(const p of trail)art.burst(p.x,p.y,t-p.t,p.tone);
    if(shield>0){
      art.oval(x,y,11,10,"#2694d7");art.oval(x,y,10,9,"#87f3fc");
    }
    art.oval(x,y+6,6,1,"#463452");
    const rise=reduced?0:step?3*sin(PI*step/.153):sin(5*t);
    bee(art,round(x),round(y-rise),t,left,!reduced);
  }
  return {logo:p=>bee(p,11,12,0,false,false),level,key,target,tick,draw,cancel(){queued="";},
    snapshot(){return {x,y,row,col,step,cars,flowers,home:X(mid),shield};}};
}
export const start=ctx=>cabinet(ctx,"bee",crossing);
