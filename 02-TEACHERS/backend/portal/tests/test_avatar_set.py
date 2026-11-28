"""D95: the built-in avatars are the owner's 40 pocket consoles, served from the repository in every language."""
import json
from pathlib import Path
import unittest

PORTAL = Path(__file__).resolve().parents[1]
REPO = PORTAL.parents[2]
OWNER_ORDER = ("sunbeam", "crescent", "comet", "orbit", "nimbus", "drizzle", "bolt", "flurry", "fox", "panda", "frog",
               "owl", "penguin", "axolotl", "bee", "octopus", "aloe", "sprout", "mushroom", "petal", "ember", "ripple",
               "pebble", "coral", "bookworm", "sketch", "melody", "palette", "puzzle", "knight", "dice", "hourglass",
               "heart", "key", "crown", "diamond", "trophy", "rocket", "saucer", "ghost")


def choices():
    """AVATAR_CHOICES read from the source, without importing the app (no settings needed)."""
    import ast
    tree = ast.parse((PORTAL / "app/services/avatars.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "AVATAR_CHOICES" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("AVATAR_CHOICES not found")


class AvatarSetTests(unittest.TestCase):
    def test_forty_avatars_in_the_owners_order(self):
        self.assertEqual(tuple(key for key, _ in choices()), OWNER_ORDER)
        self.assertEqual([name for _, name in choices()], [key.capitalize() for key in OWNER_ORDER])

    def test_every_avatar_is_a_256_pixel_webp_in_the_repository_and_nothing_else_is_there(self):
        from PIL import Image
        folder = PORTAL / "app/static/img/avatars"
        self.assertEqual(sorted(path.stem for path in folder.glob("*.webp")), sorted(OWNER_ORDER))
        self.assertEqual([path.name for path in folder.iterdir() if path.suffix != ".webp" and not path.name.startswith(".")], [])
        for key in OWNER_ORDER:
            path = folder / f"{key}.webp"
            with Image.open(path) as picture:
                self.assertEqual((picture.format, picture.size, picture.mode), ("WEBP", (256, 256), "RGBA"), key)
            self.assertLess(path.stat().st_size, 30_000, key)
        # The workspace keeps some files out of git (K37); the teachers.games repository tracks them and has no list.
        release_list = PORTAL.parent / ".gitignore"
        ignored = release_list.read_text(encoding="utf-8") if release_list.is_file() else ""
        self.assertNotIn("img/avatars", ignored, "the avatars must be tracked in git, not kept out as release files")

    def test_the_owners_source_pictures_are_kept_beside_the_design(self):
        sources = REPO / "04-DESIGN/avatars/pocket-console-40-avatars"
        self.assertEqual([path.name for path in sorted(sources.glob("*.png"))],
                         [f"{n:02d}-{key}.png" for n, key in enumerate(OWNER_ORDER, 1)])

    def test_every_avatar_is_named_in_all_ten_languages(self):
        for path in sorted((PORTAL / "app/static/revival/locales").glob("*.json")):
            catalog = json.loads(path.read_text(encoding="utf-8"))
            for _key, name in choices():
                label = catalog.get("Avatar: " + name)
                self.assertTrue(label and label.strip(), (path.stem, name))
            for old in ("Quiz Whiz", "Pixel Pal", "Board Buddy", "Star Player"):
                self.assertNotIn(old, catalog, path.stem)

    def test_an_old_avatar_key_falls_back_to_one_of_the_forty(self):
        from tests import test_security_remediation as security
        fixture = security.SecurityRemediationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from app.services.avatars import selected_avatar
        for old in ("quiz-whiz", "pixel-pal", "board-buddy", "star-player", ""):
            chosen = selected_avatar({"avatar_key": old, "username": "teacher_" + old})
            self.assertIn(chosen, OWNER_ORDER, old)
        self.assertEqual(selected_avatar({"avatar_key": "fox", "username": "anyone"}), "fox")

if __name__ == "__main__":
    unittest.main()
