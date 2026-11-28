"""Folder ingestion, teacher metadata and automatic previews on disposable data."""
import io
import json
import re
import unittest
import zipfile
from unittest.mock import patch

from werkzeug.datastructures import MultiDict, FileStorage
from tests import test_security_remediation as fixtures


HTML = b'<!doctype html>\r\n<html><head><link rel="stylesheet" href="assets/style.css"></head><body><h1>Folder game</h1><script src="assets/main.js"></script></body></html>\r\n'
FILES = [('Garden/index.html', HTML), ('Garden/assets/style.css', b'body{background:#124d48;color:white}'),
         ('Garden/assets/main.js', b'document.querySelector("h1").textContent="Ready to play";')]


class FolderUploadTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def post(self, files=FILES, manifest=True, **extra):
        data = MultiDict({
            'title': 'Folder garden', 'ingest_path': 'folder', 'action': 'publish',
            'licence_id': str(self.fx.licence), 'ownership_attested': '1',
            'age_min': '5', 'age_max': '10', 'classroom_mode': 'Teams', **extra,
            'csrf_token': self.fx.csrf(self.fx.owner),
        })
        if manifest and 'folder_paths' not in extra:
            data['folder_paths'] = json.dumps([name for name, _ in files])
        for name, contents in files:
            data.add('project_files', (io.BytesIO(contents), name.rsplit('/', 1)[-1] if manifest else name))
        return self.fx.owner.post('/dashboard/games/new', data=data)

    def latest(self):
        with self.fx.db() as db:
            return dict(self.fx.fetchone(db, 'SELECT * FROM games ORDER BY id DESC LIMIT 1'))

    def test_folder_preserves_all_file_bytes_hierarchy_and_source_download(self):
        with self.post() as response:
            self.assertEqual(response.status_code, 302, response.data)
        game = self.latest()
        self.assertEqual(game['ingest_path'], 'static_zip')
        self.assertEqual(game['age_band'], '5–10 years')
        self.assertEqual(game['description'], '')
        root = self.fx.config.STORAGE / 'games' / game['public_id'] / 'v1'
        for name, data in FILES:
            self.assertEqual((root / name).read_bytes(), data)
        with zipfile.ZipFile(root / 'source.zip') as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, dict(FILES))
        with self.fx.anon.get('/play-frame/' + game['slug']) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'assets/main.js', response.data)
        with self.fx.anon.get('/game-asset/' + game['slug'] + '/assets/main.js') as response:
            self.assertEqual(response.data, FILES[2][1])

    def test_relative_multipart_names_work_without_manifest_and_over_64_files(self):
        files = FILES + [(f'Garden/assets/file{i}.txt', b'resource') for i in range(80)]
        with self.post(files, manifest=False) as response:
            self.assertEqual(response.status_code, 302, response.data)

    def test_deterministic_package_handles_reordered_browser_file_lists(self):
        from app.services.folder_upload import package_folder
        def pack(items):
            uploads = [FileStorage(io.BytesIO(raw), filename=name) for name, raw in items]
            return package_folder(uploads)[1]
        self.assertEqual(pack(FILES), pack(list(reversed(FILES))))

    def test_finder_metadata_does_not_block_folder_upload_or_become_a_game_asset(self):
        metadata = [('Garden/.DS_Store', b'\x00\x00\x00\x01Bud1Finder metadata'),
                    ('Garden/assets/.DS_Store', b'\x00\x00\x00\x01Bud1nested metadata')]
        for manifest in (True, False):
            with self.subTest(manifest=manifest):
                with self.post(FILES + metadata, manifest=manifest) as response:
                    self.assertEqual(response.status_code, 302)
                game = self.latest()
                root = self.fx.config.STORAGE / 'games' / game['public_id'] / 'v1'
                for name, contents in FILES:
                    self.assertEqual((root / name).read_bytes(), contents)
                for name, _ in metadata:
                    self.assertFalse((root / name).exists())
                # The original upload remains intact in its source package.
                with zipfile.ZipFile(root / 'source.zip') as archive:
                    self.assertEqual({name: archive.read(name) for name in archive.namelist()},
                                     dict(FILES + metadata))
                with self.fx.anon.get('/play-frame/' + game['slug']) as response:
                    self.assertEqual(response.status_code, 200)
                for name in ('.DS_Store', 'assets/.DS_Store'):
                    with self.fx.anon.get('/game-asset/' + game['slug'] + '/' + name) as response:
                        self.assertEqual(response.status_code, 404)

    def test_zip_finder_metadata_outside_wrapper_does_not_hide_the_start_page(self):
        files = FILES + [('.DS_Store', b'Finder metadata'),
                         ('Garden/.DS_Store', b'Folder metadata'),
                         ('Garden/assets/.DS_Store', b'Nested metadata')]
        package = io.BytesIO()
        with zipfile.ZipFile(package, 'w') as archive:
            for name, contents in files:
                archive.writestr(name, contents)
        original = package.getvalue()
        with self.fx.post(self.fx.owner, '/dashboard/games/new', {
            'title': 'Finder ZIP', 'ingest_path': 'static_zip', 'action': 'publish',
            'licence_id': str(self.fx.licence), 'ownership_attested': '1',
            'package': (io.BytesIO(original), 'Garden.zip'),
        }) as response:
            self.assertEqual(response.status_code, 302)
        game = self.latest()
        root = self.fx.config.STORAGE / 'games' / game['public_id'] / 'v1'
        self.assertEqual((root / 'source.zip').read_bytes(), original)
        self.assertEqual({path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()},
                         {name for name, _ in FILES} | {'source.zip'})
        with self.fx.anon.get('/play-frame/' + game['slug']) as response:
            self.assertEqual(response.status_code, 200)

    def test_metadata_name_does_not_bypass_path_or_symlink_rules(self):
        from app.services.game_validate import validate_zip_bytes
        for name, attributes in (('../.DS_Store', None), ('Garden/.DS_Store', (0o120777 << 16))):
            with self.subTest(name=name):
                package = io.BytesIO()
                with zipfile.ZipFile(package, 'w') as archive:
                    for path, contents in FILES:
                        archive.writestr(path, contents)
                    member = zipfile.ZipInfo(name)
                    if attributes is not None:
                        member.create_system = 3
                        member.external_attr = attributes
                    archive.writestr(member, b'../target')
                self.assertFalse(validate_zip_bytes(package.getvalue())['ok'])

    def test_ignored_metadata_still_has_size_and_integrity_limits(self):
        from app.services.game_validate import validate_zip_bytes
        package = io.BytesIO()
        contents = b'Finder-metadata-integrity-probe' + b'x' * 2048
        with zipfile.ZipFile(package, 'w') as archive:
            for name, raw in FILES + [('Garden/.DS_Store', contents)]:
                archive.writestr(name, raw)
        original = package.getvalue()
        with patch.object(self.fx.config, 'MAX_INDIVIDUAL_GAME_FILE_BYTES', 2048):
            result = validate_zip_bytes(original)
            self.assertFalse(result['ok'])
            self.assertTrue(any('File too large' in error and '.DS_Store' in error for error in result['errors']))
        corrupted = bytearray(original)
        corrupted[original.index(contents)] ^= 1
        self.assertFalse(validate_zip_bytes(bytes(corrupted))['ok'])

    def test_unsafe_ambiguous_or_incomplete_folders_create_no_game(self):
        cases = [
            ([('../escape.html', HTML)], {}),
            ([('/absolute/index.html', HTML)], {}),
            (FILES + [('Garden/.env', b'SECRET=value')], {}),
            (FILES + [('Garden/assets/MAIN.js', b'1')], {}),
            (FILES, {'folder_paths': '["only-one.html"]'}),
            (FILES, {'folder_paths': '{"bad":true}'}),
            (FILES, {'folder_paths': json.dumps(['Garden/other.html', *[name for name, _ in FILES[1:]]])}),
            ([], {}),
        ]
        for files, extra in cases:
            with self.subTest(files=files), self.post(files, **extra) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'error-list', response.data)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, 'SELECT count(*) AS n FROM games')['n'], 0)

    def test_extra_html_and_python_helpers_preserve_bytes_without_blocking_the_game(self):
        files = FILES + [('Garden/Game.html', HTML),
                         ('Garden/unfinished.html', b'An unfinished alternative export'),
                         ('Garden/build_game.py', b'raise RuntimeError("must never execute")\n'),
                         ('Garden/generate_audio.py', b'# helper source, not browser code\n')]
        with self.post(files) as response:
            self.assertEqual(response.status_code, 302, response.data)
        game = self.latest()
        root = self.fx.config.STORAGE / 'games' / game['public_id'] / 'v1'
        for name, data in files:
            self.assertEqual((root / name).read_bytes(), data)
        with self.fx.anon.get('/download/' + game['slug'] + '.zip') as response:
            self.assertEqual(response.status_code, 302, "downloading needs a free account")
        with self.fx.owner.get('/download/' + game['slug'] + '.zip') as response:
            self.assertEqual(response.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertEqual({name: archive.read(name) for name in archive.namelist()}, dict(files))
        with self.fx.anon.get('/play-frame/' + game['slug']) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'assets/main.js', response.data)
        for name, status in [('build_game.py', 404), ('generate_audio.py', 404), ('Game.html', 415)]:
            with self.subTest(name=name), self.fx.anon.get('/game-asset/' + game['slug'] + '/' + name) as response:
                self.assertEqual(response.status_code, status)

    def test_d84_packaged_navigation_and_fetch_are_bound_to_the_checked_version(self):
        files = FILES + [('Garden/pages/next.html', b'<!doctype html><p>Next round</p>'),
                         ('Garden/inner/help.html', b'<!doctype html><p>Help</p>'),
                         ('Garden/pages/invalid.html', b'<!doctype html><iframe src="https://test.invalid/">')]
        with self.post(files) as response:
            self.assertEqual(response.status_code, 302, response.data)
        game = self.latest()
        slug = game['slug']
        pinned = f'/game-asset/{slug}/_v/1/'
        for wrong in ('pages/missing.html', 'pages/invalid.html', 'inner/help.html', './inner/help.html', '%2e/inner/help.html', 'inner%2fhelp.html', 'pages//next.html', '../index.html'):
            self.assertGreaterEqual(self.fx.anon.get(pinned + wrong).status_code, 400, wrong)
        self.assertEqual(self.fx.anon.get(pinned.replace('/1/', '/2/') + 'pages/next.html').status_code, 404)
        with self.fx.anon.get('/play-frame/' + slug, base_url='http://localhost') as response:
            self.assertIn(f'connect-src http://localhost{pinned} blob:', response.headers['Content-Security-Policy'])
        self.assertEqual(self.fx.anon.get(pinned + 'index.html').status_code, 200)
        with self.fx.anon.get(pinned + 'pages/next.html') as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'Next round', response.data)
            self.assertIn(b'<base href="' + (pinned + 'pages/').encode(), response.data)
            self.assertNotIn('allow-same-origin', response.headers['Content-Security-Policy'])
            self.assertNotIn('Set-Cookie', response.headers)

    def test_helper_source_still_rejects_credentials_and_reserved_server_names(self):
        # Build the synthetic marker at runtime so the source scan still rejects
        # literal keys everywhere, including this test file.
        for name, data in [('Garden/build.py', b'-----BEGIN ' + b'PRIVATE KEY-----'),
                           ('Garden/passenger_wsgi.py', b'# reserved server entry')]:
            with self.subTest(name=name), self.post(FILES + [(name, data)]) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'error-list', response.data)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, 'SELECT count(*) AS n FROM games')['n'], 0)

    def test_conflicting_input_does_not_get_silently_discarded(self):
        for extra in ({'ingest_path':'paste','html':HTML.decode()}, {'html':HTML.decode()},
                      {'ingest_path':'external','external_url':'https://example.com/','runtime_type':'external_launch'}):
            with self.subTest(extra=extra), self.post(**extra) as response:
                self.assertIn(b'error-list', response.data)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, 'SELECT count(*) AS n FROM games')['n'], 0)

    def test_age_boundaries_and_invalid_range(self):
        with self.post(age_min='0', age_max='150') as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.latest()['age_band'], '0–150 years')
        for minimum, maximum in [('7','6'), ('-1','10'), ('0','151'), ('4',''), ('1.5','7'), ('abc','8')]:
            with self.subTest(minimum=minimum, maximum=maximum), self.post(age_min=minimum, age_max=maximum) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'Choose both ages from 0 to 150', response.data)

    def test_legacy_age_and_classroom_values_survive_metadata_save(self):
        game = self.fx.create_game()
        with self.fx.db() as db:
            self.fx.execute(db, 'UPDATE games SET age_band=?,classroom_mode=? WHERE id=?',
                            ('Primary 1–3', 'Partners on a board', game['id']))
        with self.fx.owner.get(f"/dashboard/games/{game['id']}/edit") as response:
            self.assertIn('Primary 1–3'.encode(), response.data)
            self.assertIn(b'Partners on a board (existing)', response.data)
        with self.fx.edit(game, 'save', age_min='', age_max='', classroom_mode='Partners on a board') as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fx.game(game['id'])['age_band'], 'Primary 1–3')
        self.assertEqual(self.fx.game(game['id'])['classroom_mode'], 'Partners on a board')

    def test_form_order_controls_and_no_manual_capture_prompt(self):
        self.fx.config.AUTO_SCREENSHOTS_ENABLED = True
        with self.fx.owner.get('/dashboard/games/new') as response:
            page = response.get_data(as_text=True)
        page = page[page.index('<form method="post" enctype="multipart/form-data"'):]
        names = ('title','made_with','summary','age_min','age_max','classroom_mode','description','learning_objective')
        positions = [page.index(f'name="{name}"') for name in names]
        self.assertEqual(positions, sorted(positions))
        for field in ('age_min','age_max'):
            field_tag = re.search(rf'<input[^>]*name="{field}"[^>]*>', page)
            self.assertIsNotNone(field_tag)
            for attribute, expected in (('type', 'number'), ('min', '0'), ('max', '150'), ('step', '1')):
                self.assertIn(f'{attribute}="{expected}"', field_tag[0])
        for mode in ('Whole Class (One Player)','Teams','Hybrid Movement'):
            self.assertIn(mode, page)
        self.assertIn('Upload normal folder directly', page)
        self.assertIn('webkitdirectory', page)
        self.assertIn('on the server', page)
        self.assertNotIn('data-capture-screenshot', page)
        self.assertNotIn('choose that tab', page)
        self.assertNotRegex(page, r'<textarea[^>]*name="description"[^>]*required')

    def test_size_and_file_count_limits_still_apply(self):
        from app.services.folder_upload import package_folder
        with patch.object(self.fx.config, 'MAX_EXTRACTED_GAME_FILES', 2), self.assertRaises(ValueError):
            package_folder([FileStorage(io.BytesIO(raw), filename=name) for name,raw in FILES])
        with patch.object(self.fx.config, 'MAX_INDIVIDUAL_GAME_FILE_BYTES', 4), self.assertRaises(ValueError):
            package_folder([FileStorage(io.BytesIO(b'12345'), filename='Folder/index.html')])


if __name__ == '__main__':
    unittest.main()
