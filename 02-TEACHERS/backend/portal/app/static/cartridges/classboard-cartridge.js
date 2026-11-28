/* classboard-cartridge-helper v1 start · CC0 1.0: no rights reserved, copy, change and share freely.
 * Lets a game play a teacher's Game cartridge from ClassBoard Games, and its own words everywhere else.
 * 1. Paste this whole block inside a <script> in your game's HTML file.
 * 2. Put this line in the <head>, with what your game needs at least:
 *    <meta name="classboard-cartridge" content="version=1; cards=4; pictures=yes">
 *    (cards, sentences, gaps and questions are counts; pictures and meanings are yes or no)
 * 3. Set ClassBoardCartridge.fallback to your game's own words, in the same shape, then start your game with
 *    ClassBoardCartridge.onCartridge(function (cartridge, session, fromBoard) { ... });
 * A cartridge: {format: 'cbg-cartridge/1', title, taught_in, meanings_in, groups: [name],
 *   cards: [{word, meaning, emoji, group}], sentences: [{text (___ marks the gap), fills: [], group}],
 *   questions: [{q, answer, wrong: []}]}.
 * Return 'cards', 'pictures', 'meanings', 'sentences', 'gaps' or 'questions' from your function to refuse a
 * cartridge that does not fit: every function then starts again with your own words. Keep the game on one page:
 * a reload keeps the cartridge, another page plays its own words. */
(function () {
  'use strict';
  var V = 1, REFUSAL = /^(cards|pictures|meanings|sentences|gaps|questions)$/;
  var framed = true, board = '', tries = 0, timer = 0, handlers = [], heard = null, refused = '', told = '';
  try { framed = window.parent !== window; } catch (e) { framed = true; }
  // The board's key in this page's address, read before the game can change it: a reload keeps it, a link to
  // another page has none, so only the page the board opened gets the teacher's cartridge.
  try { board = (/[#&]classboard=([0-9a-f]{32})(?=&|$)/.exec(String(window.location.hash)) || ['', ''])[1]; } catch (e) { board = ''; }
  var api = window.ClassBoardCartridge = {
    cartridge: null, session: {}, fromBoard: false, fallback: null,
    // A game that sets up after the answer came still plays it, or its own words as they are now.
    onCartridge: function (handler) { handlers.push(handler); if (heard) play([handler]); },
    picture: function (card) {
      if (!card || !card.emoji) return '';
      try {
        var canvas = document.createElement('canvas'), pen = canvas.getContext('2d');
        canvas.width = canvas.height = 192; pen.textAlign = 'center'; pen.textBaseline = 'middle';
        pen.font = '150px "Segoe UI Emoji","Apple Color Emoji","Noto Color Emoji",sans-serif';
        pen.fillText(String(card.emoji), 96, 104);
        return canvas.toDataURL('image/png');
      } catch (e) { return ''; }
    },
    letters: function (text, lang) {
      text = String(text || '');
      try { if (window.Intl && Intl.Segmenter) return Array.from(new Intl.Segmenter(lang || undefined, {granularity: 'grapheme'}).segment(text), function (part) { return part.segment; }); } catch (e) {}
      try { return text.match(new RegExp('\\P{M}\\p{M}*', 'gu')) || []; } catch (e) { return text.split(''); }
    },
    shuffle: function (list) {
      var a = (list || []).slice(), i, j, t, r = new Uint32Array(1);
      for (i = a.length - 1; i > 0; i--) {
        if (window.crypto && crypto.getRandomValues) { crypto.getRandomValues(r); j = r[0] % (i + 1); } else { j = Math.floor(Math.random() * (i + 1)); }
        t = a[i]; a[i] = a[j]; a[j] = t;
      }
      return a;
    },
    others: function (card, count) {
      var seen = {}, same = [], rest = [], cards = (api.cartridge && api.cartridge.cards) || [], i, k;
      seen[key(card && card.word)] = 1;
      for (i = 0; i < cards.length; i++) {
        k = key(cards[i].word); if (!k || seen[k]) continue; seen[k] = 1;
        (card && card.group && cards[i].group === card.group ? same : rest).push(cards[i]);
      }
      return api.shuffle(same).concat(api.shuffle(rest)).slice(0, count || 3);
    }
  };
  function key(text) { text = String(text || ''); try { text = text.normalize('NFKC'); } catch (e) {} return text.toLowerCase().replace(/^\s+|\s+$/g, ''); }
  function post(message) { message.classboard = V; try { window.parent.postMessage(message, '*'); } catch (e) {} }
  function usable(cartridge) {
    return !!cartridge && typeof cartridge === 'object' && cartridge.format === 'cbg-cartridge/1' &&
      Object.prototype.toString.call(cartridge.cards) === '[object Array]';
  }
  // The functions get the board's cartridge until one refuses it, then the game's own words as they are now.
  function give(list) {
    var taking = !!heard.cartridge && !refused, cartridge = taking ? heard.cartridge : api.fallback, refusal = '', said, i;
    api.cartridge = cartridge; api.session = heard.session; api.fromBoard = heard.fromBoard;
    for (i = 0; i < list.length; i++) {
      said = list[i](cartridge, api.session, api.fromBoard);
      if (taking && !refusal && typeof said === 'string' && REFUSAL.test(said)) refusal = said;
    }
    return refusal;
  }
  // One refusal and every function starts again with the game's own words. The board hears once, after a function
  // has really started, and once more if a later function refused the cartridge the earlier ones took.
  function play(list) {
    var taking = !!heard.cartridge && !refused, refusal = give(list);
    if (refusal) { refused = refusal; give(handlers.slice()); }
    if (!heard.fromBoard || (told && !(refusal && told === 'took'))) return;
    post(refusal ? {type: 'ready', fits: false, missing: refusal} : taking ? {type: 'ready', fits: true} : {type: 'ready', fits: true, own: true});
    told = refusal ? 'refused' : 'took';
  }
  // The first answer is kept (the board's cartridge, its "none", or own words when nobody answers), so the game
  // never switches words under the class.
  function answered(cartridge, session, fromBoard) {
    clearInterval(timer);
    heard = {cartridge: cartridge, session: session && typeof session === 'object' ? session : {}, fromBoard: fromBoard};
    api.cartridge = cartridge || api.fallback; api.session = heard.session; api.fromBoard = fromBoard;
    if (handlers.length) play(handlers.slice());
  }
  window.addEventListener('message', function (event) {
    var data = event.data;
    if (heard || !framed || event.source !== window.parent || !data || data.classboard !== V) return;
    if (data.type === 'cartridge' && usable(data.cartridge)) answered(data.cartridge, data.session, true);
    else if (data.type === 'none') answered(null, data.session, true);
  });
  function hello() {
    if (heard) { clearInterval(timer); return; }
    if (!framed || ++tries > 5) { answered(null, {}, false); return; }
    post({type: 'hello', accepts: [V], board: board});
  }
  function begin() { timer = setInterval(hello, 250); hello(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', begin); else setTimeout(begin, 0);
})();
/* classboard-cartridge-helper v1 end */
