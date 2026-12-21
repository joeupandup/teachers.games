/* No address supplied by the parent is used to open a game. */
'use strict';
(() => {
  if (window.parent === window) return;
  const origin = location.origin, bridge = CBGLessonBridge;
  const entry = new URL(document.body.dataset.gameEntry, origin);
  if (entry.origin !== origin || entry.search || entry.hash) return;
  let game = null, key = null, loads = 0, announced = false, heard = bridge.budget(), pending;
  const send = message => window.parent.postMessage(message, origin);
  const relay = message => send(bridge.envelope(key, message));
  function open(mode) {
    game = document.createElement('iframe');
    game.title = 'Lesson game';
    game.setAttribute('sandbox', 'allow-scripts allow-forms');
    game.referrerPolicy = 'no-referrer';
    game.allow = mode === 'lesson' ? 'autoplay' : 'fullscreen; autoplay';
    if (mode === 'lesson') entry.hash = 'classboard=' + key;
    game.addEventListener('load', () => {
      loads++;
      heard = bridge.budget();
      announced = false;
      send({type: 'cbg:wrapper', event: 'load', key, n: loads});
      if (pending) {
        relay(pending);
        pending = null;
      }
    });
    game.src = entry.href;
    document.body.append(game);
  }
  window.addEventListener('message', event => {
    if (event.source === window.parent && event.origin === origin) {
      if (!game && bridge.launch(event.data)) {
        key = event.data.key;
        open(event.data.mode);
      } else if (game && loads && bridge.relay(event.data, key, false)) {
        const message = event.data.message;
        if (message.type === 'lesson') {
          if (announced) return;
          announced = true;
          game.focus();
        } else if (!announced) return;
        game.contentWindow.postMessage(message, '*');
      }
      return;
    }
    if (!game || event.source !== game.contentWindow || event.origin !== 'null' || !bridge.gameMessage(event.data, key) || !heard()) return;
    if (loads) relay(event.data);
    else if (event.data.type === 'hello') pending = event.data;
  });
  send({type: 'cbg:wrapper', event: 'ready'});
})();
