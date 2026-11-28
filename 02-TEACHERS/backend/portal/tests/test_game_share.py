"""Published game share links use the configured portal and stay off draft previews."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class GameShareTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_published_share_link_is_visible_localized_and_host_independent(self):
        from app.i18n import t

        game = self.fx.create_game(title="Share fixture", action="publish")
        expected = f'http://localhost/games/{game["slug"]}'
        for locale in ("en", "zh-TW", "es", "ru"):
            with self.subTest(locale=locale):
                response = self.fx.anon.get(
                    f'/games/{game["slug"]}', query_string={"lang": locale},
                    base_url="http://untrusted.invalid",
                )
                self.assertEqual(response.status_code, 200)
                page = response.get_data(as_text=True)
                self.assertIn(f'value="{expected}"', page)
                self.assertIn('id="game-share-url" type="url"', page)
                self.assertIn('readonly spellcheck="false" autocomplete="off" aria-describedby="game-share-hint" data-select-on-focus', page)
                self.assertIn('data-copy-target="game-share-url"', page)
                self.assertIn('id="game-share-hint"', page)
                self.assertIn(t("game.shareLink", _locale=locale), page)
                self.assertIn(t("game.copyLink", _locale=locale), page)
                self.assertNotIn("untrusted.invalid", page)

    def test_draft_preview_has_no_share_control(self):
        game = self.fx.create_game(title="Private share fixture", action="draft")
        response = self.fx.owner.get(f'/games/{game["slug"]}')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('id="game-share-url"', response.get_data(as_text=True))
        self.assertEqual(self.fx.anon.get(f'/games/{game["slug"]}').status_code, 404)

    def test_legacy_mount_is_included_once_without_request_host(self):
        from app.routes.public import _published_game_share_url

        with mock.patch.object(self.fx.config, "PUBLIC_BASE_URL", "https://classboardgames.com/upload"):
            for script_name in ("", "/upload"):
                with self.subTest(script_name=script_name):
                    with self.fx.app.test_request_context(
                        "/games/share-fixture", base_url="https://untrusted.invalid",
                        environ_overrides={"SCRIPT_NAME": script_name},
                    ):
                        self.assertEqual(
                            _published_game_share_url("share-fixture"),
                            "https://classboardgames.com/upload/games/share-fixture",
                        )


if __name__ == "__main__":
    unittest.main()
