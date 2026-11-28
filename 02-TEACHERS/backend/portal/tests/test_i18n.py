"""Language selection, escaping and original-file preservation on isolated fixtures."""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_all_four_languages_render_public_and_creator_pages(self):
        from app.i18n import HTML_LANG, t
        routes = ["/", "/games", "/how-it-works", "/publish-guide", "/about",
                  "/terms", "/privacy", "/community-guidelines", "/login", "/register",
                  "/forgot-password", "/resend-verification", "/@creator",
                  "/categories/esl-efl", "/dashboard", "/dashboard/games",
                  "/dashboard/games/new", "/settings/profile"]
        for locale, tag in HTML_LANG.items():
            for route in routes:
                with self.subTest(locale=locale, route=route):
                    client = self.fx.owner if route.startswith(("/dashboard", "/settings")) else self.fx.anon
                    response = client.get(route, query_string={"lang": locale}, follow_redirects=True)
                    self.assertEqual(response.status_code, 200, route)
                    page = response.get_data(as_text=True)
                    self.assertIn(f'<html lang="{tag}">', page)
                    self.assertEqual(response.headers["Content-Language"], tag)
                    self.assertIn(t("common.skipToContent", _locale=locale), page)
                    self.assertIn(f'/static/js/locales/{locale}.js', page)
                    self.assertNotRegex(page, r'<script(?![^>]*src=)[^>]*>')


    def test_language_cookie_and_invalid_locale_do_not_cross_requests_or_hosts(self):
        client = self.fx.app.test_client()
        first = client.get("/games?lang=ru", base_url="https://portal.classboardgames.com")
        cookie = [c for c in first.headers.getlist("Set-Cookie") if c.startswith("cbg_language=")][0]
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertNotIn("Domain=", cookie)
        self.assertEqual(client.get("/games?lang=../secret", base_url="https://portal.classboardgames.com").headers["Content-Language"], "ru")
        self.assertEqual(self.fx.app.test_client().get("/games").headers["Content-Language"], "en")
        self.assertEqual(self.fx.app.test_client().get("/games", headers={"Accept-Language": "es-MX, en;q=.7"}).headers["Content-Language"], "es")
        self.assertEqual(client.get("/games?lang=en", base_url="https://portal.classboardgames.com").headers["Content-Language"], "en")

    def test_original_game_bytes_and_user_text_remain_identical(self):
        game = self.fx.create_game(action="publish")
        routes = [f'/play-frame/{game["slug"]}', f'/games/{game["slug"]}/download.html']
        # The direct HTML download route is read from the actual Flask URL map.
        from flask import url_for
        with self.fx.app.test_request_context():
            routes[1] = url_for("play_api.download_html", slug=game["slug"])
        for route in routes:
            # Downloads need a free account (6 Nov 2026); the frame is public.
            client = self.fx.owner if "/download/" in route else self.fx.anon
            baseline = client.get(route)
            self.assertEqual(baseline.status_code, 200)
            for locale in ["zh-TW", "es", "ru"]:
                response = client.get(route, query_string={"lang": locale})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, baseline.data)
                self.assertNotIn("Content-Language", response.headers)
                self.assertFalse(any(c.startswith("cbg_language=") for c in response.headers.getlist("Set-Cookie")))
        with self.fx.db() as db:
            before = dict(db.execute("SELECT * FROM games WHERE id=?", (game["id"],)).fetchone())
        for locale in ["en", "zh-TW", "es", "ru"]:
            page = self.fx.anon.get(f'/games/{game["slug"]}?lang={locale}').get_data(as_text=True)
            self.assertIn(game["title"], page)
            edit = self.fx.owner.get(f'/dashboard/games/{game["id"]}/edit?lang={locale}')
            self.assertEqual(edit.status_code, 200)
        with self.fx.db() as db:
            after = dict(db.execute("SELECT * FROM games WHERE id=?", (game["id"],)).fetchone())
        self.assertEqual(before, after)

    def test_placeholders_are_escaped_and_russian_plural_forms_are_correct(self):
        from app.i18n import t, count_message
        from flask import render_template_string
        for n, ending in [(1, "one"), (2, "few"), (5, "many"), (11, "many"), (21, "one"), (1.5, "other")]:
            from app.i18n import plural_form
            self.assertEqual(plural_form("ru", n), ending)
        with self.fx.app.test_request_context("/?lang=ru"):
            self.fx.app.preprocess_request()
            page = render_template_string("{{ t('teacher.spaceTitle', name=name) }}", name='<img src=x onerror=alert(1)>')
            self.assertNotIn("<img", page)
            self.assertIn("&lt;img", page)
            self.assertIn("<strong>21</strong>", count_message("teacher.playsCount", 21))

    def test_email_locale_preserves_recipient_username_and_token(self):
        from app.services import mailer
        from app.i18n import t, with_locale
        token_link = "https://portal.classboardgames.com/reset-password?token=original-test-token"
        for locale in ["en", "zh-TW", "es", "ru"]:
            link = with_locale(token_link, locale=locale)
            with mock.patch.object(mailer, "send_mail", return_value={"ok": True}) as send:
                mailer.reset_email("fixture@example.invalid", "OriginalName", link, locale=locale)
            recipient, subject, body = send.call_args.args
            self.assertEqual(recipient, "fixture@example.invalid")
            self.assertEqual(subject, t("email.reset.subject", _locale=locale))
            self.assertIn("OriginalName", body)
            self.assertIn(link, body)
            self.assertEqual(parse_qs(urlsplit(link).query)["token"], ["original-test-token"])

    def test_catalogs_have_identical_keys_and_preserve_message_parameters(self):
        from app.i18n import catalog
        english = catalog("en")
        placeholders = lambda text: set(re.findall(r"\{([a-zA-Z_]\w*)\}", text))
        for locale in ["zh-TW", "es", "ru"]:
            translated = catalog(locale)
            self.assertEqual(english.keys(), translated.keys())
            for key, original in english.items():
                message = translated[key]
                expected = placeholders(original.get("value", original.get("forms", {}).get("other", "")))
                for value in message.get("forms", {"value": message.get("value", "")}).values():
                    self.assertEqual(placeholders(value), expected, f"{locale}: {key}")

    def test_school_and_player_links_are_never_localized(self):
        from app.i18n import with_locale
        for url in ["/Wellesley/", "https://wellesley.classboardgames.com/", "https://school.classboardgames.com/",
                    "/play-frame/example", "/game-asset/example/1/index.js", "/download/example"]:
            self.assertEqual(with_locale(url, locale="ru"), url)

    def test_fullscreen_control_precedes_every_embedded_game_and_keeps_sandbox(self):
        from flask import render_template
        from app.i18n import t
        game = self.fx.create_game(action="publish")
        for locale in ["en", "zh-TW", "es", "ru"]:
            response = self.fx.anon.get(f'/games/{game["slug"]}/play?lang={locale}')
            self.assertEqual(response.status_code, 200)
            page = response.get_data(as_text=True)
            self.assertLess(page.index('id="btn-fullscreen"'), page.index('<iframe'))
            self.assertIn(t('play.fullscreen', _locale=locale), page)
            self.assertIn('data-exit-label="' + t('play.exitFullscreen', _locale=locale) + '"', page)
            self.assertIn('sandbox="allow-scripts allow-pointer-lock allow-forms"', page)
            self.assertNotIn('allowfullscreen', page.lower())
        # External embeds get the same parent-owned toolbar, with no added iframe permissions.
        with self.fx.app.test_request_context('/?lang=en'):
            self.fx.app.preprocess_request()
            page = render_template('public/play.html', game={**game, 'username': 'creator'},
                                   external={'type': 'external_embed', 'url': 'https://example.invalid/game', 'host': 'example.invalid'})
            self.assertLess(page.index('id="btn-fullscreen"'), page.index('<iframe'))
            self.assertNotIn('allowfullscreen', page.lower())
            self.assertIn('data-src="https://example.invalid/game" sandbox="allow-scripts allow-pointer-lock" ', page)
            self.assertNotIn('allow-forms', page)
