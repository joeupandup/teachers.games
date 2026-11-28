"""The host zip is the empty Teachers.games site, not this Mac's rehearsal tools."""
import importlib.util
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
SCRIPT = PORTAL / "scripts" / "make_host_bundle.py"

# Rehearsal tools. look_show.py lives outside the portal and must stay absent.
BANNED_SCRIPTS = {
    "seed_demo.py",
    "demo_content.py",
    "demo_publish_locally.py",
    "run_demo_locally.py",
    "bootstrap_staging_admin_once.py",
    "bootstrap_staging_admin_interactive.py",
    "verify_demo_walks.py",
    "verify_demo_walks.cjs",
    "audit_shelf.py",
    "audit_shelf_browser.cjs",
    "shelf_sources.py",
    "probe_shelf_network.cjs",
    "prove_shelf_network.py",
    "drill_publication_restore.py",
    "verify_publication_lock_locally.py",
    "verify_clean_walk.py",
    "verify_clean_walk.cjs",
    "look_show.py",
}


def load_bundle():
    spec = importlib.util.spec_from_file_location("make_host_bundle_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def kept_names(module):
    """collect() refuses a dirty tree. The name filter is the same either way."""
    try:
        names, _asset_count = module.collect()
    except SystemExit:
        files = module.tracked(module.PORTAL) + [module.GUIDE]
        files += [
            name for name in module.tracked("03-SHARED/contracts")
            if name.count("/") == 2 and name.endswith(".schema.json")
        ]
        assets = module.release_assets()
        names = sorted({name for name in files + assets if not module.unwanted(name)})
    return names


MAC_PATH_NEEDLES = (
    b"/Users/",
    b"/Volumes/",
    b"VibeCoding/!~Sandbox",
    b".classboard-private-evidence",
)


class HostBundleTests(unittest.TestCase):
    def test_collect_drops_seed_and_shelf_scripts(self):
        names = kept_names(load_bundle())
        kept = [name for name in names if name.rsplit("/", 1)[-1] in BANNED_SCRIPTS or "look_show" in name]
        self.assertEqual(kept, [])

    def test_kept_files_have_no_mac_paths(self):
        module = load_bundle()
        hits = []
        for name in kept_names(module):
            data = (module.ROOT / name).read_bytes()
            found = [needle.decode() for needle in MAC_PATH_NEEDLES if needle in data]
            if found:
                hits.append(f"{name}: {found}")
        self.assertEqual(hits, [])

    def test_collect_drops_dotenv_and_keeps_guide_and_schemas(self):
        module = load_bundle()
        files = kept_names(module)
        self.assertIn(module.GUIDE, files)

        def dotenv_name(name):
            base = name.rsplit("/", 1)[-1]
            return base == ".env" or base.startswith(".env")

        self.assertFalse(dotenv_name(module.GUIDE))
        schemas = [name for name in files if name.count("/") == 2 and name.endswith(".schema.json")]
        self.assertTrue(schemas)
        self.assertTrue(all(not dotenv_name(name) for name in schemas))
        self.assertEqual([name for name in files if dotenv_name(name)], [])


if __name__ == "__main__":
    unittest.main()
