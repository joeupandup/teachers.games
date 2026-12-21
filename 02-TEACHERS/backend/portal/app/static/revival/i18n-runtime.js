// Interface strings only. Teacher-authored fields never pass through this module.
window.CBGI18n=(()=>{
 const locale=id=>({'zh-TW':'zh-Hant-TW','zh-Hans':'zh-Hans-CN','ms-MY':'ms-MY'}[id]||id);
 // Every book has the same English keys, including the diagnostic patterns.
 const source=CBGCopy.en||Object.values(CBGCopy)[0];
 function translate(key,params={},id='en'){
  const catalog=CBGCopy[id]||source;
  let value=catalog?.[key]??source?.[key];
  if(value&&typeof value==='object')value=value[new Intl.PluralRules(locale(id)).select(Number(params.count))]??value.other;
  const phrase=value===undefined?String(key):String(value).replaceAll('[[lesson]]',()=>catalog.Lesson??source.Lesson);
  return phrase.replace(/\{(\w+)\}/g,(match,name)=>params[name]===undefined?match:String(params[name]));
 }
 const patternKeys=Object.keys(source).filter(key=>/\{\w+\}/.test(key));
 const patterns=patternKeys.map(key=>{
  const names=[];let pattern='^',offset=0;
  for(const match of key.matchAll(/\{(\w+)\}/g)){
   pattern+=key.slice(offset,match.index).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'(.+?)';
   names.push(match[1]);offset=match.index+match[0].length;
  }
  pattern+=key.slice(offset).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'$';
  return {key,names,regex:new RegExp(pattern)};
 });
 const renderedErrors=new Set();
 function error(message,id='en'){
  const value=String(message||'');
  if(value.includes('\n'))return value.split('\n').map(part=>error(part,id)).join('\n');
  if(renderedErrors.has(id+'\0'+value))return value;
  if(source[value]){const result=translate(value,{},id);renderedErrors.add(id+'\0'+result);return result;}
  for(const rule of patterns){const match=value.match(rule.regex);if(match){
   const params=Object.fromEntries(rule.names.map((name,index)=>[name,match[index+1]]));
   if(params.field)params.field=translate(params.field,{},id);
   const result=translate(rule.key,params,id);renderedErrors.add(id+'\0'+result);return result;
  }}
  if(/Failed to fetch|NetworkError|Load failed/i.test(value))return translate('The request could not be completed. Please try again.',{},id);
  // A backend extension may add validation copy before its translation ships.
  // Keep that diagnostic visible as plain text instead of hiding the remedy.
  // Callers use textContent or escape the returned text before inserting HTML.
  if(Object.values(CBGCopy[id]||{}).some(item=>typeof item==='string'&&item===value))return value;
  console.warn('Unmapped interface error:',value);
  return value||translate('The request could not be completed. Please try again.',{},id);
 }
 return Object.freeze({translate,error,locale});
})();
