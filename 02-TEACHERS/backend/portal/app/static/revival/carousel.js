/* The Game carousel and the Class Cup (the owner's names, 6 Nov 2026).
   The owner's selection of games (debranded, chosen by an admin: the "carousel" resource) is played in
   a row on the board as one team match: teams are set once, the
   carousel spins to pick the next game, every round adds to the same scores, the final round can count
   double, and a cup finale ends the lesson. Points come from the teacher tapping a team.
   Everything lives in this board's browser for 12 hours: no pupil data is stored or sent, and nothing
   new reaches the server. Teacher text is always escaped; inline styles are set through the CSSOM. */
'use strict';
window.CBGCarousel = function (ui) {
  const {T, text, esc, icon, gameCover, url, api, base, A, getLanguage, recordActivity, toast, playGate} = ui;
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const SAVE_KEY = 'cbg-class-cup', SETUP_KEY = 'cbg-class-cup-setup', BEST_KEY = 'cbg-class-cup-best', KEEP_MS = 12 * 3600e3;
  // Colour and shape together, so pupils who can't tell the colours apart can still follow their team.
  const TEAMS = [['Red team', 'star'], ['Blue team', 'circle'], ['Green team', 'triangle'], ['Yellow team', 'square'], ['Purple team', 'diamond'], ['Orange team', 'heart']];
  const SHAPES = {
    star: '<path d="M12 2.6l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17l-5.7 3.1 1.2-6.4-4.7-4.4 6.4-.8z"/>',
    circle: '<circle cx="12" cy="12" r="8.6"/>', triangle: '<path d="M12 3.2 21.4 20H2.6z"/>',
    square: '<rect x="3.6" y="3.6" width="16.8" height="16.8" rx="2.4"/>', diamond: '<path d="M12 2.4 21.6 12 12 21.6 2.4 12z"/>',
    heart: '<path d="M12 20.6S3.6 15.2 3.6 9.4a4.4 4.4 0 0 1 8.4-2 4.4 4.4 0 0 1 8.4 2c0 5.8-8.4 11.2-8.4 11.2z"/>',
  };
  const MINUTES = [10, 15, 20, 30];
  const TEAM_CHOICES = [['class', 'Whole class'], ['teacher', 'Class v teacher'], ['2', '2'], ['3', '3'], ['4', '4'], ['5', '5'], ['6', '6']];
  const clean = (value, limit = 80) => String(value ?? '').replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, limit);
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const random = n => crypto.getRandomValues(new Uint32Array(1))[0] % n;
  const shape = name => `<svg class="cup-shape" viewBox="0 0 24 24" aria-hidden="true">${SHAPES[name] || SHAPES.circle}</svg>`;
  const view = () => document.body.dataset.view;
  let lesson = null, cup = null, tick = 0, roundEnds = 0, noteTimer = 0, spinning = false, confirming = false;

  function store(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} }
  function stored(key) { try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch { return null; } }
  function forget(key) { try { localStorage.removeItem(key); } catch {} }

  const game = slug => lesson.games.find(item => item.slug === slug);
  const teamName = team => text(team.name);
  const isFinal = () => cup && cup.round >= cup.games.length;
  const worth = () => (isFinal() && cup.double ? 2 : 1);
  const left = () => (cup.phase === 'paused' ? cup.left : Math.max(0, (roundEnds - performance.now()) / 1000));
  const clock = seconds => { const s = Math.ceil(seconds); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  const remaining = () => cup.games.filter(slug => !cup.played.includes(slug));

  // ----- the page ---------------------------------------------------------------------------------
  async function page() {
    const data = await api('carousel');
    const playable = data.games.filter(item => !item.external);
    lesson = {title: text('Game Party'), games: playable, away: data.games.length - playable.length,
      key: playable.map(item => item.slug).join(',')};
    cup = null; confirming = false; clearInterval(tick);
    const saved = resumable();
    return `<section class="section cup-page" aria-labelledby="cup-title"><div class="wrap">
      <div class="cup-head"><div><div class="kicker">${icon('trophy')}${T('Game carousel')}</div><h1 id="cup-title">${T('Game Party')}</h1></div></div>
      <div class="cup-shell" id="cup-shell">${lesson.games.length < 2 ? tooFew() : saved ? resumeCard(saved) : setupSheet()}</div></div></section>`;
  }

  function tooFew() {
    return `<div class="cup-card"><h2>${T('A Game Party needs at least 2 games that play on this site.')}</h2><a data-nav class="btn btn-primary" href="${esc(url('games'))}">${T('Explore all games')}</a></div>`;
  }

  // ----- before you start -------------------------------------------------------------------------
  function setupSheet() {
    const last = stored(SETUP_KEY) || {};
    const known = (Array.isArray(last.games) ? last.games : []).filter(slug => game(slug));
    const chosen = new Set(known.length >= 2 ? known : lesson.games.slice(0, 6).map(item => item.slug));
    const teams = TEAM_CHOICES.some(([value]) => value === last.teams) ? last.teams : '4';
    const minutes = MINUTES.includes(last.minutes) ? last.minutes : 20;
    const order = last.order === 'order' ? 'order' : 'spin';
    const radio = (name, value, label, on) => `<label class="cup-pick"><input type="radio" name="${name}" value="${esc(value)}"${on ? ' checked' : ''}><span>${label}</span></label>`;
    return `<form class="cup-setup" data-cup-form aria-labelledby="cup-setup-title" novalidate>
      <h2 id="cup-setup-title">${T('Before you start')}</h2>
      <fieldset class="cup-row"><legend>${T('Games for this Game Party')}</legend><div class="cup-games">${lesson.games.map(item => `<label class="cup-game"><input type="checkbox" name="game" value="${esc(item.slug)}"${chosen.has(item.slug) ? ' checked' : ''}>${picture(item)}<span>${esc(item.title)}</span></label>`).join('')}</div></fieldset>
      <fieldset class="cup-row"><legend>${T('Teams')}</legend><div class="cup-picks">${TEAM_CHOICES.map(([value, label]) => radio('teams', value, /^\d$/.test(label) ? esc(label) : T(label), value === teams)).join('')}</div></fieldset>
      <fieldset class="cup-row"><legend>${T('Time for games')}</legend><div class="cup-picks">${MINUTES.map(value => radio('minutes', String(value), T('{count} min', {count: value}), value === minutes)).join('')}</div><output class="cup-split" id="cup-split"></output></fieldset>
      <div class="cup-row cup-options"><div class="cup-picks">${radio('order', 'spin', T('Spin the games'), order === 'spin')}${radio('order', 'order', T('In order'), order === 'order')}</div>
        <label class="cup-check"><input type="checkbox" name="double"${last.double === false ? '' : ' checked'}><span>${T('Final round counts double')}</span></label></div>
      ${lesson.away ? `<p class="cup-note-line">${T('{count} games open on their creators’ websites and were left out.', {count: lesson.away})}</p>` : ''}
      <p class="cup-error" id="cup-error" role="alert" hidden></p>
      <button type="submit" class="btn btn-primary cup-start">${icon('play')}${T('Start on the board')}</button></form>`;
  }

  function picture(item) {
    return gameCover(item, 'cup-cover', 'loading="lazy" width="320" height="180"');
  }

  function showSplit(form) {
    const count = $$('input[name=game]:checked', form).length, minutes = Number(form.elements.minutes.value);
    const each = count ? new Intl.NumberFormat(getLanguage(), {maximumFractionDigits: 1}).format(Math.round(minutes / count * 2) / 2) : 0;
    $('#cup-split').innerHTML = count >= 2 ? T('{games} games · about {minutes} min each', {games: count, minutes: each}) : '';
  }

  function start(form) {
    const picked = $$('input[name=game]:checked', form).map(input => input.value).filter(slug => game(slug));
    if (picked.length < 2) {
      const error = $('#cup-error'); error.innerHTML = T('Pick at least 2 games.'); error.hidden = false; return;
    }
    const teams = form.elements.teams.value, minutes = Number(form.elements.minutes.value) || 20;
    const setup = {games: picked, teams, minutes, order: form.elements.order.value === 'order' ? 'order' : 'spin', double: form.elements.double.checked};
    store(SETUP_KEY, setup);
    // Full screen needs the tap itself, so it is asked for first.
    $('#cup-shell').requestFullscreen?.().catch(() => {});
    begin(setup);
  }

  function begin(setup) {
    const mode = setup.teams === 'class' ? 'class' : setup.teams === 'teacher' ? 'teacher' : 'teams';
    const teams = mode === 'class' ? [{name: 'Our class', shape: 'star', colour: 0}]
      : mode === 'teacher' ? [{name: 'The class', shape: 'star', colour: 1}, {name: 'The teacher', shape: 'circle', colour: 0}]
      : TEAMS.slice(0, Math.min(6, Math.max(2, Number(setup.teams) || 4))).map(([name, mark], colour) => ({name, shape: mark, colour}));
    cup = {v: 1, key: lesson.key, title: lesson.title, games: setup.games.slice(0, 20), mode, double: setup.double && mode !== 'class',
      order: setup.order, perRound: Math.max(60, Math.round(setup.minutes * 60 / setup.games.length)), round: 1, played: [],
      current: null, phase: 'spin', left: 0, teams: teams.map(team => ({...team, score: 0})), roundPoints: teams.map(() => 0), log: [],
      best: Number(stored(BEST_KEY)?.[lesson.key]) || 0, savedAt: Date.now()};
    nextRound();
  }

  // ----- carrying on after a reload ---------------------------------------------------------------
  function resumable() {
    const saved = stored(SAVE_KEY);
    if (!saved || saved.v !== 1 || saved.key !== lesson.key || saved.phase === 'finale' || Date.now() - saved.savedAt > KEEP_MS) return null;
    if (!Array.isArray(saved.teams) || !Array.isArray(saved.games) || !saved.games.every(slug => game(slug))) return null;
    return saved;
  }
  function resumeCard(saved) {
    return `<div class="cup-card cup-resume"><h2>${T('Carry on where you left off?')}</h2>
      <p>${T('Round {number} of {total}', {number: saved.round, total: saved.games.length})} · ${saved.teams.map(team => `${esc(text(team.name))} ${Number(team.score) || 0}`).join(' · ')}</p>
      <div class="row"><button type="button" class="btn btn-primary" data-cup="resume">${icon('play')}${T('Carry on')}</button><button type="button" class="btn btn-outline" data-cup="restart">${T('Start again')}</button></div></div>`;
  }
  function save() { if (cup) { cup.savedAt = Date.now(); if (cup.phase === 'play') cup.left = left(); store(SAVE_KEY, cup); } }

  // ----- rounds -----------------------------------------------------------------------------------
  function nextRound() {
    const open = remaining();
    if (!open.length) return finale();
    cup.current = null;
    // The final round and the "In order" choice need no spin.
    if (cup.order === 'order' || open.length === 1) { cup.current = open[0]; cup.phase = 'ready'; } else cup.phase = 'spin';
    save(); draw();
  }

  async function spin() {
    if (spinning || cup.phase !== 'spin') return;
    const open = remaining(), pick = open[random(open.length)], strip = $('.reel-strip'), windowBox = $('.reel-window');
    spinning = true;
    const target = $$('.reel-tile', strip).filter(tile => tile.dataset.slug === pick).at(-1);
    if (strip && target && windowBox && !reduced()) {
      const box = windowBox.getBoundingClientRect(), at = target.getBoundingClientRect(), from = strip.getBoundingClientRect();
      const distance = at.left - from.left + at.width / 2 - (box.left - from.left + box.width / 2);
      $('.cup-spin')?.setAttribute('disabled', '');
      await strip.animate([{transform: 'translateX(0)'}, {transform: `translateX(${-distance}px)`}],
        {duration: 2600, easing: 'cubic-bezier(.08,.6,.12,1)', fill: 'forwards'}).finished.catch(() => {});
    }
    spinning = false;
    if (!cup || cup.phase !== 'spin') return;
    cup.current = pick; cup.phase = 'ready'; save(); draw();
    $('.cup-go')?.focus();
  }

  function go() {
    if (cup.phase !== 'ready' || !cup.current) return;
    cup.phase = 'play'; cup.left = cup.perRound; cup.roundLength = cup.perRound; cup.roundPoints = cup.teams.map(() => 0); roundEnds = performance.now() + cup.perRound * 1000;
    save(); draw(); loadFrame(cup.current); runClock();
  }

  // Same trusted path as a game page: the play page chooses the sandboxed player frame.
  async function loadFrame(slug) {
    const item = game(slug);
    try {
      const response = await fetch(base + '/games/' + encodeURIComponent(slug) + '/play?lang=' + getLanguage(), {credentials: 'same-origin', headers: {'X-Classboard-Form': '1'}});
      if (response.status === 401) {
        // The teacher's sign-in ended during the Cup: the carousel games are for signed-in teachers.
        if (cup && cup.current === slug && $('#cup-frame')) {
          $('#cup-frame').innerHTML = playGate(item || {slug}, 'frame');
          $('#cup-frame .play-gate .btn-primary')?.focus();
        }
        return;
      }
      if (!response.ok) throw Error('The game could not be opened.');
      const source = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('#player-wrap iframe');
      if (!source) throw Error('The game could not be opened.');
      if (!cup || cup.current !== slug || !['play', 'paused'].includes(cup.phase) || !$('#cup-frame')) return;
      const frame = document.createElement('iframe');
      // D101: a game on our servers may use its own Submit buttons; a page from another site keeps the stricter box.
      // The play page's frame decides, and only these two boxes exist.
      const hostedBox = 'allow-scripts allow-pointer-lock allow-forms', otherSiteBox = 'allow-scripts allow-pointer-lock';
      frame.title = item.title; frame.sandbox = source.getAttribute('sandbox') === hostedBox ? hostedBox : otherSiteBox; frame.allow = 'fullscreen'; frame.referrerPolicy = 'no-referrer';
      frame.src = source.getAttribute('data-src') || source.getAttribute('src');
      $('#cup-frame').replaceChildren(frame);
      void recordActivity({...item, status: 'published'}, 'play_start');
    } catch (error) { toast(error.message); }
  }

  function runClock() { clearInterval(tick); tick = setInterval(onTick, 250); onTick(); }
  function onTick() {
    if (!cup || view() !== 'class-cup') { clearInterval(tick); return; }
    if (cup.phase !== 'play') return;
    const seconds = left();
    paintClock(seconds);
    if (seconds <= 0) timesUp();
  }
  function paintClock(seconds) {
    const button = $('.cup-timer'); if (!button) return;
    $('.cup-time', button).textContent = clock(seconds);
    button.style.setProperty('--done', String(1 - seconds / Math.max(1, cup.roundLength || cup.perRound)));
    button.classList.toggle('is-ending', seconds <= 30);
  }

  function pause() {
    if (cup.phase === 'play') { cup.left = left(); cup.phase = 'paused'; clearInterval(tick); }
    else if (cup.phase === 'paused') { cup.phase = 'play'; roundEnds = performance.now() + cup.left * 1000; runClock(); }
    else return;
    save(); paintBar();
    const curtain = $('#cup-curtain'); if (curtain) curtain.hidden = cup.phase !== 'paused';
    (cup.phase === 'paused' ? $('[data-cup="pause-carry"]') : $('[data-cup="pause"]'))?.focus();
  }

  function timesUp() {
    if (!['play', 'paused'].includes(cup.phase)) return;
    clearInterval(tick); cup.phase = 'timesup'; save();
    const curtain = $('#cup-curtain');
    if (curtain) { curtain.innerHTML = `<p class="cup-curtain-big">${T('Time’s up!')}</p>`; curtain.hidden = false; }
    paintBar();
    // A moment for last points, then the round closes.
    setTimeout(() => { if (cup?.phase === 'timesup') endRound(); }, reduced() ? 600 : 1500);
  }

  function endRound() {
    if (cup.current && !cup.played.includes(cup.current)) cup.played.push(cup.current);
    cup.round = Math.min(cup.round + 1, cup.games.length + 1);
    if (cup.played.length >= cup.games.length) return finale();
    nextRound();
  }

  function skip() {
    if (!cup || ['finale', 'setup'].includes(cup.phase) || !cup.current) return;
    clearInterval(tick);
    // The game leaves this Cup; the round number and the points already given stay.
    cup.games = cup.games.filter(slug => slug !== cup.current);
    if (cup.round > cup.games.length) cup.round = cup.games.length;
    nextRound();
  }

  function point(index) {
    if (!cup || ['finale', 'setup'].includes(cup.phase)) return;
    const team = cup.teams[index]; if (!team) return;
    const points = worth();
    team.score += points; cup.roundPoints[index] = (cup.roundPoints[index] || 0) + points; cup.log.push([index, points]);
    if (cup.log.length > 200) cup.log.shift();
    save(); paintScores();
    note(`${esc(teamName(team))} +${points}`, true);
  }
  function undo() {
    const last = cup?.log.pop(); if (!last) return;
    const [index, points] = last, team = cup.teams[index];
    team.score = Math.max(0, team.score - points); cup.roundPoints[index] = Math.max(0, (cup.roundPoints[index] || 0) - points);
    save(); paintScores(); note(`${T('Undo')} · ${esc(teamName(team))} −${points}`, false);
  }
  // The note lives inside the full-screen shell: the site's own messages sit outside it and would be hidden.
  function note(html, canUndo) {
    const slot = $('#cup-note'); if (!slot) return;
    slot.innerHTML = `<span>${html}</span>${canUndo ? `<button type="button" data-cup="undo">${T('Undo')}</button>` : ''}`;
    slot.hidden = false; clearTimeout(noteTimer); noteTimer = setTimeout(() => { slot.hidden = true; }, 4000);
  }

  function finale() {
    clearInterval(tick);
    cup.phase = 'finale'; cup.current = null;
    if (cup.mode === 'class') {
      const score = cup.teams[0].score, best = stored(BEST_KEY) || {};
      cup.newBest = score > (Number(best[cup.key]) || 0);
      if (cup.newBest) { best[cup.key] = score; store(BEST_KEY, best); }
    }
    forget(SAVE_KEY); draw();
    $('.cup-finale .btn-primary')?.focus();
  }

  // ----- drawing ----------------------------------------------------------------------------------
  function draw() {
    const shell = $('#cup-shell'); if (!shell || !cup) return;
    shell.classList.add('is-running');
    shell.innerHTML = `${bar()}<div class="cup-stage" id="cup-stage">${stage()}</div><div class="cup-note" id="cup-note" role="status" hidden></div>${confirming ? confirmBox() : ''}`;
    paintScores(); towersHeight();
    if (cup.phase === 'play' || cup.phase === 'paused') paintClock(left());
  }

  function bar() {
    const final = isFinal() && cup.games.length > 1;
    const round = final && cup.double ? T('Final round · points ×2') : T('Round {number} of {total}', {number: Math.min(cup.round, cup.games.length), total: cup.games.length});
    const live = ['play', 'paused', 'timesup'].includes(cup.phase);
    return `<div class="cup-bar"><b class="cup-title">${esc(cup.title)}</b>${cup.phase === 'finale' ? '' : `<span class="cup-round${final ? ' is-final' : ''}">${round}</span>`}
      <div class="cup-teams" ${A('Scores')}>${cup.teams.map((team, index) => chip(team, index)).join('')}</div>
      <div class="cup-tools">${live ? `<button type="button" class="cup-timer" data-cup="more-time" ${A('Add a minute')}><span class="cup-time">${clock(left())}</span></button>
        <button type="button" class="cup-tool" data-cup="pause">${icon(cup.phase === 'paused' ? 'play' : 'pause')}<span>${T(cup.phase === 'paused' ? 'Carry on' : 'Pause')}</span></button>
        <button type="button" class="cup-tool" data-cup="end-round">${T('End this round')}</button>` : ''}
        <details class="cup-more"><summary ${A('More')}>${icon('menu')}</summary><div class="cup-menu">
          ${cup.current && cup.phase !== 'finale' ? `<button type="button" data-cup="skip">${T('Skip this game')}</button>` : ''}
          <button type="button" data-cup="undo">${T('Undo last point')}</button>
          <button type="button" data-cup="fullscreen">${icon('expand')}${T('Fullscreen')}</button>
          ${cup.phase !== 'finale' ? `<button type="button" data-cup="end-cup">${T('End the Game Party')}</button>` : ''}</div></details></div></div>`;
  }
  function chip(team, index) {
    return `<button type="button" class="cup-chip team-${team.colour}" data-cup="point" data-team="${index}">${shape(team.shape)}<span class="cup-chip-name">${esc(teamName(team))}</span><b class="cup-chip-score">${team.score}</b></button>`;
  }
  function paintBar() {
    const old = $('.cup-bar'); if (!old || !cup) return;
    const fresh = document.createElement('div'); fresh.innerHTML = bar(); old.replaceWith(fresh.firstElementChild);
    paintScores(); if (['play', 'paused'].includes(cup.phase)) paintClock(left());
  }
  function paintScores() {
    if (!cup) return;
    const top = Math.max(...cup.teams.map(team => team.score));
    $$('.cup-chip').forEach(button => {
      const team = cup.teams[Number(button.dataset.team)]; if (!team) return;
      $('.cup-chip-score', button).textContent = String(team.score);
      button.classList.toggle('is-leading', cup.teams.length > 1 && top > 0 && team.score === top);
      button.setAttribute('aria-label', `${text('{team}: {count} points', {team: teamName(team), count: team.score})} · +${worth()}`);
    });
  }

  function stage() {
    if (cup.phase === 'play' || cup.phase === 'paused' || cup.phase === 'timesup') {
      return `<div class="cup-frame" id="cup-frame"><span class="cup-wait">${icon('play')}</span></div>
        <div class="cup-curtain" id="cup-curtain"${cup.phase === 'play' ? ' hidden' : ''}>${cup.phase === 'timesup' ? `<p class="cup-curtain-big">${T('Time’s up!')}</p>` : `<p class="cup-curtain-big">${T('Paused')}</p><button type="button" class="btn btn-primary cup-big" data-cup="pause-carry">${icon('play')}${T('Carry on')}</button>`}</div>`;
    }
    if (cup.phase === 'finale') return finaleStage();
    return `<div class="cup-between"><div class="cup-left"><p class="cup-left-title">${cup.round > 1 ? T('After round {number} of {total}', {number: cup.round - 1, total: cup.games.length}) : T('The teams')}</p>${towers(false)}</div>
      <div class="cup-right">${cup.phase === 'spin' ? reel() : readyCard()}</div></div>`;
  }

  function towers(finale) {
    const order = cup.teams.map((team, index) => ({team, index}));
    return `<div class="cup-towers${finale ? ' is-finale' : ''}">${order.map(({team, index}) => `<div class="cup-tower team-${team.colour}" data-score="${team.score}" data-rank="${rank(index)}">
      ${!finale && cup.roundPoints[index] && cup.round > 1 ? `<span class="cup-plus">+${cup.roundPoints[index]}</span>` : ''}<b class="cup-tower-score">${team.score}</b><span class="cup-tower-bar"></span><span class="cup-tower-name">${shape(team.shape)}${esc(teamName(team))}</span></div>`).join('')}</div>`;
  }
  const rank = index => cup.teams.filter(team => team.score > cup.teams[index].score).length + 1;
  function towersHeight() {
    const top = Math.max(1, ...cup.teams.map(team => team.score));
    $$('.cup-tower').forEach(tower => {
      tower.style.setProperty('--h', String(Number(tower.dataset.score) / top));
      // In the finale the towers rise from last place to first.
      tower.style.setProperty('--delay', `${(cup.teams.length - Number(tower.dataset.rank)) * .6}s`);
    });
  }

  function reel() {
    const open = remaining();
    // Enough copies of the remaining games for a long, smooth spin; the last copy holds the landing tile.
    const copies = Math.max(4, Math.ceil(24 / open.length));
    const tiles = Array.from({length: copies}, () => open).flat();
    return `<div class="cup-reel-head"><p class="cup-left-title">${T('Game carousel')}</p><p class="cup-left-count">${T('{count} games left', {count: open.length})}</p></div>
      <div class="reel" aria-hidden="true"><div class="reel-strip">${tiles.map(slug => `<span class="reel-tile" data-slug="${esc(slug)}">${picture(game(slug))}<b>${esc(game(slug).title)}</b></span>`).join('')}</div><span class="reel-window"></span></div>
      <button type="button" class="btn btn-primary cup-big cup-spin" data-cup="spin">${icon('shuffle')}${T('Spin')}</button>`;
  }
  function readyCard() {
    const item = game(cup.current), final = isFinal() && cup.games.length > 1;
    return `<div class="cup-ready">${final ? `<p class="cup-final-flag">${T(cup.double ? 'Final round · points ×2' : 'Final round')}</p>` : `<p class="cup-left-title">${T('Next game')}</p>`}
      <div class="cup-ready-tile">${picture(item)}<b>${esc(item.title)}</b>${item.summary ? `<p>${esc(item.summary)}</p>` : ''}</div>
      <button type="button" class="btn btn-primary cup-big cup-go" data-cup="go">${icon('play')}${T('Go!')}</button></div>`;
  }

  function finaleStage() {
    const top = Math.max(...cup.teams.map(team => team.score));
    const winners = cup.teams.filter(team => team.score === top);
    const list = new Intl.ListFormat(getLanguage(), {type: 'conjunction'}).format(winners.map(teamName));
    const headline = cup.mode === 'class' ? T(cup.newBest ? 'New class best!' : 'Well played!')
      : winners.length === 1 ? T('{team} wins!', {team: teamName(winners[0])}) : T('It’s a tie! {teams} share the win.', {teams: list});
    return `<div class="cup-finale"><div class="cup-left"><p class="cup-left-title">${T('Final scores')}</p>${towers(true)}</div>
      <div class="cup-right cup-winner">${trophy()}<h2>${headline}</h2>${cup.mode === 'class' ? '' : `<p>${T('Well played, everyone!')}</p>`}
        <div class="row"><button type="button" class="btn btn-primary" data-cup="again">${icon('play')}${T('Play again')}</button><button type="button" class="btn btn-outline" data-cup="setup">${T('Change set-up')}</button></div></div></div>`;
  }
  const trophy = () => `<svg class="cup-trophy" viewBox="0 0 64 64" aria-hidden="true"><path class="cup-trophy-body" d="M18 8h28v10c0 9-6 16-14 16S18 27 18 18z"/><path class="cup-trophy-handles" d="M18 12H9v4c0 6 4 10 10 10M46 12h9v4c0 6-4 10-10 10" fill="none"/><path class="cup-trophy-body" d="M28 34h8v8h-8zM20 46h24l2 10H18z"/><path class="cup-trophy-shine" d="M24 12v8"/></svg>`;

  function confirmBox() {
    return `<div class="cup-confirm" role="alertdialog" aria-labelledby="cup-confirm-title"><p id="cup-confirm-title">${T('End the Game Party now?')}</p><div class="row"><button type="button" class="btn btn-primary" data-cup="end-yes">${T('Show final scores')}</button><button type="button" class="btn btn-outline" data-cup="end-no">${T('Keep playing')}</button></div></div>`;
  }

  // ----- events -----------------------------------------------------------------------------------
  document.addEventListener('submit', event => {
    const form = event.target.closest('[data-cup-form]'); if (!form) return;
    event.preventDefault(); start(form);
  });
  document.addEventListener('change', event => {
    const form = event.target.closest('[data-cup-form]'); if (!form) return;
    $('#cup-error').hidden = true; showSplit(form);
  });
  document.addEventListener('click', async event => {
    const target = event.target.closest('[data-cup]'); if (!target || view() !== 'class-cup' || !lesson) return;
    const action = target.dataset.cup;
    if (action === 'resume') { cup = resumable(); if (!cup) return; if (cup.phase === 'play' || cup.phase === 'timesup') cup.phase = 'paused'; $('#cup-shell').requestFullscreen?.().catch(() => {}); draw(); if (cup.phase === 'paused') loadFrame(cup.current); return; }
    if (action === 'restart') { forget(SAVE_KEY); $('#cup-shell').innerHTML = setupSheet(); showSplit($('[data-cup-form]')); return; }
    if (!cup) return;
    $$('.cup-more[open]').forEach(menu => { menu.open = false; });
    switch (action) {
      case 'spin': return spin();
      case 'go': return go();
      case 'point': return point(Number(target.dataset.team));
      case 'undo': return undo();
      case 'pause': case 'pause-carry': return pause();
      case 'more-time': if (cup.phase === 'play') { roundEnds += 60000; cup.roundLength = (cup.roundLength || cup.perRound) + 60; } else if (cup.phase === 'paused') { cup.left += 60; cup.roundLength = (cup.roundLength || cup.perRound) + 60; } save(); paintClock(left()); return;
      case 'end-round': return timesUp();
      case 'skip': return skip();
      case 'fullscreen': if (document.fullscreenElement) await document.exitFullscreen(); else await $('#cup-shell')?.requestFullscreen(); return;
      case 'end-cup': confirming = true; draw(); $('[data-cup="end-no"]')?.focus(); return;
      case 'end-no': confirming = false; draw(); if (cup.phase === 'paused' || cup.phase === 'play') loadFrame(cup.current); return;
      case 'end-yes': confirming = false; return finale();
      case 'again': begin(stored(SETUP_KEY) || {games: cup.games, teams: String(cup.teams.length), minutes: 20, order: cup.order, double: cup.double}); return;
      case 'setup': forget(SAVE_KEY); cup = null; clearInterval(tick); $('#cup-shell').classList.remove('is-running'); $('#cup-shell').innerHTML = setupSheet(); showSplit($('[data-cup-form]')); return;
    }
  });
  // A hidden tab (the teacher switched to a video) pauses the round; leaving full screen does not.
  document.addEventListener('visibilitychange', () => { if (document.hidden && cup?.phase === 'play') pause(); });
  // The split line needs the form on the page first.
  new MutationObserver(() => { const form = $('[data-cup-form]'); if (form && !$('#cup-split')?.textContent) showSplit(form); })
    .observe(document.documentElement, {childList: true, subtree: true});

  return {page, get title() { return lesson?.title || ''; }};
};
