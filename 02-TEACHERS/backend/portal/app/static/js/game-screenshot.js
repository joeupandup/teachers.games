/* Optional uploaded image preview. No browser, tab or screen-sharing prompts. */
(() => {
  'use strict';
  const editor = document.querySelector('[data-screenshot-editor]');
  if (!editor) return;
  const input = editor.querySelector('[data-screenshot-file]');
  const preview = editor.querySelector('[data-screenshot-preview]');
  const status = editor.querySelector('[data-screenshot-status]');
  const savedSource = preview.getAttribute('src');
  let previewURL;
  function clearURL() { if (previewURL) URL.revokeObjectURL(previewURL); previewURL = null; }
  input.addEventListener('change', () => {
    const file = input.files[0];
    input.setCustomValidity('');
    if (!file) {
      clearURL();
      const source = preview.dataset.savedScreenshot || savedSource;
      if (source) { preview.src = source; preview.hidden = false; }
      else { preview.removeAttribute('src'); preview.hidden = true; }
      status.textContent = '';
      return;
    }
    if (file.size > 2 * 1024 * 1024 || !['image/png','image/jpeg','image/webp','image/gif'].includes(file.type)) {
      status.textContent = window.cbgI18n.t("js.thumb.fileType");
      input.setCustomValidity(status.textContent);
      return;
    }
    clearURL();
    previewURL = URL.createObjectURL(file);
    preview.src = previewURL;
    preview.hidden = false;
    status.textContent = window.cbgI18n.t("js.thumb.selected");
  });
  window.addEventListener('pagehide', clearURL);
})();
