/* Lesson bags: compact game search, an ordered bag and a playlist player.
   Teacher text is always escaped. The bag is kept in this browser only. */
'use strict';
window.CBGLessons = function (ui) {
  const {T, text, esc, icon, url, api, publicApi, toast, base, A, ageLabel, getState, getLanguage, publicLink, recordActivity,
    playGate, lockedForVisitor} = ui;
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const MAX = 20, KEY = 'cbg-lesson-bag';
  const SUBJECTS = ['', 'English / ESL', 'Mathematics', 'Phonics', 'Vocabulary', 'Mandarin'];
  const MODES = [['games', 'board', 'Games', 'Browse by picture'], ['collections', 'book', 'Full curricula', 'Complete teaching programmes'],
    ['lessons', 'bag', 'Build a playlist', 'Collect games and play them in order']];
  if (ui.cleanInstance) MODES.splice(1, 0, ['paper', 'paper', 'Paper & Whiteboard Activities', 'Browse activities']);
  const result = {title: '', page, modeSwitch};
  const clean = (value, limit = 80) => String(value ?? '').replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, limit);
  let bag = load(), found = {games: [], total: 0, page: 1, pages: 1}, criteria = {}, searchTimer = 0, searchVersion = 0;
  let undo = null, dragSlug = null, dragStep = null, lesson = null, step = 0;
  const view = () => document.body.dataset.view;
  const inBag = slug => bag.games.some(game => game.slug === slug);
  const byName = game => game.display_name || game.username || game.by || '';
  const filled = values => Object.fromEntries(Object.entries(values).filter(([, value]) => value));

  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (saved && Array.isArray(saved.games)) return {
        title: clean(saved.title),
        games: saved.games.filter(game => game && /^[a-z0-9-]{1,80}$/.test(game.slug) && typeof game.title === 'string')
          .slice(0, MAX).map(game => ({slug: game.slug, title: clean(game.title, 200), by: clean(game.by, 120),
            ...(game.members_only === true ? {members_only: true} : {})})),
        credit: saved.credit && typeof saved.credit.title === 'string' ? {title: clean(saved.credit.title, 120),
          name: clean(saved.credit.name, 120), id: /^[0-9a-f]{32}$/.test(saved.credit.id || '') ? saved.credit.id : ''} : null};
    } catch {}
    return {title: '', games: [], credit: null};
  }
  // Every change tells the rest of the page (the top bar's bag, the ＋ on cards) to redraw.
  // A browser that keeps no site data says so once, so a lesson is never lost without a word.
  let unkept = false;
  function persist() {
    try { localStorage.setItem(KEY, JSON.stringify(bag)); }
    catch { if (!unkept) { unkept = true; toast('This browser is not keeping your bag. Play the playlist before you leave this page.'); } }
    announceBag();
  }
  const announceBag = () => window.dispatchEvent(new CustomEvent('cbg:lesson-bag'));
  // Another tab changed the bag: this one follows.
  window.addEventListener('storage', event => { if (event.key === KEY) { bag = load(); refreshBag(); announceBag(); } });
  const bagEntry = game => ({slug: game.slug, title: clean(game.title, 200), by: clean(byName(game), 120),
    ...(game.members_only ? {members_only: true} : {})});
  const lessonTitle = () => bag.title || text('My playlist');
  const lessonArgs = (games, title) => ({games: games.map(game => game.slug).join(','), title});

  // Keep the same navigation on all catalogue views.
  function modeSwitch(active) {
    return `<nav class="search-modes${ui.cleanInstance ? ' with-paper' : ''}" ${A('Ways to find')}>${MODES.map(([id, glyph, label, hint]) => `<a data-nav class="search-mode" href="${esc(url(id))}"${id === active ? ' aria-current="page"' : ''}>${icon(glyph)}<span><b>${T(label)}</b><small>${T(hint)}</small></span></a>`).join('')}</nav>`;
  }

  async function page(name, params) {
    if (name === 'lesson-play') return playerPage(params);
    result.title = text('Build a playlist');
    criteria = {q: clean(params.get('q'), 200), subject: SUBJECTS.includes(params.get('subject') || '') ? params.get('subject') || '' : '',
      age: clean(params.get('age'), 120), mode: params.get('mode') === 'Teams' ? 'Teams' : ''};
    undo = null;
    const [, notice] = await Promise.all([search(1), importInto(params).then(async message => (await freshen()) || message)]);
    if (params.has('remix') || params.has('games') || params.has('add')) history.replaceState(null, '', url('lessons', filled(criteria)));
    return builderPage(notice);
  }

  // A curriculum remix or a lesson link fills the bag. The previous bag can come back.
  async function importInto(params) {
    let games = null, title = '', credit = null;
    if (/^[0-9a-f]{32}$/.test(params.get('remix') || '')) {
      let folder;
      try { folder = await publicApi('collections/' + params.get('remix')); }
      catch { return T('This folder is unavailable.'); }
      games = folder.sequence.filter(item => item.game).map(item => item.game);
      title = clean(folder.title);
      credit = {title: clean(folder.title, 120), name: clean(byName(folder.creator), 120), id: folder.public_id};
    } else if (params.get('games')) {
      games = (await api('lesson?games=' + encodeURIComponent(params.get('games')))).games;
      title = clean(params.get('title'));
    } else if (params.has('add')) {
      const slug = params.get('add');
      if (!/^[a-z0-9][a-z0-9-]{0,119}$/.test(slug) || bag.games.some(game => game.slug === slug)) return '';
      if (bag.games.length >= MAX) return T('A playlist holds up to 20 games.');
      const reply = await api('lesson?games=' + encodeURIComponent(slug));
      const game = reply.games.find(item => item.slug === slug);
      if (!game) return T('None of these games can be played right now.');
      undo = JSON.parse(JSON.stringify(bag));
      bag.games.push(bagEntry(game));
      persist();
      return T('Added “{title}”. {count} games in your playlist.', {title: game.title, count: bag.games.length});
    }
    if (!games) return '';
    const next = games.slice(0, MAX).map(bagEntry), same = next.map(g => g.slug).join(',') === bag.games.map(g => g.slug).join(',');
    if (!same && bag.games.length) undo = JSON.parse(JSON.stringify(bag));
    bag = {title: title || bag.title, games: next, credit: credit || (same ? bag.credit : null)};
    persist();
    if (!next.length) return T('None of these games can be played right now.');
    return T('Your bag now holds “{title}”, ready to rearrange.', {title: lessonTitle()}) + (games.length > MAX ? ' ' + T('A playlist holds up to 20 games, so the first 20 were added.') : '');
  }

  // Re-check the bag against live publication state; titles may have changed too.
  async function freshen() {
    if (!bag.games.length) return '';
    try {
      const data = await api('lesson?games=' + encodeURIComponent(bag.games.map(g => g.slug).join(',')));
      const live = new Map(data.games.map(game => [game.slug, game])), before = bag.games.length;
      bag.games = bag.games.filter(game => live.has(game.slug)).map(game => bagEntry(live.get(game.slug)));
      persist();
      return bag.games.length < before ? T('{count} games are no longer available and were taken out of your bag.', {count: before - bag.games.length}) : '';
    } catch { return ''; }
  }

  async function search(pageNumber) {
    const version = ++searchVersion;
    const data = await api('lesson-search?' + new URLSearchParams({...filled(criteria), page: String(pageNumber)}));
    if (version !== searchVersion) return false;
    const seen = new Set(pageNumber > 1 ? found.games.map(game => game.slug) : []);
    found = {...data, games: pageNumber > 1 ? found.games.concat(data.games.filter(game => !seen.has(game.slug))) : data.games};
    return true;
  }

  function facts(game) {
    return [game.language_focus ? esc(game.language_focus) : '', game.age_band ? ageLabel(game.age_band) : '',
      game.classroom_mode ? T(game.classroom_mode) : ''].filter(Boolean).join(' · ');
  }

  function row(game) {
    const on = inBag(game.slug), about = 'lesson-about-' + esc(game.slug), details = facts(game);
    return `<li class="lesson-tab${on ? ' in-bag' : ''}" draggable="true" data-l-game="${esc(game.slug)}">
      <a class="lesson-tab-open" href="${esc(url('game', {id: game.slug}))}" target="_blank" rel="noopener" aria-describedby="${about}" draggable="false"><b>${esc(game.title)}</b><small>${details || T('Classroom game')}</small></a>
      <button type="button" class="lesson-tab-info" data-l-action="about" aria-expanded="false" ${A('About {title}', {title: game.title})}>i</button>
      <button type="button" class="lesson-tab-add" data-l-action="toggle" data-slug="${esc(game.slug)}" aria-pressed="${on}" ${A(on ? 'Remove {title} from your playlist' : 'Add {title} to your playlist', {title: game.title})}>${icon(on ? 'check' : 'plus')}</button>
      <span class="lesson-about" role="tooltip" id="${about}"><b>${esc(game.title)}</b><span class="lesson-about-by">${T('By {name}', {name: byName(game)})}</span>${game.summary ? `<span>${esc(game.summary)}</span>` : ''}${game.about ? `<span>${esc(game.about)}</span>` : ''}${game.goal ? `<span class="lesson-about-goal">${T('Learning goal: {goal}', {goal: game.goal})}</span>` : ''}${details ? `<span class="lesson-about-facts">${details}</span>` : ''}<span class="lesson-about-how">${T('Click to open the game in a new tab. ＋ puts it in your bag.')}</span></span>
    </li>`;
  }

  function results() {
    if (!found.games.length) return `<div class="lesson-empty"><h2>${T('No games found')}</h2><p>${T('Try another subject or a shorter search.')}</p></div>`;
    return `<ul class="lesson-tabs" id="lesson-tabs">${found.games.map(row).join('')}</ul>`;
  }

  const counts = () => T('{count} games match', {count: found.total}) + (found.total > found.games.length ? ' · ' + T('showing {shown}', {shown: found.games.length}) : '');
  const disabled = () => bag.games.length ? '' : 'disabled';

  function builderPage(notice) {
    const state = getState();
    return `<section class="section lesson-section"><div class="wrap lesson-builder">
      <div class="lesson-finder">${modeSwitch('lessons')}<h1>${T('Build a playlist')}</h1><p class="lede">${T('Find games in compact rows. Hover to read about a game, click to open it, and put the ones you want in your bag.')}</p>
        <form class="lesson-criteria" data-l-form="criteria" role="search">
          <label class="search-box">${icon('search')}<input type="search" name="q" value="${esc(criteria.q)}" maxlength="200" autocomplete="off" ${A('Find a game about…')} placeholder="${esc(text('Find a game about…'))}" data-p="Find a game about…"></label>
          <p class="agent-search-soon">${icon('spark')}${T('Coming very soon: super intelligence agents will search for you.')}</p>
          <div class="lesson-filters"><div class="lesson-subjects" role="group" ${A('Subject')}>${SUBJECTS.map(subject => `<button type="button" class="chip" data-l-subject="${esc(subject)}" aria-pressed="${criteria.subject === subject}">${T(subject || 'All subjects')}</button>`).join('')}</div>
            <label class="lesson-select"><span>${T('Age / level')}</span><select name="age"><option value="" data-t="All ages">${esc(text('All ages'))}</option>${(state.ages || []).map(age => `<option ${criteria.age === age ? 'selected' : ''}>${esc(age)}</option>`).join('')}</select></label>
            <label class="lesson-select"><span>${T('Classroom mode')}</span><select name="mode"><option value="" data-t="All modes">${esc(text('All modes'))}</option><option value="Teams" ${criteria.mode === 'Teams' ? 'selected' : ''} data-t="Teams">${esc(text('Teams'))}</option></select></label></div>
        </form>
        <p class="lesson-count" id="lesson-count" role="status">${counts()}</p>
        <div id="lesson-results">${results()}</div>
        <div class="lesson-more"><button type="button" class="btn btn-outline" data-l-action="more" ${found.page < found.pages ? '' : 'hidden'}>${T('Show more games')}</button></div>
      </div>
      ${bagPanel(notice)}
    </div>
    <div class="lesson-bag-bar" id="lesson-bag-bar"><span class="lesson-bar-satchel" id="lesson-bar-count" aria-hidden="true">${bag.games.length}</span><b id="lesson-bar-label">${T('Your bag · {count} games', {count: bag.games.length})}</b><button type="button" class="btn btn-primary btn-small" data-l-action="play" ${disabled()}>${icon('play')}${T('Play')}</button><button type="button" class="btn btn-outline btn-small" data-l-action="open-bag" aria-expanded="false" aria-controls="lesson-bag">${T('Open bag')}</button></div></section>
    ${ethos()}`;
  }

  function bagPanel(notice) {
    return `<aside class="lesson-bag" id="lesson-bag" aria-labelledby="lesson-bag-heading">
      <div class="lesson-bag-head"><h2 id="lesson-bag-heading">${T('Your bag')}</h2><span id="lesson-bag-count">${T('{count} games', {count: bag.games.length})}</span><button type="button" class="lesson-bag-close" data-l-action="close-bag" ${A('Close the bag')}>${icon('close')}</button></div>
      <div class="satchel${bag.games.length ? '' : ' is-empty'}" id="lesson-satchel">${satchel()}</div>
      <label class="field lesson-title-field"><span>${T('Playlist title')}</span><input id="lesson-title" name="lesson_title" maxlength="80" value="${esc(bag.title)}" placeholder="${esc(text('My playlist'))}" data-p="My playlist"></label>
      <ol class="lesson-steps" id="lesson-steps" ${A('Games in your playlist, in teaching order')}>${steps()}</ol>
      <p class="lesson-credit" id="lesson-credit"${bag.credit ? '' : ' hidden'}>${credit()}</p>
      <div class="lesson-status" id="lesson-status" role="status">${statusLine(notice, Boolean(undo))}</div>
      <div class="lesson-bag-actions">
        <button type="button" class="btn btn-primary" data-l-action="play" ${disabled()}>${icon('play')}${T('Play the playlist')}</button>
        <div class="lesson-bag-row"><button type="button" class="btn btn-outline btn-small" data-l-action="save" ${disabled()}>${icon('folder')}${T('Save to my folders')}</button><button type="button" class="btn btn-outline btn-small" data-l-action="copy" ${disabled()}>${icon('link')}${T('Copy playlist link')}</button></div>
        <button type="button" class="btn btn-ghost btn-small" data-l-action="clear" ${disabled()}>${T('Empty the bag')}</button>
      </div>
    </aside>`;
  }

  function satchel(dropped = '') {
    const visible = bag.games.slice(-7), first = bag.games.length - visible.length;
    return `<span class="satchel-handle"></span><span class="satchel-back"></span><span class="satchel-items" aria-hidden="true">${visible.map((game, i) => `<span class="satchel-item${game.slug === dropped ? ' drop' : ''}" style="--tilt:${((i % 3) - 1) * 5}deg">${first + i + 1}</span>`).join('')}</span>${bag.games.length ? '' : `<span class="satchel-empty">${T('Empty for now: press ＋ or drag games here')}</span>`}<span class="satchel-front" aria-hidden="true"><span class="satchel-badge">${bag.games.length}</span></span>`;
  }

  function steps() {
    return bag.games.map((game, i) => `<li class="lesson-step" draggable="true" data-step="${i}"><span class="lesson-step-num">${i + 1}</span><span class="lesson-step-title">${esc(game.title)}</span><button type="button" data-l-action="up" data-step="${i}" ${A('Move {title} earlier', {title: game.title})} ${i ? '' : 'disabled'}>↑</button><button type="button" data-l-action="down" data-step="${i}" ${A('Move {title} later', {title: game.title})} ${i < bag.games.length - 1 ? '' : 'disabled'}>↓</button><button type="button" data-l-action="remove" data-step="${i}" ${A('Remove {title}', {title: game.title})}>${icon('close')}</button></li>`).join('');
  }

  function credit() {
    if (!bag.credit) return '';
    const line = T('Based on “{title}” by {name}.', {title: bag.credit.title, name: bag.credit.name});
    return `${bag.credit.id ? `<a data-nav href="${esc(url('collection', {id: bag.credit.id}))}">${line}</a>` : line} ${T('Credit stays with the original teacher.')}`;
  }

  const statusLine = (message, offerUndo = false) => message ? `<span>${message}</span>${offerUndo && undo ? ` <button type="button" class="text-link" data-l-action="undo">${T('Undo')}</button>` : ''}` : ui.cleanInstance && !bag.games.length ? T('Empty for now: press ＋ on any game.') : '';

  // Redraw only what changed, so the title field and the results keep their place.
  function refreshBag(dropped = '', message = '', offerUndo = false) {
    const count = bag.games.length, box = $('#lesson-satchel');
    if (!box) return;
    if (!offerUndo) undo = null;
    box.classList.toggle('is-empty', !count); box.innerHTML = satchel(dropped);
    $('#lesson-bag-count').innerHTML = T('{count} games', {count});
    $('#lesson-steps').innerHTML = steps();
    const creditBox = $('#lesson-credit'); creditBox.hidden = !bag.credit; creditBox.innerHTML = credit();
    $('#lesson-status').innerHTML = statusLine(message, offerUndo);
    $$('[data-l-action="play"],[data-l-action="save"],[data-l-action="copy"],[data-l-action="clear"]').forEach(button => { button.disabled = !count; });
    $('#lesson-bar-count').textContent = count;
    $('#lesson-bar-label').innerHTML = T('Your bag · {count} games', {count});
    const titleField = $('#lesson-title'); if (document.activeElement !== titleField) titleField.value = bag.title;
    $$('.lesson-tab').forEach(tab => {
      const on = inBag(tab.dataset.lGame), add = $('.lesson-tab-add', tab), title = $('.lesson-tab-open b', tab).textContent;
      tab.classList.toggle('in-bag', on); add.setAttribute('aria-pressed', String(on)); add.innerHTML = icon(on ? 'check' : 'plus');
      add.dataset.a = on ? 'Remove {title} from your playlist' : 'Add {title} to your playlist'; add.dataset.ap = JSON.stringify({title});
      add.setAttribute('aria-label', text(add.dataset.a, {title}));
    });
  }

  function redrawResults() {
    $('#lesson-results').innerHTML = results();
    $('#lesson-count').innerHTML = counts();
    $('[data-l-action="more"]').hidden = found.page >= found.pages;
  }

  function addGame(slug, from, at = bag.games.length) {
    const game = found.games.find(item => item.slug === slug);
    if (!game) return;
    if (inBag(slug)) {
      bag.games = bag.games.filter(item => item.slug !== slug); persist();
      return refreshBag('', T('Removed “{title}”.', {title: game.title}));
    }
    if (bag.games.length >= MAX) return refreshBag('', T('A playlist holds up to 20 games.'));
    bag.games.splice(at, 0, bagEntry(game)); persist(); fly(from);
    refreshBag(slug, T('Added “{title}”. {count} games in your playlist.', {title: game.title, count: bag.games.length}));
  }

  function move(from, to) {
    if (to < 0 || to >= bag.games.length || from === to) return;
    const [game] = bag.games.splice(from, 1); bag.games.splice(to, 0, game); persist();
    refreshBag('', T('Moved “{title}” to step {count}.', {title: game.title, count: to + 1}));
  }

  function fly(from) {
    if (!from || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const target = matchMedia('(max-width:760px)').matches ? $('#lesson-bar-count') : $('#lesson-satchel');
    if (!target) return;
    const a = from.getBoundingClientRect(), b = target.getBoundingClientRect(), token = document.createElement('span');
    token.className = 'lesson-flyer'; token.textContent = '+1'; token.setAttribute('aria-hidden', 'true');
    token.style.left = a.left + a.width / 2 - 14 + 'px'; token.style.top = a.top + 'px'; document.body.append(token);
    requestAnimationFrame(() => { token.style.transform = `translate(${b.left + b.width / 2 - a.left - a.width / 2}px,${b.top + b.height / 2 - a.top}px) scale(.6)`; token.style.opacity = '.2'; });
    setTimeout(() => token.remove(), 480);
  }

  async function runSearch(pageNumber = 1) {
    if (view() !== 'lessons') return;
    if (pageNumber === 1) history.replaceState(null, '', url('lessons', filled(criteria)));
    const box = $('#lesson-results'); box?.setAttribute('aria-busy', 'true');
    try { if (await search(pageNumber) && view() === 'lessons') redrawResults(); }
    catch (error) { toast(error.message); }
    finally { box?.removeAttribute('aria-busy'); }
  }

  async function saveLesson(button) {
    if (!getState().user) {
      $('#lesson-status').innerHTML = `<span>${T('Sign in to save playlists in your folders. Your bag stays here.')}</span> <a class="text-link" href="${esc(base + '/login?next=' + encodeURIComponent(base + '/lessons') + '&lang=' + getLanguage())}">${T('Sign in')}</a>`;
      return;
    }
    button.disabled = true;
    try {
      await ui.refreshState();
      const data = new FormData();
      data.set('csrf_token', getState().csrf); data.set('title', lessonTitle()); data.set('games', bag.games.map(g => g.slug).join(','));
      if (criteria.subject) data.set('subject', criteria.subject);
      if (criteria.age) data.set('level', criteria.age);
      if (bag.credit) data.set('description', text('Based on “{title}” by {name}.', {title: bag.credit.title, name: bag.credit.name}));
      const response = await fetch(base + '/api/community/lessons', {method: 'POST', body: data, credentials: 'same-origin'});
      const value = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(value.error || 'The request could not be completed. Please try again.');
      const skipped = value.dropped ? ' ' + T('{count} games are no longer available and were left out.', {count: value.dropped}) : '';
      $('#lesson-status').innerHTML = `<span>${T('Saved privately in My folders as “{title}”.', {title: lessonTitle()})}${skipped}</span> <a data-nav class="text-link" href="${esc(url('collection', {id: value.public_id}))}">${T('Open folder')}</a>`;
    } catch (error) {
      $('#lesson-status').innerHTML = `<span data-interface-message="${esc(error.message)}">${esc(CBGI18n.error(error.message, getLanguage()))}</span>`;
    } finally { button.disabled = !bag.games.length; }
  }

  async function copyLesson(games, title) {
    const link = publicLink('lesson-play', lessonArgs(games, title));
    // The owner's carousel games need a free teacher account; say so when the lesson has one.
    const note = games.some(game => game.members_only)
      ? 'Playlist link copied. Games marked “Free for teachers” need a free teacher account; the others play without signing in.'
      : 'Playlist link copied. Anyone can play these public games in this order, without signing in.';
    try { await navigator.clipboard.writeText(link); toast(note); }
    catch { toast('Clipboard access was unavailable. Select and copy the text manually.'); }
  }

  function openBag(open) {
    const panel = $('#lesson-bag'), toggle = $('[data-l-action="open-bag"]');
    if (!panel || !toggle) return;
    panel.classList.toggle('is-open', open); toggle.setAttribute('aria-expanded', String(open));
    toggle.innerHTML = T(open ? 'Close' : 'Open bag');
    $$('#header,#footer,.lesson-finder,.lesson-ethos').forEach(part => { part.inert = open; });
    (open ? $('.lesson-bag-close') : toggle).focus({preventScroll: true});
  }
  matchMedia('(max-width:760px)').addEventListener('change', event => { if (!event.matches && $('#lesson-bag.is-open')) openBag(false); });
  // The header and footer outlive a page; never leave them inactive on another view.
  new MutationObserver(() => { if (view() !== 'lessons') $$('#header,#footer').forEach(part => { part.inert = false; }); })
    .observe(document.body, {attributes: true, attributeFilter: ['data-view']});

  // A description is text only. It stays on screen, above or below its row.
  function place(tab) {
    const about = $('.lesson-about', tab); if (!about) return;
    about.classList.remove('to-left', 'below');
    const box = tab.getBoundingClientRect(), width = Math.min(360, innerWidth * .86);
    if (box.left + width > innerWidth - 8) about.classList.add('to-left');
    if (box.top < 240) about.classList.add('below');
  }

  function ethos() {
    return `<section class="lesson-ethos" aria-labelledby="lesson-ethos-heading"><div class="wrap lesson-ethos-inner"><div><div class="kicker">${T('Why Teachers.games')}</div><h2 id="lesson-ethos-heading">${T('Teachers’ creativity, free for every classroom.')}</h2><p>${T('Teachers already make wonderful things on many platforms, some of them paid, yet too much of that creativity stays hidden in one classroom. Today’s tools let teachers give their ideas more form, personality and heart. Teachers.games helps that work travel: find it fast, use it on your board and build it into your own playlists, free.')}</p></div>
      <ul class="lesson-principles">${['Free to find and play', 'Credit stays with the creator', 'Fast to search, not endless tiles', 'Built into playlists, not lost in folders'].map(item => `<li>${icon('check')}<span>${T(item)}</span></li>`).join('')}<li class="lesson-principle-soon">${icon('spark')}<span>${T('Very soon: super intelligence agents bring what you need, free, wherever you need it')}</span></li></ul></div></section>`;
  }

  // The lesson player: the bag played in order, one game per step.
  async function playerPage(params) {
    const data = await api('lesson?games=' + encodeURIComponent(params.get('games') || ''));
    lesson = {title: clean(params.get('title')) || text('My playlist'), games: data.games, dropped: data.dropped};
    step = 0; result.title = lesson.title;
    return `<section class="section lesson-player" aria-labelledby="lesson-player-title"><div class="wrap">
      <div class="lesson-player-head"><div class="lesson-player-name"><div class="kicker">${T('Playlist')}</div><h1 id="lesson-player-title">${esc(lesson.title)}</h1></div>
        <ol class="lesson-player-steps" id="lesson-player-steps" ${A('Playlist steps')}>${chips()}</ol>
        <div class="lesson-player-tools"><a data-nav class="btn btn-outline btn-small" href="${esc(url('lessons', lessonArgs(lesson.games, lesson.title)))}">${icon('bag')}${T('Edit in the playlist builder')}</a>${lesson.games.length ? `<button type="button" class="btn btn-outline btn-small" data-l-action="copy-lesson">${icon('link')}${T('Copy playlist link')}</button>` : ''}</div></div>
      ${lesson.dropped ? `<p class="lesson-player-note">${T('{count} games in this link are no longer available and were skipped.', {count: lesson.dropped})}</p>` : ''}
      <div class="player-shell lesson-stage-shell" id="lesson-stage-shell"><div class="player-screen lesson-stage" id="lesson-stage">${stage()}</div>
        <div class="lesson-controls"><button type="button" class="lesson-nav" data-l-action="prev" disabled>${T('Previous')}</button><p class="lesson-where" id="lesson-where" role="status">${where()}</p><div class="lesson-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p><button type="button" class="lesson-nav is-next" data-l-action="next" ${lesson.games.length ? '' : 'disabled'}>${T(lesson.games.length === 1 ? 'Finish' : 'Next')}</button>${document.fullscreenEnabled ? `<button type="button" class="lesson-nav" data-l-action="fullscreen" ${A('Fullscreen')}>${icon('expand')}<span class="lesson-nav-label">${T('Fullscreen')}</span></button>` : ''}</div></div>
    </div></section>`;
  }

  const chips = () => lesson.games.map((game, i) => `<li><button type="button" data-l-action="goto" data-step="${i}"${i === step ? ' aria-current="step"' : ''}${i < step ? ' class="is-done"' : ''} ${A('Game {number}: {title}', {number: i + 1, title: game.title})}>${i + 1}</button></li>`).join('');

  function where() {
    if (!lesson.games.length) return '';
    return step >= lesson.games.length ? T('Playlist complete!') : T('Game {number} of {total}: {title}', {number: step + 1, total: lesson.games.length, title: lesson.games[step].title});
  }

  function stage() {
    const games = lesson.games;
    if (!games.length) return `<div class="lesson-stage-card"><h2>${T('This playlist has no games that can be played right now.')}</h2><a data-nav class="btn btn-primary" href="${esc(url('lessons'))}">${T('Build a playlist')}</a></div>`;
    if (step >= games.length) return `<div class="lesson-stage-card is-done"><span class="lesson-stage-mark">${icon('check')}</span><h2>${T('Playlist complete!')}</h2><div class="row"><button type="button" class="btn btn-primary" data-l-action="again">${T('Play again')}</button><a data-nav class="btn btn-outline" href="${esc(url('lessons', lessonArgs(games, lesson.title)))}">${T('Edit in the playlist builder')}</a></div></div>`;
    const game = games[step];
    return `<div class="lesson-stage-card"><span class="lesson-stage-count">${T('Game {number} of {total}', {number: step + 1, total: games.length})}</span><h2>${esc(game.title)}</h2><p class="lesson-stage-by">${T('By {name}', {name: byName(game)})}</p>${game.summary ? `<p>${esc(game.summary)}</p>` : ''}
      ${lockedForVisitor(game) || game.signInNeeded ? playGate(game, 'compact') : game.external ? `<p>${T('This game opens on its creator’s website.')}</p><a class="btn btn-primary" href="${esc(base + '/games/' + encodeURIComponent(game.slug) + '/play?lang=' + getLanguage())}" target="_blank" rel="noopener">${icon('play')}${T('Open the game')}</a>` : `<button type="button" class="btn btn-primary lesson-start" data-l-action="start">${icon('play')}${T('Play game')}</button>`}</div>`;
  }

  function go(to) {
    if (!lesson) return;
    const chipFocused = document.activeElement?.closest?.('#lesson-player-steps');
    step = Math.max(0, Math.min(lesson.games.length, to));
    $('#lesson-player-steps').innerHTML = chips();
    $('#lesson-stage').innerHTML = stage(); $('#lesson-stage').classList.remove('is-playing');
    $('#lesson-where').innerHTML = where();
    const prev = $('[data-l-action="prev"]'), next = $('[data-l-action="next"]');
    prev.disabled = step === 0; next.disabled = step >= lesson.games.length;
    next.innerHTML = T(step === lesson.games.length - 1 ? 'Finish' : 'Next');
    if (chipFocused) $(`#lesson-player-steps [data-step="${Math.min(step, lesson.games.length - 1)}"]`)?.focus();
    else if (document.activeElement === document.body || !document.activeElement?.isConnected) (next.disabled ? prev : next).focus();
  }

  // Same trusted path as a game page: the play page chooses the sandboxed player frame.
  async function startStep(button) {
    const activeLesson = lesson, activeStage = $('#lesson-stage');
    const game = activeLesson.games[step]; if (!game) return;
    button.disabled = true;
    try {
      const response = await fetch(base + '/games/' + encodeURIComponent(game.slug) + '/play?lang=' + getLanguage(), {credentials: 'same-origin', headers: {'X-Classboard-Form': '1'}});
      if (response.status === 401) {
        // One of the owner's carousel games, and nobody is signed in on this board (any more): the step
        // keeps its title and shows the card, with focus on its Sign in button.
        if (view() === 'lesson-play' && lesson === activeLesson && lesson.games[step] === game && $('#lesson-stage') === activeStage) {
          game.signInNeeded = true;
          activeStage.innerHTML = stage();
          $('.play-gate .btn-primary', activeStage)?.focus();
        }
        return;
      }
      if (!response.ok) throw Error('The game could not be opened.');
      const source = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('#player-wrap iframe');
      if (!source) throw Error('The game could not be opened.');
      if (view() !== 'lesson-play' || lesson !== activeLesson || lesson.games[step] !== game || $('#lesson-stage') !== activeStage) return;
      const frame = document.createElement('iframe');
      // D101: a game on our servers may use its own Submit buttons; a page from another site keeps the stricter box.
      // The play page's frame decides, and only these two boxes exist.
      const hostedBox = 'allow-scripts allow-pointer-lock allow-forms', otherSiteBox = 'allow-scripts allow-pointer-lock';
      frame.title = game.title; frame.sandbox = source.getAttribute('sandbox') === hostedBox ? hostedBox : otherSiteBox; frame.allow = 'fullscreen'; frame.referrerPolicy = 'no-referrer';
      frame.src = source.getAttribute('data-src') || source.getAttribute('src');
      $('#lesson-stage').replaceChildren(frame); $('#lesson-stage').classList.add('is-playing');
      $('[data-l-action="next"]').focus({preventScroll: true});
      void recordActivity({...game, status: 'published'}, 'play_start');
    } catch (error) { toast(error.message); button.disabled = false; }
  }

  document.addEventListener('click', async event => {
    const target = event.target.closest('[data-l-action],[data-l-subject]');
    if (!target || !['lessons', 'lesson-play'].includes(view())) return;
    if (target.dataset.lSubject !== undefined) {
      criteria.subject = target.dataset.lSubject;
      $$('[data-l-subject]').forEach(chip => chip.setAttribute('aria-pressed', String(chip === target)));
      return runSearch();
    }
    const action = target.dataset.lAction, index = Number(target.dataset.step);
    try {
      switch (action) {
        case 'toggle': return addGame(target.dataset.slug, target);
        case 'about': { const tab = target.closest('.lesson-tab'), open = !tab.classList.contains('show-about'); tab.classList.toggle('show-about', open); target.setAttribute('aria-expanded', String(open)); return; }
        case 'more': target.disabled = true; await runSearch(found.page + 1); target.disabled = false; return;
        case 'up': move(index, index - 1); return ($(`[data-l-action="up"][data-step="${index - 1}"]:not(:disabled)`) || $(`[data-l-action="down"][data-step="${index - 1}"]`))?.focus();
        case 'down': move(index, index + 1); return ($(`[data-l-action="down"][data-step="${index + 1}"]:not(:disabled)`) || $(`[data-l-action="up"][data-step="${index + 1}"]`))?.focus();
        case 'remove': { const [game] = bag.games.splice(index, 1); persist(); refreshBag('', T('Removed “{title}”.', {title: game.title})); return ($(`[data-l-action="remove"][data-step="${Math.min(index, bag.games.length - 1)}"]`) || $('#lesson-title')).focus(); }
        case 'clear': undo = JSON.parse(JSON.stringify(bag)); bag = {title: '', games: [], credit: null}; persist(); refreshBag('', T('Your bag is empty.'), true); return $('[data-l-action="undo"]')?.focus();
        case 'undo': if (undo) { bag = undo; persist(); refreshBag('', T('Your bag is back.')); } return $('#lesson-title').focus();
        case 'play': return location.assign(url('lesson-play', lessonArgs(bag.games, lessonTitle())));
        case 'save': return saveLesson(target);
        case 'copy': return copyLesson(bag.games, lessonTitle());
        case 'copy-lesson': return copyLesson(lesson.games, lesson.title);
        case 'open-bag': return openBag(target.getAttribute('aria-expanded') !== 'true');
        case 'close-bag': return openBag(false);
        case 'prev': return go(step - 1);
        case 'next': return go(step + 1);
        case 'goto': return go(index);
        case 'again': return go(0);
        case 'start': return startStep(target);
        case 'fullscreen': if (document.fullscreenElement) await document.exitFullscreen(); else await $('#lesson-stage-shell').requestFullscreen(); return;
      }
    } catch (error) { toast(error.message); }
  });

  document.addEventListener('input', event => {
    if (view() !== 'lessons') return;
    if (event.target.id === 'lesson-title') { bag.title = clean(event.target.value); persist(); return; }
    if (event.target.name === 'q' && event.target.closest('[data-l-form="criteria"]')) {
      criteria.q = clean(event.target.value, 200); clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 250);
    }
  });
  document.addEventListener('change', event => {
    if (!event.target.closest('[data-l-form="criteria"]') || event.target.tagName !== 'SELECT') return;
    criteria[event.target.name] = event.target.value; runSearch();
  });
  document.addEventListener('submit', event => {
    if (event.target.dataset.lForm !== 'criteria') return;
    event.preventDefault(); clearTimeout(searchTimer); criteria.q = clean(event.target.elements.q.value, 200); runSearch();
  });
  document.addEventListener('pointerover', event => { const tab = event.target.closest?.('.lesson-tab'); if (tab) place(tab); });
  document.addEventListener('focusin', event => { const tab = event.target.closest?.('.lesson-tab'); if (tab) place(tab); });
  for (const type of ['pointerout', 'focusout']) document.addEventListener(type, event => {
    const tab = event.target.closest?.('.lesson-tab'); if (tab && !tab.contains(event.relatedTarget)) tab.classList.remove('hide-about');
  });
  document.addEventListener('keydown', event => {
    if (view() === 'lessons' && event.key === 'Escape') {
      $$('.lesson-tab:hover,.lesson-tab:focus-within').forEach(tab => tab.classList.add('hide-about'));
      $$('.lesson-tab.show-about').forEach(tab => { tab.classList.remove('show-about'); $('.lesson-tab-info', tab).setAttribute('aria-expanded', 'false'); });
      if ($('#lesson-bag.is-open')) openBag(false);
    }
    // Arrow keys and presentation clickers (Page Up / Page Down) move through the lesson.
    if (view() === 'lesson-play' && lesson && ['ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown'].includes(event.key) && !event.target.closest('input,textarea,select,[contenteditable]')) {
      event.preventDefault(); go(step + (['ArrowRight', 'PageDown'].includes(event.key) ? 1 : -1));
    }
  });

  // Drag a row into the bag, or drag steps to reorder them. The buttons do the same without a mouse.
  document.addEventListener('dragstart', event => {
    const tab = event.target.closest?.('.lesson-tab'), item = event.target.closest?.('.lesson-step');
    if (tab) { dragSlug = tab.dataset.lGame; event.dataTransfer.setData('text/plain', dragSlug); event.dataTransfer.effectAllowed = 'copy'; }
    else if (item) { dragStep = Number(item.dataset.step); event.dataTransfer.setData('text/plain', 'step:' + dragStep); event.dataTransfer.effectAllowed = 'move'; }
  });
  document.addEventListener('dragend', () => {
    dragSlug = dragStep = null; $('#lesson-bag')?.classList.remove('is-target'); $$('.lesson-step.drop-before').forEach(item => item.classList.remove('drop-before'));
  });
  document.addEventListener('dragover', event => {
    const panel = event.target.closest?.('#lesson-bag'); if (!panel || (dragSlug === null && dragStep === null)) return;
    event.preventDefault(); panel.classList.add('is-target');
    $$('.lesson-step.drop-before').forEach(item => item.classList.remove('drop-before'));
    event.target.closest('.lesson-step')?.classList.add('drop-before');
  });
  document.addEventListener('dragleave', event => { const panel = event.target.closest?.('#lesson-bag'); if (panel && !panel.contains(event.relatedTarget)) panel.classList.remove('is-target'); });
  document.addEventListener('drop', event => {
    const panel = event.target.closest?.('#lesson-bag'); if (!panel || (dragSlug === null && dragStep === null)) return;
    event.preventDefault(); panel.classList.remove('is-target');
    const item = event.target.closest('.lesson-step'), at = item ? Number(item.dataset.step) : bag.games.length;
    if (dragSlug !== null && !inBag(dragSlug)) addGame(dragSlug, null, at);
    else if (dragStep !== null) move(dragStep, at > dragStep ? at - 1 : at);
    dragSlug = dragStep = null;
  });
  // The bag as one store for every page (the owner's proposal, 7 Nov 2026): the top bar, the ＋ on game
  // cards and the game page all add to the same lesson as this builder.
  result.bag = {
    has: slug => inBag(slug),
    count: () => bag.games.length,
    games: () => bag.games.map(game => ({...game})),
    playUrl: () => url('lesson-play', lessonArgs(bag.games, lessonTitle())),
    toggle(game) {
      if (!game || !/^[a-z0-9-]{1,80}$/.test(game.slug || '')) return 'invalid';
      if (inBag(game.slug)) { bag.games = bag.games.filter(item => item.slug !== game.slug); persist(); refreshBag(); return 'removed'; }
      if (bag.games.length >= MAX) return 'full';
      bag.games.push(bagEntry(game)); persist(); refreshBag(game.slug); return 'added';
    },
    remove(slug) {
      const game = bag.games.find(item => item.slug === slug); if (!game) return null;
      bag.games = bag.games.filter(item => item.slug !== slug); persist(); refreshBag(); return game;
    },
  };
  return result;
};
