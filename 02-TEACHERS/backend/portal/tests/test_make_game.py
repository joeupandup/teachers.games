"""The public editorial guide must render without remote calls or data changes."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unittest
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

ROOT = Path(__file__).resolve().parents[1]


class MakeGameGuideTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_public_guide_has_real_actions_and_readable_no_javascript_content_in_ten_languages(self):
        from app.services.make_game import guide
        source = guide()
        self.assertEqual(len(source['tools']), 10)
        for locale in ('en','zh-TW','es','ru','vi','th','ms-MY','ko','ja','zh-Hans'):
            with self.subTest(locale=locale):
                catalog = json.loads((ROOT/'app/static/revival/locales'/f'{locale}.json').read_text())
                result = self.fx.anon.get('/make-a-game?lang='+locale)
                self.assertEqual(result.status_code, 200)
                html = result.get_data(as_text=True)
                self.assertIn(catalog['Make a game'], html)
                self.assertEqual(html.count('class="make-tool"'), 10)
                self.assertIn(catalog['Choose a tool'], html)
                self.assertIn(catalog['Post your game'], html)
                self.assertIn(catalog['Game-making tools'], html)
                self.assertIn('data-make-game-tools=', html)
                class ConfigParser(HTMLParser):
                    def handle_starttag(self, tag, attrs):
                        attrs = dict(attrs)
                        if attrs.get('id') == 'cbg-config':
                            self.guide = json.loads(attrs['data-make-game-tools'])
                parsed = ConfigParser()
                parsed.feed(html)
                self.assertEqual(parsed.guide, source)
                self.assertIn('name="robots" content="index,follow"', html)
                self.assertIn('/dashboard/games/new?lang='+locale, html)
                self.assertIn('/recipes?lang='+locale, html)
                self.assertIn(catalog['Start with a classroom game prompt'], html)
                for tool in source['tools']:
                    self.assertIn('href="'+tool['start']+'"', html)
                    self.assertIn('src="/static/revival/'+tool['logo']+'"',html)
                    self.assertIn(tool['name'], html)
                    # Source/steps are actual server HTML, including with JS off.
                    self.assertIn(catalog[tool['summary']], html)
                    self.assertIn(catalog[tool['steps'][0]], html)
                for href, rel in re.findall(r'<a[^>]+href="(https://[^"]+)"[^>]+rel="([^"]+)"',html):
                    self.assertIn('noopener',rel,href)
                    self.assertIn('noreferrer',rel,href)

    def test_loading_guide_preserves_accounts_original_game_versions_and_files(self):
        from app.db import fetchall
        self.fx.create_game(title='Original synthetic fixture')
        def records():
            with self.fx.db() as db:
                return {table:[dict(row) for row in fetchall(db,'SELECT * FROM '+table+' ORDER BY id')]
                        for table in ('users','games','game_versions')}
        def files():
            storage=Path(self.fx.tmp.name)/'storage'
            return {str(p.relative_to(storage)):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in storage.rglob('*') if p.is_file()}
        before=records()
        before_files=files()
        # Both anonymous and authenticated routes use the same editorial source.
        for client in (self.fx.anon,self.fx.owner):
            for query in ('','?lang=ru','?view=publish&tool=javascript:alert(1)'):
                response=client.get('/make-a-game'+query)
                self.assertEqual(response.status_code,200)
                class Attributes(HTMLParser):
                    def __init__(self):super().__init__();self.links=[];self.views=[]
                    def handle_starttag(self,tag,attrs):
                        attrs=dict(attrs)
                        if tag=='a':self.links.append(attrs.get('href',''))
                        if attrs.get('id')=='cbg-config':self.views.append(attrs.get('data-view'))
                parsed=Attributes();parsed.feed(response.get_data(as_text=True))
                self.assertEqual(parsed.views,['make-game'])
                self.assertFalse(any(link.startswith('javascript:') for link in parsed.links))
            self.assertEqual(self.fx.post(client,'/make-a-game').status_code,405)
        self.assertEqual(records(),before)
        self.assertEqual(files(),before_files)

    def test_reviewed_registry_links_and_copy_have_a_complete_local_translation(self):
        from app.services.make_game import guide
        registry=guide()
        self.assertEqual(registry['reviewed'],'2026-10-08')
        identifiers=[tool['id'] for tool in registry['tools']]
        self.assertEqual(len(set(identifiers)),10)
        self.assertEqual(identifiers[:3],['chatgpt','claude','gemini'])
        domains={'chatgpt.com','learn.chatgpt.com','gemini.google.com','support.google.com',
                 'claude.ai','support.claude.com','rosebud.ai','www.canva.com','replit.com',
                 'bolt.new','lovable.dev','docs.lovable.dev','base44.com','v0.app'}
        keys=set()
        for tool in registry['tools']:
            self.assertRegex(tool['id'],r'^[a-z0-9]+$')
            self.assertTrue(set(tool['methods']) <= {'paste','external'})
            self.assertRegex(tool['logo'],r'^assets/tool-logos/[a-z0-9]+\.png$')
            self.assertTrue((ROOT/'app/static/revival'/tool['logo']).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
            keys.update([tool['summary'],*tool['steps']])
            if tool.get('note'):keys.add(tool['note'])
            for field in ('start','source','extra_source'):
                if field not in tool:continue
                url=urlsplit(tool[field])
                self.assertEqual(url.scheme,'https')
                self.assertIn(url.netloc,domains)
                self.assertNotIn('utm_',url.query)
        for f in (ROOT/'app/static/revival/locales').glob('*.json'):
            with self.subTest(locale=f.stem):
                copy=json.loads(f.read_text())
                self.assertFalse(keys-set(copy))
                if f.stem!='en':
                    self.assertTrue(all(copy[key]!=key for key in keys))
        self.assertEqual(next(tool for tool in registry['tools'] if tool['id']=='claude')['methods'],['paste'])

    def test_discovery_includes_the_public_resource_page_and_language_links(self):
        html=self.fx.anon.get('/sitemaps/pages.xml').get_data(as_text=True)
        self.assertEqual(html.count('/make-a-game?lang='),10)
        for path in ('/','/for-creators','/recipes'):
            response=self.fx.anon.get(path)
            self.assertEqual(response.status_code,200)
            self.assertIn(b'/make-a-game',response.data)


if __name__ == '__main__':
    unittest.main()
