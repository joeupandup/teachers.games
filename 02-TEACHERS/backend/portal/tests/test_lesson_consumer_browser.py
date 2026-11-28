"""Acceptance tests for the same ESM consumer check used by lesson preview."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest


PORTAL = Path(__file__).resolve().parents[1]
VENDOR = PORTAL / "app/vendor/lesson_consumer_red"
VECTORS_SHA256 = "1c1e500b01e3b3db68575cd3fb26b23618100318f97fd1bf129752610f3a3a53"


class BrowserConsumerSafetyTests(unittest.TestCase):
    def test_browser_delivery_is_reproducible_from_the_pinned_reference(self):
        check = subprocess.run([sys.executable, "-B", "scripts/build_lesson_consumer_browser.py", "--check"],
                               cwd=PORTAL, text=True, capture_output=True, timeout=10)
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_the_shipped_esm_matches_all_270_accepted_consumer_vectors(self):
        self.assertEqual(sha256((VENDOR / "consumer-red-vectors.json").read_bytes()).hexdigest(), VECTORS_SHA256)
        program = r"""
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {
  consumerLessonErrors, consumerTextErrors, skeleton,
} from './app/static/revival/lesson-consumer-safety.mjs';

const require = createRequire(resolve('app/vendor/lesson_consumer_red/consumer-red.cjs'));
const reference = require('./consumer-red.cjs');
const {vectors, testWordLists} = require('./consumer-red-vectors.json');
const rows = [];
for (const vector of vectors) {
  const wordLists = vector.testRows ? testWordLists : undefined;
  const actual = Object.hasOwn(vector, 'lesson') ? consumerLessonErrors(vector.lesson, wordLists)
    : Object.hasOwn(vector, 'normal') ? skeleton(vector.text)
    : consumerTextErrors(vector.text, {language: vector.language, wordLists});
  assert.deepEqual(actual, Object.hasOwn(vector, 'normal') ? vector.normal : vector.want, vector.name);
  rows.push([vector.name, actual]);
}
const digest = createHash('sha256').update(JSON.stringify(rows), 'utf8').digest('hex');
assert.equal(rows.length, 270);
assert.deepEqual([rows.length, digest], reference.runVectors());
"""
        check = subprocess.run(["node", "--input-type=module", "-e", program], cwd=PORTAL,
                               text=True, capture_output=True, timeout=20)
        self.assertEqual(check.returncode, 0, check.stderr)
