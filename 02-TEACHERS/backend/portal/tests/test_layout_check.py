import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('cbg_layout_check', Path(__file__).resolve().parents[1]/'scripts/check_layout.py')
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)


class LayoutCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root/'private'/'app'; self.app.mkdir(parents=True)
        self.storage = self.root/'private'/'storage'; self.storage.mkdir()
        self.public = self.root/'public_html'; self.public.mkdir()

    def checks(self, **kw):
        return {row['name']:row['ok'] for row in layout.check_layout(kw.get('app', self.app), kw.get('storage', self.storage), kw.get('roots', [self.public]), kw.get('config'))}

    def test_private_app_and_storage_pass(self):
        self.assertTrue(all(self.checks().values()))

    def test_public_storage_sibling_of_private_app_fails(self):
        storage = self.public/'storage'; storage.mkdir()
        self.assertFalse(self.checks(storage=storage)['storage_private'])

    def test_any_addon_domain_root_or_symlink_escape_fails(self):
        addon=self.root/'addon'; addon.mkdir()
        app=addon/'portal'; app.mkdir()
        self.assertFalse(self.checks(app=app,roots=[self.public,addon])['application_private'])
        alias=self.root/'private'/'alias'; alias.symlink_to(app,target_is_directory=True)
        self.assertFalse(self.checks(app=alias,roots=[self.public,addon])['application_private'])

    def test_missing_public_root_and_public_config_fail(self):
        self.assertFalse(self.checks(roots=[self.root/'missing'])['document_roots'])
        config=self.public/'.env'; config.write_text('not-a-secret'); config.chmod(0o600)
        self.assertFalse(self.checks(config=config)['config_private'])

    def test_config_permissions_and_separate_storage(self):
        config=self.app/'.env'; config.write_text('not-a-secret'); config.chmod(0o644)
        self.assertFalse(self.checks(config=config)['config_permissions'])
        config.chmod(0o600)
        self.assertTrue(all(self.checks(config=config).values()))
        self.assertFalse(self.checks(storage=self.app)['storage_separate'])
