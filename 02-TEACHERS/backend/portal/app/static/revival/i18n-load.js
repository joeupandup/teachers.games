// Added to the individual books only. The current page keeps its words,
// links, history and unsaved inputs until the new book has actually arrived.
window.CBGChooseLanguage=(()=>{
 const tag=document.currentScript;
 const pending=new Map();
 let choice=0;
 function load(id){
  const url=tag?.getAttribute('data-book-'+id.toLowerCase());
  if(!url)return Promise.resolve(false);
  if(!pending.has(id)){
   const script=document.createElement('script');
   const ready=new Promise(resolve=>{
    const finish=ok=>{pending.delete(id);script.remove();resolve(ok);};
    script.onload=()=>finish(Object.hasOwn(CBGCopy,id));
    script.onerror=()=>finish(false);
   });
   pending.set(id,ready);
   script.src=url;
   document.head.append(script);
  }
  return pending.get(id);
 }
 return async id=>{
  const current=++choice;
  const ready=Object.hasOwn(CBGCopy,id)||await load(id);
  return ready&&current===choice;
 };
})();
