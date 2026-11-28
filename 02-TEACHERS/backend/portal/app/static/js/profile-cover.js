/* Classroom covers use plain text or a locally previewed, server-decoded photo. */
(() => {
  'use strict';
  const editor = document.querySelector('[data-cover-editor]');
  if (!editor) return;
  const form = editor.closest('form');
  const input = document.getElementById('cover-photo');
  const text = document.getElementById('cover-text');
  const photo = editor.querySelector('[data-cover-photo]');
  const message = editor.querySelector('[data-cover-message]');
  const preview = editor.querySelector('[data-cover-preview]');
  const chalk = editor.querySelector('.board-chalk');
  const error = document.getElementById('cover-error');
  const original = photo.getAttribute('src') || '';
  const create = editor.querySelector('[data-create-board]');
  const status = editor.querySelector('[data-cover-status]');
  let objectURL;
  const revoke = () => { if (objectURL) URL.revokeObjectURL(objectURL); objectURL = undefined; };
  function refresh() {
    revoke();
    error.textContent = '';
    input.setCustomValidity('');
    const action = form.elements.cover_action.value;
    let showPhoto = action === 'photo' || (action === 'keep' && editor.dataset.currentMode === 'photo');
    if (original) photo.src = original;
    if (action === 'upload') {
      const file = input.files[0];
      if (file && (file.size > 5 * 1024 * 1024 || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type))) {
        error.textContent = window.cbgI18n.t("js.cover.fileType");
        input.setCustomValidity(error.textContent);
      } else if (file) {
        objectURL = URL.createObjectURL(file);
        photo.src = objectURL;
        showPhoto = true;
      }
    }
    message.textContent = text.value.trim() || window.cbgI18n.t("js.cover.defaultText");
    photo.hidden = !showPhoto;
    message.hidden = showPhoto;
    chalk.hidden = showPhoto;
    preview.classList.toggle('creator-cover-photo', showPhoto);
    preview.classList.toggle('creator-cover-board', !showPhoto);
    document.getElementById('cover-count').textContent = window.cbgI18n.t("profile.cover.charCount", {count: Array.from(text.value).length});
    text.setCustomValidity(text.value.trim().split(/\r?\n/).length > 5 ? window.cbgI18n.t("js.cover.fiveLines") : '');
  }
  create.hidden = false;
  create.addEventListener('click', () => {
    form.querySelector('[name="cover_action"][value="board"]').checked = true;
    refresh();
    status.textContent = window.cbgI18n.t("js.cover.boardReady");
  });
  input.addEventListener('change', () => {
    if (input.files.length) form.querySelector('[name="cover_action"][value="upload"]').checked = true;
    refresh();
  });
  text.addEventListener('input', refresh);
  editor.querySelectorAll('[name="cover_action"]').forEach(radio => radio.addEventListener('change', refresh));
  form.addEventListener('submit', () => { if (form.elements.cover_action.value !== 'upload') input.disabled = true; });
  window.addEventListener('pagehide', revoke);
  refresh();
})();
