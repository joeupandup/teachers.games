"""Revival release checks use isolated synthetic accounts, uploads and prompts."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class RevivalTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def recipe(self, *, action='draft', **values):
        return self.fx.post(self.fx.owner, '/api/community/recipes', {
            'title': 'Classroom prompt', 'prompt': '  Literal <script> text\n漢字  ',
            'action': action, **values,
        })

    def test_founders_grandfather_every_existing_member_without_mutating_accounts_or_games(self):
        from app.migrations import _m014_community_recipes_and_founders
        from app.db import fetchall
        game = self.fx.create_game()
        with self.fx.db() as db:
            for n in range(28):
                self.fx.execute(db, '''INSERT INTO users
                    (username,email,password_hash,display_name,role,status,email_verified_at,auth_version,created_at,updated_at)
                    SELECT ?,?,password_hash,display_name,'teacher','active',email_verified_at,auth_version,created_at,updated_at
                    FROM users WHERE id=?''', (f'founder{n}', f'founder{n}@example.invalid', self.fx.ids['creator']))
            before_users = [dict(r) for r in fetchall(db, 'SELECT * FROM users ORDER BY id')]
            before_games = [dict(r) for r in fetchall(db, 'SELECT * FROM games ORDER BY id')]
            _m014_community_recipes_and_founders(db)
            self.assertEqual([dict(r) for r in fetchall(db, 'SELECT * FROM users ORDER BY id')], before_users)
            self.assertEqual([dict(r) for r in fetchall(db, 'SELECT * FROM games ORDER BY id')], before_games)
            awards = fetchall(db, "SELECT user_id,seal FROM creator_seals ORDER BY user_id")
            self.assertEqual([r['user_id'] for r in awards], [r['id'] for r in before_users])
            self.assertTrue(all(r['seal'] == 'founding' for r in awards))
            _m014_community_recipes_and_founders(db)
            self.assertEqual(len(fetchall(db, 'SELECT * FROM creator_seals')), len(before_users))
        profile = self.fx.anon.get('/api/library/creators/creator?founding=0&laurels=10').json
        self.assertEqual(profile['recognition']['seals'], ['founding'])
        self.assertEqual(profile['recognition']['laurels'], 2)

    def test_new_founders_stop_at_twenty_five_and_never_grant_permissions(self):
        from app.services.recognition import award_new_founder
        with self.fx.db() as db:
            original = dict(self.fx.fetchone(db, 'SELECT * FROM users WHERE id=?', (self.fx.ids['creator'],)))
            for user_id in self.fx.ids.values():
                award_new_founder(db, user_id)
            self.assertEqual(self.fx.fetchone(db, 'SELECT COUNT(*) AS n FROM creator_seals')['n'], 3)
            self.fx.execute(db, 'UPDATE recognition_programme SET founding_limit=3 WHERE id=1')
            award_new_founder(db, self.fx.ids['creator'])
            self.assertEqual(dict(self.fx.fetchone(db, 'SELECT * FROM users WHERE id=?', (self.fx.ids['creator'],))), original)
            self.assertEqual(self.fx.fetchone(db, 'SELECT COUNT(*) AS n FROM creator_seals')['n'], 3)

    def test_laurels_use_distinct_published_games_only(self):
        for n in range(5):
            self.fx.create_game(title=f'Published {n}')
        self.fx.create_game(title='Private', action='draft')
        self.recipe(action='publish')
        result = self.fx.anon.get('/api/library/creators/creator?laurels=10&seals=founding').json
        self.assertEqual(result['recognition']['published_games'], 5)
        self.assertEqual(result['recognition']['laurels'], 4)
        self.assertEqual(result['recognition']['seals'], [])
        from app.services.recognition import laurel_progress
        self.assertEqual([laurel_progress(n)['laurels'] for n in [0,4,5,14,15,24,25,49,50,51]], [2,2,4,4,6,6,8,8,10,10])

    def test_recipe_is_private_until_explicitly_published_and_text_is_exact(self):
        response = self.recipe()
        self.assertEqual(response.status_code, 201, response.data)
        recipe = response.json
        self.assertEqual(recipe['prompt'], '  Literal <script> text\n漢字  ')
        self.assertFalse(recipe['is_public'])
        path = f"/api/community/recipes/{recipe['id']}"
        self.assertEqual(self.fx.anon.get(path).status_code, 404)
        self.assertEqual(self.fx.owner.get('/api/library/recipes/'+str(recipe['id'])).status_code, 404)
        response = self.fx.post(self.fx.owner, path, {'title':recipe['title'], 'prompt':recipe['prompt'], 'action':'publish'})
        self.assertTrue(response.json['is_public'])
        self.assertEqual(self.fx.anon.get(path).json['prompt'], recipe['prompt'])
        page = self.fx.anon.get('/recipes/'+str(recipe['id']))
        self.assertIn(b'&lt;script&gt;', page.data)
        self.assertNotIn(b'<script> text', page.data)
        self.fx.post(self.fx.owner, path, {'title':recipe['title'], 'prompt':recipe['prompt'], 'action':'draft'})
        self.assertEqual(self.fx.anon.get(path).status_code, 404)

    def test_recipe_csrf_ownership_and_exact_deletion_confirmation(self):
        self.assertEqual(self.fx.owner.post('/api/community/recipes', data={'title':'X','prompt':'X','action':'publish'}).status_code, 400)
        self.assertIn(self.fx.post(self.fx.anon, '/api/community/recipes', {'title':'X','prompt':'X','action':'publish'}).status_code, (401,403))
        recipe = self.recipe().json
        path = f"/api/community/recipes/{recipe['id']}"
        other = self.fx.login('moderator')
        self.assertEqual(self.fx.post(other, path, {'title':'X','prompt':'X','action':'publish'}).status_code, 404)
        self.assertEqual(self.fx.post(other, path+'/delete', {'confirm_title':recipe['title']}).status_code, 404)
        self.assertEqual(self.fx.post(self.fx.owner, path+'/delete', {'confirm_title':'wrong'}).status_code, 400)
        self.assertEqual(self.fx.post(self.fx.owner, path+'/delete', {'confirm_title':recipe['title']}).status_code, 200)
        self.assertEqual(self.fx.owner.get(path).status_code, 404)

    def test_linked_recipe_follows_game_visibility_and_survives_deleted_game_privately(self):
        game = self.fx.create_game()
        payload = {'prompt':'original prompt\n  ', 'share':'1'}
        response = self.fx.post(self.fx.owner, f"/api/community/game/{game['slug']}/recipe", payload)
        self.assertEqual(response.status_code, 200, response.data)
        recipe = response.json['recipe']; path = f"/api/community/recipes/{recipe['id']}"
        self.assertTrue(recipe['is_public'])
        self.fx.edit(game, 'unpublish')
        self.assertEqual(self.fx.anon.get(path).status_code, 404)
        self.assertEqual(self.fx.owner.get(path).json['prompt'], payload['prompt'])
        # Only a synthetic row: prove a missing game never publishes its prompt.
        with self.fx.db() as db:
            self.fx.execute(db, 'DELETE FROM game_versions WHERE game_id=?', (game['id'],))
            self.fx.execute(db, 'DELETE FROM games WHERE id=?', (game['id'],))
        self.assertEqual(self.fx.anon.get(path).status_code, 404)
        self.assertEqual(self.fx.owner.get(path).json['kind'], 'game')
        self.assertEqual(self.fx.owner.get(path).json['prompt'], payload['prompt'])

    def test_recipe_search_treats_wildcards_literally(self):
        self.recipe(action='publish', title='100% teacher')
        self.recipe(action='publish', title='1000 teacher', prompt='A different prompt')
        response = self.fx.anon.get('/api/library/recipes?q=100%25')
        self.assertEqual(response.json['total'], 1)
        self.assertEqual(response.json['recipes'][0]['title'], '100% teacher')

    def test_library_is_stateless_public_only_with_exact_origin_cors(self):
        game = self.fx.create_game(action='draft')
        for client in [self.fx.owner, self.fx.anon]:
            response = client.get('/api/library/state?lang=ja', headers={'Origin':'https://classboardgames.com'})
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json['user'])
            self.assertIsNone(response.json['csrf'])
            self.assertNotIn('Set-Cookie', response.headers)
            self.assertEqual(response.headers['Access-Control-Allow-Origin'], 'https://classboardgames.com')
            self.assertEqual(client.get('/api/library/game/'+game['slug']).status_code, 404)
            self.assertEqual(client.get('/api/library/dashboard').status_code, 404)
        self.assertNotIn('Access-Control-Allow-Origin', self.fx.anon.get('/api/library/state',headers={'Origin':'https://hostile.invalid'}).headers)
        self.assertEqual(self.fx.owner.get('/api/studio/game/'+game['slug']).status_code, 200)
        self.assertEqual(self.fx.anon.get('/api/studio/dashboard').status_code, 401)

    def test_pages_metadata_and_existing_edit_handlers(self):
        game = self.fx.create_game(title='Teacher & original <title>')
        for locale in ['en','zh-TW','es','ru','vi','th','ms-MY','ko','ja','zh-Hans']:
            for path in ['/', '/games', '/recipes', '/for-creators', '/login', '/how-it-works']:
                response = self.fx.anon.get(path+'?lang='+locale, follow_redirects=True)
                self.assertEqual(response.status_code, 200, (path,locale))
        page = self.fx.anon.get('/games/'+game['slug']+'?lang=ru')
        self.assertIn(b'property="og:title" content="Teacher &amp; original &lt;title&gt;"', page.data)
        self.assertIn(('href="http://localhost/games/'+game['slug']+'"').encode(), page.data)
        self.assertEqual(self.fx.anon.get('/edit/'+game['slug']).status_code, 302)
        self.assertEqual(self.fx.owner.get('/edit/'+game['slug']).status_code, 200)
        self.assertEqual(self.fx.owner.get(f"/dashboard/games/{game['id']}/edit?classic=1").status_code, 200)
        private = self.fx.create_game(title='Private', action='draft')
        self.assertEqual(self.fx.anon.get('/games/'+private['slug']).status_code, 404)
        self.assertIn(b'noindex,nofollow', self.fx.owner.get('/games/'+private['slug']).data)
        self.assertNotIn(b'property="og:title"', self.fx.owner.get('/games/'+private['slug']).data)

    def test_revival_game_page_allows_only_the_configured_existing_player(self):
        game = self.fx.create_game()
        from app.routes import api_play
        with mock.patch.object(api_play, 'player_origin', return_value='https://play.example'):
            response = self.fx.anon.get('/games/'+game['slug'])
            self.assertIn("frame-src 'self' https://play.example", response.headers['Content-Security-Policy'])
            self.assertNotIn('https://play.example', self.fx.anon.get('/login').headers['Content-Security-Policy'])


if __name__ == '__main__':
    unittest.main()
