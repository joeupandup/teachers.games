// Installed only in the eight team boards. All prompts, correct answers and
// distractors come from the original Game Well bank at build time.
(() => {
  "use strict";
  const bank = __WELL_BANK__;
  const host = document.createElement("div");
  host.id = "well-question";
  const root = host.attachShadow({mode:"open"});
  root.innerHTML = `<style>__WELL_QUESTION_STYLE__</style>
    <dialog aria-labelledby="clue" aria-describedby="kind">
      <header><span id="team"></span><span id="topic"></span>
        <button class="leave" aria-label="Cancel this turn" title="Cancel this turn">×</button>
      </header>
      <main>
        <p id="kind"></p><h2 id="clue" tabindex="-1"></h2>
        <div id="word" aria-label="Your word" aria-live="polite"></div>
        <div id="answers"></div>
        <div id="result" role="status"></div>
        <button id="next" hidden>Back to the board</button>
      </main>
    </dialog>`;
  document.body.append(host);
  const el=selector=>root.querySelector(selector), dialog=el("dialog"),
    answers=el("#answers"), word=el("#word"), next=el("#next"), result=el("#result");
  const shuffle=items=>{
    const copy=Array.from(items);
    for(let i=copy.length-1;i>0;i--){
      const j=Math.floor(Math.random()*(i+1));
      [copy[i],copy[j]]=[copy[j],copy[i]];
    }
    return copy;
  };
  // Draw without replacement. Do not repeat the last question when a pack rolls over.
  let pool=[],last=null,choice="all",turn=null;
  const packs=new Map();
  for(const [slug,subject,title,type,rounds] of bank) {
    for(const row of rounds){
      const question={title,type,row};
      for(const key of ["all",subject,slug]){
        if(!packs.has(key))packs.set(key,[]);
        packs.get(key).push(question);
      }
    }
  }
  function tell(busy){
    if(window.parent!==window)window.parent.postMessage({type:"well:turn",busy},"*");
  }
  window.addEventListener("message",event=>{
    if(event.source!==window.parent||event.data?.type!=="well:pack"||turn)return;
    const key=event.data.key;
    if(!packs.has(key)||choice===key)return;
    choice=key;
    pool=[];
  });
  function draw(){
    if(!pool.length){
      pool=shuffle(packs.get(choice));
      if(pool.length>1 && pool.at(-1)===last)pool.unshift(pool.pop());
    }
    return last=pool.pop();
  }
  function leave(){
    if(!turn)return;
    const current=turn;
    turn=null;
    clearTimeout(current.timer);
    dialog.close();
    tell(false);
    if(current.ok)current.award();
    else if(!current.done)pool.push(last);
  }
  // Some boards open a question on pointerup. An emulated click from the
  // same touch can land on the new dialog, even on the right answer. Accept
  // a pointer click only if it began here. Keyboard and AT clicks have detail 0.
  dialog.addEventListener("pointerdown",event=>{
    if(turn)turn.pressed=event.target.closest("button");
  },true);
  dialog.addEventListener("pointercancel",()=>{if(turn)turn.pressed=null;},true);
  dialog.addEventListener("click",event=>{
    const pressed=turn?.pressed;
    if(turn)turn.pressed=null;
    if(event.detail>0 && (!pressed||event.target.closest("button")!==pressed)){
      event.preventDefault();event.stopImmediatePropagation();
    }
  },true);
  el(".leave").onclick=leave;
  dialog.oncancel=e=>{e.preventDefault();leave();};
  next.onclick=leave;
  function finish(ok){
    if(!turn||turn.done)return;
    turn.done=true;
    turn.ok=ok;
    const answer=turn.question.row[1];
    for(const b of answers.children){
      b.disabled=true;
      if(b.dataset.value===answer)b.classList.add("right");
    }
    dialog.dataset.state=ok?"right":"miss";
    if(ok){
      result.textContent="Correct! "+turn.team+" earns a point.";
      turn.timer=setTimeout(leave,850);
    }else{
      result.textContent="Good try! The answer is "+answer+".";
      next.hidden=false;next.focus({preventScroll:true});
    }
  }
  function pick(b){
    if(!turn||turn.done||b.disabled)return;
    const value=b.dataset.value, correct=turn.question.row[1];
    if(turn.question.type==="pick"){
      if(value!==correct)b.classList.add("miss");
      finish(value===correct);
      return;
    }
    if(value!==correct[turn.pos]){
      b.classList.add("miss");
      result.textContent="Try a different letter.";
      setTimeout(()=>b.classList.remove("miss"),420);
      return;
    }
    result.textContent="";
    b.disabled=true;
    word.children[turn.pos++].textContent=value;
    if(turn.pos===correct.length)finish(true);
    else answers.querySelector("button:enabled")?.focus({preventScroll:true});
  }
  function ask(team,award){
    if(turn||dialog.open||typeof award!=="function")return;
    const question=draw(), [prompt,correct,...others]=question.row;
    const spell=question.type==="build";
    turn={question,team:"Team "+team,award,pos:0,done:false,ok:false};
    dialog.dataset.state="open";
    dialog.dataset.mode=question.type;
    el("#team").textContent=turn.team;
    el("#topic").textContent=question.title;
    el("#kind").textContent=spell?"Build the word":"Choose one answer";
    el("#clue").textContent=prompt;
    word.replaceChildren();word.hidden=!spell;
    result.textContent="";next.hidden=true;
    if(spell)for(const c of correct)word.append(document.createElement("span"));
    const options=shuffle(spell?correct:[correct,...others]);
    if(spell&&options.join("")===correct)options.push(options.shift());
    answers.replaceChildren();
    options.forEach((value,i)=>{
      const b=document.createElement("button");
      b.type="button";b.dataset.value=value;
      if(!spell){
        const key=document.createElement("span");
        key.className="key";key.textContent=i+1;
        b.append(key);
      }
      const label=document.createElement("span");
      label.textContent=value;b.append(label);
      b.onclick=()=>pick(b);
      answers.append(b);
    });
    dialog.showModal();el("#clue").focus({preventScroll:true});tell(true);
  }
  window.addEventListener("keydown",e=>{
    if(!turn)return;
    e.stopImmediatePropagation();
    if(e.repeat){e.preventDefault();return;}
    if(e.key==="Escape"){e.preventDefault();leave();return;}
    if(turn.done||e.altKey||e.metaKey||e.ctrlKey)return;
    if(turn.question.type==="pick"){
      const i="123".indexOf(e.key);
      if(i>=0){e.preventDefault();pick(answers.children[i]);}
    }else if(/^[a-z]$/i.test(e.key)){
      const key=Array.from(answers.children).find(b=>!b.disabled&&b.dataset.value===e.key.toUpperCase());
      if(key){e.preventDefault();pick(key);}
    }
  },true);
  // Re-enter the native action only once. Native locks, cooldowns and the
  // original win rules still run before the award. Teacher corrections bypass it.
  let pass=false;
  window.wellTurn=(team,award)=>{
    if(pass)return true;
    ask(team,()=>{pass=true;try{award();}finally{pass=false;}});
    return false;
  };
})();
