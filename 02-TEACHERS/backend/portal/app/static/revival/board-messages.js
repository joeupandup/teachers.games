/* Board messages (the owner's names, 7 Nov 2026): the board's side of a cartridge-ready game.
   A game frame (always sandboxed, so its origin is "null") says hello; the board answers with the cartridge the
   teacher chose, or "none" so the game plays its own words at once. It is passive: a frame that never says hello
   gets nothing, so today's games see no change. Nothing a game sends is ever drawn as markup, and the board never
   sends ids, tokens, account data or team names: only the cartridge's own words and how it is shown.
   The cartridge goes only to the page the board opened. attach() makes a key and address() puts it in the frame's
   address as its #fragment (a fragment never reaches a server); the helper sends it back in its hello. A reload
   keeps the address, so "Play again" keeps the cartridge, but a link to another page (another teacher's game
   loaded in the same frame) has no key and gets "none". */
'use strict';
(() => {
  const V = 1, MAX_IN = 2048, PER_SECOND = 30, PER_FRAME = 600, PER_LOAD = 3;
  const MISSING = new Set(['cards', 'pictures', 'meanings', 'sentences', 'gaps', 'questions']);
  const links = new Set();
  const plain = value => value !== null && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype;
  // 128 random bits: a page in the frame can't guess it in the few hellos it is answered.
  function newKey() {
    try { return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join(''); }
    catch { return ''; }
  }

  function answer(link, board) {
    const session = {mode: link.mode, ui: link.ui};
    // No key (no crypto) means no cartridge for anyone, never one for every hello.
    const keyed = link.key !== '' && board === link.key;
    link.frame.contentWindow?.postMessage(link.cartridge && keyed ? {classboard: V, type: 'cartridge', cartridge: link.cartridge, session}
      : {classboard: V, type: 'none', session}, '*');
  }
  function receive(link, event) {
    if (event.origin !== 'null') return;
    const now = Date.now();
    if (now - link.second >= 1000) { link.second = now; link.count = 0; }
    if (++link.count > PER_SECOND || ++link.total > PER_FRAME) return;
    const data = event.data;
    if (!plain(data) || data.classboard !== V || (data.type !== 'hello' && data.type !== 'ready')) return;
    // Measure before stringify. One huge string field must not be copied into a second string first.
    let size = 2;
    const pending = [data];
    while (pending.length) {
      const item = pending.pop();
      if (typeof item === 'string') size += item.length;
      else if (Array.isArray(item)) { size += 2; for (const part of item) pending.push(part); }
      else if (plain(item)) {
        size += 2;
        for (const key of Object.keys(item)) { size += key.length + 3; pending.push(item[key]); }
      } else size += 8;
      if (size > MAX_IN) break;
    }
    if (size > MAX_IN) return;
    try { size = JSON.stringify(data).length; } catch { return; }
    if (size > MAX_IN) return;
    if (data.type === 'hello') {
      if (!Array.isArray(data.accepts) || !data.accepts.includes(V) || link.answers >= PER_LOAD) return;
      // Counted before it is sent, so the game's 'ready' always finds its answer.
      link.answers++; link.owed = Math.min(link.owed + 1, PER_LOAD);
      answer(link, data.board);
      return;
    }
    // A 'ready' is heard only as the reply to an answer, once per answer (a page load is answered at most PER_LOAD
    // times), plus one fits:false after a fits:true for the link's life (a part of the game that set up late and
    // turned the cartridge down). A game that says it more often is not heard; the page shows its notice once per
    // play sheet (app.js ownWords). None of this restarts on a load: the frame's load event can come after the
    // answer to that page's own hello, and after its first 'ready'.
    const fits = data.fits !== false;
    if (link.owed > 0) { link.owed--; if (fits) link.took = true; }
    else if (!fits && link.took && !link.corrected) link.corrected = true;
    else return;
    if (typeof link.onReady === 'function') link.onReady(fits ? {fits: true, own: data.own === true} : {fits: false, missing: MISSING.has(data.missing) ? data.missing : ''});
  }
  addEventListener('message', event => {
    for (const link of links) {
      if (!link.frame.isConnected) { links.delete(link); continue; }
      if (event.source && event.source === link.frame.contentWindow) { receive(link, event); return; }
    }
  });
  // The same rule as the server's cartridge_ready.fits: why a cartridge (its summary) cannot play in a game.
  function fits(spec, summary) {
    const s = summary || {}, need = spec || {};
    if ((s.cards || 0) < (need.cards || 0)) return {kind: 'cards', count: need.cards};
    if (need.pictures && (s.cards_with_emoji || 0) < (need.cards || 0)) return {kind: 'pictures', count: need.cards};
    if (need.meanings && (s.cards_with_meaning || 0) < (need.cards || 0)) return {kind: 'meanings', count: need.cards};
    // Pictures and meanings: the words that have both (an older summary has only the two separate counts).
    const both = s.cards_with_both ?? Math.min(s.cards_with_emoji || 0, s.cards_with_meaning || 0);
    if (need.pictures && need.meanings && both < (need.cards || 0)) return {kind: 'both', count: need.cards};
    if ((s.sentences || 0) < (need.sentences || 0)) return {kind: 'sentences', count: need.sentences};
    if ((s.gap_sentences || 0) < (need.gaps || 0)) return {kind: 'gaps', count: need.gaps};
    if ((s.questions || 0) < (need.questions || 0)) return {kind: 'questions', count: need.questions};
    return null;
  }
  globalThis.CBGBoardMessages = {
    fits,
    attach(frame, {cartridge = null, mode = 'sheet', ui = 'en', onReady = null} = {}) {
      const link = {frame, cartridge: plain(cartridge) ? cartridge : null, mode: String(mode), ui: String(ui), onReady,
        key: newKey(), answers: 0, owed: 0, took: false, corrected: false, second: 0, count: 0, total: 0};
      // Every page the frame loads may say hello again (a game that reloads itself).
      const rearm = () => { link.answers = 0; };
      frame.addEventListener('load', rearm);
      links.add(link);
      return {
        detach() { links.delete(link); frame.removeEventListener?.('load', rearm); },
        // The frame's address with the board's key as its fragment, replacing any fragment it had: set it as the
        // frame's src after attach().
        address(url) {
          const text = String(url ?? '');
          if (!text) return text;
          const cut = text.indexOf('#');
          return (cut < 0 ? text : text.slice(0, cut)) + '#classboard=' + link.key;
        },
      };
    },
  };
})();
