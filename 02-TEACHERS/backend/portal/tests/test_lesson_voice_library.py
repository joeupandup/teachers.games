"""Local fixtures for the library's future eligible-pack controls (LS-80 and LS-81)."""
from datetime import datetime, timedelta, timezone
import json
from html import unescape
from pathlib import Path
import re
import subprocess
import unittest

from tests import test_lesson_moderation as moderation


PORTAL = Path(__file__).resolve().parents[1]


class LessonVoiceLibraryTests(unittest.TestCase):
    def test_only_an_exact_synthetic_grant_exposes_a_control_to_its_owner(self):
        fixture = moderation.LessonModerationTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        from app.services.lesson_records import format, store
        from app.services.lesson_voice import worker
        from app.services.security import iso

        app = fixture.fixture.app
        app.testing = True
        app.config.update(LESSON_APPROVED_LISTING_LANGUAGES=("en",), LESSON_VOICE="stand-in")
        engine = worker.provider("stand-in", testing=True)
        app.extensions["lesson_voice_stand_in"] = engine
        selector = fixture._make()
        submitted = fixture._submit(selector)
        self.assertEqual(submitted.status_code, 200, submitted.get_json())
        public_id = submitted.get_json()["public_id"]
        approved = fixture._action(fixture.editor, public_id, "list")
        self.assertEqual(approved.status_code, 200, approved.get_json())
        page = f"/library/lesson/{public_id}"
        with app.app_context():
            self.assertTrue(worker.prepare_next(engine, lock_path=Path(fixture.fixture.tmp.name) / "voice-library.lock"))

        silent = fixture.owner.get(page)
        self.assertIn(b"Teacher reads", silent.data)
        self.assertNotIn(b"data-lesson-line-audio", silent.data)
        with fixture.fixture.db() as db:
            row = db.execute("SELECT * FROM game_cartridges WHERE public_id=?", (selector,)).fetchone()
            lesson = store.read_version(db, row)
            self.assertTrue(worker.add_test_grant(db, row["id"], row["current_version"], format.lesson_key(lesson),
                "library-preview", iso(datetime.now(timezone.utc) + timedelta(hours=1)), testing=True))

        synthetic = fixture.owner.get(page)
        self.assertEqual(synthetic.status_code, 200)
        self.assertIn("no-store", synthetic.headers["Cache-Control"])
        self.assertEqual(synthetic.data.count(b"data-lesson-line-audio"), 6)
        self.assertIn(b'aria-label="Play apple"', synthetic.data)
        embedded = re.search(r'data-lesson-voice-clips="([^"]+)"', synthetic.get_data(as_text=True))
        self.assertEqual(len(json.loads(unescape(embedded[1]))), 1)
        self.assertNotIn(b"data-lesson-line-audio", fixture.fixture.anon.get(page).data)
        self.assertNotIn(b"data-lesson-line-audio", fixture.editor.get(page).data)
        app.config["LESSON_VOICE"] = "off"
        self.assertNotIn(b"lesson-library-voice.js", fixture.owner.get(page).data)
        app.config["LESSON_VOICE"] = "stand-in"
        app.testing = False
        self.assertNotIn(b"data-lesson-line-audio", fixture.owner.get(page).data)
        app.testing = True
        with fixture.fixture.db() as db:
            db.execute("UPDATE lesson_voice_packs SET sha256=?", ("f" * 64,))
        self.assertNotIn(b"data-lesson-line-audio", fixture.owner.get(page).data)

    def test_controls_start_only_after_click_and_stop_the_previous_source(self):
        program = r"""
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const listeners = {}, stats = {starts: 0, stops: 0};
const entry = {dataset: {lessonVoiceClips: '["YQ=="]'}, addEventListener(name, callback) { listeners[name] = callback; }};
class TestAudioContext {
    async resume() {}
    async decodeAudioData(bytes) { assert.deepEqual([...new Uint8Array(bytes)], [97]); return {}; }
    createBufferSource() {
        return {addEventListener() {}, connect() {}, start() { stats.starts++; }, stop() { stats.stops++; }};
    }
}
function button() {
    const fallback = {hidden: true};
    return {dataset: {lessonLineAudio: '0'}, parentElement: {querySelector() { return fallback; }},
        closest() { return this; }, setAttribute(_name, value) { this.pressed = value; }};
}
async function run() {
    runInNewContext(readFileSync(process.argv[1], 'utf8'), {atob, Uint8Array, AudioContext: TestAudioContext,
        document: {querySelector() { return entry; }}, window: {addEventListener(name, callback) { listeners[name] = callback; }}});
    const first = button(), second = button();
    assert.deepEqual(stats, {starts: 0, stops: 0});
    await listeners.click({target: first});
    assert.equal(first.pressed, 'true');
    await listeners.click({target: second});
    assert.equal(first.pressed, 'false');
    assert.equal(second.pressed, 'true');
    assert.deepEqual(stats, {starts: 2, stops: 1});
    listeners.pagehide();
    assert.equal(second.pressed, 'false');
    assert.deepEqual(stats, {starts: 2, stops: 2});
}
run().catch(error => { console.error(error); process.exitCode = 1; });
"""
        script = PORTAL / "app/static/revival/lesson-library-voice.js"
        result = subprocess.run(["node", "-e", program, str(script)], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
