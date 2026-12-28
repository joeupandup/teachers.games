// No menu from a right click or a long press (the owner, 28 Dec 2026): on a digital board it pops up by accident and
// stops the children. These lines run on the public pages of the website, in the Game Well and, put in by the server,
// inside every game that is kept here (app/routes/api_play.py). The Well has a copy of this file (js/core/no-menu.js).
// A field to type in keeps its menu, because teachers paste words there, and the event itself still reaches a game that
// uses the right button.
(function () {
  // On a phone the pages of the website keep the menu of a link, which opens a game in a new tab.
  var page = document.currentScript && document.currentScript.src;
  if (page && Math.min(screen.width, screen.height) < 600) return;
  function typing(at) {
    return !!at && (at.isContentEditable || at.nodeName === 'TEXTAREA' || at.nodeName === 'INPUT' &&
      !/^(button|submit|reset|image|checkbox|radio|range|color|file)$/.test(at.type));
  }
  addEventListener('contextmenu', function (e) {
    if (typing(e.composedPath ? e.composedPath()[0] : e.target)) return;
    e.preventDefault();
    // A long press also marks a word, and the browser has a small menu of its own for that.
    var marked = e.pointerType && e.pointerType !== 'mouse' && window.getSelection && getSelection();
    if (marked) marked.removeAllRanges();
  }, true);
  // An iPad has no such event. There it is the preview of a link or a picture.
  document.documentElement.style.webkitTouchCallout = 'none';
})();
