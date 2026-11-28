import assert from "node:assert/strict";
import test from "node:test";
import "../app/static/revival/upload-progress.js";

const upload = globalThis.CBGUpload;

class FakeRequest {
  constructor() {
    this.upload = {};
    this.headers = {};
    this.status = 0;
    this.responseText = "";
    this.responseURL = "";
    FakeRequest.current = this;
  }
  open(method, url) { this.method = method; this.url = url; }
  setRequestHeader(name, value) { this.headers[name] = value; }
  send(body) { this.body = body; }
  abort() { if (this.onabort) this.onabort(); }
}

test("formatBytes uses B, KB and MB", () => {
  assert.equal(upload.formatBytes(0), "0 B");
  assert.equal(upload.formatBytes(1536), "1.5 KB");
  assert.equal(upload.formatBytes(4.8 * 1024 * 1024), "4.8 MB");
  assert.equal(upload.formatBytes(8 * 1024 * 1024), "8.0 MB");
});

test("time left is averaged over the last 3 seconds", () => {
  const samples = [];
  const start = upload.estimateTransfer(samples, 0, 0, 8 * 1024 * 1024);
  assert.equal(start.speed, 0);
  assert.equal(start.secondsLeft, null);
  const moving = upload.estimateTransfer(samples, 3000, 3 * 1024 * 1024, 8 * 1024 * 1024);
  assert.ok(Math.abs(moving.speed - 1024 * 1024) < 1);
  assert.ok(Math.abs(moving.secondsLeft - 5) < 0.01);
  const crowded = [[0, 0], [1000, 100], [2000, 200]];
  upload.estimateTransfer(crowded, 6000, 800, 1000);
  assert.equal(crowded[0][0], 2000);
  assert.equal(crowded.at(-1)[0], 6000);
});

test("precheck enforces the package, file and count limits", () => {
  const small = upload.precheck([{name: "index.html", size: 1024}, {name: "pic.png", size: 2048}]);
  assert.equal(small.ok, true);
  assert.equal(small.total, 3072);
  const huge = upload.precheck([{name: "game.zip", size: 60 * 1024 * 1024}]);
  assert.equal(huge.ok, false);
  assert.deepEqual(huge.problems.map(item => item.code), ["package", "file"]);
  const oneBig = upload.precheck([{name: "clip.mp4", size: 26 * 1024 * 1024}]);
  assert.deepEqual(oneBig.problems.map(item => item.code), ["file"]);
  const many = Array.from({length: 5001}, (_, index) => ({name: "f" + index + ".txt", size: 1}));
  const crowded = upload.precheck(many);
  assert.equal(crowded.ok, false);
  assert.equal(crowded.problems.at(-1).code, "count");
  assert.equal(crowded.problems.at(-1).count, 5001);
});

test("classifyFailure names cancel, network loss, 413 and other HTTP errors", () => {
  assert.equal(upload.classifyFailure({kind: "aborted"}), "cancel");
  assert.equal(upload.classifyFailure({kind: "network"}), "network");
  assert.equal(upload.classifyFailure({kind: "http", status: 413}), "413");
  assert.equal(upload.classifyFailure({kind: "http", status: 500}), "http");
  assert.equal(upload.classifyFailure({kind: "http", status: 400}), "http");
  assert.equal(upload.classifyFailure(new Error("Choose an HTML file first.")), "");
});

test("HTML and ZIP packages keep the 50 MiB boundary; folder members keep 25 MiB", () => {
  for (const name of ["game.html", "game.zip"]) {
    assert.equal(upload.precheck([{name, size: 50 * 1024 * 1024}], {individualFiles: false}).ok, true);
    const over = upload.precheck([{name, size: 50 * 1024 * 1024 + 1}], {individualFiles: false});
    assert.deepEqual(over.problems.map(item => item.code), ["package"]);
  }
  assert.equal(upload.precheck([{name: "asset.png", size: 25 * 1024 * 1024}]).ok, true);
  assert.deepEqual(upload.precheck([{name: "asset.png", size: 25 * 1024 * 1024 + 1}]).problems.map(item => item.code), ["file"]);
});

