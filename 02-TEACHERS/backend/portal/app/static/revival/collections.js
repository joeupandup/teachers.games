/* Ordered curricula of playable board games. Creator text is always escaped. */
'use strict';
window.CBGCollections = function (ui) {
  const {T, text, esc, icon, url, api, publicApi, toast, applyLanguage, base, getState, refreshState} = ui;
  const $ = (selector, root = document) => root.querySelector(selector);
  const kinds = {folder:'Folder', curriculum:'Curriculum', course:'Course', unit:'Unit', collection:'Collection'};
  const itemKinds = {game:'Games and activities', recipe:'Game recipes', link:'Resource link', note:'Teaching note', file:'Resource file'};
  let current = null, dialog = null, controller = null, pendingGame = null, arranged = null;
  const result = {title:'', page, folderCards, saveGame};
  const field = (name, label, value = '', max = 120, required = false) => `<label class="field">${T(label)}<input name="${name}" value="${esc(value)}" maxlength="${max}" ${required?'required':''}></label>`;
  const bodyField = (value = '') => `<label class="field">${T('Lesson instructions or notes')}<textarea name="body" rows="4" maxlength="20000">${esc(value)}</textarea></label>`;
  const visibility = row => T(row.archived?'Archived':row.visibility==='public'?'Shared publicly':'Private');
  const button = (action, label, glyph = '', attrs = '', cls = 'btn btn-outline btn-small') => `<button type="button" class="${cls}" data-c-action="${action}" ${attrs}>${glyph?icon(glyph):''}${T(label)}</button>`;
  const link = (view, label, cls = 'btn btn-outline', args = {}) => `<a class="${cls}" href="${esc(url(view,args))}">${T(label)}</a>`;

  function folderCards(rows, own = false, args = {}) {
    return `<div class="curriculum-grid">${rows.map(row => `<article class="curriculum-card ${row.archived?'curriculum-archived':''}">
      <a class="curriculum-card-link" href="${esc(url('collection',{id:row.public_id,...args}))}" aria-labelledby="folder-title-${esc(row.public_id)}">
        <div class="curriculum-card-top"><span class="curriculum-symbol">${icon('folder')}</span>${own?`<span class="curriculum-privacy">${visibility(row)}</span>`:`<span class="curriculum-type">${T(kinds[row.kind])}</span>`}</div>
        <h2 id="folder-title-${esc(row.public_id)}">${esc(row.title)}</h2>
        <div class="curriculum-card-context">${own?`${T(kinds[row.kind])}${row.subject||row.level?' · ':''}`:''}${esc([row.subject,row.level].filter(Boolean).join(' · '))}</div>
        ${!own&&row.description?`<p class="curriculum-card-description">${esc(row.description)}</p>`:''}
        <div class="curriculum-card-bottom"><div class="curriculum-counts">${row.folder_count?`<span>${icon('folder')}${T('{count} folders',{count:row.folder_count})}</span>`:''}<span>${icon('play')}${T('{count} games',{count:row.game_count})}</span></div>${icon('arrow')}</div>
      </a>
      ${row.creator?`<a class="curriculum-credit" href="${esc(url('profile',{creator:row.creator.username}))}">${T('By {name}',{name:row.creator.display_name||row.creator.username})}</a>`:''}
      ${!own&&row.game_count?`<a class="curriculum-remix" href="${esc(url('lessons',{remix:row.public_id}))}">${icon('bag')}${T('Remix as a playlist')}</a>`:''}
    </article>`).join('')}</div>`;
  }

  async function page(view, params) {
    current = null;
    result.title = view==='folders'?text('My folders'):text('Curriculum collections');
    if (view==='collection') return detailPage(params);
    const own = view==='folders';
    const data = own?await api('my-folders'):await publicApi('collections?'+new URLSearchParams({q:params.get('q')||'',page:params.get('page')||'1',creator:params.get('creator')||''}));
    return `<section class="section curriculum-page"><div class="wrap">
      ${own?'':ui.modeSwitch?.('collections')||''}
      <div class="curriculum-heading"><div><div class="kicker">${T('Plan. Organise. Teach.')}</div><h1>${T(own?'My folders':'Curriculum collections')}</h1><p class="lede">${T(own?'A home for your semesters, courses and game-based curricula.':'Shared collections for a semester, course or topic—with games already on Teachers.games and subfolders for units and lessons.')}</p><p class="small muted">${T('For example: Semester 1 → Unit 1 → Week 1.')}</p></div><div class="row">${own?button('new-root','New folder','plus','','btn btn-primary'):link('folders','My folders','btn btn-primary')}${own?link('collections','Browse collections'):''}</div></div>
      ${own?`<details class="curriculum-help"><summary>${icon('book')}${T('How it works')}${icon('chevron')}</summary><div class="curriculum-help-body"><p>${T('Add games you’ve already uploaded, or save other teachers’ published games. Use subfolders for semesters, units and lessons, then arrange the games in teaching order.')}</p>${link('dashboard','My creations','text-link')}</div></details>`:`<form class="curriculum-search" data-c-form="browse"><label class="search-box">${icon('search')}<input name="q" type="search" value="${esc(params.get('q')||'')}" aria-label="${esc(text('Search collections'))}" data-a="Search collections" placeholder="${esc(text('Search collections'))}" data-p="Search collections"><button class="btn btn-blue">${T('Search')}</button></label></form>`}
      ${data.collections.length?folderCards(data.collections,own):`<div class="empty"><span class="curriculum-symbol">${icon('folder')}</span><h2>${T(own?'Your first curriculum starts here.':'No shared collections yet.')}</h2><p>${T(own?'Create a folder for a topic, class or complete course.':'Collections appear here when teachers choose to share them.')}</p>${own?button('new-root','New folder','plus','','btn btn-primary'):''}</div>`}
      ${data.pages>1?`<nav class="row pagination" aria-label="${esc(text('Pages'))}">${Array.from({length:data.pages},(_,i)=>link('collections',String(i+1),'btn btn-outline',{q:params.get('q')||'',creator:params.get('creator')||'',page:i+1})).join('')}</nav>`:''}
      ${paidCurriculaNotice()}
    </div></section>`;
  }

  const paidCurriculumRequirement = 'Games are required for a future paid curriculum. Include the other three parts, clear learning goals and an ordered teaching sequence. Games must work well on a classroom board, and all content must be accurate.';

  function curriculumFormats(interactiveQuiz = false) {
    const formats = [
      ['Classroom games','play','Required'],
      ['Presentations and/or a detailed curriculum plan','board',''],
      ['Flashcards and/or printable worksheets','copy',''],
      ['Supplied quiz','check','Free'],
    ];
    return `<ol class="curriculum-future-formats" data-a="For a future paid curriculum" aria-label="${esc(text('For a future paid curriculum'))}">${formats.map(([label,glyph,badge],index)=>{
      const content = `<span class="curriculum-format-number" aria-hidden="true">${index+1}</span>${icon(glyph)}<span class="curriculum-format-label">${T(label)}</span>${badge?`<span class="${badge==='Free'?'curriculum-free-badge':'curriculum-required-badge'}">${T(badge)}</span>`:''}`;
      return badge==='Free'&&interactiveQuiz?`<li class="curriculum-free-quiz"><button type="button" data-c-action="curriculum-info" aria-haspopup="dialog">${content}</button></li>`:`<li>${content}</li>`;
    }).join('')}</ol>`;
  }

  function paidCurriculaNotice() {
    return `<section class="curriculum-future" aria-labelledby="paid-curricula-heading">
      <div class="curriculum-future-copy"><div class="curriculum-future-heading"><h2 id="paid-curricula-heading">${T('Create & Earn')}</h2><span class="curriculum-future-badge">${T('Coming soon')}</span></div>
        <p>${T('Teachers will be able to apply to sell complete curricula for the classroom board.')}</p>
        <p class="curriculum-future-note">${T('Selling curricula and receiving creator payments are planned for a future update.')}</p>
        <div class="curriculum-future-actions">${button('curriculum-info','More information','arrow','aria-haspopup="dialog"')}</div>
      </div>
      <div class="curriculum-future-requirements">${curriculumFormats(true)}
        <p>${T(paidCurriculumRequirement)}</p>
      </div>
    </section>`;
  }

  function curriculumInfo() {
    openDialog('Build your curriculum', `<section class="curriculum-info-requirements"><h3>${T('For a future paid curriculum')}</h3>${curriculumFormats()}<p>${T(paidCurriculumRequirement)}</p></section>
      <p class="curriculum-info-intro">${T('You’re not on your own. Our free starter quiz is ready to play, and you can use it unchanged or make it your own.')}</p>
      <div class="curriculum-info-grid"><section class="curriculum-info-quiz">
        <div class="curriculum-info-heading"><span class="curriculum-info-symbol">${icon('check')}</span><h3>${T('Your free starter quiz')}</h3><span class="curriculum-free-badge">${T('Free')}</span></div>
        <p>${T('Play straight away in your browser—no sign-in or download needed. Download the complete source whenever you want to customise it.')}</p>
        <div class="curriculum-info-actions"><a class="btn btn-primary" href="${esc(base+'/starter-quizzes/cbg-quiz/')}" target="_blank" rel="noopener noreferrer">${icon('play')}${T('Play quiz')}</a><a class="btn btn-outline" href="${esc(base+'/starter-quizzes/cbg-quiz/source.zip')}" download>${icon('download')}${T('Download source')}</a></div>
        <p class="curriculum-info-note">${T('The starter quiz interface and questions are currently in English. You can adapt them for your class.')}</p>
        <ol class="curriculum-info-steps"><li><h4>${T('Use it as it is')}</h4><p>${T('The quiz is plug and play. Open it, choose your teams in Teacher Setup and start teaching. To play locally, unzip the download and open index.html.')}</p></li>
          <li><h4>${T('Make it yours')}</h4><p>${T('Change the questions, pictures, colours, rules and logos. Edit the HTML source yourself or use a coding tool to adapt it for your class.')}</p><p class="curriculum-info-note">${T('Question Manager changes stay in that browser. Export your questions and include them in your edited source before uploading.')}</p></li>
          <li><h4>${T('Add it to your folder')}</h4><p>${T('Keep index.html and the assets folder together. Upload the ZIP with Publish a game, then add the published quiz to your own folder.')}</p></li></ol>
      </section><div class="curriculum-info-plans"><section><h3>${T('Presentations, plans and flashcards')}</h3><p>${T('Your PowerPoint presentations, flashcards and even pictures can easily be turned into HTML files with tools such as Google Antigravity. They open in a browser and work on a classroom board.')}</p><p>${T('A detailed curriculum plan can accompany or replace the presentations. Printable worksheets can accompany or replace the flashcards.')}</p><p>${T('Games, HTML presentations, flashcards and quizzes can be used straight on the classroom board. Curriculum plans and printable worksheets support the lesson away from the board.')}</p>${link('make-game','Make a game','text-link')}</section>
        <section class="curriculum-info-future"><div class="curriculum-info-heading"><h3>${T('Earn from your curriculum folder')}</h3><span class="curriculum-future-badge">${T('Coming soon')}</span></div><p>${T('You can build your curriculum folder now. Later, you will be able to apply to sell it as a paid curriculum and earn from your work.')}</p></section>
      </div></div>`, 'curriculum-info-dialog');
  }

  async function detailPage(params) {
    current = params.get('public')==='1'?await publicApi('collections/'+params.get('id')):await api('collections/'+params.get('id'));
    const c = current, own = c.owned, active = own && !c.effective_archived;
    const saved = c.items.filter(item=>item.kind!=='game');
    // Lesson links carry public games only; the player re-checks every one.
    const playable = c.sequence.filter(item=>item.game&&item.public_item).map(item=>item.game.slug).slice(0,20);
    result.title = c.title;
    const publicArgs = params.get('public')==='1'?{public:'1'}:{};
    return `<section class="section curriculum-page curriculum-detail"><div class="wrap">
      <nav class="curriculum-breadcrumbs" aria-label="${esc(text('Folder location'))}"><a href="${esc(url(own?'folders':'collections'))}">${T(own?'My folders':'Curriculum collections')}</a>${c.breadcrumbs.map((r,i)=>`<span aria-hidden="true">/</span>${i===c.breadcrumbs.length-1?`<span aria-current="page">${esc(r.title)}</span>`:`<a href="${esc(url('collection',{id:r.public_id,...publicArgs}))}">${esc(r.title)}</a>`}`).join('')}</nav>
      <header class="curriculum-hero"><span class="curriculum-symbol">${icon(c.kind==='folder'?'folder':'book')}</span><div class="grow"><div class="curriculum-meta"><span class="tag">${T(kinds[c.kind])}</span><span class="curriculum-privacy">${visibility(c)}</span>${[c.subject,c.level].filter(Boolean).map(v=>`<span class="tag">${esc(v)}</span>`).join('')}</div><h1>${esc(c.title)}</h1><p class="authored-description">${esc(c.description)}</p><a class="curriculum-credit" href="${esc(url('profile',{creator:c.creator.username}))}">${T('By {name}',{name:c.creator.display_name||c.creator.username})}</a></div><div class="curriculum-tools">${active?button('add','Add game','plus','','btn btn-primary')+button('new-child','New subfolder','folder')+button('manage','Folder settings'):own&&c.archived?button('restore-folder','Restore folder','folder'):''}${playable.length?link('lesson-play','Play as a playlist','btn btn-primary btn-small',{games:playable.join(','),title:c.title}):''}${c.is_public&&!own&&playable.length?link('lessons','Remix as a playlist','btn btn-outline btn-small',{remix:c.public_id}):''}${c.is_public?button('copy-link','Copy link','link'):''}${(playable.length||c.folders.length)&&ui.openClass?button('use-for-class','Use for a class','board'):''}${own&&c.is_public?link('collection','Preview public collection','btn btn-outline btn-small',{id:c.public_id,public:'1'}):''}</div></header>
      ${own?`<p class="curriculum-status">${icon(c.visibility==='public'?'share':'folder')}${T(c.effective_archived?'Archived folders keep their content. Restore to edit or share again.':c.visibility==='public'?'This collection is shared. Private or unavailable creations stay hidden from visitors.':'Only you can see this collection. Sharing is controlled in folder settings.')}</p>`:''}
      <div class="curriculum-layout">
      <div id="folder-content" class="curriculum-content">
        ${c.folders.length?`<section class="curriculum-subfolders"><div class="section-head"><h2>${T('Folders and units')}</h2><div class="curriculum-shelf-actions"><span class="small muted">${T('{count} folders',{count:c.folders.filter(r=>!r.archived).length})}</span>${active&&c.folders.filter(r=>!r.archived).length>1?`<details class="curriculum-order curriculum-arrange"><summary>${T('Arrange folders')}</summary><div class="curriculum-arrange-list">${c.folders.filter(r=>!r.archived).map((r,i,all)=>orderControls(r,i,all,'folders')).join('')}</div></details>`:''}</div></div>${folderCards(c.folders,own,publicArgs)}</section>`:''}
        <section><div class="section-head"><div><h2>${T('Teaching sequence')}</h2><p>${T('Play these games in order on your classroom board.')}<span data-arrange-help ${active&&arranged===c.public_id?'':'hidden'}><br>${T('Use Move up and Move down to set the teaching order.')}</span></p></div>${active?`<div class="curriculum-sequence-actions">${c.sequence.length?button('arrange-sequence',arranged===c.public_id?'Done arranging':'Arrange games','',`aria-pressed="${arranged===c.public_id}" aria-controls="curriculum-sequence"`):''}${button('add','Add game','plus')}</div>`:''}</div>
        ${c.sequence.length?`<ol class="curriculum-lessons" id="curriculum-sequence">${c.sequence.map((item,i,all)=>itemRow(item,i,all,active,'sequence')).join('')}</ol>`:`<div class="curriculum-empty"><span class="curriculum-symbol">${icon('play')}</span><h3>${T('Build your teaching sequence')}</h3><p>${T('Add games and arrange them in the order you teach them.')}</p>${active?button('add','Add game','plus','','btn btn-primary'):''}</div>`}</section>
        ${own&&saved.length?`<details class="curriculum-order curriculum-saved"><summary>${T('Previously saved material')} (${saved.length})</summary><p class="small muted">${T('Older saved material is kept here for its owner. The teaching sequence contains games.')}</p><ul class="curriculum-lessons">${saved.map((item,i,all)=>itemRow(item,i,all,active,'saved')).join('')}</ul></details>`:''}
        ${own&&c.removed_items.length?`<details class="curriculum-order"><summary>${T('Removed resources')} (${c.removed_items.length})</summary>${c.removed_items.map(item=>`<div class="curriculum-order-row"><span>${esc(item.title||text('Unavailable content'))}</span>${button('restore-item','Restore','plus',`data-item="${item.id}"`)}</div>`).join('')}</details>`:''}
      </div></div></div></section>`;
  }

  function orderControls(row,index,all,scope) {
    return `<div class="curriculum-order-row"><span>${esc(row.title)}</span>${button('up','Move up','',`data-item="${row.id}" data-scope="${scope}" ${index===0?'disabled':''}`)}${button('down','Move down','',`data-item="${row.id}" data-scope="${scope}" ${index===all.length-1?'disabled':''}`)}</div>`;
  }

  function itemRow(item,index,all,active,scope='sequence') {
    const glyph = {game:'play',recipe:'code',link:'link',note:'book',file:'file'}[item.kind];
    const dest = item.game?url('game',{id:item.game.slug}):item.recipe?url('recipe',{id:item.recipe.id}):item.kind==='file'?base+item.download:item.url;
    const unavailable = !item.available;
    const content = `<span class="curriculum-item-icon">${icon(glyph)}</span><div class="grow"><div class="curriculum-item-kind">${T(item.kind==='game'?'Game':itemKinds[item.kind])}${!item.public_item?` · ${T('Private or unavailable')}`:''}</div><h3>${esc(item.title||text('Unavailable content'))}</h3>${item.game||item.recipe?`<small>${T('By {name}',{name:(item.game||item.recipe).display_name||(item.game||item.recipe).username})}</small>`:''}${item.file_name?`<small>${esc(item.file_name)} · ${esc(CBGUpload.formatBytes(item.file_size))}</small>`:''}</div>`;
    return `<li class="${scope==='sequence'?'curriculum-lesson':'curriculum-saved-item'}" data-c-item="${item.id}">${scope==='sequence'?`<span class="curriculum-step">${index+1}</span>`:''}<div class="curriculum-lesson-main">${dest&&!unavailable?`<a class="curriculum-item-link" href="${esc(dest)}" ${item.kind==='link'?'target="_blank" rel="noopener noreferrer"':''}>${content}${item.kind==='game'?`<span class="curriculum-play">${T('Play game')}${icon('play')}</span>`:icon(item.kind==='file'?'download':'arrow')}</a>`:`<div class="curriculum-item-link">${content}</div>`}${item.body?`<details class="curriculum-note" ${item.kind==='note'?'open':''}><summary>${T('Lesson instructions or notes')}</summary><div class="authored-description">${esc(item.body)}</div></details>`:''}${active?`<div class="curriculum-item-tools" ${scope==='sequence'&&arranged!==current.public_id?'hidden':''}>${button('edit-item','Edit','',`data-item="${item.id}"`)}${button('move-item','Move to folder','folder',`data-item="${item.id}"`)}${button('remove-item','Remove from folder','',`data-item="${item.id}"`)}<span class="grow"></span>${button('up','Move up','',`data-item="${item.id}" data-scope="${scope}" ${index===0?'disabled':''}`)}${button('down','Move down','',`data-item="${item.id}" data-scope="${scope}" ${index===all.length-1?'disabled':''}`)}</div>`:''}</div></li>`;
  }

  function openDialog(title, html, extraClass = '') {
    if (!dialog) {
      dialog = document.createElement('dialog'); dialog.className='curriculum-dialog';
      dialog.id='curriculum-dialog'; dialog.setAttribute('aria-labelledby','curriculum-dialog-title'); document.body.append(dialog);
      dialog.addEventListener('cancel', event=>{if(controller){event.preventDefault();return;} });
    }
    dialog.className = 'curriculum-dialog' + (extraClass ? ' ' + extraClass : '');
    dialog.innerHTML=`<div class="dialog-head"><h2 id="curriculum-dialog-title">${T(title)}</h2>${button('close','Close','close','','close-dialog')}</div><div class="error" data-c-error role="alert" hidden></div>${html}`;
    applyLanguage(); if(!dialog.open)dialog.showModal();
  }

  function folderForm(edit=false, child=false) {
    const c = edit?current:{};
    openDialog(edit?'Folder settings':child?'New subfolder':'New folder', `<form data-c-form="folder" data-edit="${edit?'1':''}" data-parent="${child?current.public_id:''}">
      ${field('title','Folder title',c.title,120,true)}<div class="field-row"><label class="field">${T('Folder type')}<select name="kind">${Object.entries(kinds).map(([v,label])=>`<option value="${v}" data-t="${esc(label)}" ${v===(c.kind||'folder')?'selected':''}>${text(label)}</option>`).join('')}</select></label>${field('level','Age / level',c.level)}</div>
      ${field('subject','Subject',c.subject)}<label class="field">${T('Description')}<textarea name="description" rows="3" maxlength="5000">${esc(c.description||'')}</textarea></label>
      ${edit?`<label class="field">${T('Parent folder')}<select name="parent"><option value="" data-t="Top level">${text('Top level')}</option>${current.destinations.filter(r=>r.public_id!==current.public_id).map(r=>`<option value="${r.public_id}" ${r.public_id===current.breadcrumbs.at(-2)?.public_id?'selected':''}>${esc('— '.repeat(r.depth-1)+r.title)} · ${text(r.visibility==='public'?'Shared publicly':'Private')}</option>`).join('')}</select></label><label class="field">${T('Visibility')}<select name="visibility" ${current.breadcrumbs.length>1?'disabled':''}><option value="private" data-t="Private" ${c.visibility!=='public'||current.breadcrumbs.length>1?'selected':''}>${text('Private')}</option><option value="public" data-t="Shared publicly" ${c.visibility==='public'&&current.breadcrumbs.length===1?'selected':''}>${text('Shared publicly')}</option></select><small>${T('Subfolders inherit the visibility of their top-level collection.')}</small></label><label class="curriculum-consent"><input type="checkbox" name="share_confirm" value="1"><span>${T('I choose to share this collection, its contents and subfolders publicly.')}</span></label>`:`<p class="small muted">${T(child?'Subfolders inherit the visibility of their top-level collection.':'New collections are private. You can share them from folder settings.')}</p>`}
      <div class="form-actions"><button class="btn btn-primary">${T(edit?'Save changes':'Create folder')}</button>${button('close','Cancel')}</div>
      ${edit?`<div class="curriculum-archive">${button('archive','Archive folder','trash')}<small>${T('Archiving hides the folder and keeps every resource and original game.')}</small></div>`:''}</form>`);
  }

  async function choices(kind, query='') {
    openDialog('Add game',`<form data-c-form="picker" data-kind="${kind}" class="curriculum-picker-search"><label class="field"><span class="sr-only">${T('Search')}</span><input type="search" name="q" value="${esc(query)}" aria-label="${esc(text('Search'))}" placeholder="${esc(text('Search'))}"></label><button class="btn btn-blue">${T('Search')}</button></form><p class="small muted">${T('Choose from your uploaded games and other teachers’ published games.')}</p><div class="curriculum-picker" data-c-choices aria-busy="true"></div>`);
    const data = await api('collection-choices?q='+encodeURIComponent(query));
    const rows = data.games.filter(row=>!current.items.some(item=>item.game?.id===row.id));
    const holder = $('[data-c-choices]',dialog);if(!holder)return;
    holder.removeAttribute('aria-busy');
    holder.innerHTML = rows.map(row=>`<button class="curriculum-pick" data-c-action="pick" data-kind="${kind}" data-target="${row.id}" data-name="${esc(row.title)}"><span><b>${esc(row.title)}</b><small>${esc(row.display_name||row.username)} · ${T(row.status==='published'?'Published':'Private')}</small></span>${icon('plus')}</button>`).join('')||`<p>${T('No matching content found.')}</p>`;
    applyLanguage();
  }

  function itemForm(kind, item={}, selected={}) {
    openDialog(kind==='game'?(item.id?'Edit game':'Add game'):'Edit resource',`<form data-c-form="item" data-item="${item.id||''}" enctype="multipart/form-data"><input type="hidden" name="kind" value="${kind}"><input type="hidden" name="target_id" value="${selected.id||''}">
      ${field('title',kind==='game'?'Game title':'Resource title',item.title||selected.title||'',120,!['game','recipe'].includes(kind))}
      ${kind==='link'?`<label class="field">${T('Resource link')}<input type="url" name="url" value="${esc(item.url||'')}" placeholder="https://" maxlength="2048" required></label>`:''}
      ${kind==='file'&&!item.id?`<label class="field">${T('Resource file')}<input type="file" name="file" accept=".pdf,.txt,.png,.jpg,.jpeg,.webp,.docx,.pptx,.xlsx" required><small>${T('PDF, TXT, images, DOCX, PPTX or XLSX · up to 25 MB. Files open as downloads.')}</small></label>`:''}
      ${bodyField(item.body)}${current?.visibility==='public'?`<p class="curriculum-status">${T(kind==='game'?'This collection is shared publicly. The game’s teaching notes will also be public.':'This folder is shared publicly. Notes, links and files you add will be public.')}</p>`:''}
      <progress class="curriculum-upload" max="100" value="0" data-c-progress hidden aria-label="${esc(text('Upload progress'))}"></progress><p class="small muted" data-c-upload-status role="status"></p>${button('cancel-upload','Cancel','', 'data-c-cancel-upload hidden') }
      <div class="form-actions"><button class="btn btn-primary">${T(item.id?'Save changes':'Add to folder')}</button>${button('close','Cancel')}</div></form>`);
  }

  async function post(path, data, form) {
    await refreshState();
    if(!(data instanceof FormData)) {const fields=new FormData();Object.entries(data).forEach(([k,v])=>Array.isArray(v)?v.forEach(x=>fields.append(k,x)):fields.set(k,v));data=fields;}
    data.set('csrf_token',getState().csrf);
    const target=base+'/api/community/collections'+path;
    if(form && data.get('file') instanceof File && data.get('file').size) {
      if(data.get('file').size>25*1024*1024)throw Error('Choose a resource file up to 25 MB.');
      controller=new AbortController();
      const bar=$('[data-c-progress]',form),status=$('[data-c-upload-status]',form);bar.hidden=false;const cancel=$('[data-c-cancel-upload]',form);cancel.hidden=false;cancel.disabled=false;
      try {
        const response=await CBGUpload.uploadWithProgress({url:target,body:data,signal:controller.signal,
          onProgress(sent,total){const pct=Math.floor(sent/total*100);bar.value=pct;status.textContent=text('Uploading: {pct}%',{pct});},
          onUploaded(){status.textContent=text('Saving resource…');}});
        return JSON.parse(response.body);
      } catch(error) {
        let message;try{message=JSON.parse(error.body).error;}catch{}
        throw Error(message||(error.kind==='aborted'?'Upload cancelled. Your choices are still here.':'The upload could not be confirmed. Check the folder before trying again.'));
      } finally {controller=null;cancel.hidden=true;}
    }
    const response=await fetch(target,{method:'POST',body:data,credentials:'same-origin'});
    const value=await response.json().catch(()=>({}));
    if(!response.ok)throw Error(value.error||'The request could not be completed. Please try again.');
    return value;
  }

  async function reload() {
    dialog?.close(); const scroll = window.scrollY; await ui.render(); window.scrollTo(0,scroll);
  }

  async function saveGame(game) {
    const data = await api('my-folder-tree');
    if(!data.folders.length) {pendingGame=game;folderForm();return;}
    openDialog('Add to folder',`<form data-c-form="save-game" data-game="${game.id}"><p>${esc(game.title)}</p><label class="field">${T('Choose a folder')}<select name="destination">${data.folders.map(r=>`<option value="${r.public_id}" data-revision="${r.revision}">${esc('— '.repeat(r.depth-1)+r.title)}</option>`).join('')}</select></label><div class="form-actions"><button class="btn btn-primary">${T('Add to folder')}</button>${button('close','Cancel')}</div></form>`);
  }

  document.addEventListener('click',async event=>{
    const target=event.target.closest('[data-c-action]');if(!target)return;event.preventDefault();
    const action=target.dataset.cAction,item=current?.items.find(r=>r.id===Number(target.dataset.item));
    try {
      if(action==='cancel-upload'){controller?.abort();return;}
      if(action==='close') {if(!controller)dialog.close();return;}
      if(action==='curriculum-info')return curriculumInfo();
      if(action==='new-root') {pendingGame=null;return folderForm();}
      if(action==='new-child')return folderForm(false,true);
      if(action==='manage')return folderForm(true);
      if(action==='arrange-sequence') {
        arranged=arranged===current.public_id?null:current.public_id;
        const open=arranged===current.public_id;
        target.setAttribute('aria-pressed',String(open));target.innerHTML=T(open?'Done arranging':'Arrange games');
        document.querySelectorAll('#curriculum-sequence .curriculum-item-tools').forEach(tools=>{tools.hidden=!open;});
        $('[data-arrange-help]').hidden=!open;return;
      }
      if(action==='add')return await choices('game');
      if(action==='pick')return itemForm(target.dataset.kind,{}, {id:target.dataset.target,title:target.dataset.name});
      if(action==='edit-item')return itemForm(item.kind,item);
      if(action==='use-for-class') {ui.openClass?.({public_id:current.public_id,title:current.title,visibility:current.visibility});return;}
      if(action==='copy-link') {await navigator.clipboard.writeText(new URL(url('collection',{id:current.public_id}),location.origin).href);toast('Link copied.');return;}
      if(action==='archive')return openDialog('Archive folder',`<form data-c-form="archive"><p>${T('Archiving hides the folder and keeps every resource and original game.')}</p>${field('confirm_title','Type the folder title', '',120,true)}<p><b>${esc(current.title)}</b></p><button class="btn btn-danger">${T('Archive folder')}</button></form>`);
      if(action==='move-item')return openDialog('Move to folder',`<form data-c-form="move" data-item="${item.id}"><p>${esc(item.title)}</p><label class="field">${T('Choose a folder')}<select name="destination" required>${current.destinations.filter(r=>r.public_id!==current.public_id).map(r=>`<option value="${r.public_id}">${esc('— '.repeat(r.depth-1)+r.title)} · ${text(r.visibility==='public'?'Shared publicly':'Private')}</option>`).join('')}</select></label><label class="curriculum-consent"><input type="checkbox" name="share_confirm" value="1"><span>${T('I choose to share this resource if the destination is public.')}</span></label><button class="btn btn-primary">${T('Move to folder')}</button></form>`);
      target.disabled=true;
      if(action==='restore-folder')await post('/'+current.public_id+'/restore',{revision:current.revision});
      if(['remove-item','restore-item'].includes(action))await post('/'+current.public_id+'/items/'+target.dataset.item+'/'+(action==='remove-item'?'remove':'restore'),{revision:current.revision});
      if(action==='up'||action==='down') {
        const scope=target.dataset.scope,rows=scope==='folders'?current.folders.filter(r=>!r.archived):scope==='sequence'?current.sequence:current.items.filter(r=>r.kind!=='game');
        const order=rows.map(r=>r.id),index=order.indexOf(Number(target.dataset.item)),other=index+(action==='up'?-1:1);
        if(index<0||other<0||other>=order.length)return;
        [order[index],order[other]]=[order[other],order[index]];
        // Reorder the visible sequence while retaining every legacy item and
        // its slot in the complete revision-checked server payload.
        const ids=new Set(order);let next=0;
        const all=scope==='folders'?order:current.items.map(row=>ids.has(row.id)?order[next++]:row.id);
        await post('/'+current.public_id+'/reorder',{revision:current.revision,scope:scope==='folders'?'folders':'items',order:all});
      }
      await reload();
    } catch(error) {const box=dialog?.open?$('[data-c-error]',dialog):null;if(box){box.textContent=text(error.message);box.hidden=false;}else toast(error.message);} finally {target.disabled=false;}
  });

  document.addEventListener('change',event=>{if(event.target.name==='parent'&&event.target.form?.dataset.cForm==='folder'){const control=event.target.form.elements.visibility;if(control)control.disabled=!!event.target.value;}});
  window.addEventListener('beforeunload',event=>{if(controller){event.preventDefault();event.returnValue=text('Your upload is still in progress.');}});

  document.addEventListener('submit',async event=>{
    const form=event.target,kind=form.dataset.cForm;if(!kind)return;event.preventDefault();
    if(kind==='browse'){location.assign(url('collections',{q:new FormData(form).get('q')}));return;}
    const error=$('[data-c-error]',dialog);if(error)error.hidden=true;
    const buttons=[...form.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
    try {
      const data=new FormData(form);if(current)data.set('revision',current.revision);
      if(kind==='picker')return await choices(form.dataset.kind,data.get('q'));
      if(kind==='folder') {
        if(form.dataset.parent)data.set('parent',form.dataset.parent);
        const response=await post(form.dataset.edit?'/'+current.public_id:'',data);
        if(pendingGame&&!form.dataset.edit) {
          await post('/'+response.public_id+'/items',{kind:'game',target_id:pendingGame.id,revision:1});pendingGame=null;
        }
        location.assign(url('collection',{id:response.public_id}));return;
      }
      if(kind==='item')await post('/'+current.public_id+(form.dataset.item?'/items/'+form.dataset.item+'/edit':'/items'),data,form);
      if(kind==='archive')await post('/'+current.public_id+'/archive',data);
      if(kind==='move')await post('/'+current.public_id+'/items/'+form.dataset.item+'/move',data);
      if(kind==='save-game') {
        const selected=form.elements.destination.selectedOptions[0];
        await post('/'+selected.value+'/items',{kind:'game',target_id:form.dataset.game,revision:selected.dataset.revision});
        location.assign(url('collection',{id:selected.value}));return;
      }
      await reload();
    } catch(failure) {if(error){error.textContent=text(failure.message);error.hidden=false;error.scrollIntoView({block:'nearest'});}} finally {buttons.forEach(b=>b.disabled=false);}
  });
  return result;
};
