// Progressive enhancement only. No file input, network requests or persistent state.
(() => {
  const desk = document.querySelector('.lb-lab');
  if (!desk) return;
  const find = selector => desk.querySelector(selector);
  const choices = find('.lb-choices');
  const buttons = [...choices.querySelectorAll('button')];
  const panels = buttons.map(button => document.getElementById(button.getAttribute('aria-controls')));
  const ticks = [...desk.querySelectorAll('input[type="checkbox"]')];
  const clear = find('.lb-clear'), copy = find('.lb-copy'), message = find('.lb-message');
  const manual = find('.lb-manual-copy'), box = manual.querySelector('textarea');
  let current = 0, change = 0;

  function select(index, focus = false) {
    current = (index + buttons.length) % buttons.length;
    buttons.forEach((button, i) => {
      const show = current === i;
      button.tabIndex = show ? 0 : -1;
      button.setAttribute('aria-selected', String(show));
      panels[i].hidden = !show;
    });
    if (focus) buttons[current].focus();
  }

  choices.setAttribute('role', 'tablist');
  buttons.forEach((button, index) => {
    button.setAttribute('role', 'tab');
    panels[index].setAttribute('role', 'tabpanel');
    panels[index].setAttribute('aria-labelledby', button.id);
    button.addEventListener('click', () => select(index));
    button.addEventListener('keydown', event => {
      const targets = {ArrowLeft:index - 1, ArrowRight:index + 1, Home:0, End:buttons.length - 1};
      if (!Object.hasOwn(targets, event.key)) return;
      event.preventDefault();
      select(targets[event.key], true);
    });
  });
  select(0);
  desk.classList.add('lb-enhanced');
  choices.hidden = find('.lb-controls').hidden = find('.lb-print').hidden = false;
  find('.lb-next').addEventListener('click', () => {
    select(current + 1, true);
    if (buttons[current].getBoundingClientRect().top < 130) choices.scrollIntoView({block:'center'});
  });

  function refresh() {
    change++;
    clear.hidden = copy.disabled = !ticks.some(item => item.checked);
    message.textContent = box.value = '';
    manual.hidden = true;
  }
  desk.addEventListener('change', refresh);
  window.addEventListener('pageshow', refresh);
  clear.addEventListener('click', () => {
    ticks.forEach(item => { item.checked = false; });
    refresh();
    buttons[current].focus();
  });
  copy.addEventListener('click', async () => {
    const revision = change;
    const notes = panels.map((panel, i) => {
      const selected = [...panel.querySelectorAll('input:checked')];
      if (!selected.length) return '';
      return buttons[i].querySelector('span').textContent.trim() + '\n' +
        selected.map(item => '• ' + item.labels[0].textContent.trim()).join('\n');
    }).filter(Boolean);
    const lines = [document.title, ...notes].join('\n\n');
    try {
      await navigator.clipboard.writeText(lines);
      if (change === revision) message.textContent = message.dataset.success;
    } catch {
      if (change !== revision) return;
      box.value = lines;
      manual.hidden = false;
      box.focus();
      box.select();
    }
  });
  find('.lb-print').addEventListener('click', () => window.print());
  refresh();
})();
