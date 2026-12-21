(() => {
  const form = document.querySelector('.lb-entry');
  if (form) {
    const fields = form.elements;
    const game = fields.namedItem('game');
    const goal = fields.namedItem('goal');
    const demo = form.querySelector('[data-example-key]');
    const key = fields.namedItem('key');
    const example = '1 + 2 | 3\n2 + 2 | 4\n3 + 2 | 5\n4 + 2 | 6';
    if (demo) demo.addEventListener('click', () => {
      if (!key.value.trim()) key.value = example;
      key.focus();
      sync();
    });
    key.addEventListener('input', sync);
    let touched = Boolean(goal.value && goal.value !== game?.selectedOptions[0]?.dataset.goal);
    function sync() {
      const hosted = fields.namedItem('source').value === 'game';
      const keyed = fields.namedItem('mode').value === 'brief';
      const byLink = fields.namedItem('source').value === 'link';
      const shown = {file:!hosted && !byLink, link:byLink, game:hosted, brief:keyed, reuse:keyed && hosted};
      form.querySelectorAll('[data-show]').forEach(group => {
        group.hidden = !shown[group.dataset.show];
        group.querySelectorAll('input, select, textarea').forEach(el => {
          el.disabled = group.hidden;
          el.required = !group.hidden && ['game','file','address','goal','key'].includes(el.name);
        });
      });
      if (demo) demo.hidden = !(keyed && hosted && game?.selectedOptions[0]?.dataset.example && !key.value.trim());
      if (!touched) goal.value = hosted ? (game?.selectedOptions[0]?.dataset.goal || '') : '';
    }
    goal.addEventListener('input', () => { touched = true; });
    form.addEventListener('change', sync);
    window.addEventListener('pageshow', sync);
    sync();
  }

  const stamp = new Intl.DateTimeFormat(document.documentElement.lang || undefined,
    {month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
  document.querySelectorAll('.lb-recent time').forEach(tag => {
    const date = new Date(tag.dateTime);
    if (Number.isFinite(date.getTime())) tag.textContent = stamp.format(date);
  });
  const status = document.querySelector('[data-status]');
  if (!status) return;
  const title = status.querySelector('[data-running]');
  // Bounded refresh, status only. A manual refresh always works without JS.
  let tries = 0;
  async function refresh() {
    if (++tries > 60) return;
    if (!document.hidden) {
      try {
        const reply = await fetch(status.dataset.status, {cache:'no-store', redirect:'error'});
        if (!reply.ok) return;
        const {state} = await reply.json();
        if (state === 'running') title.textContent = title.dataset.running;
        else if (state !== 'queued') { window.location.reload(); return; }
      } catch { return; }
    }
    setTimeout(refresh, Math.min(5000, 1200 + tries * 200));
  }
  setTimeout(refresh, 1300);
})();
