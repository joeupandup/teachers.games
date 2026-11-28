'use strict';

(() => {
  const defaultError = document.querySelector('[data-library-form-error]')?.dataset.libraryFormError ??
    'The request could not be completed. Please try again.';

  function bagGames() {
    try {
      const bag = JSON.parse(localStorage.getItem('cbg-lesson-bag') || 'null');
      if (Array.isArray(bag?.games)) {
        return bag.games.filter(game => game?.members_only !== true && /^[a-z0-9-]{1,80}$/.test(game?.slug))
          .slice(0, 20).map(game => game.slug);
      }
    } catch {}
    return [];
  }

  function payload(form) {
    const data = new FormData(form);
    switch (form.dataset.libraryAction) {
      case 'listing':
        return {
          id: data.get('id'),
          rights: data.has('rights'),
          no_names: data.has('no_names'),
          ages: {min: Number(data.get('age_min')), max: Number(data.get('age_max'))},
          categories: data.getAll('categories'),
          credit: data.has('credit'),
        };
      case 'playlist': {
        const selection = data.get('lesson');
        const playlist = {
          format: 'cbg-playlist/1',
          lesson: selection === 'standard' ? {ready: 'starter.standard.questions'} : {own: selection},
          party: data.has('party'),
          length: 'normal',
        };
        const title = data.get('title')?.trim();
        if (title) playlist.title = title;
        if (data.get('games') === 'bag') {
          playlist.games = bagGames();
          if (!playlist.games.length) throw new Error(form.dataset.emptyBag);
        }
        return {playlist};
      }
      case 'review':
        return {public_id: data.get('public_id'), action: data.get('action'), reason: data.get('reason'),
                submission_id: Number(data.get('submission_id')), version: Number(data.get('version')),
                read: data.has('read')};
      case 'rights-review':
        return {request_id: Number(data.get('request_id')), action: data.get('action'), reason: data.get('reason')};
      case 'copy': {
        const fields = {public_id: data.get('public_id'), version: Number(data.get('version'))};
        if (form.hasAttribute('data-copy-selection')) fields.lines = data.getAll('lines');
        return fields;
      }
      default:
        data.delete('csrf_token');
        return Object.fromEntries(data);
    }
  }

  function hintListing(form) {
    const selected = form.elements.id.selectedOptions[0];
    form.querySelector('[data-listing-preview-title]').textContent = selected.value ? selected.text : form.dataset.emptyPreview;
    form.querySelector('[data-listing-preview-summary]').textContent = selected.dataset.summary || '';
    form.querySelector('[data-listing-review-note]').textContent = selected.dataset.reviewNote || '';
  }

  function connectListing(form) {
    try {
      const selected = sessionStorage.getItem('cbg-lesson-listing-selection');
      sessionStorage.removeItem('cbg-lesson-listing-selection');
      if ([...form.elements.id.options].some(option => option.value === selected)) form.elements.id.value = selected;
    } catch {}
    const preview = form.querySelector('[data-listing-text-preview]');
    const lines = form.querySelector('[data-listing-preview-text]');
    const marks = form.querySelector('[data-listing-preview-marks]');
    let pending;
    async function chooseLesson() {
      hintListing(form);
      pending?.abort();
      message(form.querySelector('[data-action-error]'), '');
      preview.hidden = true;
      lines.textContent = '';
      marks.replaceChildren();
      const id = form.elements.id.value;
      if (!id) return;
      const controller = new AbortController();
      pending = controller;
      try {
        const response = await fetch(form.dataset.previewUrl, {
          method: 'POST',
          mode: 'same-origin',
          credentials: 'same-origin',
          cache: 'no-store',
          redirect: 'error',
          headers: {'Content-Type': 'application/json', 'X-CSRF-Token': form.elements.csrf_token.value},
          body: JSON.stringify({id}),
          signal: controller.signal,
        });
        const outcome = await response.json();
        if (controller.signal.aborted) return;
        if (!response.ok) throw new Error(outcome?.error || defaultError);
        lines.textContent = outcome.text;
        const notes = [...outcome.title_advice, ...outcome.problems].map(mark => mark.text);
        if (outcome.name_hold) notes.push(form.dataset.nameHold);
        for (const note of notes) {
          const item = document.createElement('li');
          item.textContent = note;
          marks.append(item);
        }
        marks.hidden = !marks.childElementCount;
        preview.hidden = false;
      } catch (failure) {
        if (!controller.signal.aborted) message(form.querySelector('[data-action-error]'), failure.message);
      }
    }
    void chooseLesson();
    form.elements.id.addEventListener('change', chooseLesson);
    const firstAge = form.elements.age_min;
    const lastAge = form.elements.age_max;
    firstAge.addEventListener('input', () => { lastAge.min = firstAge.value || '2'; });
  }

  function connectReview(form) {
    const ack = form.querySelector('[data-editor-read]');
    const control = form.elements.read;
    form.elements.action.addEventListener('change', () => {
      const listing = form.elements.action.value === 'list';
      ack.hidden = !listing;
      control.required = listing;
      form.elements.reason.required = form.elements.action.value === 'fix';
    });
  }

  function connectLineSelection(form) {
    const toggle = document.querySelector('[data-take-lines]');
    const choices = [...document.querySelectorAll('[data-take-choice]')];
    const boxes = choices.map(choice => choice.querySelector('input'));
    const copy = form.querySelector('[type=submit]');
    const setEnabled = () => {
      const count = boxes.filter(box => box.checked).length;
      copy.disabled = Boolean(form.dataset.busy) || count < 1 || count > 100;
      for (const box of boxes) box.disabled = form.hidden || (!box.checked && count >= 100);
    };
    form.addEventListener('change', setEnabled);
    for (const box of boxes) box.addEventListener('change', setEnabled);
    toggle.addEventListener('click', () => {
      form.hidden = !form.hidden;
      toggle.setAttribute('aria-expanded', String(!form.hidden));
      for (const choice of choices) choice.hidden = form.hidden;
      setEnabled();
    });
    setEnabled();
  }

  function connectPublicPreview(opener) {
    const status = opener.parentElement.querySelector('[data-public-preview-status]');
    const labels = {
      Close: opener.dataset.close,
      'Change game': opener.dataset.changeGame,
      Fullscreen: opener.dataset.fullscreen,
      'This lesson couldn’t be played in this game.': opener.dataset.unavailable,
    };
    const escape = value => String(value).replace(/[&<>"']/g, char =>
      ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[char]);
    const T = key => escape(labels[key] ?? key);
    const preview = window.CBGLessonPreview({
      T, esc: escape, A: key => `aria-label="${T(key)}"`, icon: () => '×',
      getLanguage: () => opener.dataset.language,
    });
    const post = async (path, fields) => {
      const body = new FormData();
      body.set('csrf_token', opener.dataset.csrf);
      for (const [key, value] of Object.entries(fields)) body.set(key, value);
      const response = await fetch(opener.dataset.api + path, {
        method: 'POST', body, credentials: 'same-origin', mode: 'same-origin',
        cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer',
        headers: {Accept: 'application/json'},
      });
      if (!response.ok) throw new Error();
      return response.json();
    };
    opener.addEventListener('click', async () => {
      status.textContent = '';
      opener.disabled = true;
      try {
        await preview.open({publicId: opener.dataset.lesson, post, opener,
          fallback: () => { status.textContent = opener.dataset.noGames; }});
      } catch {
        status.textContent = opener.dataset.unavailable;
      } finally {
        opener.disabled = false;
      }
    });
  }

  function message(container, value) {
    if (!container) return;
    container.textContent = value;
    if (container.hasAttribute('data-action-error')) container.hidden = !value;
  }

  async function submit(form) {
    if (form.dataset.busy) return;
    const status = form.querySelector('[data-action-status]');
    const error = form.querySelector('[data-action-error]');
    const copiedLink = form.querySelector('[data-copy-link]');
    const buttons = [...form.querySelectorAll('[type=submit]')];
    form.dataset.busy = 'yes';
    for (const button of buttons) button.disabled = true;
    message(status, '');
    message(error, '');
    if (copiedLink) copiedLink.hidden = true;
    try {
      const fields = payload(form);
      let destination = form.getAttribute('action');
      if (form.dataset.libraryAction === 'listing' && form.elements.id.selectedOptions[0].dataset.state === 'listed') {
        destination = form.dataset.updateUrl;
      }
      const response = await fetch(destination, {
        method: 'POST',
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-CSRF-Token': form.elements.csrf_token.value,
        },
        body: JSON.stringify(fields),
      });
      const outcome = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof outcome?.error === 'string' ? outcome.error : defaultError);
      if (form.hasAttribute('data-reload')) {
        window.location.reload();
        return;
      }
      let confirmation = form.dataset.success ?? '';
      if (form.dataset.libraryAction === 'listing' && outcome?.state === 'listed') {
        confirmation = outcome.review === 'none' ? form.dataset.listed : form.dataset.alreadyListed;
      }
      message(status, confirmation);
      if (copiedLink) copiedLink.hidden = false;
      if (form.dataset.libraryAction === 'listing') {
        const picked = form.elements.id.selectedOptions[0];
        if (outcome?.state) picked.dataset.state = outcome.state;
        form.elements.rights.checked = false;
        form.elements.no_names.checked = false;
      } else {
        form.reset();
      }
    } catch (failure) {
      message(error, failure instanceof TypeError ? defaultError : failure.message);
    } finally {
      for (const button of buttons) button.disabled = false;
      delete form.dataset.busy;
      if (form.hasAttribute('data-copy-selection')) form.dispatchEvent(new Event('change'));
    }
  }

  for (const form of document.querySelectorAll('form[data-library-action]')) {
    if (form.dataset.libraryAction === 'listing') connectListing(form);
    else if (form.dataset.libraryAction === 'review') connectReview(form);
    else if (form.hasAttribute('data-copy-selection')) connectLineSelection(form);
    form.addEventListener('submit', event => {
      event.preventDefault();
      void submit(form);
    });
  }
  const publicPreview = document.querySelector('[data-public-preview]');
  if (publicPreview && window.CBGLessonPreview) connectPublicPreview(publicPreview);
})();
