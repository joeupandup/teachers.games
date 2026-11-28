"""Cropped profile pictures use the existing avatar and cover pipeline."""
import io
import json
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from tests import test_security_remediation as remediation


ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
NEW_STRINGS = (
    "Adjust",
    "Adjust your photo",
    "Picture position. Drag to move, or use the arrow keys. Plus and minus zoom.",
    "Drag to move · scroll or pinch to zoom · arrow keys and + / − also work",
    "Zoom",
    "Rotate",
    "Reset",
    "Choose another photo",
    "Save picture",
    "Preview",
    "This picture is quite small for this size, so it may look blurry. Zoom out or choose a larger photo.",
    "Please choose a JPG, PNG or WebP picture. (Some phone formats, like HEIC, can't be opened here.)",
    "This file is over 25 MB. Please choose a smaller photo.",
    "This picture couldn't be opened. Please try another one.",
    "Profile card",
    "Header",
    "Game cards",
    "These previews use the same sizes and circle frame as the live site (120, 84, 36 and 29 pixels).",
    "This is the shape of your classroom board.",
)


def marked_webp(size):
    image = Image.new("RGB", size, "#1266a8")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 47, 47), fill=(255, 0, 0))
    draw.rectangle((size[0] - 48, size[1] - 48, size[0] - 1, size[1] - 1), fill=(0, 255, 0))
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=90)
    return output.getvalue()


class PictureCropperContractTests(unittest.TestCase):
    def setUp(self):
        self.fx = remediation.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def user(self):
        with self.fx.db() as db:
            return dict(self.fx.fetchone(db, "SELECT * FROM users WHERE id=?", (self.fx.ids["creator"],)))

    def post(self, **extra):
        return self.fx.post(self.fx.owner, "/settings/profile", {
            "display_name": "Sample teacher", "bio": "Teaching together.", **extra})

    def test_cropped_avatar_webp_is_stored_at_256(self):
        response = self.post(avatar_action="upload", avatar=(io.BytesIO(marked_webp((512, 512))), "avatar.webp", "image/webp"))
        self.assertEqual(response.status_code, 302)
        from app.services.avatars import photo_path
        user = self.user()
        with Image.open(photo_path(user["id"], user["avatar_path"])) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertEqual(image.format, "WEBP")
            self.assertGreater(image.getpixel((4, 4))[0], 180)
            self.assertGreater(image.getpixel((251, 251))[1], 180)

    def test_cropped_cover_webp_keeps_its_frame(self):
        response = self.post(cover_action="upload", cover=(io.BytesIO(marked_webp((1600, 520))), "cover.webp", "image/webp"))
        self.assertEqual(response.status_code, 302)
        from app.services.avatars import cover_path
        user = self.user()
        self.assertEqual(user["cover_mode"], "photo")
        with Image.open(cover_path(user["id"], user["cover_path"])) as image:
            self.assertEqual(image.size, (1600, 520))
            self.assertEqual(image.format, "WEBP")
            self.assertGreater(image.getpixel((8, 8))[0], 180)
            self.assertGreater(image.getpixel((1591, 511))[1], 180)

    def test_page_loads_the_cropper_before_the_app(self):
        html = (ROOT / "app/templates/revival/page.html").read_text(encoding="utf-8")
        self.assertLess(html.index("revival/picture-cropper.js"), html.index("revival/app.js"))

    def test_profile_crop_preview_uses_current_published_game_level(self):
        def level():
            response = self.fx.owner.get("/api/studio/profile-settings")
            self.assertEqual(response.status_code, 200)
            return response.get_json()["recognition"]
        self.assertEqual(level()["laurel_pairs"], 1)
        self.fx.create_game("Private crop fixture", action="draft")
        for index in range(4):
            self.fx.create_game(f"Published crop fixture {index}")
        self.assertEqual((level()["published_games"], level()["laurel_pairs"]), (4, 1))
        self.fx.create_game("Fifth published crop fixture")
        self.assertEqual((level()["published_games"], level()["laurel_pairs"]), (5, 2))

    def test_studio_laurels_ignore_quizzes_and_extra_versions(self):
        def level(client, path):
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            return response.get_json()["recognition"]
        game = None
        for index in range(4):
            game = self.fx.create_game(f"Laurel type fixture {index}")
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "Laurel quiz fixture", "ingest_path": "paste", "html": remediation.HTML,
            "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1",
            "creation_type": "quiz",
        })
        self.assertEqual(response.status_code, 302, response.data[:200])
        with self.fx.db() as db:
            quiz = self.fx.fetchone(db, "SELECT * FROM games WHERE title=?",
                                    ("Laurel quiz fixture",))
            self.assertIsNotNone(quiz, "quiz fixture must actually be created")
            self.assertEqual((quiz["creation_type"], quiz["status"], quiz["owner_id"]),
                             ("quiz", "published", self.fx.ids["creator"]))
            versions_before = self.fx.fetchone(db,
                "SELECT COUNT(*) AS n FROM game_versions WHERE game_id=?", (game["id"],))["n"]
        expected = (4, 1)
        studio = level(self.fx.owner, "/api/studio/profile-settings")
        public = level(self.fx.anon, "/api/library/creators/creator")
        self.assertEqual((studio["published_games"], studio["laurel_pairs"]), expected)
        self.assertEqual((public["published_games"], public["laurel_pairs"]), expected)
        replaced = self.fx.edit(game, "replace_code", ingest_path="paste",
                                 html="<html><body>Second version</body></html>")
        self.assertEqual(replaced.status_code, 302, replaced.data[:200])
        with self.fx.db() as db:
            versions_after = self.fx.fetchone(db,
                "SELECT COUNT(*) AS n FROM game_versions WHERE game_id=?", (game["id"],))["n"]
        self.assertEqual(versions_after, versions_before + 1,
                         "replacement must actually create another version")
        studio = level(self.fx.owner, "/api/studio/profile-settings")
        public = level(self.fx.anon, "/api/library/creators/creator")
        self.assertEqual((studio["published_games"], studio["laurel_pairs"]), expected)
        self.assertEqual((public["published_games"], public["laurel_pairs"]), expected)

    def test_new_strings_exist_in_every_locale(self):
        for lang in LOCALES:
            catalog = json.loads((ROOT / "app/static/revival/locales" / f"{lang}.json").read_text(encoding="utf-8"))
            missing = [key for key in NEW_STRINGS if key not in catalog or not str(catalog[key]).strip()]
            self.assertEqual(missing, [], lang)
