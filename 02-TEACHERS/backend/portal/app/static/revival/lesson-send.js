'use strict';

(() => {
  const page = document.querySelector('[data-lesson-send]');
  if (!page) return;

  const claimForm = page.querySelector('[data-send-claim]');
  const selection = page.querySelector('[data-send-selection]');
  const selectionList = selection.querySelector('.lesson-send-items');
  const paired = page.querySelector('[data-send-paired]');
  const proposal = page.querySelector('[data-save-proposal]');
  const errorBox = page.querySelector('[data-send-error]');
  const status = page.querySelector('[data-send-status]');
  const codeInput = claimForm.elements.code;
  const sendButton = selection.querySelector('[type=submit]');
  const moreButton = page.querySelector('[data-send-more]');
  const stopButton = page.querySelector('[data-send-stop]');
  const checkboxes = [...selection.querySelectorAll('[type=checkbox]')];
  const review = window.CBGLessonBoardReview?.(page);
  const maxSelections = 10;
  let claim = null;
  let requestId = null;
  let pollTimer;
  let pollRequest;
  let actionRequest;

  function tellError(message = '') {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  function setProposal(data) {
    requestId = data?.request_id ?? null;
    if (!proposal) return;
    proposal.hidden = !requestId;
    if (!requestId) {
      proposal.querySelector('[data-proposal-title]').textContent = '';
      proposal.querySelector('[data-proposal-game-count]').textContent = '';
      return;
    }
    proposal.querySelector('[data-proposal-title]').textContent = data.title;
    proposal.querySelector('[data-proposal-explicit]').hidden = data.game_count === null;
    proposal.querySelector('[data-proposal-suggested]').hidden = data.game_count !== null;
    proposal.querySelector('[data-proposal-game-count]').textContent = data.game_count ?? '';
  }

  function updateSelection() {
    const count = checkboxes.filter(box => box.checked).length;
    for (const box of checkboxes) {
      box.disabled = Boolean(actionRequest) || (count >= maxSelections && !box.checked);
    }
    sendButton.disabled = Boolean(actionRequest) || !count || count > maxSelections;
    page.querySelector('[data-send-count]').textContent = `${count} / ${maxSelections}`;
  }

  function stopPolling() {
    clearTimeout(pollTimer);
    pollRequest?.abort();
  }

  function resetPairing() {
    stopPolling();
    review?.close();
    claim = null;
    paired.hidden = true;
    claimForm.hidden = false;
    claimForm.reset();
    selection.reset();
    page.querySelector('[data-send-visible-code]').textContent = '';
    selectionList.hidden = false;
    sendButton.hidden = false;
    moreButton.hidden = true;
    setProposal(null);
    updateSelection();
    codeInput.focus();
  }

  function request(path, fields, options = {}) {
    return fetch(page.dataset.api + path, {
      method: 'POST',
      mode: 'same-origin',
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
      signal: actionRequest?.signal,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'X-CSRF-Token': claimForm.elements.csrf_token.value,
      },
      body: JSON.stringify(fields),
      ...options,
    });
  }

  function requireSignIn(response) {
    if (response.status !== 401) return false;
    resetPairing();
    window.location.assign(page.dataset.signIn);
    return true;
  }

  function schedulePoll(delay = 5000) {
    clearTimeout(pollTimer);
    if (proposal && claim && !document.hidden && !actionRequest) {
      pollTimer = setTimeout(pollPending, delay);
    }
  }

  async function pollPending() {
    if (!claim || document.hidden || actionRequest || pollRequest) return;
    const currentClaim = claim;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    pollRequest = controller;
    let delay = 5000;
    try {
      const response = await request('pending-save', {claim: currentClaim}, {signal: controller.signal});
      if (claim !== currentClaim || controller.signal.aborted) return;
      if (requireSignIn(response)) return;
      if (response.status === 404) {
        resetPairing();
        status.textContent = page.dataset.ended;
        return;
      }
      if (response.status === 204) {
        setProposal(null);
      } else if (response.ok) {
        const data = await response.json();
        if (claim === currentClaim && !controller.signal.aborted && !actionRequest) setProposal(data);
      } else {
        const retryAfter = Number(response.headers.get('Retry-After'));
        delay = Number.isFinite(retryAfter) && retryAfter > 0 ? Math.max(10000, retryAfter * 1000) : 15000;
      }
    } catch {
      delay = 15000;
    } finally {
      clearTimeout(timeout);
      pollRequest = null;
      schedulePoll(delay);
    }
  }

  async function runAction(action, fallback = page.dataset.error) {
    if (actionRequest) return;
    stopPolling();
    actionRequest = new AbortController();
    const timeout = setTimeout(() => actionRequest.abort(), 8000);
    tellError();
    status.textContent = '';
    claimForm.querySelector('button').disabled = true;
    stopButton.disabled = true;
    moreButton.disabled = true;
    proposal?.querySelectorAll('button').forEach(button => { button.disabled = true; });
    updateSelection();
    try {
      const focus = await action();
      if (focus && !document.hidden) {
        requestAnimationFrame(() => focus.focus({preventScroll: true}));
      }
    } catch {
      tellError(fallback);
    } finally {
      clearTimeout(timeout);
      actionRequest = null;
      claimForm.querySelector('button').disabled = false;
      stopButton.disabled = false;
      moreButton.disabled = false;
      proposal?.querySelectorAll('button').forEach(button => { button.disabled = false; });
      updateSelection();
      schedulePoll(1000);
    }
  }

  claimForm.addEventListener('submit', event => {
    event.preventDefault();
    const code = codeInput.value.normalize('NFKC').replace(/[\s-]/g, '').toLowerCase();
    runAction(async () => {
      if (!/^[23456789abcdefghjkmnpqrstuvwxyz]{6}$/.test(code)) throw new Error();
      const response = await request('claim', {code});
      if (requireSignIn(response)) return;
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (actionRequest.signal.aborted || typeof data.claim !== 'string' || !data.claim) throw new Error();
      claim = data.claim;
      codeInput.value = '';
      page.querySelector('[data-send-visible-code]').textContent = code.toUpperCase().replace(/^(...)/, '$1 ');
      claimForm.hidden = true;
      paired.hidden = false;
      return checkboxes[0] ?? stopButton;
    }, page.dataset.claimError);
  });

  async function sendSelection(payload) {
    let challenge;
    await runAction(async () => {
      const response = await request('send', payload);
      if (requireSignIn(response)) return;
      if (response.status === 404) {
        resetPairing();
        status.textContent = page.dataset.ended;
        return;
      }
      if (response.status === 409 && review && !payload.confirm_own) {
        challenge = await response.json();
        if (typeof challenge?.confirm_own !== 'string') throw new Error();
        return;
      }
      if (!response.ok) throw new Error();
      selection.reset();
      selectionList.hidden = true;
      sendButton.hidden = true;
      moreButton.hidden = false;
      status.textContent = page.dataset.sent;
      return moreButton;
    });
    if (!challenge || claim !== payload.claim) return;
    const proof = await review.ask(challenge, id =>
      checkboxes.find(box => box.name === 'lessons' && box.value === id)?.labels[0]?.textContent.trim());
    if (claim !== payload.claim) return;
    if (proof) {
      await sendSelection({...payload, confirm_own: proof});
    } else {
      sendButton.focus();
    }
  }

  selection.addEventListener('change', updateSelection);
  selection.addEventListener('submit', event => {
    event.preventDefault();
    if (!claim || sendButton.disabled) return;
    const fields = new FormData(selection);
    void sendSelection({claim, lessons: fields.getAll('lessons'), playlists: fields.getAll('playlists')});
  });

  moreButton.addEventListener('click', () => {
    status.textContent = '';
    tellError();
    selectionList.hidden = false;
    sendButton.hidden = false;
    moreButton.hidden = true;
    (checkboxes[0] ?? stopButton).focus();
  });

  stopButton.addEventListener('click', () => {
    if (!claim) return;
    runAction(async () => {
      const response = await request('stop', {claim});
      if (requireSignIn(response)) return;
      if (!response.ok && response.status !== 404) throw new Error();
      resetPairing();
      status.textContent = page.dataset.stopped;
    });
  });

  proposal?.addEventListener('submit', event => {
    event.preventDefault();
    if (!claim || !requestId || !event.submitter) return;
    const confirm = event.submitter.value === 'yes';
    runAction(async () => {
      const response = await request('save-confirm', {claim, request_id: requestId, confirm});
      if (requireSignIn(response)) return;
      if (!response.ok) throw new Error();
      setProposal(null);
      status.textContent = confirm ? page.dataset.saved : page.dataset.declined;
      return moreButton.hidden ? stopButton : moreButton;
    });
  });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stopPolling();
    else schedulePoll(0);
  });
  window.addEventListener('pagehide', () => {
    actionRequest?.abort();
    if (claim) resetPairing();
  });
})();
