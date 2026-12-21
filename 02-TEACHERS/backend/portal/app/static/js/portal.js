/* ClassBoard Games Creator Portal — v3.2 client behaviour.
   Plain JS, no dependencies, safe to fail silently on old browsers. */
(function () {
  "use strict";

  // --- Show / hide password buttons ---------------------------------------
  document.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var id = btn.getAttribute("data-toggle-password");
      var input = document.getElementById(id);
      if (!input) return;
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.textContent = show ? window.cbgI18n.t("auth.toggle.hide") : window.cbgI18n.t("auth.toggle.show");
      btn.setAttribute("aria-pressed", show ? "true" : "false");
    });
  });

  // --- Caps Lock hint ------------------------------------------------------
  var capsHintCount = 0;
  document.querySelectorAll('input[type="password"]').forEach(function (input) {
    capsHintCount += 1;
    var hint = document.createElement("div");
    hint.className = "hint";
    hint.hidden = true;
    hint.id = (input.id || "password") + "-caps-" + capsHintCount;
    hint.setAttribute("role", "status");
    hint.setAttribute("aria-live", "polite");
    hint.textContent = window.cbgI18n.t("auth.capsLock");
    input.insertAdjacentElement("afterend", hint);
    input.addEventListener("keyup", function (e) {
      var on = e.getModifierState && e.getModifierState("CapsLock");
      hint.hidden = !on;
      // Only a shown hint describes the field: a hidden one's words would still be read out with it.
      if (on) input.setAttribute("aria-describedby", hint.id);
      else input.removeAttribute("aria-describedby");
    });
  });

  // --- Local password strength (never sent anywhere) -----------------------
  var pw = document.getElementById("password");
  var bar = document.getElementById("strength-bar");
  var label = document.getElementById("strength-label");
  if (pw && bar) {
    pw.addEventListener("input", function () {
      var v = pw.value || "";
      var score = 0;
      if (v.length >= 10) score++;
      if (v.length >= 14) score++;
      if (/[A-Z]/.test(v) && /[a-z]/.test(v)) score++;
      if (/\d/.test(v)) score++;
      if (/[^A-Za-z0-9]/.test(v)) score++;
      bar.dataset.score = String(score);
      bar.querySelector("span").style.width = score * 20 + "%";
      if (label) {
        var labels = ["", window.cbgI18n.t("auth.strength.weak"), window.cbgI18n.t("auth.strength.fair"), window.cbgI18n.t("auth.strength.good"), window.cbgI18n.t("auth.strength.strong"), window.cbgI18n.t("auth.strength.excellent")];
        label.textContent = v ? window.cbgI18n.t("auth.strength.prefix", {label: labels[score] || labels[1]}) : "";
      }
    });
  }

  // --- Fullscreen player ----------------------------------------------------
  var fsBtn = document.getElementById("btn-fullscreen");
  var wrap = document.getElementById("player-wrap");
  if (fsBtn && wrap) {
    fsBtn.addEventListener("click", async function () {
      try {
        if (document.fullscreenElement === wrap) {
          await document.exitFullscreen();
        } else if (wrap.requestFullscreen) {
          await wrap.requestFullscreen();
        }
      } catch (error) {
        // The browser can deny fullscreen; retain the normal playable layout.
      }
    });
    document.addEventListener("fullscreenchange", function () {
      var active = document.fullscreenElement === wrap;
      fsBtn.setAttribute("aria-pressed", active ? "true" : "false");
      fsBtn.textContent = active ? fsBtn.dataset.exitLabel : fsBtn.dataset.enterLabel;
    });
  }

  // --- Copy buttons (source page, prompts, share links) ---------------------
  document.querySelectorAll("[data-select-on-focus]").forEach(function (el) {
    el.addEventListener("focus", function () { el.select(); });
    el.addEventListener("click", function () { el.select(); });
  });
  document.querySelectorAll("[data-copy-target]").forEach(function (btn) {
    btn.addEventListener("click", async function () {
      var el = document.getElementById(btn.getAttribute("data-copy-target"));
      if (!el) return;
      var text = "value" in el && el.value !== undefined && el.tagName !== "PRE"
        ? el.value : (el.textContent || "");
      var original = btn.textContent;
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = window.cbgI18n.t("js.copy.copied");
      } catch (e) {
        btn.textContent = window.cbgI18n.t("js.copy.manual");
        if (typeof el.select === "function") {
          el.focus();
          el.select();
        }
      }
      setTimeout(function () { btn.textContent = original; }, 1600);
    });
  });

  // --- Ingest method tabs (publish + replace-code forms) --------------------
  function wireIngestTabs(scope) {
    var tabs = scope.querySelectorAll(".ingest-tab");
    if (!tabs.length) return;
    var interactive = Array.prototype.some.call(tabs, function (tab) {
      return !!tab.querySelector("input[type=radio]");
    });
    if (!interactive) return;
    function refresh() {
      var value = "paste";
      tabs.forEach(function (tab) {
        var input = tab.querySelector("input[type=radio]");
        if (input && input.checked) value = input.value;
        tab.classList.toggle("active", !!(input && input.checked));
      });
      scope.querySelectorAll("[data-ingest-show]").forEach(function (area) {
        var wanted = area.getAttribute("data-ingest-show").split(" ");
        var visible = wanted.indexOf(value) !== -1;
        area.hidden = !visible;
        area.querySelectorAll("input, textarea, select").forEach(function (control) {
          control.disabled = !visible;
        });
      });
    }
    tabs.forEach(function (tab) {
      var input = tab.querySelector("input[type=radio]");
      if (input) input.addEventListener("change", refresh);
    });
    refresh();
  }
  document.querySelectorAll("[data-ingest-form]").forEach(wireIngestTabs);

  // --- Licence cards --------------------------------------------------------
  document.querySelectorAll(".licence-grid").forEach(function (grid) {
    var options = grid.querySelectorAll(".licence-option");
    function refresh() {
      options.forEach(function (o) {
        var input = o.querySelector("input[type=radio]");
        o.classList.toggle("active", !!(input && input.checked));
      });
    }
    options.forEach(function (o) {
      var input = o.querySelector("input[type=radio]");
      if (input) input.addEventListener("change", refresh);
    });
    refresh();
  });

  // --- Code editor: live size counter + drop/browse a .html file ------------
  // A chosen or dropped file is uploaded as the file itself, byte for byte;
  // read into the box, its line breaks would reach the server changed. The
  // box is then left empty. Typing in the box switches back to pasted code.
  document.querySelectorAll("[data-code-editor]").forEach(function (area) {
    var counter = document.getElementById(area.getAttribute("data-code-editor"));
    var fileInput = area.id ? document.querySelector('[data-load-into="' + area.id + '"]') : null;
    var maxBytes = Number(area.getAttribute("data-max-game-package-bytes"));
    if (!Number.isSafeInteger(maxBytes) || maxBytes <= 0) maxBytes = 0;
    function chosenFile() {
      return fileInput && fileInput.files && fileInput.files[0];
    }
    function sizeLabel(bytes) {
      var kb = (bytes / 1024).toFixed(bytes > 102400 ? 0 : 1);
      var overLimit = maxBytes === 0 || bytes > maxBytes;
      return {overLimit: overLimit, text: window.cbgI18n.t(overLimit ? "js.code.overLimit" : "js.code.size", {size: kb})};
    }
    function update() {
      var file = chosenFile();
      var label = sizeLabel(file ? file.size : new Blob([area.value || ""]).size);
      // The limit counts the file's own bytes, as the server does; an
      // oversized file is stopped here instead of after a 50 MB upload.
      area.setCustomValidity(file && label.overLimit ? label.text : "");
      if (!counter) return;
      counter.textContent = file ? file.name + " · " + label.text : (area.value ? label.text : "");
      counter.style.color = label.overLimit ? "#ff9d9d" : "";
    }
    area.addEventListener("input", function () {
      if (area.value && chosenFile()) fileInput.value = "";
      update();
    });
    if (fileInput) {
      fileInput.addEventListener("change", function () {
        if (chosenFile()) area.value = "";
        update();
      });
    }
    update();

    // Drag a .html file straight into the editor
    ["dragover", "dragleave", "drop"].forEach(function (evt) {
      area.addEventListener(evt, function (e) {
        e.preventDefault();
        area.classList.toggle("dragover", evt === "dragover");
        if (evt !== "drop") return;
        var file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        if (!file) return;
        if (!/\.(html?|txt)$/i.test(file.name)) return;
        if (fileInput) {
          try {
            var transfer = new DataTransfer();
            transfer.items.add(file);
            fileInput.files = transfer.files;
          } catch (error) {
            // Older browsers cannot attach a dropped file; read it below.
          }
          if (chosenFile()) {
            fileInput.dispatchEvent(new Event("change"));
            return;
          }
        }
        var reader = new FileReader();
        reader.onload = function () {
          area.value = String(reader.result || "");
          update();
        };
        reader.readAsText(file);
      });
    });
  });

  // --- Thumbnail preview -----------------------------------------------------
  document.querySelectorAll("[data-thumb-preview]").forEach(function (input) {
    input.addEventListener("change", function () {
      var img = document.getElementById(input.getAttribute("data-thumb-preview"));
      var file = input.files && input.files[0];
      if (!img || !file) return;
      if (!/^image\//.test(file.type)) return;
      var url = URL.createObjectURL(file);
      img.src = url;
      img.hidden = false;
    });
  });

  // --- Destructive-action confirmation without inline script ----------------
  document.addEventListener("click", function (event) {
    var control = event.target.closest && event.target.closest("[data-confirm]");
    if (!control) return;
    var message = control.getAttribute("data-confirm");
    if (message && !window.confirm(message)) event.preventDefault();
  });
})();
