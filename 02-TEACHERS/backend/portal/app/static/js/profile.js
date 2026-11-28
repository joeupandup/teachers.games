(() => {
  const form = document.getElementById('profile-form');
  if (!form) return;
  const input = document.getElementById('avatar');
  const preview = document.getElementById('avatar-preview');
  const original = preview.src;
  const error = document.getElementById('avatar-error');
  const photoMode = document.getElementById('photo-mode');
  const bio = document.getElementById('bio');
  let objectURL;
  function revoke() { if (objectURL) URL.revokeObjectURL(objectURL); objectURL = undefined; }
  function refresh() {
    revoke();
    error.textContent = '';
    input.setCustomValidity('');
    const mode = form.elements.avatar_action.value;
    if (mode === 'upload') {
      const file = input.files[0];
      if (!file) { preview.src = original; return; }
      if (file.size > 2 * 1024 * 1024 || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
        error.textContent = window.cbgI18n.t("js.avatar.fileType");
        input.setCustomValidity(error.textContent);
        preview.src = original;
        return;
      }
      objectURL = URL.createObjectURL(file);
      preview.src = objectURL;
    } else if (mode === 'choose') {
      preview.src = form.querySelector('input[name="avatar_choice"]:checked').closest('label').querySelector('img').src;
    } else { preview.src = original; }
  }
  input.addEventListener('change', () => { photoMode.checked = true; refresh(); });
  form.querySelectorAll('input[name="avatar_choice"]').forEach((radio) => radio.addEventListener('change', () => {
    document.getElementById('choice-mode').checked = true; refresh();
  }));
  form.querySelectorAll('input[name="avatar_action"]').forEach((radio) => radio.addEventListener('change', refresh));
  bio.addEventListener('input', () => { document.getElementById('bio-count').textContent = window.cbgI18n.t("profile.bioCount", {count: Array.from(bio.value).length}); });
  form.addEventListener('submit', () => {
    // No file is transmitted unless the user has selected the upload action.
    if (form.elements.avatar_action.value !== 'upload') input.disabled = true;
  });
  window.addEventListener('pagehide', revoke);
})();
