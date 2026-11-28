"""The owner, 27 Nov 2026: a game's automatic picture is taken during play, not of its menu.

scripts/screenshot_play.py starts a hosted game inside the worker's disposable browser before its picture is taken.
These tests check its words and its choice of picture without a browser, the worker's settings and limits, and that
Teachers.games' clean site accepts automatic pictures from its own server's browser only. The browser run itself is
scripts/verify_screenshot_play.py, on made-up games.
"""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from PIL import Image, ImageDraw

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL / "scripts"))
import screenshot_play as play  # noqa: E402


def png(draw=None, colour=(240, 240, 240)):
    image = Image.new("RGB", (1280, 720), colour)
    if draw:
        draw(ImageDraw.Draw(image))
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def busy(canvas):
    for x in range(0, 1280, 40):
        canvas.rectangle((x, 100 + x % 200, x + 20, 300 + x % 300), fill=(20, 90 + x % 150, 200))


def control(text, x=540, y=500, w=200, h=60, **extra):
    return {"index": 0, "text": text, "x": x, "y": y, "w": w, "h": h, "native": True, "onscreen": True, **extra}


def frame(stage, **flags):
    return {"png": b"", "stage": stage, "usable": True, "over": False, "menu": False, "stuck": False,
            "countdown": False, **flags}


class WordsTests(unittest.TestCase):
    def test_start_words_in_the_sites_languages(self):
        for text in ("Start", "▶ PLAY", "Let's go!", "開始遊戲", "开始", "スタート", "시작", "Начать", "Bắt đầu",
                     "เริ่ม", "Mula", "Empezar", "START THE TUG!", "Start building!", "Go!"):
            with self.subTest(text=text):
                self.assertEqual(play.words_score(text)[0], 10)
        for text in ("OK", "Got it!", "Next", "確定", "我知道了", "Continue", "Let's spell!"):
            with self.subTest(text=text):
                self.assertEqual(play.words_score(text)[0], 6)

    def test_controls_that_explain_set_up_or_leave_are_never_pressed(self):
        for text in ("How to Play", "❓ How to Play", "Settings", "Test sound", "🔊 Sound", "Back", "Question Studio",
                     "Learn the actions", "Review", "Teacher login", "玩法說明", "設定", "Как играть", "Main menu"):
            with self.subTest(text=text):
                self.assertLess(play.words_score(text)[0], 0)

    def test_a_start_word_at_either_end_lifts_a_soft_word(self):
        self.assertEqual(play.words_score("Start learning")[0], 10)
        self.assertEqual(play.words_score("TEACHER CHECKS ▶")[0], 10)
        self.assertEqual(play.words_score("Start test")[0], 10)

    def test_a_card_is_scored_by_its_best_line_and_a_sentence_is_not_a_label(self):
        self.assertEqual(play.words_score("Age 3\n5 levels\nHonest activities for early ESL\nChoose age →"),
                         (3, "choose"))
        self.assertEqual(play.words_score("READY?\nStart Match\nLAUNCH · RICOCHET · SCORE"), (10, "start"))
        self.assertEqual(play.words_score("Children play this together with the whole class")[0], 6)

    def test_the_strongest_largest_control_is_pressed_and_never_twice_without_effect(self):
        start = control("Start", w=300, h=80)
        small = control("Start", x=1200, y=10, w=40, h=30)
        modal = control("OK", w=120, h=50)
        self.assertIs(play.pick([small, modal, start])["candidate"], start)
        self.assertIs(play.pick([small, modal, start], tried={play.key(start)})["candidate"], small)
        self.assertIsNone(play.pick([control("Start", away=True), control("Play", disabled=True)]))
        self.assertIsNone(play.pick([control("Settings"), control("Quick Match")]))

    def test_once_under_way_a_small_sign_is_not_a_way_in(self):
        arrow = control("▶", w=30, h=30)
        self.assertFalse(play.under_way(arrow))
        self.assertTrue(play.under_way(control("▶", w=200, h=80)))
        self.assertTrue(play.under_way(control("Next", w=60, h=24)))

    def test_countdowns_and_end_screens(self):
        self.assertTrue(play.countdown("ROUND 1\nNEXT UP: TEAM 1", []))
        self.assertTrue(play.countdown("", ["3"]))
        self.assertTrue(play.countdown("", ["Go!"]))
        self.assertFalse(play.countdown("6 + 4 = ?\n7\n11\n6\n10", []))
        self.assertTrue(play.over("GAME OVER\nScore 120"))
        self.assertTrue(play.over("遊戲結束"))
        self.assertFalse(play.over("Round 1: Spelling time!"))


