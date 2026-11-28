/* The classboard:3 relay used by the portal's trusted lesson preview. */
'use strict';
(() => {
  const FRAME_KEY = /^[0-9a-f]{32}(?![\s\S])/;
  const LESSON_KEY = /^l[0-9a-f]{20}(?![\s\S])/;
  const SET_ID = /^[a-z]+(?:\.[a-z-]+)?\/[a-z-]+(?![\s\S])/;
  const RED_IDS = new Set(['blocked-word', 'email', 'link']);
  const TYPES = new Set(['cbg:state', 'cbg:esc', 'cbg:close', 'cbg:navigate', 'cbg:error']);
  const LESSON_FIELDS = new Set(['format', 'format_revision', 'requires', 'ready', 'title', 'taught_in', 'meanings_in',
    'groups', 'sort_by_topic', 'read_aloud', 'cards', 'sentences', 'questions', 'true_false', 'pairs', 'sorts',
    'orders', 'values', 'opinions', 'stories', 'magnets', 'prompts']);
  const plain = value => value !== null && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype;
  const has = (value, key) => Object.hasOwn(value, key);
  const closed = (value, required, optional = []) => plain(value) && required.every(key => has(value, key))
    && Object.keys(value).every(key => required.includes(key) || optional.includes(key));
  const int = (value, min, max) => Number.isInteger(value) && min <= value && value <= max;
  const bool = value => typeof value === 'boolean';
  const list = (value, min, max, check) => Array.isArray(value) && int(value.length, min, max) && value.every(check);
  const distinct = value => new Set(value).size === value.length;
  const token = (value, pattern) => typeof value === 'string' && pattern.test(value);
  const inputString = (value, min, max) => typeof value === 'string' && int(Array.from(value).length, min, max)
    && !/[\p{Cc}\p{Cf}\p{Co}\p{Cs}]/u.test(value);

  function bounded(value, maximum) {
    let remaining = maximum;
    function visit(item, depth) {
      if (remaining < 0 || depth > 24) return false;
      if (typeof item === 'string') {
        if (item.length + 2 > remaining) return false;
        remaining -= JSON.stringify(item).length;
      } else if (item === null || bool(item) || (typeof item === 'number' && Number.isFinite(item))) {
        remaining -= JSON.stringify(item).length;
      } else if (Array.isArray(item)) {
        remaining -= Math.max(0, item.length - 1) + 2;
        if (remaining < 0) return false;
        for (const member of item) if (!visit(member, depth + 1)) return false;
      } else if (plain(item)) {
        const keys = Object.keys(item);
        remaining -= Math.max(0, keys.length - 1) + 2 + keys.length;
        if (remaining < 0) return false;
        for (const key of keys) if (!visit(key, depth + 1) || !visit(item[key], depth + 1)) return false;
      } else return false;
      return remaining >= 0;
    }
    return visit(value, 0);
  }

  function span(value, end = false) {
    return closed(value, end ? ['before', 'take', 'after', 'skipped'] : ['before', 'take', 'after'])
      && int(value.before, 0, 299) && int(value.take, 1, 40) && int(value.after, 0, 299)
      && (!end || int(value.skipped, 0, 20));
  }

  function state(value) {
    if (!closed(value, ['format', 'lesson', 'teams', 'start', 'bookmark', 'lap', 'stars', 'practise', 'asked', 'games'], ['names', 'game'])
        || value.format !== 'cbg-party/1' || !token(value.lesson, LESSON_KEY) || !int(value.teams, 1, 4)) return false;
    const team = n => int(n, 0, value.teams - 1);
    const stars = all => list(all, value.teams, value.teams, n => int(n, 0, 9999));
    if (!team(value.start) || !int(value.bookmark, 0, 299) || !int(value.lap, 1, 99) || !stars(value.stars)
        || !list(value.practise, 0, 300, n => int(n, 0, 299)) || !distinct(value.practise)
        || !int(value.asked, 0, 9999) || !int(value.games, 0, 20)
        || (has(value, 'names') && !list(value.names, 0, value.teams, n => inputString(n, 1, 20)))) return false;
    if (!has(value, 'game')) return true;
    const game = value.game;
    return closed(game, ['left', 'next', 'stars', 'warm', 'skipped', 'skippedItems', 'helped'])
      && int(game.left, 0, 40) && team(game.next) && stars(game.stars) && int(game.warm, 0, Math.min(3, game.left))
      && int(game.skipped, 0, 20) && list(game.skippedItems, game.skipped, game.skipped, n => int(n, 0, 299))
      && distinct(game.skippedItems) && int(game.helped, 0, 40);
  }

  function choices(value) {
    return closed(value, ['sound', 'voice', 'think', 'rail']) && bool(value.sound) && bool(value.voice)
      && [3, 5, 8].includes(value.think) && ['left', 'right'].includes(value.rail);
  }

  function gameMessage(value, key) {
    if (!plain(value) || !bounded(value, 2048)) return false;
    if (TYPES.has(value.type)) {
      if (value.type === 'cbg:state') return closed(value, ['type', 'onTitle']) && bool(value.onTitle);
      if (value.type === 'cbg:esc') return closed(value, ['type'], ['onTitle']) && (!has(value, 'onTitle') || bool(value.onTitle));
      if (value.type === 'cbg:error') return closed(value, ['type'], ['status']) && (!has(value, 'status') || int(value.status, 0, 599));
      return closed(value, ['type']);
    }
    if (value.type === 'hello') {
      return key !== null && closed(value, ['type', 'classboard', 'board', 'accepts']) && value.classboard === 1
        && value.board === key && list(value.accepts, 1, 2, version => version === 1 || version === 3) && distinct(value.accepts);
    }
    if (key === null || value.classboard !== 3) return false;
    const root = ['type', 'classboard'];
    if (value.type === 'hold') return closed(value, [...root, 'on']) && bool(value.on);
    if (value.type === 'playlist') return closed(value, [...root, 'go']) && ['next', 'back', 'practise'].includes(value.go);
    if (value.type === 'change-lesson') return closed(value, root);
    if (value.type === 'ready' && value.fits === true) {
      const set = token(value.set, SET_ID) && value.set.length <= 64;
      return closed(value, [...root, 'fits', 'lesson', 'play', 'set', 'deal']) && token(value.lesson, LESSON_KEY)
        && (value.play === 'turn' ? value.set === null || set : value.play === 'native' && set)
        && span(value.deal);
    }
    if (value.type === 'ready' && value.fits === false) {
      return closed(value, [...root, 'fits', 'lesson', 'reason', 'playing'], ['red'])
        && (value.lesson === null || token(value.lesson, LESSON_KEY))
        && ['unreadable', 'format', 'too-big', 'checks', 'cannot-start'].includes(value.reason)
        && (value.reason === 'cannot-start' ? value.playing === null : token(value.playing, LESSON_KEY))
        && (value.reason === 'checks' ? list(value.red, 1, RED_IDS.size, item => RED_IDS.has(item)) && distinct(value.red) : !has(value, 'red'));
    }
    if (value.type === 'progress') return closed(value, [...root, 'state'], ['choices'])
      && state(value.state) && (!has(value, 'choices') || choices(value.choices));
    if (value.type !== 'game-end' || !closed(value, [...root, 'asked', 'stars', 'points', 'winners', 'finished', 'state'], ['choices'])
        || !state(value.state) || !span(value.asked, true) || (has(value, 'choices') && !choices(value.choices))) return false;
    const {teams} = value.state;
    return list(value.stars, teams, teams, n => int(n, 0, value.asked.take))
      && (value.points === null || list(value.points, teams, teams, n => int(n, 0, 999999)))
      && (teams === 1 ? list(value.winners, 0, 0, () => false) : list(value.winners, 0, teams, n => int(n, 0, teams - 1)) && distinct(value.winners))
      && ['questions', 'finish-line', 'teacher'].includes(value.finished);
  }

  function boardMessage(value, key) {
    if (key === null || !plain(value) || value.classboard !== 3) return false;
    if (value.type === 'pause') return closed(value, ['type', 'classboard', 'on']) && bool(value.on);
    // The portal supplies lessons from its own checked preview endpoint. This relay never carries private metadata.
    if (value.type !== 'lesson' || !closed(value, ['type', 'classboard', 'lesson', 'label', 'session']) || !bounded(value, 131072)) return false;
    const {lesson, label, session} = value;
    return plain(lesson) && lesson.format === 'cbg-lesson/1' && Object.keys(lesson).every(key => LESSON_FIELDS.has(key))
      && ['cards', 'sentences', 'questions', 'groups'].every(field => Array.isArray(lesson[field]))
      && closed(label, ['title', 'badge']) && inputString(label.title, 1, 120)
      && ['teachers-games', 'ready-made', 'file', 'maths'].includes(label.badge)
      && closed(session, ['mode', 'ui', 'sound', 'voice', 'turn', 'think', 'rail', 'length'])
      && session.mode === 'single' && ['en', 'zh-TW', 'zh-Hans', 'ja', 'ko', 'ru', 'es', 'th', 'ms', 'vi'].includes(session.ui)
      && bool(session.sound) && session.voice === false && bool(session.turn) && [3, 5, 8].includes(session.think)
      && ['left', 'right'].includes(session.rail) && ['short', 'normal', 'whole'].includes(session.length);
  }

  function launch(value) {
    return closed(value, ['type', 'mode', 'key']) && value.type === 'cbg:frame-launch'
      && (value.mode === 'lesson' ? token(value.key, FRAME_KEY) : value.mode === 'plain' && value.key === null);
  }

  function relay(value, key, fromGame) {
    return closed(value, ['type', 'key', 'message']) && value.type === 'cbg:frame-relay' && value.key === key
      && (fromGame ? bounded(value, 2176) && gameMessage(value.message, key) : boardMessage(value.message, key));
  }

  function budget() {
    let second = 0, current = 0, total = 0;
    return () => {
      const now = performance.now();
      if (now - second >= 1000) { second = now; current = 0; }
      return ++current <= 30 && ++total <= 600;
    };
  }

  function envelope(key, message) { return {type: 'cbg:frame-relay', key, message}; }

  function nonce() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
  }

  function attach(frame, game, lesson, handlers = {}) {
    const key = nonce(), origin = location.origin, lessonMode = {type: 'cbg:frame-launch', mode: 'lesson', key};
    let started = false, loads = 0, sent = false, accepted = null, teams = null, heard = budget(), timer;
    const route = new URL(game.wrapper, origin);
    if (route.origin !== origin || !game.release?.lesson || !boardMessage(lesson.message, key)) throw new Error('Invalid lesson launch.');
    frame.referrerPolicy = 'no-referrer';
    frame.allow = 'autoplay';
    function receive(event) {
      if (event.origin !== origin || event.source !== frame.contentWindow || !frame.isConnected) return;
      const data = event.data;
      if (!started && closed(data, ['type', 'event']) && data.type === 'cbg:wrapper' && data.event === 'ready') {
        started = true;
        frame.contentWindow.postMessage(lessonMode, origin);
        return;
      }
      if (started && closed(data, ['type', 'event', 'key', 'n']) && data.type === 'cbg:wrapper' && data.event === 'load'
          && data.key === key && data.n === loads + 1) {
        loads = data.n;
        sent = false;
        accepted = teams = null;
        heard = budget();
        clearTimeout(timer);
        timer = setTimeout(() => handlers.failure?.(), 5000);
        return;
      }
      if (!loads || !relay(data, key, true) || !heard()) return;
      const msg = data.message;
      if (msg.type === 'hello' && !sent && msg.accepts.includes(3)) {
        sent = true;
        frame.focus();
        frame.contentWindow.postMessage(envelope(key, lesson.message), origin);
      } else if (sent && !accepted && msg.type === 'ready') {
        clearTimeout(timer);
        if (!msg.fits || msg.lesson !== lesson.key || (msg.play === 'turn') !== lesson.message.session.turn
            || msg.deal.before !== 0 || msg.deal.after !== 0 || msg.deal.take > lesson.askCount) {
          handlers.failure?.();
          return;
        }
        accepted = msg.deal;
        handlers.ready?.(msg);
      } else if (accepted && msg.type === 'cbg:error') {
        handlers.failure?.();
      } else if (accepted && msg.type === 'cbg:close') {
        handlers.close?.();
      } else if (accepted && ['progress', 'game-end'].includes(msg.type)) {
        const state = msg.state, game = state.game;
        if (state.lesson !== lesson.key || (teams !== null && state.teams !== teams)
            || state.bookmark >= lesson.askCount || state.practise.some(n => n >= lesson.askCount)
            || (game && (game.helped > accepted.take || game.stars.some(n => n > accepted.take)
              || game.skippedItems.some(n => n >= lesson.askCount)))
            || (msg.type === 'game-end' && (msg.asked.take !== accepted.take
              || msg.asked.before !== accepted.before || msg.asked.after !== accepted.after))) return;
        teams = state.teams;
        handlers.progress?.(msg);
      }
    }
    addEventListener('message', receive);
    timer = setTimeout(() => handlers.failure?.(), 8000);
    frame.src = route.href;
    return () => { removeEventListener('message', receive); clearTimeout(timer); };
  }

  globalThis.CBGLessonBridge = {launch, relay, gameMessage, boardMessage, envelope, budget, attach, token, FRAME_KEY};
})();
