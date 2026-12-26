/* A game's home in the 3D Game Well: the room step of the publish form, the live picture of the game in
   its own window, and the way from publishing to that window. The rooms, their photographs and the painter
   come from the world itself (well-window.js). */
'use strict';
window.CBGWellHome = ({T, text, esc, icon, base, assets, getLanguage, getState, getGame, refreshState}) => {
  const kit = window.CBGWellWindow;
  if (!kit) return null;
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const rooms = new Map(kit.rooms.map(room => [room.id, room]));
  const corridors = new Map(kit.corridors.map(corridor => [corridor.id, corridor]));
  const WINDOWS = ['game', 'quiz'];
  const named = place => place.name[getLanguage()] || place.name.en;
  const photo = (id, size = '') => `${assets}/${id}${size}.webp?v=${rooms.get(id).photo.v}`;
  const roomName = id => `<span data-well-name="${esc(id)}">${esc(named(rooms.get(id)))}</span>`;
  const stage = id => `<div class="well-stage" data-well-stage data-room="${esc(id)}"><div class="well-scene"><canvas width="320" height="448" aria-hidden="true"></canvas><img alt="" width="960" height="600" src="${esc(photo(id))}"></div></div>
    <p class="well-place"><b data-well-room-name></b><span data-well-corridor-name></span></p>`;
  let stops = [];

  // The step of the form, inside "Game details".
  function fields(game) {
    const home = game.well || {};
    const picked = home.chosen && rooms.has(home.room) ? home.room : '';
    const groups = kit.corridors.map(corridor => {
      const inside = kit.rooms.filter(room => room.corridor === corridor.id && room.photo);
      return `<div class="well-corridor" data-well-corridor="${esc(corridor.id)}"><h3><span data-well-name="${esc(corridor.id)}">${esc(named(corridor))}</span></h3><div class="well-rooms">${inside.map(room =>
        `<label class="well-room"><input type="radio" name="well_place" value="${esc(room.id)}"${picked === room.id ? ' checked' : ''}><img src="${esc(photo(room.id, '-small'))}" alt="" width="280" height="175" loading="lazy"><span>${roomName(room.id)}</span></label>`).join('')}</div></div>`;
    }).join('');
    return `<fieldset class="well-home" data-well-home><legend>${T('Where children will find it')}</legend><input type="hidden" name="well_place_present" value="1">
      <p class="small muted">${T('Children walk through the Game Well, our 3D world, and find your game in a window. Choose the room that suits it.')}</p>
      <label class="well-auto"><input type="radio" name="well_place" value=""${picked ? '' : ' checked'}><span><b>${T('Let the Game Well choose')}</b><small data-well-why role="status" aria-live="polite">${T('We match the words you write above to a room.')}</small></span></label>
      <details class="well-pick"${picked ? ' open' : ''}><summary>${T('Choose the room yourself')}</summary>${groups}</details>
      <p class="small muted" data-well-none hidden>${T('Only games and quizzes get a window in the Game Well.')}</p></fieldset>`;
  }

  function tint(root) {
    for (const el of $$('[data-well-corridor]', root)) el.style.setProperty('--corridor', corridors.get(el.dataset.wellCorridor).color);
  }

  // Beside the form, under the card of the library.
  function preview(game) {
    const home = rooms.has(game.well?.room) ? game.well.room : kit.rooms[0].id;
    return `<section class="well-preview" data-well-preview><div class="kicker">${T('Your window in the Game Well')}</div>${stage(home)}<p class="small muted" data-well-note></p>${game.id ? steps(game) : ''}</section>`;
  }

  // The way of a saved game into its window.
  function steps(game) {
    return `<div data-well-journey="${Number(game.id)}" data-status="${esc(game.status || '')}" hidden><ol class="well-steps">
      <li data-well-step="published"><i></i><span>${T('Published')}</span></li>
      <li data-well-step="picture"><i></i><span>${T('A picture from inside your game')}<small data-well-picture role="status"></small><button type="button" class="btn btn-outline btn-small" data-well-retry hidden>${T('Try again')}</button></span></li>
      <li data-well-step="here"><i></i><span data-well-here></span></li></ol>
      <a class="btn btn-primary" data-well-link hidden>${icon('arrow')}${T('See it in the Game Well')}</a></div>`;
  }

  function journey(game) {
    if (!game.id || !game.well || !rooms.has(game.well.room)) return '';
    return `<section class="panel well-journey" data-well-panel><div>${stage(game.well.room)}</div><div><h2 data-well-title>${T('On its way to the Game Well')}</h2>${steps(game)}</div></section>`;
  }

  // Links to the window of one game. Pointing at them opens the small well over the page, with this game in
  // one of its windows (well-portal.js).
  const way = (game, picture) => `href="${esc(base)}/game-well/?at=door:${encodeURIComponent(game.slug)}&amp;lang=${esc(getLanguage())}" data-well-portal data-well-picture="${esc(picture || '')}" data-well-title="${esc(game.title)}"`;
  const findLink = game => game.well?.here
    ? `<a class="btn btn-outline" ${way(game, game.well.picture_url && base + game.well.picture_url)}>${icon('door')}${T('Find it in the Game Well')}</a>` : '';
  const cardLink = game => game.in_well
    ? `<a class="card-well" ${way(game, game.thumbnail)} data-a="Find it in the Game Well" aria-label="${esc(text('Find it in the Game Well'))}"><img src="${esc(base)}/static/revival/assets/well-button.svg" width="50" height="50" alt=""></a>` : '';

  // Put a flat picture on the four corners of the open window: the map that sends its rectangle to them.
  function onto(width, height, [a, b, c, d]) {
    const sx = a[0] - b[0] + c[0] - d[0], sy = a[1] - b[1] + c[1] - d[1];
    const x1 = b[0] - c[0], y1 = b[1] - c[1], x2 = d[0] - c[0], y2 = d[1] - c[1], whole = x1 * y2 - x2 * y1;
    const g = (sx * y2 - x2 * sy) / whole, h = (x1 * sy - sx * y1) / whole;
    const m = [b[0] - a[0] + g * b[0], d[0] - a[0] + h * d[0], a[0], b[1] - a[1] + g * b[1], d[1] - a[1] + h * d[1], a[1]];
    return `matrix3d(${[m[0] / width, m[3] / width, 0, g / width, m[1] / height, m[4] / height, 0, h / height, 0, 0, 1, 0, m[2], m[5], 0, 1].join(',')})`;
  }

  // One window: its photograph, the game painted behind the glass, and the names under it.
  function open(root) {
    const box = $('[data-well-stage]', root), scene = $('.well-scene', box), canvas = $('canvas', box), image = $('img', box);
    let shown = null, picture = null, source = '', version = 0;
    const set = (selector, value) => { const el = $(selector, root); if (el && el.textContent !== value) el.textContent = value; };
    // The photograph fills the height of its box. Its sides are cropped so that the window stays in view.
    function place() {
      const wide = box.clientWidth, h = box.clientHeight, w = h * 1.6;
      if (!wide || !h) return;
      const corners = rooms.get(box.dataset.room).photo.window.map(([x, y]) => [x * w, y * h]);
      const middle = (corners[0][0] + corners[1][0]) / 2;
      scene.style.width = w + 'px';
      scene.style.left = Math.min(0, Math.max(wide - w, wide * (middle < w / 2 ? .38 : .62) - middle)) + 'px';
      // As many pixels as the screen shows, so that small letters stay sharp.
      const dots = Math.min(3, window.devicePixelRatio || 1), size = Math.min(640, Math.round((corners[1][0] - corners[0][0]) * dots * 1.1));
      if (canvas.width !== size) { canvas.width = size; canvas.height = Math.round(size * 1.4); }
      canvas.style.width = canvas.width / dots + 'px';
      canvas.style.height = canvas.height / dots + 'px';
      canvas.style.transform = onto(canvas.width / dots, canvas.height / dots, corners);
      paint();
    }
    function paint() {
      if (!shown) return;
      const room = rooms.get(box.dataset.room);
      kit.paint(canvas, {...shown, place: room.id}, picture, {fresh: shown.fresh ? text('New!') : ''});
      set('[data-well-room-name]', named(room));
      set('[data-well-corridor-name]', named(corridors.get(room.corridor)));
    }
    function move(id) {
      if (!rooms.has(id) || box.dataset.room === id) return;
      box.dataset.room = id;
      image.src = photo(id);
      place();
    }
    function show(game) {
      shown = {...shown, ...game};
      paint();
    }
    async function setPicture(url) {
      if (!url || url === source) return;
      source = url;
      const mine = ++version, next = new Image();
      next.src = url;
      try { await next.decode(); } catch { if (mine === version) source = ''; return; }
      if (mine !== version) return;
      picture = next;
      paint();
    }
    const sizes = new ResizeObserver(place);
    sizes.observe(box);
    stops.push(() => sizes.disconnect());
    // The same letters as in the 3D world. The window is painted again when they have arrived.
    lettering().then(paint);
    place();
    return {show, move, paint, setPicture};
  }

  let letters;
  function lettering() {
    const fonts = `${base}/game-well/assets/fonts/`;
    letters ||= Promise.all([['Lexend-latin', 'U+0000-00FF, U+2010-2027, U+2030-205E'], ['Lexend-latin-ext', 'U+0100-02BA, U+1E00-1E9F'],
      ['Lexend-vietnamese', 'U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB']]
      .map(async ([file, unicodeRange]) => {
        const face = new FontFace('Lexend', `url("${fonts}${file}.woff2")`, {weight: '100 900', unicodeRange});
        document.fonts.add(face);
        if (file === 'Lexend-latin') await face.load();
      })).catch(() => {});
    return letters;
  }

  function attach() {
    stops.forEach(stop => stop());
    stops = [];
    tint(document);
    const form = $('[data-form="publish"]'), panel = $('[data-well-panel]');
    const beside = $('[data-well-preview]');
    if (form && beside && $('[data-well-home]', form)) bindForm(form, beside);
    if (panel) {
      const game = getGame(), pane = open(panel);
      pane.show({title: game.title, slug: game.slug, categories: slugs(game.categories)});
      pane.setPicture(game.well.picture_url);
      follow(panel, pane, game);
    }
  }

  function slugs(ids) {
    const known = new Map((getState().categories || []).map(category => [String(category.id), category.slug]));
    return (ids || []).map(id => known.get(String(id))).filter(Boolean);
  }

  function bindForm(form, beside) {
    const game = getGame() || {}, pane = open(beside), why = $('[data-well-why]', form);
    let offer = game.well && !game.well.chosen ? {room: game.well.room, words: [], why: 'home'} : null, asked = '', timer = 0, request = null;
    const picked = () => form.elements.well_place?.value || '';
    const words = () => {
      const data = new FormData();
      for (const key of ['title', 'summary', 'learning_objective', 'language_focus']) data.set(key, (form.elements[key]?.value || '').slice(0, 600));
      for (const box of $$('input[name="categories"]:checked', form)) data.append('categories', box.value);
      if (form.dataset.gameId) data.set('game_id', form.dataset.gameId);
      return data;
    };
    const written = data => [...data].map(pair => pair.join('=')).join('\n');
    function reason() {
      if (!offer) return text('We match the words you write above to a room.');
      const match = text('Best match: {room}', {room: named(rooms.get(offer.room))});
      const because = offer.why === 'words' ? text('Because you wrote: {words}', {words: offer.words.join(', ')})
        : offer.why === 'subject' ? text('Because of its category. Write more about your game for a closer match.')
        : offer.why === 'home' ? text('Your game lives here now.') : text('This room has space. Write more about your game for a closer match.');
      return match + ' · ' + because;
    }
    function paint() {
      const window_ = WINDOWS.includes(form.elements.creation_type?.value || 'game');
      $('[data-well-none]', form).hidden = window_;
      beside.hidden = !window_;
      $$('.well-auto, .well-pick', form).forEach(el => { el.hidden = !window_; });
      if (!window_) return;
      const line = reason();
      if (why.textContent !== line) { why.textContent = line; delete why.dataset.t; }
      pane.move(picked() || offer?.room || kit.rooms[0].id);
      pane.show({title: form.elements.title.value.trim() || text('Your next great classroom game'), slug: 'preview',
        categories: slugs($$('input[name="categories"]:checked', form).map(box => box.value))});
    }
    async function ask() {
      request?.abort();
      const data = words(), key = written(data);
      if (key === asked || !form.isConnected) return;
      request = new AbortController();
      try {
        const response = await fetch(base + '/dashboard/well-room', {method: 'POST', body: data, credentials: 'same-origin',
          signal: request.signal, headers: {Accept: 'application/json', 'X-CSRF-Token': getState().csrf}});
        if (!response.ok) throw new Error('unavailable');
        const next = await response.json();
        if (!rooms.has(next.room)) return;
        asked = key;
        offer = next;
        paint();
      } catch { /* The room is matched again when the game is saved. */ }
    }
    const later = () => { clearTimeout(timer); timer = setTimeout(ask, 450); };
    form.addEventListener('input', () => { paint(); later(); });
    form.addEventListener('change', event => {
      paint();
      if (event.target.name === 'well_place' && !event.target.value) later();
      else if (event.target.name === 'categories') later();
    });
    stops.push(() => { clearTimeout(timer); request?.abort(); });
    $('[data-well-note]', beside).innerHTML = T(game.well?.picture_url ? 'This is the picture from inside your game.'
      : 'After you publish, we take a picture from inside your game for this window.');
    pane.setPicture(game.well?.picture_url);
    paint();
    if (form.elements.title.value.trim()) later();
    form.wellPaint = paint;
    if (game.id) follow(beside, pane, game);
  }

  // Ask the site how far the game is, until it stands in its window.
  function follow(root, pane, game) {
    const list = $('[data-well-journey]', root);
    if (!list) return;
    const link = $('[data-well-link]', list), retry = $('[data-well-retry]', list), title = $('[data-well-title]', root);
    let timer = 0, turns = 0, stopped = false, last = null;
    const ask = async () => {
      try {
        const response = await fetch(`${base}/dashboard/games/${list.dataset.wellJourney}/well`, {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}});
        if (!response.ok) throw new Error('unavailable');
        last = await response.json();
      } catch { /* Keep what is shown and ask again. */ }
      if (stopped || !root.isConnected) return;
      paint();
      if (last?.step === 'here' || last?.step === 'elsewhere' || last?.step === 'private') return;
      if (++turns < 90) timer = setTimeout(ask, turns < 45 ? 4000 : 15000);
    };
    const said = {queued: 'Waiting for its turn. This usually takes a minute or two.', processing: 'Taking the picture now.',
      again: 'The first picture did not work. We will try again in a few minutes. Check that your game starts with one press.',
      failed: 'We could not take a picture. Check that your game starts with one press and without signing in, then try again.',
      unavailable: 'Pictures are paused for now. Your game gets its window as soon as they start again.', check: 'A moderator will look at your picture first.'};
    function paint() {
      if (!last || !rooms.has(last.room)) return;
      const elsewhere = last.step === 'elsewhere', here = last.step === 'here';
      if (root.matches('[data-well-panel]')) {
        root.hidden = elsewhere;
        pane.move(last.room);
      }
      list.hidden = elsewhere;
      if (elsewhere) return;
      const reached = {private: 0, review: 0, picture: 1, here: 3}[last.step] || 0;
      $$('[data-well-step]', list).forEach((step, i) => { step.dataset.done = String(i < reached); step.dataset.now = String(i === reached); });
      $('[data-well-picture]', list).innerHTML = last.step === 'picture' ? T(said[last.picture] || said.queued) : '';
      $('[data-well-here]', list).textContent = text('In its window: {room}', {room: named(rooms.get(last.room))});
      $('[data-well-step="published"] span', list).innerHTML = T(last.step === 'private' ? 'Publish your game to give it a window in the Game Well.'
        : last.step === 'review' ? 'A moderator looks at this game first. Then it gets its window.' : 'Published');
      retry.hidden = last.step !== 'picture' || !['again', 'failed'].includes(last.picture);
      link.hidden = !here;
      if (here) link.href = `${base}${last.url}&lang=${getLanguage()}`;
      if (title) title.innerHTML = T(here ? 'Your game is in the Game Well' : 'On its way to the Game Well');
      pane.show({fresh: last.new});
      pane.setPicture(last.picture_url);
      const note = $('[data-well-note]', root);
      if (last.picture_url && note) note.innerHTML = T('This is the picture from inside your game.');
    }
    retry.addEventListener('click', async () => {
      retry.disabled = true;
      try {
        await refreshState();
        await fetch(`${base}/dashboard/games/${list.dataset.wellJourney}/screenshot`, {method: 'POST', credentials: 'same-origin', headers: {Accept: 'application/json', 'X-CSRF-Token': getState().csrf}});
        clearTimeout(timer); turns = 0;
        await ask();
      } finally { retry.disabled = false; }
    });
    root.wellPaint = paint;
    stops.push(() => { stopped = true; clearTimeout(timer); });
    ask();
  }

  function applyLanguage() {
    $$('[data-well-name]').forEach(el => { const place = rooms.get(el.dataset.wellName) || corridors.get(el.dataset.wellName); if (place) el.textContent = named(place); });
    $$('[data-form="publish"], [data-well-panel], [data-well-preview]').forEach(el => el.wellPaint?.());
    $$('a[data-well-portal]').forEach(el => { const to = new URL(el.href); to.searchParams.set('lang', getLanguage()); el.href = to; });
  }
  return {fields, preview, journey, findLink, cardLink, attach, applyLanguage};
};
