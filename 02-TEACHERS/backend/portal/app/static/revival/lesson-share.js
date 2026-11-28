'use strict';

(() => {
  const template = document.getElementById('lesson-share-template');
  if (!template) return;

  function openShare(opener) {
    if (document.querySelector('.lesson-share[open]')) return;
    const id = opener.dataset.lessonShare;
    if (!id) return;

    const dialog = template.content.firstElementChild.cloneNode(true);
    const control = name => dialog.querySelector(`[data-share-${name}]`);
    const close = dialog.querySelector('[data-lesson-share-close]');
    const form = control('confirm');
    const code = control('code');
    const status = control('status');
    const error = control('error');
    const linkField = control('link-field');
    const linkText = control('link-text');
    const lifetime = new AbortController();
    let current;
    let busy = false;
    let linkUnavailable = false;

    function render() {
      if (!current) return;
      const hasCode = Boolean(current.code);
      const codeAllowed = current.code_allowed;
      const canMove = hasCode && current.current_version > current.version;
      control('body').hidden = false;
      control('active').hidden = !hasCode || !codeAllowed;
      control('private').hidden = current.public_allowed;
      control('code-resting').hidden = codeAllowed || !current.public_allowed;
      control('stop').hidden = !hasCode;
      control('file').hidden = current.public_allowed !== true;
      control('link').hidden = !current.public_allowed || linkUnavailable;
      form.hidden = !codeAllowed || !current.public_allowed || (hasCode && !canMove);
      control('new').hidden = hasCode;
      control('move').hidden = !canMove;
      code.value = hasCode ? current.code.toUpperCase().match(/.{1,3}/g).join(' ') : '';
      control('version').textContent = hasCode
        ? dialog.dataset.boundLabel.replace('{version}', current.version)
        : '';
      control('move').textContent = canMove
        ? dialog.dataset.moveLabel.replace('{version}', current.current_version)
        : '';
    }

    async function request(path, fields = {}) {
      const response = await fetch(dialog.dataset.api + path, {
        method: 'POST',
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        signal: lifetime.signal,
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-CSRF-Token': dialog.dataset.csrf,
        },
        body: JSON.stringify({id, ...fields}),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        const failure = new Error(typeof data?.error === 'string' ? data.error : dialog.dataset.error);
        failure.status = response.status;
        throw failure;
      }
      return response;
    }

    async function run(action, ongoing = '') {
      if (busy) return;
      busy = true;
      const buttons = control('body').querySelectorAll('button');
      buttons.forEach(button => { button.disabled = true; });
      status.textContent = ongoing;
      error.hidden = true;
      try {
        await action();
      } catch (failure) {
        if (lifetime.signal.aborted) return;
        status.textContent = '';
        error.textContent = failure instanceof TypeError ? dialog.dataset.error : failure.message;
        error.hidden = false;
      } finally {
        busy = false;
        buttons.forEach(button => { button.disabled = false; });
        render();
      }
    }

    async function copy(input, message) {
      try {
        await navigator.clipboard.writeText(input.value);
        status.textContent = message;
      } catch {
        input.focus();
        input.select();
        status.textContent = dialog.dataset.copyManual;
      }
    }

    close.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {
      lifetime.abort();
      dialog.remove();
      if (opener.isConnected) opener.focus({preventScroll: true});
    });

    form.addEventListener('submit', event => {
      event.preventDefault();
      if (!current || !form.reportValidity()) return;
      run(async () => {
        const action = current.code ? 'move-code' : 'share';
        const response = await request(action, {
          written: form.elements.written.checked,
          no_names: form.elements.no_names.checked,
        });
        current = await response.json();
        form.reset();
        close.focus();
      });
    });

    control('copy-code').addEventListener('click', () => run(() => copy(code, dialog.dataset.codeCopied)));
    control('stop').addEventListener('click', () => run(async () => {
      await request('stop-share');
      current = {...current, code: null, version: null};
      status.textContent = dialog.dataset.shareStopped;
      close.focus();
    }));

    control('file').addEventListener('click', () => {
      if (current?.public_allowed !== true) return;
      run(async () => {
        const response = await request('file');
        const filename = response.headers.get('Content-Disposition')?.match(/filename="?([\w.-]+\.lesson\.json)"?/i)?.[1];
        const fileUrl = URL.createObjectURL(await response.blob());
        const download = document.createElement('a');
        download.href = fileUrl;
        download.download = filename || 'lesson.lesson.json';
        dialog.append(download);
        download.click();
        download.remove();
        setTimeout(() => URL.revokeObjectURL(fileUrl), 1000);
      });
    });

    control('link').addEventListener('click', () => run(async () => {
      try {
        if (linkField.hidden) {
          const response = await request('link');
          const data = await response.json();
          linkText.value = data.link;
          linkField.hidden = false;
        }
        await copy(linkText, dialog.dataset.linkCopied);
      } catch (failure) {
        if (failure.status !== 409) throw failure;
        linkUnavailable = true;
        status.textContent = dialog.dataset.linkUnavailable;
        close.focus();
      }
    }));

    document.body.append(dialog);
    dialog.showModal();
    close.focus();
    run(async () => {
      const response = await request('sharing');
      current = await response.json();
      status.textContent = '';
    }, status.textContent);
  }

  document.addEventListener('click', event => {
    const opener = event.target.closest('button[data-lesson-share]');
    if (!opener) return;
    event.preventDefault();
    openShare(opener);
  });
})();
