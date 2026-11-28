"""Anonymous discovery, reporting and activity, against isolated synthetic data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class ClassroomDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.game = self.fx.create_game("Classroom fractions")

    def activity(self, game=None, client=None, event="play_start"):
        game = game or self.game
        return self.fx.post(client or self.fx.anon,
            "/api/community/game/" + game["slug"] + "/activity", {"event": event})

    def totals(self):
        from app.services.game_activity import totals
        with self.fx.db() as db:
            return totals(db)

    def rotating_post(self, path, data, ip="198.51.100.1", **kwargs):
        client = self.fx.app.test_client()
        token = self.fx.csrf(client)
        return client.post(path, data={**data, "csrf_token": token},
                           environ_overrides={"REMOTE_ADDR": ip}, **kwargs)

    def test_cookie_cycling_and_same_network_addresses_stop_at_ten_daily_starts(self):
        path = "/api/community/game/" + self.game["slug"] + "/activity"
        for n in range(20):
            self.assertEqual(self.rotating_post(path, {"event":"play_start"}, f"198.51.100.{n+1}").status_code, 200)
        self.assertEqual(self.totals()["play_starts"], 10)
        self.assertEqual(self.rotating_post(path, {"event":"play_start"}, "198.51.101.1").status_code, 200)
        self.assertEqual(self.totals()["play_starts"], 11)
        from app.services import game_activity
        self.assertEqual(game_activity.network_prefix("2001:db8:abcd:1234::1"),
                         game_activity.network_prefix("2001:db8:abcd:1234::ffff"))
        self.assertEqual(game_activity.network_prefix("::ffff:198.51.100.1"), "198.51.100.0/24")
        with self.fx.db() as db:
            for row in db.execute("SELECT receipt FROM game_activity_receipts"):
                self.assertRegex(row["receipt"], r"^[0-9a-f]{64}$")
        with mock.patch.object(game_activity, "utcnow", return_value=game_activity.utcnow()+timedelta(days=1)):
            self.rotating_post(path, {"event":"play_start"})
        self.assertEqual(self.totals()["play_starts"], 12)

    def test_activity_hour_limit_survives_cookie_cycling(self):
        path = "/api/community/game/" + self.game["slug"] + "/activity"
        for _ in range(60):
            self.assertEqual(self.rotating_post(path, {"event":"play_start"}).status_code, 200)
        blocked = self.rotating_post(path, {"event":"play_start"})
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)
        self.assertEqual(self.totals()["play_starts"], 10)

    def test_guest_report_hour_limit_survives_cookie_cycling(self):
        path = "/games/"+self.game["slug"]+"/report"
        for n in range(6):
            response = self.rotating_post(path, {"reason":"incorrect", "details":f"Different concern {n}"})
            self.assertEqual(response.status_code, 302 if n < 5 else 429)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 5)

    def test_guest_report_daily_limit_survives_hourly_counter_pruning(self):
        from app.services import rate_limit
        start = rate_limit.utcnow().replace(hour=12,minute=10,second=0,microsecond=0)
        path = "/games/"+self.game["slug"]+"/report"
        for hour in range(4):
            with mock.patch.object(rate_limit, "utcnow", return_value=start+timedelta(hours=hour)):
                for n in range(5):
                    response = self.rotating_post(path, {"reason":"incorrect", "details":f"Concern {hour}-{n}"})
                    self.assertEqual(response.status_code, 302)
        with mock.patch.object(rate_limit, "utcnow", return_value=start+timedelta(hours=4)):
            self.assertEqual(self.rotating_post(path, {"reason":"incorrect", "details":"Another concern"}).status_code, 429)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 20)

    def test_guest_report_game_limit_applies_across_networks(self):
        path = "/games/"+self.game["slug"]+"/report"
        for n in range(21):
            response = self.rotating_post(path, {"reason":"incorrect", "details":f"Concern from network {n}"}, f"198.51.{n}.1")
            self.assertEqual(response.status_code, 302 if n < 20 else 429)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 20)

    def test_duplicate_guest_report_has_the_same_json_acknowledgement(self):
        path = "/games/"+self.game["slug"]+"/report"
        data = {"reason":"incorrect", "details":"Same synthetic concern"}
        first = self.rotating_post(path,data,headers={"Accept":"application/json"})
        duplicate = self.rotating_post(path,data,headers={"Accept":"application/json"})
        self.assertEqual((first.status_code, first.json), (202, {"ok":True}))
        self.assertEqual((duplicate.status_code, duplicate.json), (first.status_code, first.json))

    def test_hosted_and_external_frames_are_deferred_with_noscript_fallbacks(self):
        class Frames(HTMLParser):
            def __init__(self):
                super().__init__();self.noscript=False;self.active=[];self.fallback=[]
            def handle_starttag(self, tag, attrs):
                if tag == "noscript":self.noscript=True
                if tag == "iframe":(self.fallback if self.noscript else self.active).append(dict(attrs))
            def handle_endtag(self,tag):
                if tag == "noscript":self.noscript=False
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title":"Deferred external fixture", "ingest_path":"external", "runtime_type":"external_embed",
            "external_url":"https://example.com/classroom", "licence_id":str(self.fx.licence),
            "action":"publish", "ownership_attested":"1"})
        self.assertEqual(response.status_code,302)
        for slug in (self.game["slug"], "deferred-external-fixture"):
            parser = Frames();parser.feed(self.fx.anon.get("/games/"+slug+"/play").text)
            self.assertEqual(len(parser.active),1)
            self.assertNotIn("src",parser.active[0])
            self.assertTrue(parser.active[0]["data-src"])
            self.assertEqual(len(parser.fallback),1)
            self.assertEqual(parser.fallback[0]["src"],parser.active[0]["data-src"])
            # D101: our own games may use their own Submit buttons; another site's page keeps the stricter box.
            box = "allow-scripts allow-pointer-lock" + ("" if slug == "deferred-external-fixture" else " allow-forms")
            self.assertEqual(parser.active[0]["sandbox"], box)
            self.assertEqual(parser.fallback[0]["sandbox"], box)

    def test_chinese_recommendations_fold_variants_and_rank_shared_bigrams(self):
        from app.services.related_games import words
        traditional = {"title":"數學加法挑戰", "language_focus":"", "learning_objective":""}
        simplified = {"title":"数学加法练习", "language_focus":"", "learning_objective":""}
        self.assertGreaterEqual(len(words(traditional) & words(simplified)), 3)
        related = self.fx.create_game("数学加法练习")
        unrelated = self.fx.create_game("火山科學競賽")
        with self.fx.db() as db:
            db.execute("UPDATE games SET title=?,language_focus='Mandarin' WHERE id=?", (traditional["title"],self.game["id"]))
            for game in (related,unrelated):
                db.execute("UPDATE games SET owner_id=?,language_focus='Mandarin' WHERE id=?", (self.fx.ids["moderator"],game["id"]))
        response = self.fx.anon.get("/api/library/game/"+self.game["slug"])
        self.assertEqual(response.json["related_games"][0]["id"],related["id"])

    def test_anonymous_play_and_page_opens_are_separate(self):
        slug = self.game["slug"]
        self.assertEqual(self.fx.anon.get("/games/" + slug).status_code, 200)
        self.assertEqual(self.fx.anon.get("/games/" + slug + "/play").status_code, 200)
        self.assertEqual(self.fx.anon.get("/play-frame/" + slug).status_code, 200)
        self.assertEqual(self.totals()["play_starts"], 0)
        self.assertEqual(self.fx.game(self.game["id"])["play_count"], 1)
        for _ in range(3):
            self.assertEqual(self.activity().status_code, 200)
        self.assertEqual(self.totals()["play_starts"], 1)
        self.assertEqual(self.activity(event="share_click").status_code, 200)
        self.assertEqual(self.totals()["share_clicks"], 1)
        self.assertEqual(self.fx.game(self.game["id"])["play_count"], 1)

    def test_activity_csrf_privacy_and_owner_exclusion(self):
        path = "/api/community/game/" + self.game["slug"] + "/activity"
        self.assertEqual(self.fx.anon.post(path, data={"event":"play_start"}).status_code, 400)
        self.assertEqual(self.activity(client=self.fx.owner).status_code, 200)
        self.assertEqual(self.totals()["play_starts"], 0)
        draft = self.fx.create_game("Do not expose this draft", action="draft")
        self.assertEqual(self.activity(draft).status_code, 404)
        self.assertEqual(self.activity(event="classroom_session").status_code, 400)
        self.activity()
        with self.fx.db() as db:
            receipt = self.fx.fetchone(db, "SELECT * FROM game_activity_receipts")
            self.assertEqual(set(receipt.keys()), {"game_id","event","day","receipt"})
            self.assertRegex(receipt["receipt"], r"^[0-9a-f]{64}$")
        response = self.fx.owner.get("/api/library/popular", headers={"Origin":"https://classboardgames.com"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertNotIn("receipt", response.text)
        self.assertEqual(self.fx.anon.get("/api/library/dashboard").status_code, 404)

    def test_parallel_duplicate_starts_have_one_count(self):
        self.activity()  # establish the browser nonce before parallel requests
        cookie_name = self.fx.app.config["SESSION_COOKIE_NAME"]
        cookie = self.fx.anon.get_cookie(cookie_name).value
        token = self.fx.csrf(self.fx.anon)
        def send(_):
            client = self.fx.app.test_client()
            client.set_cookie(cookie_name, cookie)
            return client.post("/api/community/game/" + self.game["slug"] + "/activity",
                data={"csrf_token": token,"event":"play_start"}).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(send, range(8))), [200] * 8)
        self.assertEqual(self.totals()["play_starts"], 1)

    def test_chart_uses_seven_days_real_counts_top_ten_and_current_visibility(self):
        from app.services.security import utcnow
        self.assertEqual(self.fx.anon.get("/api/library/popular").json["games"], [])
        with self.fx.db() as db:
            db.execute("UPDATE games SET play_count=9999 WHERE id=?", (self.game["id"],))
            db.execute("INSERT INTO game_activity_daily VALUES (?,?,?,?)",
                (self.game["id"], "play_start", (utcnow().date()-timedelta(days=7)).isoformat(), 500))
        self.assertEqual(self.fx.anon.get("/api/library/popular").json["games"], [])
        for n in range(11):
            game = self.fx.create_game("Ranked game " + str(n))
            with self.fx.db() as db:
                db.execute("INSERT INTO game_activity_daily VALUES (?,?,?,?)",
                    (game["id"], "play_start", utcnow().date().isoformat(), n+1))
        chart = self.fx.anon.get("/api/library/popular").json
        self.assertEqual(len(chart["games"]), 10)
        self.assertEqual([row["recent_starts"] for row in chart["games"]], list(range(11,1,-1)))
        with self.fx.db() as db:
            db.execute("UPDATE games SET status='quarantined' WHERE slug=?", (chart["games"][0]["slug"],))
        self.assertNotIn(chart["games"][0]["slug"], str(self.fx.anon.get("/api/library/popular").json))

    def test_short_link_checks_typos_slug_changes_and_unpublication(self):
        from app.services.game_activity import short_code
        code = short_code(self.game["id"])
        response = self.fx.anon.get("/g/"+code.upper())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/games/"+self.game["slug"]))
        self.assertEqual(self.fx.anon.get("/g/"+code+"2").status_code, 404)
        with self.fx.db() as db:
            db.execute("UPDATE games SET slug='changed-public-slug' WHERE id=?", (self.game["id"],))
        self.assertTrue(self.fx.anon.get("/g/"+code).location.endswith("/games/changed-public-slug"))
        self.fx.edit(self.game, "unpublish")
        self.assertEqual(self.fx.owner.get("/g/"+code).status_code, 404)

    def test_recommendations_exclude_private_unrelated_and_inactive_content(self):
        same = self.fx.create_game("More by this teacher")
        private = self.fx.create_game("PRIVATE CANARY", action="draft")
        related = self.fx.create_game("Teaching fractions")
        unrelated = self.fx.create_game("Volcanoes")
        with self.fx.db() as db:
            for game in (related, unrelated):
                db.execute("UPDATE games SET owner_id=? WHERE id=?", (self.fx.ids["moderator"],game["id"]))
            db.execute("UPDATE games SET language_focus='Fractions' WHERE id IN (?,?)", (self.game["id"],related["id"]))
        response = self.fx.anon.get("/api/library/game/"+self.game["slug"])
        self.assertEqual([g["id"] for g in response.json["more_from_creator"]], [same["id"]])
        self.assertEqual([g["id"] for g in response.json["related_games"]], [related["id"]])
        self.assertNotIn(private["title"], response.text)
        self.assertNotIn(unrelated["title"], response.text)
        with self.fx.db() as db:
            db.execute("UPDATE users SET status='suspended' WHERE id=?", (self.fx.ids["moderator"],))
        self.assertEqual(self.fx.anon.get("/api/library/game/"+self.game["slug"]).json["related_games"], [])

    def test_recommendation_rows_supply_eight_distinct_published_games(self):
        same = [self.fx.create_game(f"Creator fractions {n}") for n in range(10)]
        related = [self.fx.create_game(f"Related fractions {n}") for n in range(10)]
        with self.fx.db() as db:
            db.execute("UPDATE games SET language_focus='Fractions' WHERE id=?", (self.game["id"],))
            for game in related:
                db.execute("UPDATE games SET owner_id=?,language_focus='Fractions' WHERE id=?",
                           (self.fx.ids["moderator"],game["id"]))
        data = self.fx.anon.get("/api/library/game/"+self.game["slug"]).json
        for key, candidates in (("more_from_creator", same),("related_games", related)):
            identifiers = [game["id"] for game in data[key]]
            self.assertEqual(len(identifiers), 8)
            self.assertEqual(len(set(identifiers)), 8)
            self.assertTrue(set(identifiers) <= {game["id"] for game in candidates})

    def test_guest_report_uses_existing_queue_without_forged_identity_or_game_change(self):
        path = "/games/"+self.game["slug"]+"/report"
        data = {"reason":"incorrect", "details":"2 + 2 should be 4. <script>alert(1)</script>","reporter_id":self.fx.ids["creator"]}
        self.assertEqual(self.fx.anon.post(path, data=data).status_code, 400)
        before = self.fx.game(self.game["id"])
        for _ in range(2):
            self.assertEqual(self.fx.post(self.fx.anon, path, data).status_code, 302)
        with self.fx.db() as db:
            reports = db.execute("SELECT * FROM reports").fetchall()
        self.assertEqual(len(reports), 1)
        self.assertIsNone(reports[0]["reporter_id"])
        self.assertEqual(reports[0]["reason"], "Incorrect educational content")
        self.assertEqual(reports[0]["status"], "open")
        self.assertEqual(self.fx.game(self.game["id"]), before)
        admin = self.fx.login("moderator")
        response = admin.get("/admin/reports")
        self.assertNotIn("<script>alert(1)</script>", response.text)
        self.assertIn("&lt;script&gt;", response.text)
        draft = self.fx.create_game("Private report target", action="draft")
        self.assertEqual(self.fx.post(self.fx.anon, "/games/"+draft["slug"]+"/report", data).status_code, 404)
        html = self.fx.anon.get("/games/"+self.game["slug"]+"?classic=1").text
        self.assertIn('value="incorrect"', html)
        self.assertIn('action="'+path+'"', html)

    def test_successful_publications_and_repeat_creators_are_transactional(self):
        self.assertEqual(self.totals()["successful_publishing"], 1)
        self.assertEqual(self.totals()["returning_creators"], 0)
        draft = self.fx.create_game("Second game", action="draft")
        self.assertEqual(self.totals()["successful_publishing"], 1)
        self.fx.edit(draft, "publish")
        self.assertEqual(self.totals()["successful_publishing"], 2)
        self.assertEqual(self.totals()["returning_creators"], 1)
        self.fx.edit(self.game, "unpublish")
        self.fx.edit(self.game, "publish")
        self.assertEqual(self.totals()["successful_publishing"], 2)
        self.fx.post(self.fx.owner,"/dashboard/games/new", {"title":"Invalid publish","action":"publish"})
        self.assertEqual(self.totals()["successful_publishing"], 2)
        from app.services.game_activity import record_publication
        later = self.fx.create_game("Rollback publication",action="draft")
        with self.assertRaises(RuntimeError):
            with self.fx.db() as db:
                db.execute("UPDATE games SET status='published' WHERE id=?",(later["id"],))
                record_publication(db,later["id"])
                raise RuntimeError("Synthetic rollback")
        self.assertEqual(self.totals()["successful_publishing"], 2)

    def test_school_guide_is_public_and_player_domain_is_configured(self):
        from app import config
        with mock.patch.object(config, "PLAYER_BASE_URL", "https://play.example.invalid"):
            response = self.fx.anon.get("/api/library/school-it")
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertIn("https://play.example.invalid", str(response.json))
            html = self.fx.anon.get("/school-it").text
            self.assertIn("https://play.example.invalid", html)
            self.assertIn("actual board", html)
        self.assertNotIn("SECRET_KEY", html)

    def test_review_submission_counts_only_when_actually_published(self):
        from app import config
        draft=self.fx.create_game("Review mode fixture",action="draft")
        with mock.patch.object(config,"PUBLISH_MODE","review"):
            self.fx.edit(draft,"publish")
        self.assertEqual(self.fx.game(draft["id"])["status"],"pending_review")
        self.assertEqual(self.totals()["successful_publishing"],1)
        self.fx.moderate(draft,"published")
        self.assertEqual(self.totals()["successful_publishing"],2)

    def test_parallel_moderation_publish_counts_the_game_once(self):
        draft=self.fx.create_game("Concurrent moderation fixture",action="draft")
        moderator=self.fx.login("moderator")
        token=self.fx.csrf(moderator)
        cookie_name=self.fx.app.config["SESSION_COOKIE_NAME"]
        cookie=moderator.get_cookie(cookie_name).value
        def send(_):
            client=self.fx.app.test_client();client.set_cookie(cookie_name,cookie)
            return client.post('/admin/games/'+str(draft['id'])+'/status',
                data={'csrf_token':token,'status':'published'}).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(send,range(4))),[302]*4)
        self.assertEqual(self.totals()["successful_publishing"],2)

    def test_migration17_is_empty_idempotent_and_emits_mariadb_ddl(self):
        from app.migrations import _m017_game_activity
        with self.fx.db() as db:
            before=[tuple(row) for row in db.execute("SELECT * FROM games")]
            _m017_game_activity(db)
            _m017_game_activity(db)
            self.assertEqual(before,[tuple(row) for row in db.execute("SELECT * FROM games")])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_activity_daily").fetchone()[0],0)
        class MariaDBDDL:
            dialect_name='mysql'
            def __init__(self):self.statements=[]
            def execute(self,sql,*args):self.statements.append(sql);return self
            def fetchall(self):return []
            def fetchone(self):return None
        fake=MariaDBDDL()
        _m017_game_activity(fake)
        ddl='\n'.join(fake.statements)
        self.assertEqual(ddl.count('CREATE TABLE IF NOT EXISTS'),3)
        self.assertIn('ENGINE=InnoDB',ddl)
        self.assertIn('BIGINT UNSIGNED',ddl)
        self.assertNotIn('DELETE FROM',ddl)
        self.assertNotIn('UPDATE games',ddl)

    def test_activity_does_not_rewrite_accounts_games_versions_or_files(self):
        def snapshot():
            with self.fx.db() as db:
                rows = {name:[tuple(row) for row in db.execute("SELECT * FROM "+name+" ORDER BY id")]
                        for name in ("users","games","game_versions")}
            from app import config
            files = {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in config.STORAGE.rglob('*') if p.is_file()}
            return rows,files
        before = snapshot()
        self.activity()
        self.activity(event="share_click")
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
