'use strict';
(() => {
  const sheet = document.querySelector('.pr-reader');
  const board = sheet.querySelector('#pr-board');
  const show = sheet.querySelector('[data-board]');
  if (board.showModal) {
    show.hidden = false;
    show.addEventListener('click', () => {
      board.querySelector('p').textContent = sheet.querySelector('#pr-prompts').textContent;
      board.showModal();
      board.scrollTop = 0;
    });
  }
  sheet.querySelector('.pr-tools').hidden = false;
  sheet.querySelectorAll('[data-print]').forEach(button => {
    button.addEventListener('click', () => {
      sheet.dataset.print = button.dataset.print;
      window.print();
    });
  });
  window.addEventListener('afterprint', () => delete sheet.dataset.print);
})();
