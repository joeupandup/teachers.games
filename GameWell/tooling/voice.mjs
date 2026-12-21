// Narration stays on the device. Captions work even on a machine without
// a suitable voice. Never interrupt another classroom sound source.
export function localSpeech(options){
  const synth=window.speechSynthesis;
  let active;
  function stop(){
    if(!active)return;
    active=null;
    try{synth.cancel();}catch{}
  }
  const tag=()=>{
    const lang=options.i18n?.lang||options.lang;
    return ({"zh-Hans":"zh-CN",en:"en-GB",ru:"ru-RU",es:"es-ES",th:"th-TH",ko:"ko-KR",vi:"vi-VN",ja:"ja-JP"})[lang]||lang;
  };
  function voice(){
    if(!synth||!window.SpeechSynthesisUtterance)return;
    const voices=synth.getVoices().filter(v=>v.localService);
    const aim=tag();
    return voices.find(v=>v.lang.replace("_","-")===aim)||
      voices.find(v=>v.lang.split(/[-_]/)[0]===aim.split("-")[0]);
  }
  function speak(text,pitch=1.11){
    if(options.bus.audio?.()?.muted||document.hidden||synth?.speaking||synth?.pending)return;
    try{
      const speaker=voice();
      if(!speaker)return;
      const u=new SpeechSynthesisUtterance(text);
      u.lang=tag();u.voice=speaker;
      u.pitch=pitch;u.rate=.97;u.volume=.85;
      u.onend=u.onerror=()=>{if(active===u)active=null;};
      active=u;synth.speak(u);
    }catch{active=null;}
  }
  return {speak,stop,voice,get busy(){return !!active;}};
}
