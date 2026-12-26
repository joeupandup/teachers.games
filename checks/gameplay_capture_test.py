"""Offline Teachers.games checks for strict play, receipts and localized upload notice.

Run with the portal's Python and -B. The browser double records taps and simulated
time. All database rows, assets and worker files exist only in the clean test root.
"""
from html import unescape
from io import BytesIO
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

if __package__:
    from . import quarantine_test
else:
    import quarantine_test


def pixels(accent):
    image = Image.new("RGB", (1280, 720), "navy")
    draw = ImageDraw.Draw(image)
    for x in range(10, 1200, 70):
        draw.rectangle((x, 150, x + 50, 520), fill=accent)
    data = BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


class CaptureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            block = patch(target, side_effect=AssertionError("No network in capture tests"))
            cls.addClassCleanup(block.stop)
            cls.addClassCleanup(block.start().assert_not_called)

    def test_strict_play(self):
        from scripts import screenshot_play as play
        title, board = pixels("yellow"), pixels("red")
        start = dict(text="Start game", x=42, y=62, area=12000, blocked=False)
        menu = dict(controls=[start], canvas=False, game=False, blocked=False)
        level = dict(menu, controls=[dict(start, text="Easy")])
        game = dict(menu, controls=[], game=True)

        def run(screens, asks=False):
            page = MagicMock()
            page.url = "https://game.invalid/index.html"

            def inspect(code):
                if code == play.VISIBLE_TEXT_JS:
                    return dict(text="Match the pairs", big=[], asks=asks)
                self.assertEqual(code, play.GUARDED_SCREEN)
                return screens[min(page.mouse.click.call_count, len(screens) - 1)].copy()

            page.evaluate.side_effect = inspect
            frames = iter([title, board])
            player = SimpleNamespace(page=page, navigated=False, origin="https://game.invalid",
                                     shoot=frames.__next__, log=lambda entry: None, _left=lambda: 30)
            return play.verified_play(player), page

        frame, page = run([menu, level, game])
        self.assertEqual(frame, board)
        self.assertEqual(page.mouse.click.call_count, 2)
        page.wait_for_timeout.assert_called_with(2500)
        for blocked in (dict(menu, blocked=True), dict(menu, controls=[dict(start, blocked=True)]),
                        dict(menu, controls=[dict(start, text="Accept")])):
            frame, page = run([blocked])
            self.assertIsNone(frame)
            page.mouse.click.assert_not_called()
        frame, page = run([menu])
        self.assertIsNone(frame)
        page.mouse.click.assert_called_once()
        self.assertIsNone(run([menu, dict(game, game=False)])[0])
        # A quiz with its question at the very top of the screen, and answers to choose from.
        answers = [dict(start, text=word) for word in ("Jupiter", "Mars")]
        quiz = dict(game, game=False, controls=answers)
        self.assertEqual(run([menu, quiz], asks=True)[0], board)
        self.assertIsNone(run([menu, quiz])[0])
        self.assertIsNone(run([menu, dict(quiz, controls=answers[:1])], asks=True)[0])
        # Without a start button the question must stand in the middle, as before.
        self.assertIsNone(run([quiz], asks=True)[0])

    def test_legacy_child_cannot_claim_verification(self):
        from app.services import screenshot_renderer as renderer
        with (patch.object(renderer.subprocess, "Popen") as launch,
              patch.object(renderer.os, "killpg")):
            child = launch.return_value
            child.returncode = 0
            child.communicate.return_value = (b"cG5n", b"")
            with self.assertRaises(renderer.ScreenshotRenderFailed):
                renderer._run_browser({"verify_gameplay": True}, timeout=1)
            self.assertEqual(renderer._run_browser({}, timeout=1), b"png")
            child.communicate.return_value = (b"cG5n", b"CBG_CAPTURE:verified-gameplay-v1\n")
            self.assertEqual(renderer._run_browser({"verify_gameplay": True}, timeout=1), b"png")

    def test_only_current_verified_image_eligible(self):
        from app import config
        from app.services import automatic_screenshots as worker, screenshot_renderer as renderer
        fx = self.fx
        with (patch.object(config, "AUTO_SCREENSHOTS_ENABLED", True),
              patch.object(config, "AUTO_SCREENSHOT_PLAY", True),
              patch.object(renderer, "backend", return_value="local"),
              patch.object(renderer, "run_browser", return_value=pixels("yellow")) as browser,
              patch("app.services.copyright_second_look.run_one", return_value=None)):
            result = worker.run_batch(renderer.render)
        self.assertEqual(result["saved"], 2, result)
        for call in browser.call_args_list:
            job = call.args[0]
            self.assertTrue(job["play"] and job["verify_gameplay"])
            self.assertFalse(job["allow_remote"] or job["menu_ok"])
            self.assertNotIn("url", job)
        game = fx.current()
        self.assertTrue(worker.verified_gameplay(game))
        with fx.get(fx.guest, "/game-well/catalogue") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(game["slug"], {row["slug"] for row in response.get_json()["games"]})
        for changes in (dict(current_version=1), dict(status="quarantined"),
                        dict(thumbnail_path="cover.webp"), dict(thumbnail_path=None)):
            self.assertFalse(worker.verified_gameplay(dict(game, **changes)))
        state_path = worker._state_path(game)
        state = worker._read(state_path)
        path = worker.existing_image(game, state)
        path.write_bytes(worker.normalise_image(pixels("red")))
        self.assertFalse(worker.verified_gameplay(game))
        with fx.get(fx.guest, "/game-well/catalogue") as response:
            self.assertNotIn(game["slug"], {row["slug"] for row in response.get_json()["games"]})
        state["capture"].pop("gameplay")
        path.write_bytes(worker.normalise_image(pixels("yellow")))
        worker._write(state_path, state)
        self.assertFalse(worker.verified_gameplay(game))

    def test_upload_notice(self):
        from app import config
        from app.services.moderation_copy import mt
        notice = "Every save requests a fresh gameplay screenshot. We keep your own cover. If a linked game needs sign-in or cannot start, upload a screenshot of the game in progress for staff to verify."
        langs = ("en", "zh-TW", "zh-Hans", "es", "ru", "vi", "th", "ms-MY", "ko", "ja")
        self.assertEqual(len({mt(notice, lang=code) for code in langs}), 10)
        with patch.object(config, "AUTO_SCREENSHOTS_ENABLED", True):
            with self.fx.get(self.fx.owner, "/dashboard/games/new") as response:
                self.assertEqual(response.status_code, 200)
                # The non-JavaScript fallback is embedded inside the interactive
                # editor. Its text alone cannot verify what a teacher sees.
                body = unescape(response.get_data(as_text=True))
                for code in langs:
                    label = mt(notice, lang=code)
                    self.assertTrue(f'data-capture-{code.lower()}="{label}"' in body, code)
            with self.fx.get(self.fx.owner, "/dashboard/games/new?classic=1") as page:
                self.assertIn(notice, unescape(page.get_data(as_text=True)))
            for code in langs:
                with self.fx.get(self.fx.owner, "/publish-guide?lang="+code) as page:
                    self.assertEqual(page.status_code, 200, code)
                    self.assertTrue(mt(notice, lang=code) in unescape(page.get_data(as_text=True)), code)
        with patch.object(config, "AUTO_SCREENSHOTS_ENABLED", False):
            with self.fx.get(self.fx.owner, "/dashboard/games/new") as response:
                self.assertNotIn(notice, response.get_data(as_text=True))


def load_tests(loader, tests, pattern):
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_capture_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=90)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_capture_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
