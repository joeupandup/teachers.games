/* Native folder selection: keep relative paths; the website handles packaging. */
(() => {
  'use strict';
  document.querySelectorAll('[data-folder-upload]').forEach(input => {
    const area = input.closest('[data-ingest-show]');
    const status = area.querySelector('[data-folder-status]');
    const manifest = area.querySelector('[data-folder-paths]');
    const maximum = Number(input.dataset.maxBytes);
    const fileLimit = Number(input.dataset.maxFiles);
    if (!('webkitdirectory' in input)) {
      input.hidden = true;
      status.textContent = window.cbgI18n.t("js.folder.noSupport");
      return;
    }
    input.addEventListener('change', () => {
      input.setCustomValidity('');
      manifest.value = '';
      const files = Array.from(input.files || []);
      if (!files.length) { status.textContent = window.cbgI18n.t("creator.folder.none"); return; }
      const paths = files.map(file => file.webkitRelativePath);
      const size = files.reduce((total, file) => total + file.size, 0);
      let problem = '';
      if (paths.some(path => !path || !path.includes('/'))) {
        problem = window.cbgI18n.t("js.folder.noStructure");
      } else if (files.length > fileLimit) {
        problem = `Choose a folder with no more than ${fileLimit.toLocaleString()} files.`;
      } else if (files.some(file => file.size > 25 * 1024 * 1024)) {
        problem = window.cbgI18n.t("js.folder.fileTooBig");
      // The server packs the folder into one ZIP and the 50 MiB rule counts
      // that ZIP: 76 bytes plus twice the UTF-8 path per file, and 22 bytes.
      } else if (size + paths.reduce((total, path) => total + new TextEncoder().encode(path).length * 2 + 76, 22) > maximum) {
        problem = window.cbgI18n.t("js.folder.folderTooBig");
      }
      if (problem) {
        status.textContent = problem;
        input.setCustomValidity(problem);
        return;
      }
      manifest.value = JSON.stringify(paths);
      status.textContent = window.cbgI18n.t("js.folder.ready", {"name":(paths[0].split('/')[0]), "files":(files.length.toLocaleString(document.documentElement.lang)), "size_mb":((size / (1024 * 1024)).toFixed(1))});
    });
    input.form.addEventListener('submit', () => {
      if (!input.disabled && input.files.length && input.validity.valid) {
        status.textContent = window.cbgI18n.t("js.folder.uploading");
      }
    });
  });
  document.querySelectorAll('[data-age-range]').forEach(group => {
    const minimum = group.querySelector('[name=age_min]');
    const maximum = group.querySelector('[name=age_max]');
    function validate() {
      const oneMissing = Boolean(minimum.value) !== Boolean(maximum.value);
      const reversed = minimum.value !== '' && maximum.value !== '' && Number(minimum.value) > Number(maximum.value);
      maximum.setCustomValidity(oneMissing ? window.cbgI18n.t("js.age.both") : reversed ? window.cbgI18n.t("js.age.order") : '');
    }
    minimum.addEventListener('change', validate);
    maximum.addEventListener('change', validate);
    validate();
  });
})();
