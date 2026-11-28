import assert from 'node:assert/strict';
import test from 'node:test';
import '../app/static/revival/picture-cropper.js';

const crop = globalThis.CBGCropper;

function zoomOf(zoom) {
  const value = Number(zoom);
  if (!Number.isFinite(value)) return 1;
  return Math.min(4, Math.max(1, value));
}

test('output sizes are the avatar and cover upload sizes', () => {
  assert.deepEqual(crop.outputSize('avatar'), {width: 512, height: 512});
  assert.deepEqual(crop.outputSize('cover'), {width: 1600, height: 520});
});

test('rotation swaps the covered photo only on quarter turns', () => {
  assert.deepEqual(crop.rotatedSize(30, 10, 0), {width: 30, height: 10});
  assert.deepEqual(crop.rotatedSize(30, 10, 90), {width: 10, height: 30});
  assert.deepEqual(crop.rotatedSize(30, 10, 180), {width: 30, height: 10});
  assert.deepEqual(crop.rotatedSize(30, 10, 270), {width: 10, height: 30});
  assert.deepEqual(crop.rotatedSize(30, 10, -90), {width: 10, height: 30});
});

test('the frame stays inside the photo at every zoom and rotation', () => {
  const photos = [
    {width: 4000, height: 3000},
    {width: 800, height: 2000},
    {width: 1600, height: 520},
    {width: 100, height: 80},
  ];
  const views = [
    {viewWidth: 340, viewHeight: 340},
    {viewWidth: 640, viewHeight: 208},
  ];
  for (const photo of photos) {
    for (const view of views) {
      for (const rotation of [0, 90, 180, 270, -90, 360]) {
        for (const zoom of [0.2, 1, 1.7, 4, 9]) {
          const state = {...photo, ...view, rotation, zoom, x: 1e9, y: -1e9};
          const rect = crop.sourceRect(state);
          const box = crop.rotatedSize(photo.width, photo.height, rotation);
          const scale = crop.coverScale(photo.width, photo.height, rotation, view.viewWidth, view.viewHeight) * zoomOf(zoom);
          const maxX = Math.max(0, (box.width * scale - view.viewWidth) / 2);
          const maxY = Math.max(0, (box.height * scale - view.viewHeight) / 2);
          const offset = crop.clampOffset(state);
          assert.ok(Math.abs(offset.x - maxX) < 1e-6, 'pan x');
          assert.ok(Math.abs(offset.y + maxY) < 1e-6, 'pan y');
          assert.ok(rect.x >= -1e-6);
          assert.ok(rect.y >= -1e-6);
          assert.ok(rect.x + rect.width <= box.width + 1e-6);
          assert.ok(rect.y + rect.height <= box.height + 1e-6);
          assert.ok(Math.abs(rect.width * scale - view.viewWidth) < 1e-4);
          assert.ok(Math.abs(rect.height * scale - view.viewHeight) < 1e-4);
        }
      }
    }
  }
});

test('source rectangle is centred on the clamped pan', () => {
  const state = {width: 2000, height: 1000, rotation: 0, zoom: 2, viewWidth: 400, viewHeight: 200, x: 50, y: -20};
  const rect = crop.sourceRect(state);
  const offset = crop.clampOffset(state);
  const box = crop.rotatedSize(state.width, state.height, state.rotation);
  const scale = crop.coverScale(state.width, state.height, state.rotation, state.viewWidth, state.viewHeight) * 2;
  assert.deepEqual(offset, {x: 50, y: -20});
  assert.ok(Math.abs(rect.x + rect.width / 2 - (box.width / 2 - offset.x / scale)) < 1e-6);
  assert.ok(Math.abs(rect.y + rect.height / 2 - (box.height / 2 - offset.y / scale)) < 1e-6);
});
