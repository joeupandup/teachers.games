'use strict';

window.CBGLessonOwnerSearch = function mountLessonSearch(root) {
  const form = root.querySelector('[data-lesson-owner-search]');
  if (!form || form.dataset.mounted) return;
  form.dataset.mounted = 'true';
  const input = form.elements.query;
  const status = form.querySelector('[role="status"]');
  const clear = form.querySelector('[data-lesson-owner-clear]');
  const lanes = new Map([...root.querySelectorAll('[data-lesson-owner-rows]')].map(list => [
    list.dataset.lessonOwnerRows,
    {list, rows: [...list.querySelectorAll('[data-cart-id]')], disclosure: list.closest('details')},
  ]));
  let pending;
  let openStates;

  function show(matches) {
    let count = 0;
    for (const [group, {list, rows, disclosure}] of lanes) {
      const byId = new Map(rows.map(row => [row.dataset.cartId, row]));
      const visible = matches
        ? matches[group === 'drafts' ? 'active' : group].map(item => byId.get(item.public_id)).filter(Boolean)
        : rows;
      for (const row of rows) row.hidden = true;
      for (const row of visible) {
        list.append(row);
        row.hidden = false;
      }
      if (disclosure && matches && visible.length) disclosure.open = true;
      count += visible.length;
    }
    return count;
  }

  function reset() {
    pending?.abort();
    show();
    for (const [disclosure, wasOpen] of openStates ?? []) disclosure.open = wasOpen;
    openStates = null;
    status.textContent = '';
    clear.hidden = true;
  }

  clear.addEventListener('click', () => {
    input.value = '';
    reset();
    input.focus();
  });
  input.addEventListener('input', () => {
    if (!input.value.trim()) reset();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const query = input.value.trim();
    if (!query) return reset();
    pending?.abort();
    const request = new AbortController();
    pending = request;
    status.textContent = form.dataset.loading;
    try {
      const response = await fetch(form.action, {
        method: 'POST',
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        headers: {'Content-Type': 'application/json', 'X-CSRF-Token': form.elements.csrf_token.value},
        body: JSON.stringify({query}),
        signal: request.signal,
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (request.signal.aborted || !form.isConnected) return;
      openStates ??= new Map([...lanes.values()].filter(lane => lane.disclosure)
        .map(({disclosure}) => [disclosure, disclosure.open]));
      const count = show(data);
      status.textContent = count
        ? form.dataset.count.replace('{count}', () => String(count))
        : form.dataset.empty;
      clear.hidden = false;
    } catch {
      if (!request.signal.aborted) status.textContent = form.dataset.error;
    }
  });
};
