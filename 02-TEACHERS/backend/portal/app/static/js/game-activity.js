'use strict';
// Trusted player-page UI only. Never inject tracking code into game packages.
(() => {
 const control=document.querySelector('[data-start-hosted]');
 const container=document.querySelector('[data-game-activity]');
 if(!container)return;
 const record=()=>{
  if(!container.dataset.gameActivity)return;
  const body=new FormData();body.set('csrf_token',container.dataset.csrf);body.set('event','play_start');
  fetch(container.dataset.gameActivity,{method:'POST',credentials:'same-origin',body,keepalive:true}).catch(()=>{});
 };
 const loadedAt=performance.now();
 if(control)control.addEventListener('click',()=>{
  const wrap=document.querySelector('#player-wrap'),frame=wrap?.querySelector('iframe[data-src]');
  if(!wrap)return;
  // A draft's or a members-only game's address lasts a limited time after the page is drawn; past that,
  // a fresh page brings a fresh one instead of a dead frame.
  const maxAge=Number(frame?.dataset.maxAge||0);
  if(maxAge&&!frame.hasAttribute('src')&&performance.now()-loadedAt>Math.max(maxAge-60,0)*1000){location.reload();return;}
  if(frame&&!frame.hasAttribute('src'))frame.src=frame.dataset.src;
  wrap.hidden=false;control.hidden=true;record();
 });
 // The press that led here was the press on the game: it starts at once.
 if(control&&new URLSearchParams(location.search).get('go')==='1')control.click();
 document.querySelectorAll('[data-external-start]').forEach(link=>link.addEventListener('click',record));
})();
