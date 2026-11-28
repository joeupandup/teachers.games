"""Short teacher URLs use synthetic accounts and never alter game originals."""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class PublicProfileURLTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enabled = mock.patch.object(self.fx.config, 'SHORT_PROFILE_URLS_ENABLED', True, create=True)
        self.enabled.start()
        self.addCleanup(self.enabled.stop)

    def test_eligible_handles_and_legacy_collisions_do_not_rename_accounts(self):
        from app.services.public_profile_urls import public_profile_url, short_profile_handle
        self.assertEqual(public_profile_url('SpringFairy', lang='zh-TW', q='a & b'),
                         'https://classboardgames.com/springfairy?lang=zh-TW&q=a+%26+b')
        for name in ['Wellesley', 'games', 'admin', 'en', 'zh-TW', '漢字老師',
                     'a/b', 'abc%2Fdef', 'abc.', '..', 'abc\n', 'x' * 31]:
            self.assertIsNone(short_profile_handle(name), name)
            self.assertTrue(public_profile_url(name).startswith('http://localhost/teachers/'))
        with mock.patch.object(self.fx.config, 'SHORT_PROFILE_URLS_ENABLED', False):
            self.assertEqual(public_profile_url('SpringFairy'), 'http://localhost/teachers/SpringFairy')

    def test_origin_surface_is_stateless_and_keeps_public_filters(self):
        published = self.fx.create_game(title='Published classroom game')
        hidden = self.fx.create_game(title='Private lesson draft', action='draft')
        with self.fx.db() as db:
            before = dict(self.fx.fetchone(db, 'SELECT * FROM users WHERE id=?', (self.fx.ids['creator'],)))
        response = self.fx.owner.get('/api/library/profile-page/Creator?lang=ja&q=Published')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.headers['X-ClassBoard-Profile-Handle'], 'creator')
        self.assertNotIn('Set-Cookie', response.headers)
        self.assertEqual(response.headers['Content-Language'], 'ja')
        self.assertIn(b'<html lang="ja">', response.data)
        self.assertIn(b'content="https://classboardgames.com/creator"', response.data)
        self.assertIn(published['title'].encode(), response.data)
        self.assertNotIn(hidden['title'].encode(), response.data)
        self.assertIn(b'http://localhost/login', response.data)
        self.assertNotIn(b'href="/settings/', response.data)
        self.assertIn(b'/static/revival/assets/fonts/fonts.css', response.data)
        self.assertIn("connect-src 'self' http://localhost", response.headers['Content-Security-Policy'])
        api = self.fx.owner.get('/api/library/creators/creator').json
        self.assertFalse(api['profile']['owned'])
        self.assertEqual(api['profile']['public_profile_url'], 'https://classboardgames.com/creator')
        self.assertEqual([game['slug'] for game in api['games']], [published['slug']])
        self.assertEqual(api['games'][0]['creator_profile_url'], 'https://classboardgames.com/creator')
        self.assertIsNone(self.fx.owner.get('/api/library/state').json['user'])
        with self.fx.db() as db:
            self.assertEqual(dict(self.fx.fetchone(db, 'SELECT * FROM users WHERE id=?', (self.fx.ids['creator'],))), before)

    def test_unknown_reserved_and_suspended_profiles_are_real_404s(self):
        for username in ['not_registered', 'Wellesley', 'games', 'abc%2Fdef', '%E6%BC%A2%E5%AD%97']:
            response = self.fx.owner.get('/api/library/profile-page/' + username)
            self.assertEqual(response.status_code, 404, username)
            self.assertNotIn('X-ClassBoard-Profile-Handle', response.headers)
            self.assertNotIn('Set-Cookie', response.headers)
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE users SET status='suspended' WHERE id=?", (self.fx.ids['creator'],))
        response = self.fx.owner.get('/api/library/profile-page/creator')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('X-ClassBoard-Profile-Handle', response.headers)

    def test_legacy_routes_still_work_and_sitemap_uses_one_helper(self):
        self.fx.create_game()
        for path in ['/teachers/Creator', '/@Creator']:
            response = self.fx.anon.get(path + '?lang=ru&type=game')
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('Location', response.headers)
            self.assertIn(b'href="https://classboardgames.com/creator"', response.data)
        sitemap = self.fx.anon.get('/sitemaps/creators/1.xml')
        self.assertIn(b'<loc>https://classboardgames.com/creator</loc>', sitemap.data)
        self.assertNotIn('Set-Cookie', sitemap.headers)

    def test_surface_html_changes_only_urls_preserving_teacher_text(self):
        from app.services.public_profile_urls import public_surface_html
        authored = '&lt;a href="/login"&gt;Teacher &amp; text&lt;/a&gt;'
        html = '<p>' + authored + '</p><a href="/teachers/Creator?lang=ja&amp;q=a%26b">Teacher</a><img src="/avatars/Creator/file.webp"><script src="/static/revival/app.js"></script>'
        result = public_surface_html(html)
        self.assertIn('<p>' + authored + '</p>', result)
        self.assertIn('href="https://classboardgames.com/creator?lang=ja&amp;q=a%26b"', result)
        self.assertIn('src="http://localhost/avatars/Creator/file.webp"', result)
        self.assertIn('src="/static/revival/app.js"', result)
        self.assertEqual(public_surface_html('<a href="https://wellesley.classboardgames.com/">School</a>'),
                         '<a href="https://wellesley.classboardgames.com/">School</a>')

    def test_php_facade_and_rewrite_reservations_match_backend(self):
        from app.services.public_profile_urls import RESERVED_HANDLES
        folder = Path(__file__).resolve().parents[2] / 'main-profiles'
        php = (folder / '_classboard_profile.php').read_text()
        reserved = re.search(r"const CBG_PROFILE_RESERVED = '([^']+)';", php).group(1)
        self.assertEqual(set(reserved.split()), RESERVED_HANDLES)
        rules = (folder / '.htaccess-profile-routes').read_text()
        route_names = re.search(r'RewriteCond %\{REQUEST_URI\} !\^/\(\?:([^)]*)\)', rules).group(1)
        self.assertEqual(set(route_names.split('|')), RESERVED_HANDLES)
        self.assertIn('^classboardgames\\.com(?::443)?$', rules)
        self.assertIn('RewriteCond %{REQUEST_FILENAME} !-f', rules)
        self.assertIn('RewriteCond %{REQUEST_FILENAME} !-d', rules)
        self.assertIn('CURLOPT_FOLLOWLOCATION => false', php)
        self.assertIn('CURLOPT_SSL_VERIFYPEER => true', php)
        self.assertIn("$path !== '/' . $handle", php)
        self.assertNotIn('$_COOKIE', php)


if __name__ == '__main__':
    unittest.main()
