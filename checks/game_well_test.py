"""Exercise the actual clean app routes, independent of the loopback preview."""
import gzip
import re
from xml.etree import ElementTree
import hashlib
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from PIL import Image

if __package__:
    from . import quarantine_test
else:
    import quarantine_test

BASE = Path(__file__).resolve().parents[1]
WEB = BASE.parent / "3D.Portal.Game/GameWell-1.0.13/web"


class WellTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        from app.routes import game_well as gw
        cls.gw = gw
        sys.path.insert(0, str(BASE / "GameWell"))
        try:
            from runtime import compile_files
            built = compile_files()
        finally:
            sys.path.pop(0)
        cls.entries = [name for name,body in built.items() if name.endswith(".js") and b"/game-well/catalogue?sort=popular" in body]
        cls.boots = [name for name in built if re.fullmatch(r"js/packed/(index|recovery)-[A-Z0-9]+\.js",name)]
        for name, val in (("WEB", WEB), ("EXTRA", BASE / "GameWell"), ("BUILT", built)):
            change = patch.object(gw, name, val)
            change.start()
            cls.addClassCleanup(change.stop)

    def request(self, path, **kw):
        return self.fx.guest.get("/game-well/" + path, base_url=quarantine_test.ORIGIN, **kw)

    def test_public_shell_and_limits(self):
        with self.request("portal-config.json") as response:
            self.assertEqual(response.json, dict(bundledSamples=False, demo=False,
                             apiBase="", playBase="/game-well", historyPath=""))
        self.assertEqual(len(self.entries),2)
        self.assertEqual(len(self.boots),2)
        for path in ("", "studio.html", "reward.html", "music.js", "css/index.css", "vendor/three/LICENSE",
                     *self.boots, *self.entries):
            with self.subTest(path=path), self.request(path + "?lang=fr", headers={"Accept-Encoding":"gzip"}) as res:
                self.assertEqual(res.status_code, 200)
                self.assertNotIn("Set-Cookie", res.headers)
                self.assertNotIn("Cookie", res.headers.get("Vary",""))
                self.assertIn("frame-ancestors 'none'", res.headers["Content-Security-Policy"])
                data = res.data
                if path != "vendor/three/LICENSE":
                    self.assertEqual(res.headers.get("Content-Encoding"), "gzip")
                    data = gzip.decompress(data)
                if not path:
                    self.assertIn(b'music.js', data)
                if path in self.entries:
                    self.assertIn(b'/game-well/catalogue?sort=popular', data)
                    self.assertNotIn(b'/api/library/catalogue', data)
                    self.assertIn("immutable", res.headers["Cache-Control"])
                if path.endswith(".js"):
                    self.assertNotIn(b'"https://teachersgames.org/"', data)
        for path in ("assets/brand/game-well-fr.svg", "assets/brand/teachers-games-reward.png",
                     "js/startup.js.br", "preview.py", "verified/15-v1.jpg", "activities/library.json",
                     "js/../index.html", "vendor/three/.env", "app/factory.py", "assets/unknown.html",
                     "play-frame/bas", "picture/bas/1"):
            with self.subTest(path=path), self.request(path) as res:
                self.assertEqual(res.status_code, 404)

    def test_placeholder_games_and_art(self):
        pages=self.gw.PLACEHOLDERS
        self.assertEqual(len(pages),16)
        self.assertEqual(pages, {k for k in self.gw.BUILT if k.startswith("placeholders/")})
        teams=0
        for name in sorted(pages):
            slug=Path(name).stem
            with self.subTest(game=slug), self.request(name, headers={"Accept-Encoding":"gzip"}) as response:
                self.assertEqual(response.status_code,200)
                self.assertNotIn("Set-Cookie",response.headers)
                self.assertEqual(response.headers["X-Frame-Options"],"SAMEORIGIN")
                policy=response.headers["Content-Security-Policy"]
                self.assertIn("sandbox allow-scripts",policy)
                self.assertIn("connect-src 'none'",policy)
                self.assertNotIn("allow-same-origin",policy)
                self.assertNotIn("unsafe-eval",policy)
                self.assertIn("frame-ancestors 'self'",policy)
                content=gzip.decompress(response.data)
                # Only static identity metadata may be inserted after the title.
                # All play code, sandbox attributes and the full srcdoc are byte-identical.
                before, end, after = self.gw.BUILT[name].partition(b"</title>")
                self.assertTrue(end)
                self.assertTrue(content.startswith(before + end) and content.endswith(after))
                head = content[len(before + end):-len(after)]
                self.assertIn(b'href="data:image/png;base64,', head)
                self.assertIn(b'property="og:image"', head)
                self.assertFalse(re.sub(rb'<(?:meta|link) [^<>]+>', b'', head).strip())
                for key in (b'Placeholder game',b'alt="Teachers.games"',b'alt="ClassBoard Games"',b'srcdoc='):
                    self.assertIn(key,content)
                for key in (b"Felt Style",b"Revision 2.4",b"cartridge-revision",b"/api/game-well",b"/play-frame/"):
                    self.assertNotIn(key,content)
                if b'window.wellTurn' in content:
                    teams+=1
                    self.assertIn(b"Team quiz",content)
                    self.assertEqual(content.count(b"<option value="),78)
                    self.assertIn(b"Which planet is known as the red planet?",content)
                    self.assertIn(b"A sweet food made by bees",content)
                else:
                    self.assertIn(b"Very early learners",content)
                    self.assertNotIn(b'Question pack',content)
            for folder,size in (("",384),("small/",172)):
                with self.request("assets/placeholders/"+folder+slug+".webp") as response:
                    self.assertEqual(response.status_code,200)
                    self.assertNotIn("Set-Cookie",response.headers)
                    with Image.open(BytesIO(response.data)) as image:
                        self.assertEqual((image.format,image.size),("WEBP",(size,size)))
        self.assertEqual(teams,8)
        for url in ("placeholders/unknown.html","activities/mars-mission.html","placeholders/mars-mission.html",
                    "play-frame/placeholder:train-builder","placeholders/../index.html","placeholders/quiz.js"):
            with self.request(url) as response:
                self.assertEqual(response.status_code,404)

    def test_popularity_across_pages(self):
        script="""import assert from 'node:assert/strict';
import {createPopularity} from './tooling/popularity.mjs';
const {order,top,record}=createPopularity();
const extras=[{slug:'quick:bowl',quick:'bowl',playCount:9999},{slug:'placeholder:feed',practice:true,playCount:9999}];
const teachers=Array.from({length:147},(_,i)=>({slug:'school-'+i,version:1,playCount:i}));
const mixed=extras.concat(teachers);
const ranked=order(mixed);
assert(ranked.ranked);
assert.deepEqual(ranked.games,teachers.slice().reverse().concat(extras));
assert.deepEqual(top(mixed,5).map(v=>v.plays),[146,145,144,143,142]);
const zero=teachers.map(g=>({...g,playCount:0}));
assert.deepEqual(order(zero).games,zero);
assert.deepEqual(top(zero,5).map(r=>r.game),zero.slice(0,5));
assert.deepEqual(top(extras),[]);
const shelf=Array.from({length:1001},(_,i)=>({slug:'teacher-'+i,handle:'u'+(i%13),version:1,playCount:i}));
const wall=order(extras.concat(shelf)).games;
assert.equal(wall[0].playCount,1000);
assert.deepEqual(wall.slice(-extras.length),extras);
assert.equal(new Set(wall.map(g=>g.slug)).size,1003);
for(let offset=0;offset+72<=1001;offset+=72){
  assert.equal(new Set(wall.slice(offset,offset+72).map(g=>g.handle)).size,13);
}
const real=[...Array(11).fill('A'),...Array(6).fill('B'),'C']
    .map((handle,i)=>({handle,slug:'real-'+i,version:1,playCount:55-i}));
const mixedWall=order(real).games;
assert.equal(new Set(mixedWall.slice(0,12).map(g=>g.handle)).size,3);
assert.equal(new Set(mixedWall.map(g=>g.slug)).size,18);
assert.deepEqual(top(real).map(r=>r.game),real.slice(0,5));
const {mergeLibrary,teacherQuery}=await import('./tooling/library-refresh.mjs');
assert.equal(teacherQuery('?teacher=some_mentor'),'@some_mentor');
assert.equal(teacherQuery('?teacher=//bad.invalid'),'');
const current={games:real,shown:18,total:18};
assert.equal(mergeLibrary(current,{games:[],shown:0,total:20,partial:true}),'');
assert.equal(current.games.length,18);
assert.equal(mergeLibrary(current,{games:real.map(g=>({...g,playCount:g.playCount+1})),shown:18,total:18}),'ranking:changed');
assert.equal(mergeLibrary(current,{games:[...real,...shelf],shown:1019,total:1019}),'catalogue:changed');
assert.equal(current.games.length,1019);
let requests=0;
globalThis.fetch=async()=>{requests++;throw Error('unexpected network');};
for (const extra of extras)assert.equal(await record(extra),false);
assert.equal(requests,0);
"""
        subprocess.run(["node","--input-type=module"],cwd=BASE/"GameWell",input=script,text=True,
                       check=True,timeout=15)

    def test_localized_marks_and_compression(self):
        self.assertEqual(len(self.gw.MARKS), 10)
        labels=set()
        for code in self.gw.LOCALES:
            tag="" if code=="en" else "-"+code
            with self.request("assets/brand/game-well"+tag+".svg") as img:
                self.assertEqual(img.status_code,200)
                self.assertEqual(img.mimetype,"image/svg+xml")
                label=ElementTree.fromstring(img.data).get("aria-label")
                self.assertTrue(label)
                labels.add(label)
            path="js/i18n/locales/"+code+".json"
            with self.request(path) as lang:
                self.assertEqual(lang.status_code,200)
                self.assertEqual(lang.json["app.name"],label)
                for word in ("placeholder","placeholders","teamQuiz","earlyEnglish","siteRank"):
                    self.assertTrue(lang.json["gw."+word])
                self.assertIn(label,lang.json["game.back"])
                original=lang.data
                etag=lang.headers["ETag"]
            with self.request(path,headers={"Accept-Encoding":"br, gzip","If-None-Match":etag}) as compressed:
                self.assertEqual(compressed.status_code,200)
                self.assertEqual(compressed.headers["Content-Encoding"],"br")
                self.assertNotEqual(etag,compressed.headers["ETag"])
                self.assertLess(len(compressed.data),len(original))
                self.assertEqual(compressed.data,self.gw.BUILT[path+".br"])
            with self.request(path,headers={"If-None-Match":etag}) as cached:
                self.assertEqual(cached.status_code,304)
        self.assertEqual(len(labels),10)
        with self.request("assets/brand/teachers-games-reward.webp") as img:
            self.assertEqual(img.mimetype,"image/webp")
            with Image.open(BytesIO(img.data)) as pic:
                self.assertEqual(pic.format,"WEBP")

    def test_giza_archive_surface(self):
        # The content hash of the corrected hall is inherited by both entry paths.
        hall, = [n for n in self.gw.BUILT if re.fullmatch(r"js/packed/entry-[A-Z0-9]+\.js",n)]
        with self.request("") as response:
            for boot in self.boots:
                self.assertIn(boot.encode(),response.data)
                with self.request(boot) as script:
                    self.assertIn(Path(hall).name.encode(),script.data)
        with self.request(hall) as scene:
            self.assertEqual(scene.status_code,200)
            self.assertIn(b"jamb",scene.data)
            self.assertIn(b".neck-.04",scene.data)
            self.assertNotIn(b'==="ceiling"||',scene.data)
        # Exercise the exact render loop with the supplied 1.0.13 dimensions.
        module = (WEB.parent / "app/js/data/annex.js").as_uri()
        source = (BASE/"GameWell/tooling/archive.js").read_text()
        script = ('import {archiveShell,passage as P} from "' + module + '";\n'  +
                  """import assert from "node:assert/strict";
const B=[0,1], faces=[], boxes=[], before=JSON.stringify(archiveShell());
const b={face:points=>faces.push(points),box:(p,s)=>boxes.push([p,s])};
""" + source + """
const plane=P.length/2;
assert.equal(JSON.stringify(archiveShell()),before);
assert.equal(faces.length,6);
assert.equal(boxes.length,4);
for(const [pos,span] of boxes) assert.ok(pos[2]+span[2]/2 < plane);
for(const quad of faces) assert.ok(!quad.every(p=>Math.abs(p[2]-plane)<1e-6));
for(const x of [-P.half,P.half]){
 const side=faces.find(quad=>quad.every(p=>Math.abs(p[0]-x)<1e-6));
 assert.ok(side);
 const z=side.map(p=>p[2]);
 assert.ok(Math.abs(Math.min(...z)-(plane-P.neck+.045))<1e-6);
 assert.ok(Math.abs(Math.max(...z)-(plane-.044))<1e-6);
}
""")
        subprocess.run(["node","--input-type=module"],input=script,text=True,check=True,timeout=10)

    def test_reviewed_selection_changes_and_quarantine(self):
        fx = self.fx
        key = (fx.gid, fx.slug, fx.game["current_version"])
        proof = self.gw.EXTRA / "verified/15-v1.jpg"
        sha = hashlib.sha256(proof.read_bytes()).hexdigest()
        def change(sql):
            with fx.db() as db:
                fx.write(db, sql + " WHERE id=?", (fx.gid,))
        def count(expected):
            with self.request("catalogue") as res:
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json["total"], expected)
                self.assertIn("no-store", res.headers["Cache-Control"])
                return res.json["games"]
        count(0)
        with patch.object(self.gw,"resolve_under_game",return_value=proof), \
             patch.dict(self.gw.REVIEWED, {key: {"sha256": sha}}):
            count(0)
            change("UPDATE games SET thumbnail_path='fixture.jpg'")
            game, = count(1)
            self.assertEqual(game["slug"], fx.slug)
            self.assertEqual(game["current_version"], fx.game["current_version"])
            self.assertEqual(game["play_count"], fx.current()["play_count"])
            self.assertTrue({"url","title","display_name","thumbnail_small"} <= game.keys())
            self.assertFalse({"email","picture","public_id","thumbnail_path"} & game.keys())
            pic = game["thumbnail"].removeprefix("/game-well/")
            play = "play-frame/" + fx.slug
            with self.request(pic + "?size=small") as res:
                self.assertEqual(res.mimetype, "image/webp")
                etag = res.headers["ETag"]
                with Image.open(BytesIO(res.data)) as im:
                    self.assertLessEqual(max(im.size), 256)
            with self.request(pic + "?size=small", headers={"If-None-Match":etag}) as res:
                self.assertEqual(res.status_code,304)
            with self.request(play) as res:
                self.assertEqual(res.status_code,302)
                self.assertEqual(res.location, "/" + play)
            # Viewing the catalogue, thumbnail or a frame URL cannot record a play.
            before = game["play_count"]
            self.assertEqual(fx.current()["play_count"], before)
            url = "/api/game-well/open/" + fx.slug
            token_url = "/api/game-well/token"
            first = fx.guest
            with fx.get(first,token_url) as res:
                self.assertEqual(res.status_code,400)
            def token_for(client):
                with client.get(token_url,base_url=quarantine_test.ORIGIN,headers={"X-Game-Well":"1"}) as res:
                    self.assertEqual(res.status_code,200)
                    self.assertEqual(set(res.json),{"csrf"})
                    self.assertIn("no-store",res.headers["Cache-Control"])
                    return res.json["csrf"]
            def record(client,token,version=2):
                return client.post(url,base_url=quarantine_test.ORIGIN,headers={"X-CSRF-Token":token},
                                   data={"version":str(version)})
            token = token_for(first)
            with record(first,"wrong") as bad:
                self.assertEqual(bad.status_code,400)
            with record(first,token,1) as old:
                self.assertEqual(old.status_code,404)
            self.assertEqual(fx.current()["play_count"], before)
            for attempt in range(2):
                with record(first,token) as res:
                    self.assertEqual(res.status_code,200)
                    self.assertEqual(res.json,{"play_count":before+1})
                    self.assertIn("no-store",res.headers["Cache-Control"])
            # Switching between the Well and the 2D player in either direction
            # shares the same threshold. Another browser gets a separate vote.
            second = fx.app.test_client()
            for client in (first,second):
                with fx.get(client,"/games/"+fx.slug+"/play") as page:
                    self.assertEqual(page.status_code,200)
            self.assertEqual(fx.current()["play_count"],before+2)
            with record(second,token_for(second)) as res:
                self.assertEqual(res.status_code,200)
                self.assertEqual(res.json,{"play_count":before+2})
            self.assertEqual(count(1)[0]["play_count"],before+2)
            with self.request("catalogue?q=unrelated") as res:
                self.assertEqual(res.json["total"],0)
            with self.request("catalogue?page=2") as res:
                self.assertEqual(res.json["games"],[])
            with patch.dict(self.gw.REVIEWED, {key: {"sha256":"0"*64}}):
                count(0)
            for fld, bad, good in (("creation_type","'paper'","'game'"),
                                   ("current_version","1","2"), ("thumbnail_path","NULL","'fixture.jpg'")):
                change("UPDATE games SET " + fld + "=" + bad)
                count(0)
                change("UPDATE games SET " + fld + "=" + good)
            with fx.db() as db:
                fx.write(db,"UPDATE game_versions SET external_url='https://example.invalid/' WHERE game_id=?", (fx.gid,))
            count(0)
            with fx.db() as db:
                fx.write(db,"UPDATE game_versions SET external_url='' WHERE game_id=?", (fx.gid,))
            count(1)
            fx.post(fx.admin, fx.status_url, dict(moderation="quarantine", serial=fx.game["status_serial"],
                    version=fx.game["current_version"], note="hold"))
            self.assertEqual(fx.current()["status"], "quarantined")
            count(0)
            with record(first,token) as refused:
                self.assertEqual(refused.status_code,404)
            self.assertEqual(fx.current()["play_count"],before+2)
            for path in (play,pic):
                with self.request(path, headers={"If-None-Match":etag}) as res:
                    self.assertEqual(res.status_code,404)


def load_tests(loader, tests, pattern):
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_well_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=150)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_well_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
