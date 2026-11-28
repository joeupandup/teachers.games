'use strict';
// Status only: the durable backend job continues after this editor is closed.
(() => {
 const messages = Object.freeze({
  checking: 'Checking your automatic preview…',
  queued: 'Your screenshot is queued. It will appear automatically—you can leave this page.',
  processing: 'Classboard is taking your screenshot. It will appear here and on your game card.',
  failed: 'Classboard couldn’t capture this game. You can retry or upload your own screenshot.',
  unavailable: 'Automatic screenshots are temporarily unavailable. Your game is saved; you can upload an image or check back later.',
  paused: 'Automatic screenshots are paused while this creation is restricted or archived.',
  automatic: 'Automatic screenshot ready. You can replace it with your own image anytime.',
  custom: 'Your chosen screenshot is saved. Classboard will keep it.',
  unknown: 'Your game is saved. Screenshot status is temporarily unavailable.',
  retry: 'Please try again shortly. Your current screenshot is unchanged.',
  selected: 'Screenshot selected. Save your creation to use it on its card.',
 });
 function attach({endpoint, file, status, retry, getCsrf, onImage, setMessage, fetcher=fetch,
                  schedule=setTimeout, cancel=clearTimeout}) {
  let timer, pending, stopped=false, polls=0, requestVersion=0, result=null, message=messages.checking;
  const selected=()=>!!file.files.length;
  function paint() {
   setMessage(status, selected()?messages.selected:message);
   retry.hidden=selected()||result?.state!=='failed';
   if (!selected() && result?.state==='ready' && result.image_url) onImage(result.image_url);
  }
  async function request(method='GET') {
   const controller=new AbortController();pending=controller;
   const timeout=schedule(()=>controller.abort(),10000);
   try {
    const headers={Accept:'application/json'};
    if(method==='POST')headers['X-CSRF-Token']=await getCsrf();
    if(stopped)throw new Error('Stopped');
    const response=await fetcher(endpoint,{method,credentials:'same-origin',cache:'no-store',headers,signal:controller.signal});
    if(method==='POST'&&response.status===409)return null;
    if(!response.ok||!response.headers.get('content-type')?.includes('application/json'))throw new Error('Unavailable');
    return await response.json();
   } finally {cancel(timeout);if(pending===controller)pending=null;}
  }
  async function refresh() {
   cancel(timer);if(stopped)return;
   const version=++requestVersion;
   try {
    const next=await request();if(stopped||version!==requestVersion)return;
    result=next;
    message=next.state==='ready'?(next.automatic?messages.automatic:messages.custom):(messages[next.state]||messages.unknown);
    paint();
    if(['queued','processing'].includes(next.state)&&++polls<30)timer=schedule(refresh,3000);
   } catch (_) {if(!stopped&&version===requestVersion){message=messages.unknown;paint();}}
  }
  async function retryCapture() {
   if(stopped||selected()||retry.disabled)return;
   retry.disabled=true;cancel(timer);pending?.abort();++requestVersion;
   try {await request('POST');polls=0;await refresh();}
   catch (_) {if(!stopped){message=messages.retry;paint();}}
   finally {retry.disabled=false;}
  }
  function stop() {stopped=true;++requestVersion;cancel(timer);pending?.abort();}
  function resume() {if(!stopped)return;stopped=false;polls=0;refresh();}
  file.addEventListener('change',paint);retry.addEventListener('click',retryCapture);
  paint();refresh();
  return {stop,resume};
 }
 window.CBGAutomaticScreenshot=Object.freeze({attach});
})();