class MadeUpGamesTests(unittest.TestCase):
    def test_every_made_up_game_has_an_expected_result(self):
        import verify_screenshot_play
        folders = {path.name for path in verify_screenshot_play.GAMES.iterdir() if path.is_dir()}
        self.assertEqual(folders, set(verify_screenshot_play.EXPECTED))
        for name in folders:
            page = (verify_screenshot_play.GAMES / name / "index.html").read_text(encoding="utf-8")
            # Nothing is fetched from anywhere: the addresses to other sites (leaves-page, form-posts-away) end in
            # .invalid and cannot exist.
            import re
            self.assertNotIn("http://", page)
            self.assertTrue(all(host.endswith(".invalid") for host in re.findall(r"https://([^/'\"]+)", page)))


class ChoiceTests(unittest.TestCase):
    def test_a_picture_of_play_always_wins_over_the_title(self):
        frames = [frame("title"), frame("play", menu=True), frame("play"), frame("play", over=True)]
        self.assertEqual(play.choose(frames), (2, "gameplay"))

    def test_a_menu_the_game_could_not_get_past_is_a_title(self):
        frames = [frame("title"), frame("play", menu=True, stuck=True), frame("play", menu=True, stuck=True)]
        self.assertEqual(play.choose(frames), (0, "title"))

    def test_a_countdown_is_taken_only_when_nothing_else_is_left(self):
        self.assertEqual(play.choose([frame("title"), frame("play"), frame("play", countdown=True)]), (1, "gameplay"))
        self.assertEqual(play.choose([frame("title"), frame("play", countdown=True)]), (1, "gameplay"))

    def test_an_end_screen_is_ended_and_nothing_usable_is_nothing(self):
        self.assertEqual(play.choose([frame("title"), frame("play", over=True), frame("play", over=True)]),
                         (1, "ended"))
        self.assertEqual(play.choose([frame("title", usable=False)]), (None, "title"))

    def test_usable_is_the_workers_own_test(self):
        from app.services.automatic_screenshots import check_usable

        def worker(data):
            try:
                check_usable(Image.open(io.BytesIO(data)).convert("RGB"))
                return True
            except ValueError:
                return False

        def gradient(canvas):
            for y in range(720):
                canvas.line((0, y, 1280, y), fill=(y // 3, y // 3, 200))

        for name, data in (("blank", png()), ("gradient", png(gradient)), ("game", png(busy))):
            with self.subTest(name=name):
                self.assertEqual(play.usable(data), worker(data))
        self.assertTrue(play.usable(png(busy)))
        self.assertFalse(play.usable(png()))


class WorkerTests(unittest.TestCase):
    def test_a_hosted_game_is_started_and_the_worker_waits_for_it(self):
        from app import config
        from app.services import screenshot_renderer
        game = {"public_id": "abc123", "status": "published"}
        version = {"runtime_type": "hosted", "html_path": "games/abc123/v1/index.html", "version_number": 1}
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "index.html"
            source.write_text("<!doctype html><button>Start</button>")
            with mock.patch.object(screenshot_renderer, "resolve_under_game_version", return_value=source), \
                    mock.patch.object(screenshot_renderer, "_run_browser", return_value=b"png") as run, \
                    mock.patch.object(config, "AUTO_SCREENSHOT_BACKEND", "local"), \
                    mock.patch.object(config, "AUTO_SCREENSHOT_PLAY", True), \
                    mock.patch.object(config, "AUTO_SCREENSHOT_MENU_PICTURES", False):
                screenshot_renderer.render(game, version)
        job = run.call_args.args[0]
        self.assertTrue(job["play"])
        self.assertFalse(job["menu_ok"])
        self.assertEqual(run.call_args.kwargs["timeout"], play.PLAY_SECONDS + 15)
        self.assertEqual(screenshot_renderer.PLAY_TIMEOUT, play.PLAY_SECONDS + 15)

    def test_a_game_that_could_not_be_started_has_its_own_label(self):
        from app.services import screenshot_renderer
        self.assertEqual(screenshot_renderer.FAILURE_KINDS[b"GameNotStarted"], "game-not-started")
        self.assertEqual(screenshot_renderer.ScreenshotRenderFailed("game-not-started").kind, "game-not-started")
        import screenshot_browser
        self.assertTrue(issubclass(screenshot_browser.GameNotStarted, ValueError))

    def test_the_worker_uses_the_players_own_box(self):
        """D101: a hosted game's page in the worker gets exactly the sandbox of the site's player. The other rules
        differ (see screenshot_browser.HOSTED_CSP); this pins the box."""
        from flask import Flask
        from app.routes.api_play import _game_document_csp
        import screenshot_browser
        site = Flask("box-parity")
        site.config.update(PUBLIC_BASE_URL="https://teachersgames.org", PLAYER_FRAME_ANCESTORS="")
        with site.app_context():
            player = _game_document_csp(allow_remote_https=True)

        def box(policy):
            first = policy.split(";", 1)[0].split()
            return first[0], frozenset(first[1:])

        self.assertEqual(box(screenshot_browser.HOSTED_CSP), box(player))
        self.assertEqual(box(player), ("sandbox", frozenset({"allow-scripts", "allow-pointer-lock", "allow-forms"})))
        for policy in (player, screenshot_browser.HOSTED_CSP, screenshot_browser.REMOTE_CSP):
            self.assertIn("form-action 'none'", policy)
        # In a remote browser every document also gets REMOTE_CSP, the stricter box.
        self.assertEqual(box(screenshot_browser.REMOTE_CSP), ("sandbox", frozenset({"allow-scripts", "allow-pointer-lock"})))

    def test_one_file_may_be_as_large_as_a_whole_upload(self):
        from app.services.upload_limits import GAME_PACKAGE_MAX_BYTES
        import screenshot_browser
        self.assertEqual(screenshot_browser.ASSET_BYTES, GAME_PACKAGE_MAX_BYTES)
        self.assertGreater(screenshot_browser.JOB_BYTES, screenshot_browser.ASSET_BYTES)

    def test_a_games_other_pages_open_only_with_play(self):
        import screenshot_browser
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.html").write_text("<a href='levels/one.html'>Start</a>")
            (root / "levels").mkdir()
            (root / "levels" / "one.html").write_text("<h1>Level one</h1>")
            job = {"root": str(root), "entry": "index.html"}
            with self.assertRaises(ValueError):
                screenshot_browser.local_resource(job, screenshot_browser.ORIGIN + "/levels/one.html")
            status, headers, body = screenshot_browser.local_resource(
                dict(job, play=True), screenshot_browser.ORIGIN + "/levels/one.html")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-security-policy"], screenshot_browser.HOSTED_CSP)
        self.assertIn(b"Level one", body)
        self.assertIn(screenshot_browser.ORIGIN.encode() + b"/levels/", body)

    def test_dialogs_get_a_players_answer_only_with_play(self):
        import screenshot_browser
        for kind, with_play, expected in (("prompt", True, ("accept", play.PLAYER_NAME)), ("confirm", True, ("accept",)),
                                          ("beforeunload", True, ("dismiss",)), ("prompt", False, ("dismiss",))):
            dialog = mock.Mock(type=kind)
            screenshot_browser.answer_dialog(dialog, with_play)
            method = getattr(dialog, expected[0])
            method.assert_called_once_with(*expected[1:])


class CleanSiteTests(unittest.TestCase):
    """Teachers.games' clean site: automatic pictures from its own server's browser, never a remote service."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="d99-pictures-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / "data"
        self.root.mkdir(mode=0o700)

    def run_code(self, code, **extras):
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
        env.update({"CLEAN_TEST_ROOT": str(self.root), "CBG_SKIP_DOTENV": "1", "PYTHONDONTWRITEBYTECODE": "1",
                    **extras})
        return subprocess.run([sys.executable, "-B", "-c", textwrap.dedent(code)], cwd=PORTAL, text=True,
                              capture_output=True, env=env, timeout=60)

    def test_the_server_browser_is_accepted_and_a_remote_service_is_refused(self):
        installed = self.run_code('''
            import os
            from pathlib import Path
            from scripts.install_clean import install
            root = Path(os.environ["CLEAN_TEST_ROOT"])
            install(root, root / "own.sqlite3", origin="http://127.0.0.1:52231", contacts=lambda: (
                "admin@example.test", "creator@example.test", "ClassBoard Games"))
        ''')
        self.assertEqual(installed.returncode, 0, installed.stderr)
        startup = "from app import config, create_app; create_app(); print(config.AUTO_SCREENSHOTS_ENABLED)"
        common = {"CBG_SKIP_DOTENV": "0", "CBG_ENV_FILE": str(self.root / "teachers.games.env")}
        accepted = self.run_code(startup, **common, AUTO_SCREENSHOTS_ENABLED="1", AUTO_SCREENSHOT_BACKEND="local")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(accepted.stdout.strip().splitlines()[-1], "True")
        for extras in ({"AUTO_SCREENSHOT_BACKEND": "cloudflare"}, {"AUTO_SCREENSHOT_CF_ACCOUNT_ID": "a" * 32},
                       {"AUTO_SCREENSHOT_CF_API_TOKEN": "fixture-token"}):
            with self.subTest(extras=extras):
                refused = self.run_code(startup, **common, AUTO_SCREENSHOTS_ENABLED="1", **extras)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("cannot use the old portal", refused.stderr)


if __name__ == "__main__":
    unittest.main()
