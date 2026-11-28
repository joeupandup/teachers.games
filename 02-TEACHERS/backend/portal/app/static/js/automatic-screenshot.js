/* Show server job progress. Capture runs on the website, never on this tab. */
(() => {
  'use strict';
  const editor = document.querySelector('[data-auto-screenshot-url]');
  if (!editor) return;
  const status = editor.querySelector('[data-auto-screenshot-status]');
  const retry = editor.querySelector('[data-auto-screenshot-retry]');
  const file = editor.querySelector('[data-screenshot-file]');
  const preview = editor.querySelector('[data-screenshot-preview]');
  const url = editor.dataset.autoScreenshotUrl;
  let timer, stopped = false, polls = 0;
  const messages = {
    queued: window.cbgI18n.t("js.screenshot.queued"),
    processing: window.cbgI18n.t("js.screenshot.processing"),
    failed: window.cbgI18n.t("js.screenshot.failed"),
    unavailable: window.cbgI18n.t("js.screenshot.unavailable"),
    paused: window.cbgI18n.t("js.screenshot.paused"),
  };
  async function refresh() {
    clearTimeout(timer);
    if (stopped) return;
    try {
      const response = await fetch(url, {credentials:'same-origin', cache:'no-store'});
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error();
      const result = await response.json();
      if (stopped) return;
      status.textContent = result.state === 'ready'
        ? (result.automatic ? window.cbgI18n.t("js.screenshot.autoReady") : window.cbgI18n.t("js.screenshot.chosenSaved"))
        : (messages[result.state] || messages.queued);
      retry.hidden = result.state !== 'failed';
      // Never replace an unsaved manual selection in the editor.
      if (result.state === 'ready' && result.image_url && !file.files.length) {
        preview.src = result.image_url + '?preview=' + Date.now();
        preview.dataset.savedScreenshot = preview.src;
        preview.hidden = false;
      }
      if (['queued','processing'].includes(result.state) && ++polls < 30) timer = setTimeout(refresh, 3000);
    } catch (_) {
      if (!stopped) status.textContent = window.cbgI18n.t("js.screenshot.statusUnavailable");
    }
  }
  retry.addEventListener('click', async () => {
    retry.disabled = true;
    try {
      const csrf = editor.closest('form').querySelector('[name=csrf_token]').value;
      const response = await fetch(url, {method:'POST', credentials:'same-origin', headers:{'X-CSRF-Token':csrf}});
      if (!response.ok && response.status !== 409) throw new Error();
      polls = 0;
      await refresh();
    } catch (_) { status.textContent = window.cbgI18n.t("js.screenshot.tryAgain"); }
    finally { retry.disabled = false; }
  });
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  window.addEventListener('pageshow', event => { if (event.persisted) { stopped = false; polls = 0; refresh(); } });
  refresh();
})();
