/* First-party interface messages only. Never inspects or translates game frames. */
(function () {
  'use strict';
  var messages = window.cbgMessages || {};
  var locale = document.documentElement.lang || 'en';
  window.cbgI18n = {
    t: function (key, values) {
      values = values || {};
      var message = messages[key];
      if (!message) throw new Error('Missing interface translation: ' + key);
      var value = message.value;
      if (message.kind === 'plural') {
        var form = new Intl.PluralRules(locale).select(Number(values[message.selector]));
        value = message.forms[form] || message.forms.other;
      }
      return value.replace(/\{([a-zA-Z_]\w*)\}/g, function (whole, name) {
        return Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : whole;
      });
    }
  };
  var forms = document.querySelectorAll('[data-language-form]');
  var dirty = false;
  document.addEventListener('input', function (event) {
    if (event.target.form && !event.target.form.hasAttribute('data-language-form') && !event.target.form.classList.contains('top-search')) dirty = true;
  });
  document.addEventListener('change', function (event) {
    if (event.target.form && !event.target.form.hasAttribute('data-language-form') && !event.target.form.classList.contains('top-search')) dirty = true;
  });
  forms.forEach(function (form) {
    var confirmed = false;
    form.addEventListener('submit', function (event) {
      if (confirmed || event.defaultPrevented) return;
      if (dirty && !window.confirm(window.cbgI18n.t('common.language.unsavedChanges'))) {
        event.preventDefault();
        return;
      }
      var button = event.submitter;
      if (!window.CBGChooseLanguage || !button || button.name !== 'lang') return;
      event.preventDefault();
      window.CBGChooseLanguage(button.value).then(function (ready) {
        if (!ready || !button.isConnected) return;
        confirmed = true;
        try { form.requestSubmit(button); } finally { confirmed = false; }
      });
    });
    var menu = form.querySelector('details');
    if (!menu) return;
    document.addEventListener('pointerdown', function (event) {
      if (!menu.contains(event.target)) menu.open = false;
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && menu.open) {
        menu.open = false;
        menu.querySelector('summary').focus();
      }
    });
  });
})();