test("a folder counts the ZIP the server builds from it", () => {
  const limit = 50 * 1024 * 1024;
  const quarter = 25 * 1024 * 1024;
  const paths = ["Garden/index.html", "Garden/音效/點擊.ogg"];
  const names = paths.reduce((sum, path) => sum + 76 + 2 * new TextEncoder().encode(path).length, 22);
  assert.equal(upload.folderZipBytes(1000, paths), 1000 + names);
  const folder = (extra) => [
    {webkitRelativePath: paths[0], size: quarter},
    {webkitRelativePath: paths[1], size: limit - names - quarter + extra},
  ];
  const fits = upload.precheck(folder(0), {individualFiles: true, folder: true});
  assert.equal(fits.ok, true);
  assert.equal(fits.packageBytes, limit);
  const over = upload.precheck(folder(1), {individualFiles: true, folder: true});
  assert.deepEqual(over.problems.map(item => item.code), ["names"]);
  assert.equal(over.problems[0].total, limit + 1);
  // Loose files without the folder option are not charged the folder's names.
  assert.equal(upload.precheck(folder(1), {individualFiles: true}).ok, true);
  const files = upload.precheck(folder(names + 1), {individualFiles: true, folder: true});
  assert.equal(files.problems[0].code, "package");
});

test("uploadWithProgress reports progress, then the response", async () => {
  globalThis.XMLHttpRequest = FakeRequest;
  const seen = [];
  const pending = upload.uploadWithProgress({
    url: "/dashboard/games/new?lang=en",
    body: "package",
    headers: {"X-Classboard-Form": "1"},
    onProgress(loaded, total) { seen.push([loaded, total]); },
    onUploaded() { seen.push("uploaded"); },
  });
  const xhr = FakeRequest.current;
  xhr.upload.onprogress({lengthComputable: false, loaded: 1, total: 0});
  xhr.upload.onprogress({lengthComputable: true, loaded: 4.8 * 1024 * 1024, total: 8 * 1024 * 1024});
  xhr.upload.onload();
  xhr.status = 200;
  xhr.responseText = "<p>Saved</p>";
  xhr.responseURL = "http://127.0.0.1:5050/dashboard/games/7/edit";
  xhr.onload();
  const result = await pending;
  assert.deepEqual(seen, [[4.8 * 1024 * 1024, 8 * 1024 * 1024], "uploaded"]);
  assert.equal(result.status, 200);
  assert.equal(result.body, "<p>Saved</p>");
  assert.equal(result.responseURL, "http://127.0.0.1:5050/dashboard/games/7/edit");
  assert.equal(xhr.method, "POST");
  assert.equal(xhr.headers["X-Classboard-Form"], "1");
  assert.equal(xhr.body, "package");
});

test("uploadWithProgress cancel, network loss, 413 and 500", async () => {
  globalThis.XMLHttpRequest = FakeRequest;
  const cancelled = upload.uploadWithProgress({url: "/upload", body: null, signal: new AbortController().signal});
  const cancelRequest = FakeRequest.current;
  cancelRequest.abort();
  await assert.rejects(cancelled, error => error.kind === "aborted");

  const dropped = upload.uploadWithProgress({url: "/upload", body: null});
  FakeRequest.current.onerror();
  await assert.rejects(dropped, error => error.kind === "network");

  const tooBig = upload.uploadWithProgress({url: "/upload", body: null});
  FakeRequest.current.status = 413;
  FakeRequest.current.responseText = "too big";
  FakeRequest.current.onload();
  await assert.rejects(tooBig, error => error.kind === "http" && error.status === 413 && error.body === "too big");

  const broken = upload.uploadWithProgress({url: "/upload", body: null});
  FakeRequest.current.status = 500;
  FakeRequest.current.responseText = "unavailable";
  FakeRequest.current.onload();
  await assert.rejects(broken, error => error.kind === "http" && error.status === 500);
});
