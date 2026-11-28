"""Keep folder validation diagnostics visible in the production interface."""
import json
from pathlib import Path
import subprocess
import unittest

from tests import test_folder_upload as folders


STATIC = Path(__file__).resolve().parents[1] / 'app/static/revival'
TYPE_ERROR = 'File type not allowed in game folder: {path}'
INDEX_ERROR = 'Include an index.html start page at the root or in one top-level folder of the game folder.'


class RevivalUploadErrorTests(unittest.TestCase):
    def render_errors(self, messages):
        script = '''
const fs=require('node:fs'),vm=require('node:vm');
const context={console:{warn(){}},Intl};context.window=context;
vm.createContext(context);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
const messages=JSON.parse(process.argv[2]);
console.log(JSON.stringify(Object.fromEntries(Object.keys(context.CBGCopy).map(lang=>[
 lang,messages.map(message=>context.CBGI18n.error(message,lang))
]))));
'''
        result = subprocess.run(['node', '-e', script, str(STATIC / 'i18n-complete.js'),
                                 json.dumps(messages)], capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_actual_folder_errors_reach_all_ten_locales_with_original_filenames(self):
        fixture = folders.FolderUploadTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        files = [('Garden/install.exe', b'unsupported native program'),
                 ('Garden/bundle.zip', b'unsupported nested archive'),
                 ('Garden/Game.html', folders.HTML)]
        with fixture.post(files) as response:
            self.assertEqual(response.status_code, 200)
            from html import unescape
            import re
            block = re.search(r'<ul class="error-list">(.*?)</ul>', response.get_data(as_text=True), re.S)
            self.assertIsNotNone(block)
            messages = [unescape(value) for value in re.findall(r'<li>(.*?)</li>', block[1], re.S)]
        self.assertEqual(messages, [TYPE_ERROR.format(path='Garden/bundle.zip'),
                                    TYPE_ERROR.format(path='Garden/install.exe'), INDEX_ERROR])
        results = self.render_errors(['\n'.join(messages)])
        self.assertEqual(len(results), 10)
        for locale, rendered in results.items():
            with self.subTest(locale=locale):
                catalog = json.loads((STATIC / 'locales' / (locale + '.json')).read_text())
                expected = [catalog[TYPE_ERROR].replace('{path}', path)
                            for path in ['Garden/bundle.zip', 'Garden/install.exe']]
                expected.append(catalog[INDEX_ERROR])
                self.assertEqual(rendered, ['\n'.join(expected)])
        with fixture.fx.db() as db:
            self.assertEqual(fixture.fx.fetchone(db, 'SELECT COUNT(*) AS n FROM games')['n'], 0)

    def test_unknown_validation_message_is_preserved_and_network_failure_stays_localized(self):
        message = 'New package validation rule: Garden/unusual.js'
        results = self.render_errors([message, 'Failed to fetch', ''])
        for locale, rendered in results.items():
            with self.subTest(locale=locale):
                catalog = json.loads((STATIC / 'locales' / (locale + '.json')).read_text())
                generic = catalog['The request could not be completed. Please try again.']
                self.assertEqual(rendered, [message, generic, generic])


if __name__ == '__main__':
    unittest.main()
