"""LS-46 and LS-50–52 against the current policy code and real portal tables."""
from datetime import timedelta
import unittest
from unittest.mock import patch

from tests import test_security_remediation as fixtures


RECORDS = "/api/community/lesson-records"
REVIEW = "/api/admin/lesson-reviews/action"


class SourceComparisonTests(unittest.TestCase):
    def test_ls46_verified_passages_apply_script_and_exact_coverage_limits(self):
        from app.services.lesson_library.source_review import Passage, compare

        candidate = {"cards": [{"word": "cat dog lake sea"}, {"word": "sparrow"}],
                     "prompts": [{"items": [{"text": "Tell me about birds."}]}]}
        p16 = "cat dog lake sea bear ink pen sky egg fog rose drum clay hill pine root"
        narrow = Passage("Fixture primer, passage 1", " ".join(p16.split()[:-1]))
        at_limit = Passage(narrow.reference, p16)
        padding = Passage("Fixture primer, passage 2", "A squirrel found branches beneath a long garden wall.")
        self.assertEqual(compare(candidate, [narrow, padding], rights_verified=True),
                         {"public": ["cards/1"], "private": ["prompts", "cards/0"], "held": []})
        self.assertEqual(compare(candidate, [at_limit], rights_verified=True)["public"], ["cards/0", "cards/1"])
        self.assertEqual(compare(candidate, [narrow], rights_verified=False)["public"], [])
        self.assertEqual(compare(candidate, [], rights_verified=True)["public"], [])

        page = Passage("Fixture bilingual reader, p. 7", "山風吹過森林，遠遠的村落亮起了燈。 We went back home.")
        parts = {"cards": [{"word": "山风吹过森林"}, {"word": "青蛙"}],
                 "questions": [{"q": "Who can walk?", "answer": "We went back home."}],
                 "sentences": [{"text": "The bird sat beside an old tree near the gate.", "fills": []}]}
        open_review = compare(parts, [page], rights_verified=True)
        self.assertEqual(open_review, {"public": ["cards/1"], "private": ["cards/0", "questions/0"],
                                      "held": ["sentences/0"]})
        approved = compare(parts, [page], rights_verified=True, approved_refs=("sentences/0", "cards/0"))
        self.assertEqual(approved["public"], ["cards/1", "sentences/0"])
        self.assertNotIn(page.text, repr(approved))


class LibraryPolicyDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.author = self.fx.owner
        self.editor = self.fx.login("operator")
        self.fx.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=("en",))

    def _post(self, client, route, body, status):
        with client.post(route, json=body, headers={"X-CSRF-Token": self.fx.csrf(client)}) as response:
            self.assertEqual(response.status_code, status, response.get_data(as_text=True))
            return response.get_json(silent=True)

    def _make(self, tag):
        text = f"LESSON\nTitle: Orchard vocabulary {tag}\nWORDS\napple\npear\nplum\npeach\nlemon\norange\nEND LESSON"
        with self.fx.post(self.author, RECORDS, {"text": text, "source": "teacher-notes"}) as response:
            self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
            return response.json["public_id"]

    def _proposal(self, selector):
        return {"id": selector, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
                "categories": ["food"], "credit": False}

    def _listed(self, tag, *, editor=True):
        proposal = self._proposal(self._make(tag))
        queuing = self._post(self.author, RECORDS + "/list", proposal, 200)
        if editor:
            self._post(self.editor, REVIEW, {
                "public_id": queuing["public_id"], "version": queuing["version"], "action": "list",
                "submission_id": queuing["submission_id"], "read": True,
            }, 200)
        return queuing["public_id"]

    def _trust(self, user_id, trust, history=False, age=100):
        from app.services.security import iso, utcnow

        with self.fx.db() as db:
            db.execute("UPDATE users SET created_at=? WHERE id=?", (iso(utcnow() - timedelta(days=age)), user_id))
            db.execute("DELETE FROM lesson_contributors WHERE user_id=?", (user_id,))
            db.execute("INSERT INTO lesson_contributors(user_id,trust,has_history) VALUES(?,?,?)",
                       (user_id, trust, int(history)))

    def _teacher(self, label, *, history=False, trust="new", age=1):
        from app.services.security import iso, utcnow

        with self.fx.db() as db:
            identity = db.execute("""INSERT INTO users (username,email,password_hash,display_name,role,status,created_at,updated_at)
                VALUES (?,?,?,?,'teacher','active',?,?)""", (label, label + "@example.invalid", "unused-fixture",
                label, iso(utcnow() - timedelta(days=age)), iso())).lastrowid
        self._trust(identity, trust, history, age)
        with self.fx.db() as db:
            return dict(db.execute("SELECT * FROM users WHERE id=?", (identity,)).fetchone())

    def test_ck2_private_save_preserves_marks_and_blocks_public_actions(self):
        self.fx.app.config["LESSON_CODE_SHARE"] = True
        for scope, line in (("consumer", "Open lesson.ai/board"), ("teacher", "Call 0912345678")):
            with self.subTest(scope=scope):
                text = ("LESSON\nTitle: Orchard vocabulary practice\nWORDS\n"
                        f"apple\npear\nplum\npeach\nlemon\norange\n{line}\nEND LESSON\n")
                with self.fx.post(self.author, RECORDS, {"text": text, "source": "teacher-notes"}) as saved:
                    self.assertEqual(saved.status_code, 201, saved.get_data(as_text=True))
                    selector = saved.json["public_id"]
                with self.fx.post(self.author, RECORDS + "/open", {"id": selector}) as opened:
                    self.assertEqual(opened.status_code, 200)
                    self.assertEqual(opened.json["text"], text)
                    self.assertIsNone(opened.json["export_text"])
                    marks = [mark for mark in opened.json["problems"] if mark["severity"] == "red"]
                    self.assertEqual({(mark["scope"], mark["line"]) for mark in marks}, {(scope, 10)})
                    if scope == "consumer":
                        self.assertEqual([mark["id"] for mark in marks], ["link"])
                with self.fx.post(self.author, RECORDS + "/preview", {"id": selector}) as preview:
                    self.assertEqual(preview.status_code, 404)
                with self.fx.post(self.author, RECORDS + "/play", {"id": selector}) as legacy_preview:
                    self.assertEqual(legacy_preview.status_code, 403 if scope == "consumer" else 404)
                for action in ("file", "link"):
                    self._post(self.author, f"{RECORDS}/{action}", {"id": selector}, 403)
                self._post(self.author, RECORDS + "/share", {"id": selector, "written": True, "no_names": True}, 403)
                self._post(self.author, RECORDS + "/list", self._proposal(selector), 403)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_cartridges").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_private_sources").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_codes").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_submissions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_seal_log").fetchone()[0], 0)

    def test_ls50_real_queue_stops_at_two_five_and_twenty_without_counting_retries(self):
        from app.services.security import iso, utcnow

        owner = self.fx.ids["creator"]
        for trust, cap in (("new", 2), ("contributor", 5), ("trusted", 20)):
            with self.subTest(trust=trust):
                self._trust(owner, trust)
                for index in range(cap + 1):
                    proposal = self._proposal(self._make(f"{trust} {index}"))
                    queued = self._post(self.author, RECORDS + "/list", proposal, 200 if index < cap else 429)
                    if index == cap - 1:
                        self.assertEqual(self._post(self.author, RECORDS + "/list", proposal, 200), queued)
                with self.fx.db() as db:
                    row = db.execute("SELECT listed_today FROM lesson_contributors WHERE user_id=?", (owner,)).fetchone()
                    self.assertEqual(row[0], cap)
                    db.execute("UPDATE lesson_contributors SET listed_day=? WHERE user_id=?",
                               (iso(utcnow() - timedelta(days=1))[:10], owner))
                self._post(self.author, RECORDS + "/list", proposal, 200)
                with self.fx.db() as db:
                    row = db.execute("SELECT listed_today FROM lesson_contributors WHERE user_id=?", (owner,)).fetchone()
                    self.assertEqual(row[0], 1)

    def test_ls51_incident_cases_keep_reports_and_holds_separate(self):
        from app.services.lesson_library import moderation
        from app.services.security import iso, utcnow

        self._trust(self.fx.ids["creator"], "trusted")
        fresh = self._teacher("fresh")
        fresh_b = self._teacher("fresh-b")
        aged = self._teacher("aged-no-history", age=60)
        teacher = self._teacher("history-a", history=True, age=100)
        teacher_b = self._teacher("history-b", history=True, age=100)
        trusted = self._teacher("trusted-reporter", trust="trusted", age=100)
        new_accounts = [(fresh, "net-a"), (fresh_b, "net-b")]
        scenarios = [
            ("new agree", new_accounts, "unsuitable", False, False),
            ("new personal agrees", new_accounts, "personal", True, False),
            ("older without history", [(aged, "net-c")], "personal", True, False),
            ("anonymous", [(None, "net-d")], "unsuitable", False, False),
            ("ten anonymous networks", [(None, f"net-{i}") for i in range(10)], "unsuitable", False, False),
            ("history with check", [(teacher, "net-h")], "personal", True, True),
            ("history without check", [(teacher, "net-h")], "personal", False, False),
            ("histories agree", [(teacher, "net-h"), (teacher_b, "net-i")], "unsuitable", False, True),
            ("trusted wrong answer", [(trusted, "net-j")], "wrong_answer", False, False),
            ("cleared and shielded", [(teacher, "net-h")], "personal", True, False),
            ("one history two networks", [(teacher, "net-h"), (teacher, "net-i")], "unsuitable", False, False),
            ("trusted safety", [(trusted, "net-j")], "unsuitable", False, True),
        ]
        with self.fx.app.app_context():
            for label, reporters, reason, agrees, hide in scenarios:
                with self.subTest(case=label):
                    listed = self._listed(label)
                    if label == "cleared and shielded":
                        with self.fx.db() as db:
                            db.execute("UPDATE lesson_library SET report_shield_until=? WHERE public_id=?",
                                       (iso(utcnow() + timedelta(days=20)), listed))
                    # Exercise storage and decisions with the scenario's instructed checker agreement.
                    with patch.object(moderation, "_checked_line", return_value=agrees):
                        for index, (user, network) in enumerate(reporters):
                            with self.fx.db() as db:
                                self.assertEqual(moderation.report(db, user, network, {
                                    "public_id": listed, "reason": reason, "line": f"cards/{index % 6}",
                                }), {"received": True})
                    with self.fx.db() as db:
                        row = db.execute("SELECT lesson_id,state FROM lesson_library WHERE public_id=?", (listed,)).fetchone()
                        self.assertEqual(row["state"], "quarantined" if hide else "listed")
                        records = db.execute("SELECT state,caused_hold FROM lesson_reports WHERE lesson_id=?",
                                             (row["lesson_id"],)).fetchall()
                        self.assertEqual(len(records), len(reporters))
                        self.assertEqual(sum(report["caused_hold"] for report in records), int(hide))
                        if reason == "wrong_answer":
                            self.assertEqual([report["state"] for report in records], ["author"])

    def test_ls52_five_distinct_eligible_teachers_are_needed_and_the_author_is_excluded(self):
        from app.services.lesson_library import activity

        author_id = self.fx.ids["creator"]
        self._trust(author_id, "trusted", history=True)
        self.fx.app.config.update(LESSON_LISTING="open", LESSON_OPEN_LISTING_APPROVED=True)
        public_id = self._listed("independent history", editor=False)
        teachers = [self._teacher(f"teacher-bench-{i}", history=True, age=100) for i in range(5)]
        outsider = self._teacher("new-bench")
        with self.fx.app.app_context(), self.fx.db() as db:
            listing = db.execute("SELECT * FROM lesson_library WHERE public_id=?", (public_id,)).fetchone()
            author = dict(db.execute("SELECT * FROM users WHERE id=?", (author_id,)).fetchone())
            self.assertFalse(activity.record_use(db, listing, user=author))
            for user in [outsider, *teachers[:4]]:
                self.assertTrue(activity.record_use(db, listing, user=user))
            self.assertFalse(activity.record_use(db, listing, user=teachers[0]))
            self.assertEqual(activity.refresh_board_fit(db), 0)
            self.assertTrue(activity.record_use(db, listing, user=teachers[4]))
            self.assertEqual(activity.refresh_board_fit(db), 1)
            self.assertEqual(activity.refresh_board_fit(db), 0)
            self.assertEqual(db.execute("SELECT board_ok FROM lesson_library WHERE public_id=?", (public_id,)).fetchone()[0], 1)
            self.assertIsNone(db.execute("SELECT 1 FROM lesson_use_receipts WHERE user_id=?", (author_id,)).fetchone())

    def test_ls51_report_holds_stop_at_daily_and_monthly_limits(self):
        from app.services.lesson_library import moderation
        from app.services.security import iso, utcnow

        self._trust(self.fx.ids["creator"], "trusted")
        scenarios = (("daily under", 2, 0, True), ("daily full", 3, 0, False),
                     ("monthly under", 9, 5, True), ("monthly full", 10, 5, False))
        with self.fx.app.app_context():
            for index, (label, holds, age, should_hide) in enumerate(scenarios):
                with self.subTest(case=label):
                    listed = self._listed(label)
                    reporter = self._teacher(f"limit-reporter-{index}", trust="trusted", age=100)
                    reporter_hash = moderation._hmac(f"user:{reporter['id']}")
                    network_hash = moderation._hmac("network:fixture-previous")
                    with self.fx.db() as db:
                        owner_row = db.execute("SELECT lesson_id FROM lesson_library WHERE public_id=?",
                                               (listed,)).fetchone()
                        db.executemany("""INSERT INTO lesson_reports (lesson_id,version_number,line_ref,reason,note,
                            reporter_id,reporter_hash,network_hash,reporter_kind,check_agrees,state,caused_hold,created_at)
                            VALUES(?,1,?,'unsuitable','',?,?,?,'trusted',0,'cleared',1,?)""",
                            [(owner_row[0], f"cards/{n}", reporter["id"], reporter_hash, network_hash,
                              iso(utcnow() - timedelta(days=age))) for n in range(holds)])
                        moderation.report(db, reporter, "fixture-new", {
                            "public_id": listed, "reason": "unsuitable",
                        })
                        status = db.execute("SELECT state FROM lesson_library WHERE public_id=?", (listed,)).fetchone()[0]
                        self.assertEqual(status, "quarantined" if should_hide else "listed")
