// The two games share the cabinet and input rules but no motion or artwork
// is imported from another game. Draw on a small integral pixel grid.
const {round,sin,cos,sqrt}=Math;
export const INK="#261839",MILK="#fff5d1",GOLD="#ffc63f";
export const themes=[
  ["#66cdea","#8de5f4","#aff0ff","#fff9d9","#87b8dd","#6483be","#5169a4","#938ebf"],
  ["#ee8776","#ffa367","#ffbf76","#ffe592","#c47789","#9c6588","#805886","#d18487"],
  ["#141447","#252268","#45398c","#ffe8ad","#493a82","#322862","#241e58","#53429b"]
];
export function pixels(canvas){
  const c=canvas.getContext("2d",{alpha:false}),W=canvas.width,H=canvas.height;
  c.imageSmoothingEnabled=false;
  function box(x,y,w,h,col){
    c.fillStyle=col;c.fillRect(round(x),round(y),round(w),round(h));
  }
  function oval(x,y,r,h,col){
    for(let j=-h;j<=h;j++){
      const d=round(r*sqrt(1-j*j/(h*h+.01)));box(x-d,y+j,d*2+1,1,col);
    }
  }
  function sprite(x,y,lines,colours,flip=false,k=1){
    for(let j=0;j<lines.length;j++){
      const s=lines[j];
      for(let i=0;i<s.length;i++)if(colours[s[i]])
        box(x+k*(flip?s.length-1-i:i),y+j*k,k,k,colours[s[i]]);
    }
  }
  function spark(x,y,d=2,col=MILK){
    box(x-d,y,2*d+1,1,col);box(x,y-d,1,2*d+1,col);box(x,y,1,1,"#fff");
  }
  function sky(round,t,low=49){
    const a=themes[round],night=round===2;
    for(let j=0;j<3;j++)box(0,j*low/3,W,low/3+2,a[j]);
    oval(W-39,16,10,10,a[3]);if(night)oval(W-35,13,8,8,a[0]);
    if(night)for(let i=0;i<W/9;i++){
      const x=(i*71+13)%W,y=3+(i*17)%31;
      if(sin(t*3+i)>.6)spark(x,y,1);else box(x,y,1,1,"#ffde91");
    }
    for(let i=0;i<6;i++){
      const x=(W+41+i*77+t*2.46)%(W+49)-24,y=7+(i*11)%23;
      const col=night?"#403575":round?"#ffe6a5":"#fff5dd";
      box(x,y,30,4,col);box(x+8,y-4,14,4,col);box(x+4,y-2,17,3,col);
      box(x+12,y-6,6,2,col);box(x-3,y+4,40,1,col);
    }
  }
  function shrub(x,y,lit=true){
    const leaf=lit?"#288957":"#1d6156",top=lit?"#97cc3d":"#439a63";
    box(x-7,y-4,16,5,leaf);
    box(x-5,y-6,9,4,leaf);box(x+3,y-5,4,3,leaf);
    box(x-4,y-6,6,2,top);box(x-6,y-4,3,2,top);
    box(x+4,y-5,2,1,top);
  }
  function jewel(x,y,c=GOLD){
    box(x-1,y-2,3,5,INK);box(x-2,y-1,5,3,INK);box(x-1,y-1,3,3,c);box(x-1,y-1,2,1,MILK);
  }
  function burst(x,y,age,tone){
    for(let j=0;j<10;j++){
      const a=j*2.4,r=age*(j%3?26:38);
      const px=x+r*cos(a),py=y+r*sin(a)-12*age+16*age*age;
      if(j%3===0&&age<.412)spark(px,py,1,tone);
      else box(px,py,age<.397?2:1,age<.376?2:1,j%2?MILK:tone);
    }
  }
  return {W,H,box,sprite,oval,shrub,jewel,spark,sky,burst};
}
// Short synthesized chip sounds. Nothing is downloaded. Only create the
// audio graph in response to a gesture. Respect the main Well mute.
export function chip(bus){
  let audio,master,enabled=!bus.audio?.()?.muted;
  function wake(){
    if(!enabled||bus.audio?.()?.muted)return;
    try{
      if(!audio){
        const A=window.AudioContext||window.webkitAudioContext;
        if(!A)return;
        audio=new A();master=audio.createGain();
        master.gain.value=.054;master.connect(audio.destination);
      }
      if(audio.state==="suspended")audio.resume()?.catch(()=>{});
    }catch{enabled=false;}
  }
  function note(freq,d=.066,offset=0,type="square"){
    if(!audio||!enabled||bus.audio?.()?.muted||audio.state==="closed")return;
    const at=audio.currentTime+offset,o=audio.createOscillator(),g=audio.createGain();
    o.type=type;o.frequency.value=freq;
    g.gain.setValueAtTime(0,at);g.gain.linearRampToValueAtTime(.5,at+.005);
    g.gain.exponentialRampToValueAtTime(.003,at+d);
    o.connect(g);g.connect(master);o.start(at);o.stop(at+d+.008);
  }
  function tune(notes,pace=.08){notes.forEach((freq,j)=>note(freq,pace*1.4,j*pace));}
  return {wake,note,tune,get enabled(){return enabled;},
    toggle(){enabled=!enabled;if(master)master.gain.value=enabled?.054:0;if(enabled){wake();tune([493,659]);}},
    dispose(){if(audio&&audio.state!=="closed")audio.close()?.catch(()=>{});audio=master=null;}};
}
