"""The maker's local handover and file intake share a bounded UTF-8 reader."""
from hashlib import sha256
from pathlib import Path
import subprocess
import unittest
import shutil


PORTAL = Path(__file__).resolve().parents[1]


class LessonTextIntakeTests(unittest.TestCase):
    def test_pinned_classic_and_module_read_and_write_the_same_browser_text(self):
        manifest = PORTAL / "app/vendor/lesson_text_reader/SHA256SUMS"
        hashes = {name: digest for digest, name in map(str.split, manifest.read_text(encoding="ascii").splitlines())}
        vendor = PORTAL / "app/static/revival/vendor"
        module, classic = vendor / "lesson-text-reader.mjs", vendor / "lesson-text-reader.js"
        for path in (module, classic):
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), hashes[path.name])
        program = r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {runInNewContext} from 'node:vm';
const module = await import(pathToFileURL(process.argv[1]));
const context = {TextEncoder};
runInNewContext(readFileSync(process.argv[2], 'utf8'), context);
const classic = context.LessonTextReader;
const source = 'Leading note\nLESSON\nTitle: Pairs \\| words\nWORDS\napple\nEND LESSON\nLESSON\nTitle: Questions\nQUESTIONS\nWhat is this?\nNOTE: Add an answer.\nEND LESSON';
const parsed = module.readText(source);
assert.equal(JSON.stringify(classic.readText(source)), JSON.stringify(parsed));
assert.equal(parsed.lessons.length, 2);
assert.equal(parsed.lessons[0].title, 'Pairs | words');
assert.equal(parsed.lessonSources[0].problems.length, 0);
assert.ok(parsed.lessonSources[1].problems.some(mark => mark.severity === 'red' && mark.line === 10));
const written = module.toText(parsed.lessons[0]);
assert.equal(classic.toText(parsed.lessons[0]), written);
assert.ok(written.includes('Title: Pairs \\| words\n'));
assert.ok(written.endsWith('END LESSON\n'));
assert.deepEqual(module.readText(written).lessons, [parsed.lessons[0]]);
"""
        result = subprocess.run(["node", "--input-type=module", "-e", program, str(module), str(classic)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ls95_to_ls97_local_handoff_file_and_text_filename(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node is needed to check the actual maker text helper")
        source = PORTAL / "app/static/revival/lesson-text.js"
        script = r"""
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {runInNewContext} = require('node:vm');
const {crc32} = require('node:zlib');
const ctx = {TextDecoder, atob, btoa, Uint8Array};
const runtime = fs.readFileSync(process.argv[1], 'utf8');
runInNewContext(runtime, ctx);
const helper = ctx.CBGLessonText;
const valid = 'LESSON\nTitle: Rain\nAges: 11–13\nLevel: Grade Seven\nSubject: Science\nTaught in: 國語\nMeanings in: none\nWORDS\n雨水\nEND LESSON';
function packet(value) {
  const bytes = Buffer.from(value);
  return `#draft=j.${bytes.toString('base64url')}.${crc32(bytes).toString(16).padStart(8,'0')}`;
}
async function test() {
  const handoff = packet(valid);
  assert.equal(helper.handoff(handoff).text, valid);
  assert.equal(helper.handoff('#draft=j.MTIzNDU2Nzg5.cbf43926').text, '123456789');
  assert.equal(helper.handoff('#draft=j..00000000').text, '');
  const limit = packet('x'.repeat(23987));
  assert.equal(limit.length - 1, 32000);
  assert.equal(helper.handoff(limit).text.length, 23987);
  for (const bad of [packet([0xff]), packet('x'.repeat(23988)), `${handoff}&${handoff.slice(1)}`,
    `${handoff}&other=1`, `#other=1&${handoff.slice(1)}`, '#draft', '#draft=z.eA.8cdc1683',
    '#draft=j.MTIzNDU2Nzg5.CBF43926', '#draft=j.MTIzNDU2Nzg5.00000000',
    packet('f').replace('.Zg.', '.Zh.'), packet('f').replace('.Zg.', '.Zg==.'), '#lesson-text=eA']) {
    const invalid = helper.handoff(bad);
    assert.equal(invalid.handled, true, bad.slice(0, 40));
    assert.equal(invalid.text, null, bad.slice(0, 40));
  }
  assert.equal(helper.handoff('#lesson-guide').handled, false);
  assert.equal(helper.handoff('#main').handled, false);
  const addresses = [];
  const early = {TextDecoder, atob, btoa, Uint8Array,
    document:{currentScript:{hasAttribute: name => name === 'data-maker-handoff'}},
    location:{hash:handoff, pathname:'/local/make-a-lesson', search:'?lang=en'},
    history:{state:1, replaceState(...values) { addresses.push(values); }}};
  runInNewContext(runtime, early);
  assert.deepEqual(addresses, [[1, '', '/local/make-a-lesson?lang=en']]);
  assert.equal(early.CBGLessonText.takeHandoff().text, valid);
  assert.equal(early.CBGLessonText.takeHandoff().handled, false);
  const fields = helper.classFields(valid, ['Science']);
  assert.equal(fields.ages, '11–13');
  assert.equal(fields.level, 'Grade Seven');
  assert.equal(fields.subject, 'Science');
  assert.equal(fields.words, '繁體中文');
  assert.equal(fields.meanings, 'none');
  const unknown = 'LESSON\nSubject: constructor\nTaught in: __proto__\nMeanings in: constructor\nWORDS\nrain\nEND LESSON';
  assert.deepEqual(Object.keys(helper.classFields(unknown, ['Science'])), []);
  assert.equal(await helper.fromFile(new File([valid], 'sample.lesson.txt')), valid);
  assert.equal(await helper.fromFile(new File(['\uFEFF'+valid], 'sample.txt')), '\uFEFF'+valid);
  assert.equal((await helper.fromFile(new File(['x'.repeat(256*1024)], 'max.md'))).length, 256*1024);
  let opened = false;
  await assert.rejects(helper.fromFile({name:'over.txt', size:256*1024+1, arrayBuffer(){opened = true;}}));
  assert.equal(opened, false);
  await assert.rejects(helper.fromFile(new File([valid], 'sample.pdf')));
  await assert.rejects(helper.fromFile(new File([Uint8Array.of(0xff)], 'invalid.txt')));
  assert.equal(helper.filename('Rain / snow\\ice'), 'Rain - snow-ice.lesson.txt');
  assert.equal(helper.filename(' '), 'lesson.lesson.txt');
}
test().catch(err => {console.error(err); process.exitCode = 1;});
"""
        result = subprocess.run([node, "-e", script, str(source)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
