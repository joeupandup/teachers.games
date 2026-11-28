/* Colours are the only custom CSS values accepted by the editor and server. */
(function () {
  "use strict";
  var editor = document.querySelector("[data-theme-editor]");
  if (!editor) return;
  var preview = editor.querySelector("[data-theme-preview]");
  var fields = Array.from(editor.querySelectorAll("[data-theme-field]"));
  var colours = {};
  function luminance(hex) {
    var c = [1, 3, 5].map(function (i) {
      var v = parseInt(hex.slice(i, i + 2), 16) / 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return c[0] * 0.2126 + c[1] * 0.7152 + c[2] * 0.0722;
  }
  function contrast(a, b) {
    var x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  function refresh() {
    fields.forEach(function (field) {
      var hex = field.querySelector("[data-theme-hex]");
      var valid = /^#[0-9a-f]{6}$/i.test(hex.value);
      hex.setCustomValidity(valid ? "" : window.cbgI18n.t("js.theme.hex"));
      if (!valid) return;
      var value = hex.value.toLowerCase();
      colours[field.dataset.themeField] = value;
      field.querySelector("[data-theme-picker]").value = value;
      field.querySelector("[data-theme-rgb]").textContent = "RGB " + [1, 3, 5].map(function (i) { return parseInt(value.slice(i, i + 2), 16); }).join(", ");
      preview.style.setProperty("--profile-" + field.dataset.themeField, value);
    });
    preview.style.setProperty("--profile-background-secondary", colours.card);
    preview.style.setProperty("--profile-button", colours.accent);
    preview.style.setProperty("--profile-button-text", contrast(colours.accent, "#000000") >= contrast(colours.accent, "#ffffff") ? "#000000" : "#ffffff");
    var bg = contrast(colours.text, colours.background), card = contrast(colours.text, colours.card);
    var low = bg < 4.5 || card < 4.5;
    var status = editor.querySelector("[data-theme-contrast]");
    status.classList.toggle("low-contrast", low);
    status.textContent = window.cbgI18n.t(low ? "js.theme.contrastLow" : "js.theme.contrastGood", {bg: bg.toFixed(2), card: card.toFixed(2)});
  }
  fields.forEach(function (field) {
    var hex = field.querySelector("[data-theme-hex]");
    field.querySelector("[data-theme-picker]").addEventListener("input", function (e) { hex.value = e.target.value; refresh(); });
    hex.addEventListener("input", refresh);
    field.querySelectorAll("[data-colour]").forEach(function (button) {
      button.addEventListener("click", function () { hex.value = button.dataset.colour; refresh(); });
    });
  });
  editor.querySelector("[data-theme-suggest]").addEventListener("click", function () {
    var black = Math.min(contrast("#000000", colours.background), contrast("#000000", colours.card));
    var white = Math.min(contrast("#ffffff", colours.background), contrast("#ffffff", colours.card));
    editor.querySelector('[name="theme_text"]').value = black >= white ? "#000000" : "#ffffff";
    refresh();
  });
  var name = document.getElementById("display_name");
  if (name) name.addEventListener("input", function () { editor.querySelector("[data-theme-name]").textContent = name.value || window.cbgI18n.t("js.theme.previewName"); });
  refresh();
})();
