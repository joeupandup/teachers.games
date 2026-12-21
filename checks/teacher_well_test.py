"""End-to-end checks on disposable uploads only. No DNS, live writes or browser profiles."""
from io import BytesIO
import time
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
    from .gameplay_capture_test import pixels
else:
    import quarantine_test
    from gameplay_capture_test import pixels


class TeacherWell(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        from app import config
        from app.services import automatic_screenshots, bench_jobs, game_revisions, screenshot_renderer
        cls.worker, cls.jobs, cls.rev, cls.renderer = automatic_screenshots, bench_jobs, game_revisions, screenshot_renderer
        for block in (patch.object(config, "AUTO_SCREENSHOTS_ENABLED", True),
                      patch.object(config, "AUTO_SCREENSHOT_PLAY", True),
                      patch("app.services.copyright_second_look.run_one", return_value=None),
                      patch("socket.getaddrinfo", side_effect=AssertionError("No DNS in these tests")),
                      patch("socket.socket.connect", side_effect=AssertionError("No network in these tests"))):
            block.start()
            cls.addClassCleanup(block.stop)
        cls.teacher = fx.ids["creator"]

    def setUp(self):
        self.queue = self.jobs.Queue(self.fx.root / ("private-" + self._testMethodName))
        self.queue.last_ready = time.monotonic()
        self.fx.app.extensions["ludusbench_queue"] = self.queue
        self.addCleanup(self.fx.app.extensions.pop, "ludusbench_queue")
        self.captured = []

    def run_worker(self, during=None):
        def render(game, version):
            self.captured.append(game["id"])
            if during:
                during(game)
            return self.renderer.GameplayCapture(pixels("yellow"))
        return self.worker.run_batch(render, limit=30)

    def game(self, gid):
        with self.fx.db() as db:
            row = self.fx.one(db, """SELECT g.*,v.runtime_type,v.external_url FROM games g
                JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                WHERE g.id=?""", (gid,))
            return self.rev.attach(db, [row])[0]

    def save(self, gid, action="save", **overrides):
        fx = self.fx
        fx.post(fx.owner, f"/dashboard/games/{gid}/edit", dict({
            "action": action, "title": self.game(gid)["title"], "ownership_attested":"1",
            "licence_id":str(fx.licence)}, **overrides))
        return self.game(gid)

    def cards(self, query="view=well"):
        with self.fx.get(self.fx.guest, "/game-well/catalogue?" + query) as res:
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("Set-Cookie", res.headers)
            self.assertNotIn(b"https://", res.data)
            return {g["slug"]:g for g in res.json["games"]}

    def submit_link(self, title, manual=False):
        fx = self.fx
        fields = dict(title=title, ingest_path="external", runtime_type="external_launch",
                      external_url="https://class-practice.chatgpt.site/", creation_type="game",
                      licence_id=str(fx.licence), action="publish", ownership_attested="1")
        if manual:
            fields["thumbnail"] = (BytesIO(pixels("green")), "lesson.png")
        fx.post(fx.owner, "/dashboard/games/new", fields)
        with fx.db() as db:
            gid = fx.one(db, "SELECT id FROM games WHERE title=?", (title,))["id"]
        return self.game(gid)

    def test_edit_mid_render_replacement_rollback_and_original_cover(self):
        fx, gid = self.fx, self.fx.gid
        self.run_worker()
        before = self.game(gid)
        self.assertTrue(self.worker.verified_gameplay(before))
        self.assertIn(before["slug"], self.cards())
        first = self.save(gid, title="New title one")
        self.assertEqual(first["current_version"], before["current_version"])
        self.assertNotEqual(first["game_revision"], before["game_revision"])
        self.assertFalse(self.worker.verified_gameplay(first))
        self.assertNotIn(first["slug"], self.cards())
        result = self.run_worker(lambda g:self.save(gid, title="New title two") if g["id"] == gid else None)
        self.assertEqual(result["superseded"], 1)
        second = self.game(gid)
        self.assertNotEqual(first["game_revision"], second["game_revision"])
        self.assertEqual(before["thumbnail_path"], second["thumbnail_path"])
        self.assertFalse(self.worker.verified_gameplay(second))
        self.run_worker()
        now = self.game(gid)
        self.assertTrue(self.worker.verified_gameplay(now))
        self.assertNotEqual(now["thumbnail_path"], before["thumbnail_path"])
        self.assertEqual(self.cards()[now["slug"]]["title"], "New title two")
        self.captured.clear()
        self.run_worker()
        self.assertNotIn(gid,self.captured)
        manual = self.save(gid, thumbnail=(BytesIO(pixels("green")), "teacher.png"))
        from app.storage_paths import resolve_under_game
        path = resolve_under_game(manual["thumbnail_path"], manual["public_id"])
        original = path.read_bytes()
        self.assertIsNone(self.worker.auto_version(path))
        self.run_worker()
        self.assertTrue(self.worker.verified_gameplay(self.game(gid)))
        self.assertEqual(self.game(gid)["thumbnail_path"], manual["thumbnail_path"])
        self.assertNotEqual(self.worker.gameplay_receipt(self.game(gid))[0], path)
        version = self.save(gid, "replace_code", ingest_path="paste",
            html="<!doctype html><html><head><title>Counting</title></head><body>Game three</body></html>")
        self.assertEqual(version["current_version"],3)
        self.assertNotIn(version["slug"],self.cards())
        self.run_worker()
        self.assertTrue(self.worker.verified_gameplay(self.game(gid)))
        restored = self.save(gid,"rollback",version_number="2")
        self.assertNotEqual(restored["game_revision"],manual["game_revision"])
        self.assertFalse(self.worker.verified_gameplay(restored))
        self.run_worker()
        self.assertTrue(self.worker.verified_gameplay(self.game(gid)))
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(self.game(gid)["thumbnail_path"],manual["thumbnail_path"])

    def test_link_requires_capture_and_current_approval(self):
        fx = self.fx
        game = self.submit_link("Number Balloons")
        gid, slug = game["id"], game["slug"]
        self.assertNotIn(slug,self.cards())
        self.assertFalse(self.queue.list(self.teacher))
        self.run_worker()
        item = self.cards("q=%40creator")[slug]
        self.assertTrue(item["external"])
        self.assertEqual(item["provider"],"ChatGPT")
        self.assertNotIn("external_url",item)
        launch = item["well_launch"]
        with fx.get(fx.guest,launch+"?url=https://ignored.invalid") as res:
            self.assertEqual(res.status_code,302)
            self.assertEqual(res.location,game["external_url"])
            self.assertIn("no-store", res.headers["Cache-Control"])
        with fx.get(fx.guest,"/game-well/play-frame/"+slug) as res:
            self.assertEqual(res.status_code,404)
        with fx.get(fx.guest,item["thumbnail"]) as res:
            self.assertEqual(res.mimetype,"image/webp")
        with fx.db() as db:
            fx.write(db,"""INSERT INTO copyright_checks(game_id,version_number,level,findings,state,wanted_status,created_at)
                          VALUES (?,1,'quiet','[]','open','published',?)""",(gid,game["created_at"]))
        self.assertNotIn(slug,self.cards())
        self.assertEqual(fx.get(fx.guest,launch).status_code,404)
        with fx.db() as db:
            fx.write(db,"UPDATE copyright_checks SET state='cleared' WHERE game_id=? AND state='open'",(gid,))
        self.assertIn(slug,self.cards())
        edited = self.save(gid,"replace_code",ingest_path="external",runtime_type="external_launch",
                           external_url="https://class-practice.chatgpt.site/play")
        self.assertEqual(edited["current_version"],2)
        self.assertNotIn(slug,self.cards())
        self.run_worker()
        self.assertNotEqual(self.cards()[slug]["well_launch"],launch)
        self.assertEqual(fx.get(fx.guest,launch).status_code,404)
        self.assertEqual(fx.get(fx.guest,item["thumbnail"]).status_code,404)

    def test_manual_review_is_separate_from_moderation(self):
        fx = self.fx
        game = self.submit_link("Mountain Steps",manual=True)
        gid, slug = game["id"], game["slug"]
        from app.routes.game_well import cover_identity
        self.assertNotIn(slug,self.cards())
        path = f"/admin/games/{gid}/well-picture"
        decision = dict(serial=game["status_serial"],version=game["current_version"],
                        stamp=cover_identity(game).hex(),decision="verify")
        with fx.get(fx.admin,"/admin/games?q=%23"+str(gid)) as page:
            self.assertIn(path.encode(),page.data)
            self.assertIn(decision["stamp"].encode(),page.data)
        fx.post(fx.owner,path,decision,403)
        fx.post(fx.moderator,path,decision,403)
        fx.post(fx.admin,path,decision,400,csrf=False)
        fx.post(fx.admin,path,dict(decision,stamp="bad"),409)
        fx.post(fx.admin,path,decision)
        self.assertIn(slug,self.cards())
        self.assertEqual(self.game(gid)["status"], "published")
        fx.post(fx.admin,path,dict(decision,decision="withdraw"))
        self.assertNotIn(slug,self.cards())
        self.save(gid,thumbnail=(BytesIO(pixels("blue")),"different.png"))
        fx.post(fx.admin,path,decision,409)
        self.assertNotIn(slug,self.cards())

    def test_simulation_race_and_delayed_intake(self):
        gid = self.fx.control["id"]
        self.save(gid,title="Two and three")
        self.assertEqual(len(self.queue.list(self.teacher)),1)
        def edit_during_play(*args):
            self.save(gid,title="New arithmetic")
            return {},0
        self.queue.process_one(edit_during_play)
        latest, stale = self.queue.list(self.teacher)
        self.assertEqual(stale["state"],"skipped")
        self.assertTrue(stale["outdated"])
        self.assertIsNone(stale["result"])
        self.assertEqual(latest["state"],"queued")
        self.assertFalse(latest["outdated"])
        self.queue.last_ready = 0
        self.save(gid,title="Saved during a restart")
        self.save(gid,title="Latest after restart")
        with self.fx.db() as db:
            self.fx.write(db,"UPDATE publication_state SET issued_at='2000-01-01' WHERE state_key LIKE 'bench-save:%'")
        self.queue.last_ready=time.monotonic()
        self.jobs._recover_saves(self.queue)
        self.jobs._recover_saves(self.queue)
        results=[job for job in self.queue.list(self.teacher) if job["game_id"] == gid]
        self.assertEqual(len(results),3)
        self.assertEqual(results[0]["label"],"Latest after restart")
        self.assertTrue(results[1]["outdated"])
        self.assertFalse(results[0]["outdated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
