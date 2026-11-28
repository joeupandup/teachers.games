/* Profile picture and cover cropper. The browser frames the photo and uploads
   the small result. The server still checks and re-encodes it. */
(function (root) {
  "use strict";

  var OUTPUT = {avatar: {width: 512, height: 512}, cover: {width: 1600, height: 520}};
  var MIN_SOURCE = {avatar: 256, cover: 1000};
  var MAX_SIDE = 2400;
  var MAX_FILE = 25 * 1024 * 1024;
  var TYPES = ["image/jpeg", "image/png", "image/webp"];
  var COPY = {
    title: "Adjust your photo",
    stage: "Picture position. Drag to move, or use the arrow keys. Plus and minus zoom.",
    hint: "Drag to move · scroll or pinch to zoom · arrow keys and + / − also work",
    zoom: "Zoom",
    rotate: "Rotate",
    reset: "Reset",
    change: "Choose another photo",
    save: "Save picture",
    cancel: "Cancel",
    close: "Close",
    preview: "Preview",
    small: "This picture is quite small for this size, so it may look blurry. Zoom out or choose a larger photo.",
    type: "Please choose a JPG, PNG or WebP picture. (Some phone formats, like HEIC, can't be opened here.)",
    big: "This file is over 25 MB. Please choose a smaller photo.",
    unreadable: "This picture couldn't be opened. Please try another one.",
    card: "Profile card",
    header: "Header",
    games: "Game cards",
    note: "These previews use the same sizes and circle frame as the live site (120, 84, 36 and 29 pixels).",
    board: "This is the shape of your classroom board."
  };

  function limitedZoom(zoom) {
    var value = Number(zoom);
    if (!isFinite(value)) return 1;
    return Math.min(4, Math.max(1, value));
  }

  function rotatedSize(width, height, rotation) {
    var turns = Math.round(Number(rotation) / 90);
    if (!isFinite(turns)) turns = 0;
    turns = ((turns % 4) + 4) % 4;
    return turns % 2 ? {width: height, height: width} : {width: width, height: height};
  }

  function coverScale(width, height, rotation, viewWidth, viewHeight) {
    var box = rotatedSize(width, height, rotation);
    return Math.max(viewWidth / box.width, viewHeight / box.height);
  }

  function clampOffset(state) {
    var zoom = limitedZoom(state.zoom);
    var box = rotatedSize(state.width, state.height, state.rotation);
    var scale = coverScale(state.width, state.height, state.rotation, state.viewWidth, state.viewHeight) * zoom;
    var maxX = Math.max(0, (box.width * scale - state.viewWidth) / 2);
    var maxY = Math.max(0, (box.height * scale - state.viewHeight) / 2);
    return {
      x: Math.min(maxX, Math.max(-maxX, Number(state.x) || 0)),
      y: Math.min(maxY, Math.max(-maxY, Number(state.y) || 0))
    };
  }

  function sourceRect(state) {
    var zoom = limitedZoom(state.zoom);
    var offset = clampOffset(state);
    var box = rotatedSize(state.width, state.height, state.rotation);
    var scale = coverScale(state.width, state.height, state.rotation, state.viewWidth, state.viewHeight) * zoom;
    var cropWidth = state.viewWidth / scale;
    var cropHeight = state.viewHeight / scale;
    return {
      x: box.width / 2 - offset.x / scale - cropWidth / 2,
      y: box.height / 2 - offset.y / scale - cropHeight / 2,
      width: cropWidth,
      height: cropHeight
    };
  }

  function outputSize(kind) {
    var size = OUTPUT[kind];
    if (!size) throw new Error("Unknown picture kind.");
    return {width: size.width, height: size.height};
  }

  function outputName(kind, mime) {
    return (kind === "cover" ? "cover" : "avatar") + (mime === "image/webp" ? ".webp" : ".jpg");
  }

  var dialog = null;
  var ui = null;
  var pending = null;
  var kind = "avatar";
  var src = null;
  var sourceFile = null;
  var loadVersion = 0;
  var rot = 0;
  var zoom = 1;
  var px = 0;
  var py = 0;
  var viewWidth = 0;
  var viewHeight = 0;
  var pointers = new Map();
  var pinch = null;
  var previewTimer = 0;

  function knownLanguage(id) {
    return !!(root.CBGLocales && root.CBGLocales.some(function (row) { return row[0] === id; }));
  }

  function interfaceLanguage() {
    var fromUrl = "";
    try { fromUrl = new URLSearchParams(location.search).get("lang") || ""; } catch (error) { fromUrl = ""; }
    if (knownLanguage(fromUrl)) return fromUrl;
    var config = root.document && document.getElementById("cbg-config");
    if (config && knownLanguage(config.dataset.language)) return config.dataset.language;
    try {
      var stored = localStorage.getItem("cbg-language") || "";
      if (knownLanguage(stored)) return stored;
    } catch (error) { /* storage can be blocked */ }
    return "en";
  }

  function tr(key) {
    if (root.CBGI18n) return root.CBGI18n.translate(key, {}, interfaceLanguage());
    return key;
  }

  function label(node, key) {
    if (!node) return;
    node.dataset.t = key;
    node.textContent = tr(key);
  }

  function currentState() {
    return {width: src.w, height: src.h, rotation: rot, zoom: zoom, viewWidth: viewWidth, viewHeight: viewHeight, x: px, y: py};
  }

  function measure() {
    viewWidth = ui.stage.clientWidth || (kind === "cover" ? 640 : 340);
    viewHeight = kind === "avatar" ? viewWidth : Math.max(1, Math.round(viewWidth * 520 / 1600));
    ui.stage.style.height = viewHeight + "px";
  }

  function drawTo(canvas, width, height, unit) {
    var context = canvas.getContext("2d");
    var scale = coverScale(src.w, src.h, rot, viewWidth, viewHeight) * limitedZoom(zoom) * unit;
    context.save();
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, width, height);
    context.translate(width / 2 + px * unit, height / 2 + py * unit);
    context.rotate(rot * Math.PI / 180);
    context.imageSmoothingEnabled = true;
    context.imageSmoothingQuality = "high";
    context.drawImage(src.img, -src.w * scale / 2, -src.h * scale / 2, src.w * scale, src.h * scale);
    context.restore();
  }

  function updatePreviews() {
    if (!src) return;
    if (kind === "avatar") {
      var avatar = document.createElement("canvas");
      avatar.width = avatar.height = 240;
      drawTo(avatar, 240, 240, 240 / viewWidth);
      var url = avatar.toDataURL("image/png");
      ui.faces.forEach(function (image) { image.src = url; });
    } else {
      var cover = document.createElement("canvas");
      cover.width = 800;
      cover.height = 260;
      drawTo(cover, 800, 260, 800 / viewWidth);
      ui.cover.src = cover.toDataURL("image/png");
    }
  }

  function render() {
    if (!src || !dialog.open) return;
    measure();
    zoom = limitedZoom(zoom);
    var offset = clampOffset(currentState());
    px = offset.x;
    py = offset.y;
    var ratio = root.devicePixelRatio || 1;
    ui.canvas.width = Math.round(viewWidth * ratio);
    ui.canvas.height = Math.round(viewHeight * ratio);
    drawTo(ui.canvas, ui.canvas.width, ui.canvas.height, ratio);
    var context = ui.canvas.getContext("2d");
    context.save();
    context.scale(ratio, ratio);
    if (kind === "avatar") {
      context.fillStyle = "rgba(7,20,43,.58)";
      context.beginPath();
      context.rect(0, 0, viewWidth, viewHeight);
      context.arc(viewWidth / 2, viewHeight / 2, viewWidth / 2 - 2, 0, Math.PI * 2, true);
      context.fill("evenodd");
      context.strokeStyle = "rgba(255,255,255,.95)";
      context.lineWidth = 2;
      context.beginPath();
      context.arc(viewWidth / 2, viewHeight / 2, viewWidth / 2 - 2, 0, Math.PI * 2);
      context.stroke();
    } else {
      context.strokeStyle = "rgba(255,255,255,.9)";
      context.lineWidth = 2;
      context.strokeRect(1, 1, viewWidth - 2, viewHeight - 2);
    }
    context.restore();
    var cropWidth = viewWidth / (coverScale(src.w, src.h, rot, viewWidth, viewHeight) * zoom);
    var blurry = cropWidth < MIN_SOURCE[kind];
    ui.warn.hidden = !blurry;
    label(ui.warn, COPY.small);
    ui.save.disabled = false;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(updatePreviews, 50);
  }

  function showError(key) {
    ui.error.hidden = !key;
    if (!key) {
      delete ui.error.dataset.t;
      ui.error.textContent = "";
      return;
    }
    label(ui.error, key);
  }

  function release(image) {
    if (image && typeof image.close === "function") image.close();
  }

  function shrink(image, width, height) {
    var factor = Math.min(1, MAX_SIDE / Math.max(width, height));
    if (factor === 1) return {img: image, w: width, h: height};
    var canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(width * factor));
    canvas.height = Math.max(1, Math.round(height * factor));
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    release(image);
    return {img: canvas, w: canvas.width, h: canvas.height};
  }

  function setSource(next, file) {
    release(src && src.img);
    src = next;
    sourceFile = file;
    pointers.clear();
    pinch = null;
    rot = 0;
    zoom = 1;
    px = 0;
    py = 0;
    ui.zoom.value = "1";
    ui.editor.hidden = false;
    showError("");
    ui.save.disabled = false;
    requestAnimationFrame(function () {
      render();
      ui.stage.focus({preventScroll: true});
    });
  }

  function pictureType(file) {
    var type = String(file && file.type || "").toLowerCase();
    if (type === "image/jpg") type = "image/jpeg";
    if (TYPES.indexOf(type) !== -1) return type;
    var name = String(file && file.name || "").toLowerCase();
    if (/\.jpe?g$/.test(name)) return "image/jpeg";
    if (/\.png$/.test(name)) return "image/png";
    if (/\.webp$/.test(name)) return "image/webp";
    return "";
  }

  function loadFile(file) {
    var version = ++loadVersion;
    function currentLoad() { return pending && dialog.open && version === loadVersion; }
    showError("");
    if (!pictureType(file)) {
      showError(COPY.type);
      ui.save.disabled = !src;
      return;
    }
    if (file.size > MAX_FILE) {
      showError(COPY.big);
      ui.save.disabled = !src;
      return;
    }
    ui.save.disabled = true;
    var viaElement = function () {
      var url = URL.createObjectURL(file);
      var image = new Image();
      image.onload = function () {
        if (currentLoad()) setSource(shrink(image, image.naturalWidth, image.naturalHeight), file);
        URL.revokeObjectURL(url);
      };
      image.onerror = function () {
        if (currentLoad()) { showError(COPY.unreadable); ui.save.disabled = !src; }
        URL.revokeObjectURL(url);
      };
      image.src = url;
    };
    if (!root.createImageBitmap) return viaElement();
    createImageBitmap(file, {imageOrientation: "from-image"}).then(function (bitmap) {
      if (currentLoad()) setSource(shrink(bitmap, bitmap.width, bitmap.height), file);
      else release(bitmap);
    }).catch(function () { if (currentLoad()) viaElement(); });
  }

  function setZoom(value) {
    zoom = limitedZoom(value);
    ui.zoom.value = String(zoom);
    render();
  }

  function settle(value) {
    var resolve = pending;
    pending = null;
    loadVersion += 1;
    pointers.clear();
    pinch = null;
    release(src && src.img);
    src = null;
    sourceFile = null;
    clearTimeout(previewTimer);
    if (dialog && dialog.open) dialog.close();
    if (resolve) resolve(value);
  }

  function focusables() {
    return Array.prototype.filter.call(dialog.querySelectorAll("button, input, [tabindex='0']"), function (node) {
      return !node.disabled && node.getAttribute("aria-hidden") !== "true" && !node.closest("[hidden]");
    });
  }

  function onKeydown(event) {
    if (!dialog.open) return;
    if (event.key === "Tab") {
      var nodes = focusables();
      if (!nodes.length) return;
      var first = nodes[0];
      var last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
      return;
    }
    if (!src || event.target.matches("input")) return;
    var step = event.shiftKey ? 40 : 10;
    switch (event.key) {
      case "ArrowLeft": px -= step; break;
      case "ArrowRight": px += step; break;
      case "ArrowUp": py -= step; break;
      case "ArrowDown": py += step; break;
      case "+":
      case "=": setZoom(zoom + 0.1); event.preventDefault(); return;
      case "-":
      case "_": setZoom(zoom - 0.1); event.preventDefault(); return;
      case "0": zoom = 1; px = 0; py = 0; ui.zoom.value = "1"; break;
      default: return;
    }
    event.preventDefault();
    render();
  }

  function laurel(side, pairs) {
    if (!pairs) return "";
    // The same drawing as laurelBranch in app.js: a branch that follows the portrait's circle.
    var leaves = ["M-17.6 54.2Q-33.7 63.2 -43.9 47.9Q-30.1 48.1 -17.6 54.2Z", "M-39.6 41Q-58 42.1 -60.5 23.8Q-48.1 30.1 -39.6 41Z", "M-53.6 19.5Q-70.6 12.4 -64.8 -5.1Q-56.5 6 -53.6 19.5Z", "M-56.7 -6Q-68.8 -19.8 -56 -33Q-53.3 -19.4 -56.7 -6Z", "M-48.3 -30.2Q-53.2 -48 -35.9 -54.2Q-39.4 -40.8 -48.3 -30.2Z"];
    var stems = ["", "M-4 56.9A57 57 0 0 1 -19 53.7", "M-4 56.9A57 57 0 0 1 -40.7 40", "M-4 56.9A57 57 0 0 1 -54.1 18.1", "M-4 56.9A57 57 0 0 1 -56.5 -7.4", "M-4 56.9A57 57 0 0 1 -47.5 -31.5"];
    return '<svg class="laurel-branch laurel-' + side + '" viewBox="-76 -66 76 132" aria-hidden="true"><path class="laurel-stem" d="' + stems[pairs] + '"/>' + leaves.slice(0, pairs).map(function (path) { return '<path class="laurel-leaf" d="' + path + '"/>'; }).join("") + '</svg>';
  }

  function ensureDialog() {
    if (dialog) return;
    dialog = document.createElement("dialog");
    dialog.className = "crop-dialog";
    dialog.innerHTML = '<div class="dialog-head"><h2 id="crop-title"></h2><button type="button" class="close-dialog" data-crop-cancel></button></div><p class="error" data-crop-error role="alert" hidden></p><div class="crop-layout"><div><div class="crop-stage" data-crop-stage tabindex="0" role="group"><canvas data-crop-canvas></canvas></div><p class="small muted" data-crop-hint></p><label class="crop-zoom"><span data-crop-zoom-label></span><input type="range" data-crop-zoom min="1" max="4" step="0.01" value="1"></label><div class="crop-actions"><button type="button" class="btn btn-outline btn-small" data-crop-rotate></button><button type="button" class="btn btn-outline btn-small" data-crop-reset></button><label class="btn btn-outline btn-small"><input class="crop-file" data-crop-file type="file" accept="image/jpeg,image/png,image/webp"><span data-crop-change></span></label></div><p class="crop-warn" data-crop-warn role="status" hidden></p><div class="row"><button type="button" class="btn btn-primary" data-crop-save></button><button type="button" class="btn btn-outline" data-crop-cancel></button></div></div><div><h3 data-crop-preview-title></h3><div data-crop-avatar><div class="laurel-portrait">' + laurel("left") + '<img class="corner-avatar" data-crop-face alt="" width="120" height="120">' + laurel("right") + '</div><div class="crop-sizes"><figure><img class="crop-circle crop-84" data-crop-face alt="" width="84" height="84"><span data-crop-card></span></figure><figure><img class="crop-circle crop-36" data-crop-face alt="" width="36" height="36"><span data-crop-header></span></figure><figure><img class="crop-circle crop-29" data-crop-face alt="" width="29" height="29"><span data-crop-games></span></figure></div><p class="small muted" data-crop-note></p></div><div data-crop-cover hidden><div class="crop-board"><img data-crop-cover-img alt="" width="1600" height="520"></div><p class="small muted" data-crop-board></p></div></div></div>';
    document.body.appendChild(dialog);
    ui = {
      stage: dialog.querySelector("[data-crop-stage]"),
      canvas: dialog.querySelector("[data-crop-canvas]"),
      zoom: dialog.querySelector("[data-crop-zoom]"),
      warn: dialog.querySelector("[data-crop-warn]"),
      error: dialog.querySelector("[data-crop-error]"),
      save: dialog.querySelector("[data-crop-save]"),
      editor: dialog.querySelector(".crop-stage"),
      faces: dialog.querySelectorAll("[data-crop-face]"),
      cover: dialog.querySelector("[data-crop-cover-img]"),
      avatarPreview: dialog.querySelector("[data-crop-avatar]"),
      coverPreview: dialog.querySelector("[data-crop-cover]")
    };
    label(dialog.querySelector("#crop-title"), COPY.title);
    label(dialog.querySelector("[data-crop-hint]"), COPY.hint);
    label(dialog.querySelector("[data-crop-zoom-label]"), COPY.zoom);
    label(dialog.querySelector("[data-crop-rotate]"), COPY.rotate);
    label(dialog.querySelector("[data-crop-reset]"), COPY.reset);
    label(dialog.querySelector("[data-crop-change]"), COPY.change);
    label(dialog.querySelector("[data-crop-save]"), COPY.save);
    dialog.querySelectorAll("[data-crop-cancel]").forEach(function (button, index) {
      if (index === 0) {
        button.dataset.a = COPY.close;
        button.setAttribute("aria-label", tr(COPY.close));
        button.textContent = "×";
        return;
      }
      label(button, COPY.cancel);
    });
    label(dialog.querySelector("[data-crop-preview-title]"), COPY.preview);
    label(dialog.querySelector("[data-crop-card]"), COPY.card);
    label(dialog.querySelector("[data-crop-header]"), COPY.header);
    label(dialog.querySelector("[data-crop-games]"), COPY.games);
    label(dialog.querySelector("[data-crop-note]"), COPY.note);
    label(dialog.querySelector("[data-crop-board]"), COPY.board);
    ui.stage.dataset.a = COPY.stage;
    ui.stage.setAttribute("aria-label", tr(COPY.stage));
    ui.zoom.dataset.a = COPY.zoom;
    ui.zoom.setAttribute("aria-label", tr(COPY.zoom));
    dialog.setAttribute("aria-labelledby", "crop-title");
    dialog.addEventListener("cancel", function (event) {
      event.preventDefault();
      settle(null);
    });
    dialog.addEventListener("click", function (event) {
      if (event.target.closest("[data-crop-cancel]")) settle(null);
      if (event.target.closest("[data-crop-rotate]")) { rot = (rot + 90) % 360; px = 0; py = 0; render(); }
      if (event.target.closest("[data-crop-reset]")) { rot = 0; zoom = 1; px = 0; py = 0; ui.zoom.value = "1"; render(); }
      if (event.target.closest("[data-crop-save]")) savePicture();
    });
    dialog.addEventListener("keydown", onKeydown);
    ui.zoom.addEventListener("input", function () { setZoom(Number(ui.zoom.value)); });
    dialog.querySelector("[data-crop-file]").addEventListener("change", function (event) {
      var file = event.target.files && event.target.files[0];
      if (file) loadFile(file);
      event.target.value = "";
    });
    ui.stage.addEventListener("pointerdown", function (event) {
      try { ui.stage.setPointerCapture(event.pointerId); } catch (error) { /* already captured */ }
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      if (pointers.size === 2) pinch = pinchDistance();
    });
    ui.stage.addEventListener("pointermove", function (event) {
      if (!pointers.has(event.pointerId) || !src) return;
      var previous = pointers.get(event.pointerId);
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      if (pointers.size === 1) {
        px += event.clientX - previous.x;
        py += event.clientY - previous.y;
        render();
      } else if (pointers.size === 2 && pinch) {
        var next = pinchDistance();
        setZoom(pinch.zoom * next.dist / pinch.dist);
      }
    });
    ["pointerup", "pointercancel"].forEach(function (name) {
      ui.stage.addEventListener(name, function (event) {
        pointers.delete(event.pointerId);
        if (pointers.size < 2) pinch = null;
      });
    });
    ui.stage.addEventListener("wheel", function (event) {
      if (!src) return;
      event.preventDefault();
      setZoom(zoom * Math.exp(-event.deltaY * 0.0015));
    }, {passive: false});
    root.addEventListener("resize", function () { if (dialog.open) requestAnimationFrame(render); });
  }

  function pinchDistance() {
    var points = Array.from(pointers.values());
    return {dist: Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y), zoom: zoom};
  }

  function applyKind(options) {
    var cover = kind === "cover";
    ui.stage.classList.toggle("cover", cover);
    ui.avatarPreview.hidden = cover;
    ui.coverPreview.hidden = !cover;
    var pairs = Math.max(0, Math.min(5, Math.floor(Number(options && options.laurelPairs) || 0)));
    ui.avatarPreview.querySelectorAll(".laurel-branch").forEach(function (branch) { branch.remove(); });
    ui.avatarPreview.querySelector(".laurel-portrait").insertAdjacentHTML("beforeend", laurel("left", pairs) + laurel("right", pairs));
  }

  function savePicture() {
    if (!src) return;
    var savingFor = pending;
    var savingKind = kind;
    var savingSource = sourceFile;
    var size = outputSize(kind);
    var canvas = document.createElement("canvas");
    canvas.width = size.width;
    canvas.height = size.height;
    measure();
    var offset = clampOffset(currentState());
    px = offset.x;
    py = offset.y;
    drawTo(canvas, size.width, size.height, size.width / viewWidth);
    ui.save.disabled = true;
    var finish = function (blob) {
      if (pending !== savingFor) return;
      if (!blob) {
        ui.save.disabled = false;
        showError(COPY.unreadable);
        return;
      }
      settle({blob: blob, filename: outputName(savingKind, blob.type), previewUrl: URL.createObjectURL(blob), source: savingSource});
    };
    canvas.toBlob(function (blob) {
      if (blob && blob.type === "image/webp") finish(blob);
      else canvas.toBlob(finish, "image/jpeg", 0.9);
    }, "image/webp", 0.9);
  }

  function open(file, options) {
    if (pending) settle(null);
    if (typeof document === "undefined" || typeof document.createElement !== "function") {
      return Promise.reject(new Error("The picture cropper is unavailable."));
    }
    kind = options && options.kind === "cover" ? "cover" : "avatar";
    return new Promise(function (resolve, reject) {
      pending = resolve;
      try {
        ensureDialog();
        applyKind(options);
        release(src && src.img);
        src = null;
        ui.editor.hidden = false;
        ui.save.disabled = true;
        showError("");
        dialog.showModal();
        loadFile(file);
      } catch (error) {
        pending = null;
        if (dialog && dialog.open) dialog.close();
        reject(error);
      }
    });
  }

  var api = {
    coverScale: coverScale,
    clampOffset: clampOffset,
    sourceRect: sourceRect,
    outputSize: outputSize,
    rotatedSize: rotatedSize,
    open: open
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  root.CBGCropper = api;
})(typeof window === "undefined" ? globalThis : window);
