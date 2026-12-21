// Botanical props built in local coordinates: the same plants appear in
// the farm and the close-ups. Fold each blade along a raised central vein.
import {rng,TAU} from "well-src/core/util.js";
const {PI,cos,sin,sqrt,abs,pow,max}=Math;
const green="#578930",fresh="#86bd3a",lime="#c1d949",sun="#ffd339",cream="#ffefac";
const herb=["#215d39","#538a37","#8abb36","#b5d347"];
export function leaf(b,at,angle,length,width,lift,bend,colour,tip,steps=5,round=false){
  b.start(at,[0,angle,0]);let a,c,d;
  for(let j=0;j<=steps;j++){
    const u=j/steps,w=width*(.038+pow(max(0,sin(PI*u)),round?.47:.78)*(.82+.44*u));
    const y=lift*u+bend*sin(u*PI),z=length*u;
    const e=[-w,y,z],f=[0,y+.17*w,z-.05*w],g=[w,y+.02*sin(u*8)*length,z];
    if(j){
      const m=j===1?colour:tip;
      b.face([a,e,f,c],[m,tip,tip,m]);b.face([c,f,g,d],[m,tip,colour,colour]);
    }
    a=e;c=f;d=g;
  }
  b.end();
}
export function cob(b,big=false){
  b.roll([0,.248,0],.119,.132,.438,"#f0ad1c",undefined,12);
  b.puff([0,.457,0],[.119,.119,.119],sun);
  const n=big?12:9;
  for(let j=0;j<9;j++)for(let i=0;i<n;i++){
    const a=i*TAU/n,r=.12*(1-.23*(j/8)**5);
    const x=r*sin(a),y=j*.055+.09,z=r*cos(a),c=(i+j*2)%7===0?"#ffef71":j%3===1?"#ffd137":"#ffba15";
    if(big)b.puff([x,y,z],[.036,.037,.036],c);
    else if(z>-.02)b.box([x,y,z],[.076,.052,.03],c,[0,a,0]);
  }
  for(let k=0;k<5;k++)leaf(b,[0,0,.003],PI+k*1.14,.243,.097,k===0?.45:k===4?.162:.322,.071,green,lime);
  for(let i=-2;i<=2;i++){
    if(big)b.line([[.027*i,.521,0],[.053*i,.629,-.032],[i*.082,.678-.014*i,.006]],.008,"#b97717",5);
    else b.roll([.027*i,.572,0],.003,.014,.138,"#d78a22",[0,0,-.146*i],4);
  }
}
export function maize(b,big=false){
  b.roll([0,1.144,0],.022,.059,2.314,"#779b34",undefined,7);
  for(let i=0;i<8;i++){
    const y=.216+i*.242,a=.92+(i%2?PI:0)+sin(i*5.31)*.87;
    b.roll([0,y,0],.051,.057,.067,"#649035",undefined,7);
    leaf(b,[0,y,0],a,.84-.021*i,.132+.022*sin(i),.037+.045*i,.29+.076*sin(i*2),herb[i%2],herb[2+i%2],7);
  }
  for(let i=-3;i<=3;i++){
    const y=2.22+.161*cos(.31*i);
    b.roll([i*.047,y,0],.008,.019,.48-abs(i)*.054,i%2?"#e4ba48":"#f3ce57",[.133*sin(i*3),0,-i*.229],5);
  }
  b.start([.114,.961,.112],[.273,.21,-.401]);cob(b,big);b.end();
  if(big){b.start([-.164,1.382,-.006],[-.016,-.52,.427],[.78,.78,.78]);cob(b);b.end();}
}
export function cabbage(b,big=false){
  b.puff([0,.29,0],[.366,.331,.366],"#a1d35c");
  const n=big?19:13,m=big?9:6;
  for(let i=0;i<n;i++){
    const outside=i/(n-1),a=2.39996*i;
    b.start([0,0,0],[0,a,0]);
    let l,c,r;
    const path=[];
    for(let j=0;j<=m;j++){
      const u=j/m,w=(.018+.25*pow(max(0,sin(u*PI)),.512))*(.649+outside*.86);
      const curve=sin(PI*u),open=outside**3;
      const z=(.137+.233*curve+.143*outside)*(.63+.37*outside)+(.533*open-.209)*u;
      const y=.061+(.65-.449*open)*u+.061*curve;
      const P=[-w,y+.063*w*sin(j*3.8),z-w*.293],Q=[0,y,z+.038],R=[w,y+.071*w*cos(j*2.17),z-w*.313];
      const tip=outside>.68?"#69ae43":outside>.24?"#aed85e":"#e0ed80";
      if(j){
        const light=j===m?"#d6e883":tip;
        b.face([l,P,Q,c],["#539e46",light,light,tip]);b.face([c,Q,R,r],[tip,light,tip,"#418442"]);
      }
      path.push([0,y,z+.046]);l=P;r=R;c=Q;
    }
    if(big||outside>.6)b.line(path,big?.009:.007,"#e2eda6",m);
    b.end();
  }
}
export function apple(b){
  const red="#d6302b";
  b.lathe([[0,-.171,"#7c2319"],[.092,-.2,"#b2281b"],[.151,-.156,red],[.215,-.04,red],[.228,.066,"#ec3b27"],
    [.181,.174,"#ff522f"],[.109,.202,"#ff7c40"],[0,.128,"#d33b22"]],15);
  b.roll([.026,.21,0],.014,.019,.192,"#643728",[0,0,-.226],5);
  leaf(b,[.05,.265,0],1.49,.202,.067,.071,.044,"#407332",fresh,4,true);
  b.puff([-.111,.121,.147],[.031,.054,.014],"#ffb07d",[0,-.449,-.378]);
}
export function orchard(b,fruit=true){
  b.roll([0,1,0],.109,.224,2,"#895331",[0,0,.059],9);
  for(const s of [-1,1])b.roll([s*.451,1.593,0],.077,.117,1.356,"#784428",[0,0,-.852*s],7);
  const r=rng("All the apples");
  for(const [x,y,z,w] of [[-.837,2.36,.111,.824],[.771,2.34,.184,.862],[0,2.17,-.643,.947],[.152,3.072,-.171,1.006],[-.31,2.82,.427,.878]]){
    b.puff([x,y,z],[w,w*.968,w],green);
    for(let j=0;j<9;j++){
      const a=TAU*j/9;
      b.puff([x+w*.667*sin(a),y+w*r()*.588,z+w*.677*cos(a)],w*(.301+r()*.214),j%3?"#71a63b":"#8eb83f");
    }
  }
  if(fruit)for(let j=0;j<18;j++){
    const a=j*2.4,v=1.774+r()*1.754;
    const x=(1.319-abs(v-2.362)*.513)*sin(a),z=(1.043+.083*(v-2))*cos(a);
    b.start([x,v,z],[.161*cos(a),a,.168*sin(a)],[.731,.726,.705]);apple(b);b.end();
  }
}
export function ananas(b,big=false){
  b.puff([0,.019,0],[.277,.456,.277],"#f18d17");
  const n=big?11:8;
  for(let j=0;j<8;j++)for(let i=0;i<n;i++){
    const a=(i+(j%2)*.5)*TAU/n,y=.101*j-.34,r=.27*sqrt(1-(y/.478)**2);
    b.start([r*sin(a),y,r*cos(a)],[0,a,0]);
    const c=(j+i)%3?"#ffbe27":"#ffdc44",w=.105*(9/n)*(r/.261);
    const A=[0,.102,0],B=[w,0,.006],C=[0,-.106,.002],D=[-w,0,.005],E=[0,.003,.057];
    for(const [q,k] of [[A,B],[B,C],[C,D],[D,A]])b.face([q,k,E],[c,"#db7216",j===7?"#d4c338":"#ffe258"]);
    b.face([[-.025,.009,.054],[.019,.011,.055],[0,-.046,.067]],"#915021");
    b.end();
  }
  for(let i=0;i<17;i++){
    const a=i*2.4,v=i/17;
    leaf(b,[0,.371+.077*v,0],a,.383*(1-v)+.046,.094*(1-.45*v),.161+.516*v,.073,"#296145",i%2?"#78b032":"#a0c848",5);
  }
}
export function pineapple(b,big=false){
  b.roll([0,.376,0],.042,.123,.753,green);
  for(let i=0;i<24;i++){
    const a=i*2.4,v=i/24;
    leaf(b,[0,v*.397,0],a,.89-.533*v,.106*(1-.22*v),.155+.459*v,.198,"#205d4c",i%2?"#45954a":"#96c551",6);
  }
  b.start([0,.995,0]);ananas(b,big);b.end();
}
export function sunflower(b){
  b.roll([0,1,0],.036,.058,2,green,undefined,7);
  for(let i=0;i<5;i++)leaf(b,[0,.363+.281*i,0],i*2.622,.428,.192,.131,.081,green,fresh,4,true);
  b.start([0,2,0],[-.371,0,0]);
  for(let j=0;j<18;j++){
    const a=TAU*j/18;
    b.puff([.354*sin(a),.354*cos(a),0],[.086,.193,.042],j%2?sun:"#ffa720",[0,0,-a]);
  }
  b.roll([0,0,.036],.249,.253,.087,"#7d4120",[PI/2,0,0],16);
  for(let j=0;j<82;j++){
    const a=2.39996*j,r=.239*sqrt(j/82),x=r*sin(a),y=r*cos(a);
    b.face([[x-.024,y,.083],[x,y+.028,.085],[x+.022,y,.084],[x,y-.024,.085]],j%2?"#ce8124":"#a45e21");
  }
  b.end();
}
export function ear(b){
  b.roll([0,.566,0],.013,.023,1.131,"#b49333",[0,0,-.044],5);
  for(let j=0;j<4;j++)leaf(b,[.027,.213+j*.18,0],j*2.4,.268,.031,.266,.076,"#9daa35","#ddb83e",3);
  b.start([.041,.862,0],[0,0,-.159]);
  for(let j=0;j<6;j++)for(const s of [-1,1]){
    b.puff([.034*s,j*.052,0],[.034,.073,.039],j%2?"#edb634":"#f0cd5b",[0,0,-.582*s]);
    b.face([[.026*s,j*.052,0],[.109*s,.19+j*.052,0],[.051*s,.025+j*.052,0]],"#f6cf70");
  }
  b.end();
}
export function egg(b,tone=cream){
  b.lathe([[0,-.281,tone],[.124,-.246,tone],[.196,-.168,tone],[.221,-.061,tone],
    [.201,.077,tone],[.153,.193,tone],[.084,.268,tone],[0,.292,tone]],20);
}
export function nest(b,n=4){
  b.puff([0,.121,0],[.576,.132,.443],"#995324");
  for(let j=0;j<38;j++){
    const a=j*2.39;
    b.puff([sin(a)*.476,.174+.043*sin(j),cos(a)*.363],[.069,.062,.191],j%3?"#ffc547":"#e49723",[.07,a+1.571,.133*sin(j)]);
  }
  for(let j=0;j<n;j++){
    b.start([.266*sin(j*1.713),.293,.157*cos(j*1.713)],[.353*sin(j),j,.411*cos(j)],[.612,.634,.602]);
    egg(b,j%2?"#f0bc87":"#fff8dd");b.end();
  }
}
