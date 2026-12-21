/* Appearance and footer layout. Existing handlers retain auth, language and unsaved-form guards. */
(() => {
  let theme='light';try{theme=localStorage.getItem('cbg-theme')||theme;}catch{}
  const system=matchMedia('(prefers-color-scheme:dark)'),phone=matchMedia('(max-width:600px)');
  function apply(){
    document.documentElement.dataset.theme=theme==='system'?(system.matches?'dark':'light'):theme;
    document.querySelectorAll('[data-native-theme]').forEach(button=>{
      button.setAttribute('aria-pressed',String(button.dataset.nativeTheme===theme));
      if(button.getAttribute('role')==='radio'){button.setAttribute('aria-checked',String(button.dataset.nativeTheme===theme));button.tabIndex=button.dataset.nativeTheme===theme?0:-1;}
    });
  }
  function footer(){
    document.querySelectorAll('#footer .footer-group').forEach(group=>{
      if((group.tagName==='DETAILS')===phone.matches)return;
      const next=document.createElement(phone.matches?'details':'div');next.className='footer-group';
      const title=document.createElement(phone.matches?'summary':'b');title.className='footer-group-title';
      title.append(group.querySelector('.footer-group-name'));
      if(phone.matches)title.insertAdjacentHTML('beforeend','<span class="footer-chevron" aria-hidden="true">⌄</span>');
      next.append(title,group.querySelector('.footer-group-links'));group.replaceWith(next);
    });
  }
  document.addEventListener('click',event=>{const button=event.target.closest('[data-native-theme]');if(!button)return;theme=button.dataset.nativeTheme;try{localStorage.setItem('cbg-theme',theme);}catch{}apply();});
  document.addEventListener('keydown',event=>{
    const group=event.target.closest('#footer [role="radiogroup"],#header [role="radiogroup"]');if(!group||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
    const buttons=[...group.querySelectorAll('button[role="radio"]')],index=buttons.indexOf(event.target);if(index<0)return;
    event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(['ArrowRight','ArrowDown'].includes(event.key)?1:-1)+buttons.length)%buttons.length;
    buttons[next].focus();if(buttons[next].type!=="submit")buttons[next].click();
  });
  // The lesson bag's count (7 Nov 2026): the same bag as the main pages, kept in this browser. Other tabs
  // follow, and the link says the count in words, in the page's language (the server sends the forms).
  const showBag = () => {
    let count = 0;
    try { const saved = JSON.parse(localStorage.getItem('cbg-lesson-bag') || 'null'); count = Array.isArray(saved?.games) ? Math.min(saved.games.length, 20) : 0; } catch {}
    document.querySelectorAll('[data-native-bag-count]').forEach(badge => { badge.textContent = String(count); badge.hidden = !count; });
    document.querySelectorAll('.native-bag[data-count-labels]').forEach(link => {
      let forms = {};
      try { forms = JSON.parse(link.dataset.countLabels); } catch {}
      let form = 'other';
      try { form = new Intl.PluralRules(link.dataset.lang || 'en').select(count); } catch {}
      const label = count ? (forms[form] || forms.other || '') : '';
      link.setAttribute('aria-label', label ? label.replace('{count}', String(count)) : link.dataset.emptyLabel);
    });
  };
  showBag();
  window.addEventListener('storage', event => { if (event.key === 'cbg-lesson-bag') showBag(); });
  // Signing out on a shared board drops the unsaved Game cartridge text kept in this tab, as the app's own Sign out
  // does (app.js dropCartridgeDrafts).
  document.addEventListener('submit',event=>{
    const form=event.target;let path='';try{path=new URL(form.action,location.href).pathname;}catch{}
    if(!/\/logout$/.test(path))return;
    try{for(const key of Object.keys(sessionStorage))if(/^cbg-(?:lesson|cartridge)-(?:reply$|edit-)/.test(key))sessionStorage.removeItem(key);}catch{}
  },true);
  system.addEventListener('change',()=>{if(theme==='system')apply();});phone.addEventListener('change',footer);apply();footer();
})();
