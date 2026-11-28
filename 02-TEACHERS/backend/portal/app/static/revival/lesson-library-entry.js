'use strict';

(() => {
  const root = document.querySelector('[data-library-entry]');
  if (!root) return;
  const list = root.querySelector('[data-entry-tabs]');
  const tabs = [...list.querySelectorAll('button')];
  if (tabs.length < 2) return;
  list.setAttribute('role', 'tablist');
  list.hidden = false;
  const panels = tabs.map(tab => document.getElementById(tab.getAttribute('aria-controls')));

  function activate(selected, focus = false) {
    for (const [index, tab] of tabs.entries()) {
      const active = index === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      panels[index].hidden = !active;
    }
    if (focus) tabs[selected].focus();
  }

  for (const [index, tab] of tabs.entries()) {
    tab.setAttribute('role', 'tab');
    panels[index].setAttribute('role', 'tabpanel');
    panels[index].setAttribute('aria-labelledby', tab.id);
    panels[index].tabIndex = 0;
    tab.addEventListener('click', () => activate(index));
    tab.addEventListener('keydown', event => {
      const targets = {
        ArrowRight: (index + 1) % tabs.length,
        ArrowLeft: (index + tabs.length - 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      };
      if (!Object.hasOwn(targets, event.key)) return;
      event.preventDefault();
      activate(targets[event.key], true);
    });
  }
  activate(0);
})();
