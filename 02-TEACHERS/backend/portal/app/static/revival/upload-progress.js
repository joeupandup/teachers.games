/* Visible upload progress. A search engine is not involved; this replaces fetch()
   for large game files because fetch cannot report how many bytes have left. */
(function (root) {
  "use strict";

  var GAME_PACKAGE_MAX_BYTES = 50 * 1024 * 1024;
  var INDIVIDUAL_FILE_MAX_BYTES = 25 * 1024 * 1024;
  var EXTRACTED_GAME_MAX_FILES = 5000;

  function formatBytes(bytes) {
    var amount = Number(bytes) || 0;
    if (amount < 1024) return Math.round(amount) + " B";
    if (amount < 1048576) return (Math.round(amount / 1024 * 10) / 10).toFixed(1) + " KB";
    return (Math.round(amount / 1048576 * 10) / 10).toFixed(1) + " MB";
  }

  function estimateTransfer(samples, now, loaded, total) {
    samples.push([now, loaded]);
    while (samples.length > 2 && now - samples[0][0] > 3000) samples.shift();
    var elapsed = (now - samples[0][0]) / 1000;
    var speed = elapsed > 0.4 ? (loaded - samples[0][1]) / elapsed : 0;
    if (speed < 0) speed = 0;
    return {speed: speed, secondsLeft: speed > 0 ? Math.max(0, (total - loaded) / speed) : null};
  }

  function utf8Length(text) {
    return new TextEncoder().encode(String(text || "")).length;
  }

  // The server packs a chosen folder into one uncompressed ZIP and applies the
  // 50 MiB rule to that ZIP (app/services/folder_upload.py). ZIP adds a 30-byte
  // local header and a 46-byte directory entry, each holding the path, per file,
  // and a 22-byte end record.
  function folderZipBytes(fileBytes, paths) {
    return paths.reduce(function (sum, path) { return sum + 76 + 2 * utf8Length(path); }, fileBytes + 22);
  }

  function precheck(files, options) {
    // The 25 MiB boundary applies to files inside a project. A standalone
    // HTML file or the compressed ZIP itself has the 50 MiB package boundary.
    var individualFiles = !options || options.individualFiles !== false;
    var folder = !!(options && options.folder);
    var list = [];
    var count = files && typeof files.length === "number" ? files.length : 0;
    for (var index = 0; index < count; index += 1) list.push(files[index]);
    var total = 0;
    var problems = [];
    var big = null;
    list.forEach(function (file) {
      var size = Number(file && file.size) || 0;
      total += size;
      if (individualFiles && !big && size > INDIVIDUAL_FILE_MAX_BYTES) {
        big = {code: "file", name: (file && (file.webkitRelativePath || file.name)) || "", size: size};
      }
    });
    var packageBytes = folder
      ? folderZipBytes(total, list.map(function (file) { return (file && (file.webkitRelativePath || file.name)) || ""; }))
      : total;
    if (total > GAME_PACKAGE_MAX_BYTES) problems.push({code: "package", total: total});
    else if (packageBytes > GAME_PACKAGE_MAX_BYTES) problems.push({code: "names", total: packageBytes});
    if (big) problems.push(big);
    if (list.length > EXTRACTED_GAME_MAX_FILES) problems.push({code: "count", count: list.length});
    return {ok: problems.length === 0, total: total, packageBytes: packageBytes, count: list.length, problems: problems};
  }

  function classifyFailure(err) {
    if (!err) return "http";
    if (err.kind === "aborted" || err.kind === "cancel" || err.name === "AbortError") return "cancel";
    if (err.kind === "network") return "network";
    if (err.status === 413) return "413";
    if (typeof err.status === "number" && err.status >= 400) return "http";
    return "";
  }

  function uploadWithProgress(opts) {
    return new Promise(function (resolve, reject) {
      var settled = false;
      function finish(value) { if (!settled) { settled = true; resolve(value); } }
      function fail(error) { if (!settled) { settled = true; reject(error); } }
      if (opts.signal && opts.signal.aborted) { fail({kind: "aborted"}); return; }
      var xhr = new XMLHttpRequest();
      xhr.open("POST", opts.url);
      if (opts.headers) Object.keys(opts.headers).forEach(function (name) { xhr.setRequestHeader(name, opts.headers[name]); });
      xhr.upload.onprogress = function (event) {
        if (event.lengthComputable && opts.onProgress) opts.onProgress(event.loaded, event.total);
      };
      xhr.upload.onload = function () { if (opts.onUploaded) opts.onUploaded(); };
      xhr.onload = function () {
        var result = {status: xhr.status, body: xhr.responseText, responseURL: xhr.responseURL || "", url: opts.url};
        if (xhr.status >= 200 && xhr.status < 300) finish(result);
        else fail({kind: "http", status: xhr.status, body: xhr.responseText, responseURL: xhr.responseURL || "", url: opts.url});
      };
      xhr.onerror = function () { fail({kind: "network"}); };
      xhr.onabort = function () { fail({kind: "aborted"}); };
      if (opts.signal) opts.signal.addEventListener("abort", function () { xhr.abort(); });
      xhr.send(opts.body);
    });
  }

  var api = {
    GAME_PACKAGE_MAX_BYTES: GAME_PACKAGE_MAX_BYTES,
    INDIVIDUAL_FILE_MAX_BYTES: INDIVIDUAL_FILE_MAX_BYTES,
    EXTRACTED_GAME_MAX_FILES: EXTRACTED_GAME_MAX_FILES,
    formatBytes: formatBytes,
    estimateTransfer: estimateTransfer,
    folderZipBytes: folderZipBytes,
    precheck: precheck,
    classifyFailure: classifyFailure,
    uploadWithProgress: uploadWithProgress,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  root.CBGUpload = api;
})(typeof window === "undefined" ? globalThis : window);
