'use strict';
const lessonConsumerModule = new URL('lesson-consumer-safety.mjs', document.currentScript.src).href;
window.CBGLessonPreview = function ({T, esc, A, icon, getLanguage}) {
  let opening = false;
  async function open({id, publicId, post, opener, fallback}) {
    if (opening || document.querySelector('dialog.lesson-preview')) return;
    opening = true;
    const selection = publicId ? {public_id: publicId} : {id};
    let result, consumerReady = false;
    try {
      result = await post('/preview', selection);
      if (result?.lesson) {
        const {consumerLessonErrors} = await import(lessonConsumerModule);
        consumerReady = !Object.keys(consumerLessonErrors(result.lesson)).length;
      }
    } catch { /* The normal private play handler can retry an unavailable preview. */ }
    finally { opening = false; }
    if (!opener?.isConnected) return;
    if (!result) return fallback();
    if (!result.games.length) return fallback();

    const dialog = document.createElement('dialog');
    dialog.className = 'lesson-preview';
    dialog.setAttribute('aria-labelledby', 'lesson-preview-title');
    dialog.innerHTML = `<div class="dialog-head">
      <h2 id="lesson-preview-title" dir="auto">${esc(result.lesson.title)}</h2>
      <button type="button" class="close-dialog" data-preview-close ${A('Close')}>${icon('close')}</button></div>
      <div class="lesson-preview-actions">
        ${result.games.length > 1 ? `<label>${T('Change game')} <select>${result.games.map(({title}, index) => `<option value="${index}">${esc(title)}</option>`).join('')}</select></label>` : ''}
        <button type="button" class="btn btn-outline btn-small" data-preview-full>${T('Fullscreen')}</button>
      </div>
      <p class="lesson-preview-status" role="status"></p>
      <div class="lesson-preview-screen"></div>`;

    const screen = dialog.querySelector('.lesson-preview-screen');
    const status = dialog.querySelector('.lesson-preview-status');
    let detach = () => {}, current = '';
    const unavailable = () => {
      detach();
      screen.replaceChildren();
      status.innerHTML = T('This lesson couldn’t be played in this game.');
      dialog.querySelector('select, [data-preview-close]')?.focus();
    };
    function play(index) {
      if (!consumerReady) return unavailable();
      detach();
      status.textContent = '';
      const selected = result.games[index];
      current = selected.wrapper;
      const frame = document.createElement('iframe');
      frame.title = selected.title;
      const session = {mode: 'single', ui: getLanguage() === 'ms-MY' ? 'ms' : getLanguage(), sound: true,
        voice: false, turn: selected.release.lesson.turn, think: 5, rail: 'right', length: 'whole'};
      const message = {classboard: 3, type: 'lesson', lesson: result.lesson,
        label: {title: result.lesson.title, badge: 'teachers-games'}, session};
      screen.replaceChildren(frame);
      try {
        detach = CBGLessonBridge.attach(frame, selected, {key: result.key, askCount: result.ask_count, message},
          {failure: unavailable, close: () => dialog.close()});
      } catch { unavailable(); }
    }
    dialog.querySelector('[data-preview-close]').addEventListener('click', () => dialog.close());
    dialog.querySelector('[data-preview-full]').addEventListener('click', () => dialog.requestFullscreen?.().catch(() => {}));
    dialog.querySelector('select')?.addEventListener('change', event => play(Number(event.target.value)));
    dialog.addEventListener('cancel', event => {
      if (document.activeElement === screen.firstElementChild) event.preventDefault();
    });
    const recheck = setInterval(async () => {
      if (document.hidden || !screen.firstElementChild) return;
      const wrapper = current;
      let checked;
      try { checked = await post('/preview', selection); } catch { checked = null; }
      if (!dialog.isConnected || current !== wrapper) return;
      if (checked?.key !== result.key || !checked.games.some(game => game.wrapper === wrapper)) unavailable();
    }, 120000);
    dialog.addEventListener('close', () => {
      detach();
      clearInterval(recheck);
      dialog.remove();
      if (opener?.isConnected) opener.focus();
    });
    document.body.append(dialog);
    dialog.showModal();
    play(0);
  }
  return {open};
};
