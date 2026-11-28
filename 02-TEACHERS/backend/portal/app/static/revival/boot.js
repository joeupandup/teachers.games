(() => {
  // Board view is set before the page draws (the app's own pages only), so its grown-up links never flash.
  try { if (document.currentScript && document.currentScript.dataset.board !== undefined && localStorage.getItem('cbg-board-view') === '1') document.documentElement.dataset.boardView = ''; } catch {}
  // Light is the look unless a teacher chooses Dark or System (owner, 22 Nov 2026).
  let theme = 'light';
  try { theme = localStorage.getItem('cbg-theme') || theme; } catch {}
  if (!['light','dark','system'].includes(theme)) theme = 'light';
  document.documentElement.dataset.theme = theme === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : theme;
})();
