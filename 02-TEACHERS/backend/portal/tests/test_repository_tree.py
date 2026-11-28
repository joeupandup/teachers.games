"""The teachers.games repository holds Teachers.games and nothing else from this workspace (26 Nov 2026)."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
SCRIPT = PORTAL / "scripts" / "make_repository_tree.py"


def load():
    spec = importlib.util.spec_from_file_location("make_repository_tree_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RepositoryTreeTests(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.names = self.module.names()

    def test_only_the_site_its_schemas_and_its_guide_go_in(self):
        guide = self.module.bundle.GUIDE
        outside = [name for name in self.names if not name.startswith(self.module.ROOTS + self.module.TEST_SOURCES)
                   and name not in (guide,) + self.module.TEST_FILES]
        self.assertEqual(outside, [])
        # What the portal's own tests read outside the portal comes along, so the suite runs in the repository.
        self.assertEqual(len([name for name in self.names if name.startswith(self.module.TEST_SOURCES)]), 40)
        for name in self.module.TEST_FILES:
            self.assertIn(name, self.names)
        for kept in ("tests/test_vps_deploy_files.py", "deploy/vps/setup-server.sh", "scripts/make_host_bundle.py",
                     "passenger_teachers_wsgi.py", "requirements-vps-lock.txt", ".env.example"):
            self.assertIn(self.module.bundle.PORTAL + "/" + kept, self.names)
        self.assertIn(guide, self.names)

    def test_no_settings_keys_or_mac_leftovers(self):
        for name in self.names:
            base = Path(name).name
            self.assertFalse(base.startswith("._") or base == ".DS_Store" or "__pycache__" in name, name)
            self.assertFalse(base.startswith(".env") and base != ".env.example", name)

    def test_a_written_tree_commits_every_file_and_ignores_none(self):
        present = [name for name in self.names if (self.module.bundle.ROOT / name).is_file()]
        if len(present) != len(self.names):
            self.skipTest("the assets kept outside git are not in this checkout (K37)")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "teachers.games"
            self.module.write_tree(self.names, out, "0" * 40)
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=out, check=True)
            subprocess.run(["git", "add", "-A"], cwd=out, check=True)
            staged = subprocess.run(["git", "diff", "--cached", "--name-only", "-z"], cwd=out, check=True,
                                    capture_output=True, text=True).stdout.split("\0")
            staged = sorted(name for name in staged if name)
            self.assertEqual(staged, sorted(self.names + ["README.md", ".gitignore"]))
            for tool in ("scripts/cbg-kill", "scripts/cbg-kill-enforce"):
                mode = (out / self.module.bundle.PORTAL / tool).stat().st_mode & 0o777
                self.assertEqual(mode, 0o755, tool)


if __name__ == "__main__":
    unittest.main()
