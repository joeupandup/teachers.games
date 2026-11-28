"""PB-11 and PB-12 hold release output to the accepted schemas and privacy boundary."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests import test_security_gauntlet_w2d_authz as authz


class PublicationRecordTests(authz._AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"

    def test_s06_share_quotas_do_not_refuse_stops(self):
        from unittest.mock import patch

        from app.db import PortableRow, get_db
        from app.services import lesson_sharing as shares
        from app.services.cartridge_store import CartridgeError
        from app.services.security import utcnow

        demo.setup(self, self.public, self.scratch)
        with get_db() as db:
            owner = db.execute("SELECT owner_id FROM games WHERE slug='publisher-demo'").fetchone()[0]
        start = utcnow()

        def issue(day):
            with patch.object(shares, "utcnow", return_value=start + timedelta(days=day)), get_db() as db:
                return shares.new_public_share(db, owner)

        ids = {issue(0) for _ in range(20)}
        with self.assertRaisesRegex(CartridgeError, "20 public shares"):
            issue(0)
        for day in range(1, 10):
            ids.update(issue(day) for _ in range(20))
        self.assertEqual(len(ids), 200)
        with self.assertRaisesRegex(CartridgeError, "200 public shares"):
            issue(89)
        self.assertNotIn(issue(91), ids)

        with patch.object(shares, "fetchone", return_value=PortableRow(("count", "labels"), (1, 1_048_576))):
            self.assertTrue(shares.revocation_pressure(None, start))

        with patch.object(shares, "REVOCATION_CAP", 125):
            target = next(iter(ids))
            with get_db() as db:
                shares.revoke(db, "share", target)
            with self.assertRaisesRegex(CartridgeError, "resting"):
                issue(1)
            with get_db() as db:
                shares.revoke(db, "share", next(value for value in ids if value != target))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_revocations").fetchone()[0], 2)

    def test_s06_compaction_revokes_a_whole_lesson_before_publishing(self):
        from unittest.mock import patch

        from app.db import get_db
        from app.services import lesson_sharing as shares
        from app.services.publication.producer import _current
        from app.services.publication_inventory import canonical

        publisher, _, _, _ = demo.setup(self, self.public, self.scratch)
        lesson_key = "l" + "a" * 20
        other = "l" + "b" * 20
        with get_db() as db:
            for i in range(6):
                shares.revoke(db, "share", f"tg.{i:022d}", lesson_key=lesson_key)
            shares.revoke(db, "key", other)
        with patch.object(shares, "REVOCATION_CAP", 300):
            self.assertEqual(publisher.run(), "published")
            _, docs = _current(publisher.paths, publisher.signer)
            result = docs["lessons-revoked"][0]
            self.assertLessEqual(len(canonical(result)), 300)
            self.assertEqual({(row["kind"], row["id"]) for row in result["entries"]},
                             {("key", lesson_key), ("key", other)})
            self.assertIn("lesson-revocations-compacted", publisher.conditions)
            with get_db() as db:
                self.assertTrue(shares.revoked(db, ("key", lesson_key)))
            self.assertEqual(publisher.run(), "unchanged")

    def test_e19_overflow_retires_the_used_key_and_reseals_only_eligible_lessons(self):
        import json
        from unittest.mock import patch

        from app.db import get_db
        from app.services import lesson_sharing as shares
        from app.services.publication.files import PublicationError
        from app.services.publication.producer import _current

        publisher, clock, _, _ = demo.setup(self, self.public, self.scratch)
        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        row = demo.reviewed_lesson(self)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        old = next(path for path in self.public.glob("catalogue/v4/lessons/*.json"))
        old_seal = json.loads(old.read_bytes())
        old_kid = old_seal["seal"]["kid"]
        successor = self.scratch / "second-key"
        successor.write_bytes(bytes([77]) * 32)
        successor.chmod(0o600)
        with get_db() as db:
            for i in range(7):
                key = "l" + f"{i:020x}"
                shares.revoke(db, "key", key)
                db.execute("""INSERT INTO lesson_seal_log(owner_id,lesson_id,version_number,share_id,
                    lesson_key,kid,channel,sealed_at) VALUES (?,?,?,?,?,?,?,?)""",
                    (row["owner_id"], row["id"], 1, f"tg.{i:022d}", key, old_kid, "file", docs["lesson-shelves"][0]["built_at"]))
            shares.revoke(db, "key", "l" + "a" * 20)  # No receipt ties this target to the retired key.
        with patch.object(shares, "REVOCATION_CAP", 285):
            clock[0] += timedelta(minutes=1)
            self.assertTrue(old.is_file())
            with patch.dict("os.environ", {"LESSON_NEXT_SIGNING_KID": "replacement",
                                            "LESSON_NEXT_SIGNING_KEY_FILE": str(successor)}):
                clock[0] -= timedelta(seconds=45)
                self.assertEqual(publisher.run(), "unchanged")
                with get_db() as db:
                    self.assertEqual(shares.signer(db)[0], old_kid)
                self.assertTrue(old.is_file())
                clock[0] += timedelta(seconds=45)
                self.assertEqual(publisher.run(), "published")
                _, docs = _current(publisher.paths, publisher.signer)
                rows = {(item["kind"], item["id"]) for item in docs["lessons-revoked"][0]["entries"]}
                self.assertEqual(rows, {("kid", old_kid), ("key", "l" + "a" * 20)})
                self.assertFalse(old.exists())
                new, = self.public.glob("catalogue/v4/lessons/*.json")
                sealed = json.loads(new.read_bytes())
                self.assertEqual(sealed["seal"]["kid"], "replacement")
                self.assertEqual(sealed["share"]["id"], old_seal["share"]["id"])
                self.assertIn("lesson-seal-key-rotated", publisher.conditions)
                with get_db() as db:
                    self.assertTrue(shares.revoked(db, ("key", "l" + "0" * 20)))
                    self.assertFalse(shares.revocation_pressure(db, clock[0]))
                self.assertEqual(publisher.run(), "unchanged")

    def test_e21_missing_successor_withdraws_the_key_and_game_then_reopens_with_a_key(self):
        from unittest.mock import patch

        from app.db import get_db
        from app.services import lesson_sharing as shares
        from app.services.cartridge_store import CartridgeError
        from app.services.publication.producer import _current

        publisher, clock, game, _ = demo.setup(self, self.public, self.scratch)
        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        lesson = demo.reviewed_lesson(self)
        self.assertEqual(publisher.run(), "published")
        self.assertIn("lesson-successor-unavailable", publisher.conditions)
        clock[0] += timedelta(minutes=1)
        with get_db() as db:
            kid = shares.signer(db)[0]
            for i in range(8):
                shares.revoke(db, "key", f"l{i:020x}")
        self._post(self.admin, f"/admin/games/{game}/status", {"status": "quarantined"})
        with patch.object(shares, "REVOCATION_CAP", 270):
            self.assertEqual(publisher.run(), "published")
            _, docs = _current(publisher.paths, publisher.signer)
            self.assertEqual(docs["games"][0]["records"], [])
            self.assertEqual(docs["withdrawn"][0]["entries"][0]["game_id"], game)
            self.assertIn(kid, {item["id"] for item in docs["lessons-revoked"][0]["entries"]})
            self.assertFalse(list(self.public.glob("catalogue/v4/lessons/*.json")))
            self.assertIn("lesson-seal-key-withdrawn", publisher.conditions)
            with get_db() as db, self.assertRaisesRegex(CartridgeError, "resting"):
                shares.new_public_share(db, lesson["owner_id"])
        key = self.scratch / "recovery-seed"
        key.write_bytes(bytes([74]) * 32)
        clock[0] += timedelta(minutes=1)
        with patch.dict("os.environ", {"LESSON_NEXT_SIGNING_KID": "successor", "LESSON_NEXT_SIGNING_KEY_FILE": str(key)}):
            self.assertEqual(publisher.run(), "published")
            with get_db() as db:
                self.assertEqual(shares.signer(db)[0], "successor")
                self.assertIsNotNone(shares.new_public_share(db, lesson["owner_id"]))

    def test_e21_uncovered_overflow_keeps_newest_and_publishes_game_withdrawal(self):
        from unittest.mock import patch

        from app.db import get_db
        from app.services import lesson_sharing as shares
        from app.services.publication.producer import _current
        from app.services.publication_inventory import canonical
        from app.services.security import iso

        publisher, clock, game, _ = demo.setup(self, self.public, self.scratch)
        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        self.assertEqual(publisher.run(), "published")
        second = self.scratch / "successor-seed"
        second.write_bytes(bytes([87]) * 32)
        clock[0] += timedelta(minutes=1)
        with get_db() as db:
            for i in range(8):
                target = f"l{i:020x}"
                shares.revoke(db, "key", target)
                db.execute("UPDATE lesson_revocations SET revoked_on=? WHERE target_id=?",
                           (iso(clock[0] - timedelta(days=8-i)), target))
        self._post(self.admin, f"/admin/games/{game}/status", {"status": "quarantined"})
        with (patch.object(shares, "REVOCATION_CAP", 270),
              patch.dict("os.environ", {"LESSON_NEXT_SIGNING_KID": "successor",
                                        "LESSON_NEXT_SIGNING_KEY_FILE": str(second)})):
            self.assertEqual(publisher.run(), "published")
            _, docs = _current(publisher.paths, publisher.signer)
            self.assertEqual(docs["games"][0]["records"], [])
            self.assertEqual(docs["withdrawn"][0]["entries"][0]["game_id"], game)
            feed = docs["lessons-revoked"][0]
            self.assertLessEqual(len(canonical(feed)), 270)
            kept = {item["id"] for item in feed["entries"] if item["kind"] == "key"}
            self.assertEqual(kept, {f"l{i:020x}" for i in range(8-len(kept), 8)})
            self.assertIn(f"lesson-revocations-trimmed:{8-len(kept)}", publisher.conditions)
            with get_db() as db:
                self.assertTrue(shares.revoked(db, ("key", "l" + "0" * 20)))
            clock[0] += timedelta(minutes=1)
            self.assertEqual(publisher.run(), "unchanged")
            with get_db() as db:
                self.assertFalse(shares.revoked(db, ("kid", "successor")))

    def test_s15_retired_category_remains_until_its_last_listing_leaves(self):
        from app.db import get_db
        from app.services.publication.producer import _current

        publisher, clock, game, _ = demo.setup(self, self.public, self.scratch)
        with get_db() as db:
            categories = db.execute("SELECT id,slug FROM categories WHERE is_active=1 ORDER BY id LIMIT 2").fetchall()
            used, unused = categories
            db.execute("INSERT INTO game_categories(game_id,category_id) VALUES(?,?)", (game, used["id"]))
        demo.fixture_approval(self)
        self.assertEqual(publisher.run(), "published")
        _, before = _current(publisher.paths, publisher.signer)
        with get_db() as db:
            db.execute("UPDATE categories SET is_active=0 WHERE id IN (?,?)", (used["id"], unused["id"]))
        other, _ = demo.lesson_game(self)
        with get_db() as db:
            db.execute("INSERT INTO game_categories(game_id,category_id) VALUES(?,?)", (other, used["id"]))
        review = f"/admin/listings/{other}"
        response = self._post(self.admin, review, {**demo._form(self, review), "action": "approve",
            "no_picture": "1", "start": "Start", "move": "Answer", "play_step": "Reach the first question"})
        self.assertEqual(response.status_code, 422)
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, after = _current(publisher.paths, publisher.signer)
        self.assertEqual(after["games"][0]["records"][0], before["games"][0]["records"][0])
        self.assertEqual({row["slug"]: row["listed_games"] for row in after["categories"][0]["entries"]}
                         [used["slug"]], 1)
        self.assertNotIn(unused["slug"], {row["slug"] for row in after["categories"][0]["entries"]})
        for game_id in (game, other):
            self._post(self.admin, f"/admin/games/{game_id}/status", {"status": "quarantined"})
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, final = _current(publisher.paths, publisher.signer)
        self.assertNotIn(used["slug"], {row["slug"] for row in final["categories"][0]["entries"]})

    def test_e20_review_opens_each_inner_document_in_staff_preview(self):
        import re

        demo.setup(self, self.public, self.scratch)
        game, _ = demo.lesson_game(self)
        with self.admin.get(f"/admin/listings/{game}") as response:
            view = response.get_data(as_text=True)
        self.assertIn("Open each inner page", view)
        link, = re.findall(r'href="([^"]+/inner/help.html)" target="_blank"', view)
        self.assertEqual(self.anon.get(link).status_code, 404)
        self.assertIn(b"How to play", self.admin.get(link).data)

    def test_s01_one_invalid_listed_record_is_withdrawn_without_stalling_the_generation(self):
        import json
        from app.db import get_db
        from app.services.publication.producer import _current
        from app.services.publication_inventory import canonical, digest

        publisher, clock, victim, release = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        good, _ = demo.lesson_game(self)
        with get_db() as db:
            rev = db.execute("""SELECT r.* FROM publication_revisions r JOIN catalogue_listings l
                ON l.listed_sha256=r.revision_sha256 WHERE l.game_id=?""", (victim,)).fetchone()
            metadata = json.loads(rev["metadata_bytes"])
            metadata["description"] = "Contact someone@example.test"
            payload = canonical(metadata)
            db.execute("UPDATE publication_revisions SET metadata_bytes=?,metadata_sha256=? WHERE revision_sha256=?",
                       (payload, digest(payload), rev["revision_sha256"]))
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual([row["game_id"] for row in docs["games"][0]["records"]], [good])
        self.assertEqual([row["game_id"] for row in docs["withdrawn"][0]["entries"]], [victim])
        self.assertFalse((self.public / "r" / release).exists())
        self.assertIn(f"record-validation-failure:{victim}", publisher.conditions)

    def test_e24_acknowledged_file_can_publish_and_mismatched_receipt_removes_only_that_game(self):
        import json
        from app.db import get_db
        from app.services.publication.producer import _current
        from app.services.publication_inventory import canonical
        from app.storage_paths import resolve_under_game_version

        publisher, clock, other, _ = demo.setup(self, self.public, self.scratch)
        with self._create_game(self.alice, "Reviewed contact fixture", action="publish", attested=True,
                               html='<!doctype html><html><body>Play<!-- packed: l@oZN.UtR --></body></html>') as result:
            self.assertEqual(result.status_code, 302)
        slug = "reviewed-contact-fixture"
        game = self._game(slug)
        with get_db() as db:
            version = db.execute("SELECT * FROM game_versions WHERE game_id=?", (game["id"],)).fetchone()
        path = resolve_under_game_version(version["html_path"], game["public_id"], version["version_number"])
        game_id, _ = demo.fixture_approval(self, slug, contact_files=[path.name])
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual({row["game_id"] for row in docs["games"][0]["records"]}, {other, game_id})
        self.assertNotIn(b"oZN", canonical(docs))
        with get_db() as db:
            revision = db.execute("SELECT listed_sha256 FROM catalogue_listings WHERE game_id=?", (game_id,)).fetchone()[0]
            key = f"render-proof:{revision}"
            value = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?", (key,)).fetchone()[0]
            proof = json.loads(value)
            self.assertEqual(proof.pop("contact_files"), [path.name])
            db.execute("UPDATE publication_state SET value_bytes=? WHERE state_key=?", (canonical(proof), key))
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual([row["game_id"] for row in docs["games"][0]["records"]], [other])
        self.assertIn(f"record-validation-failure:{game_id}", publisher.conditions)

    def test_pb11_demo_validates_three_generations_and_removes_stale_records(self):
        from app.db import get_db
        from app.services.lesson_sharing import revoke

        revocation = "l0a1b2c3d4e5f60718293"
        with get_db() as db:
            revoke(db, "key", revocation)
        snapshots = []

        def inspect(state, public, manifest, docs):
            from app.services.publication.schemas import validate

            validate("catalogueManifest", manifest)
            self.assertEqual(len(manifest["files"]), 8)
            self.assertEqual(docs["lessons-revoked"][0]["entries"][0]["id"], revocation)
            self.assertEqual(docs["lesson-shelves"][0]["shelves"][0]["entries"][0],
                             {"ready": "starter.standard.questions"})
            snapshots.append((state, manifest["generation"], manifest["counts"]["listed"]))
            if state == "Published":
                record = docs["games"][0]["records"][0]
                self.assertEqual(record["classification"]["classroom_mode"], None)
                terms = docs["search"][0]["entries"][0]["c"]
                from app.services.publication_inventory import digest, empty_terms

                self.assertEqual(terms, [])
                self.assertEqual(record["approval"]["search_terms_sha256"], digest(empty_terms(record["game_id"])))
                self.assertEqual(self.anon.get(record["links"]["report"].split("teachers.games")[1]).status_code, 200)
            elif state == "Withdrawn":
                old = public / "catalogue" / "v4" / "e" / manifest["epoch"] / "g" / "1"
                self.assertFalse(old.exists())
            else:
                ready = next(item for item in docs["games"][0]["records"] if item["release"]["lesson"])
                self.assertEqual(ready["release"]["inner_frames"], ["inner/help.html"])
                self.assertTrue((public / "r" / ready["release"]["release_digest"] / "inner/help.html").is_file())
            corpus = b"\n".join(p.read_bytes() for p in public.rglob("*") if p.is_file())
            for sentinel in (b"privatecsvmarkerfixture", b"membersmarkerfixture", b"alice@example.com",
                             b"privatebookmarkerfixture", b'"owner_id"', b'"user_id"', b'"public_id"'):
                self.assertNotIn(sentinel, corpus)

        response = self._post(self.alice, "/api/community/lesson-records", {
            "source": "book-rewrite",
            "text": "LESSON\nTitle: privatebookmarkerfixture\nTaught in: English\nWORDS\napple\nend\nEND LESSON",
        })
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True)[:200])
        demo.demonstrate(self, self.public, self.scratch, check=inspect)
        self.assertEqual(snapshots, [("Published", 1, 1), ("Withdrawn", 2, 0), ("Lesson ready", 3, 2)])

    def test_pb10_withdrawal_during_checkpoint_can_never_move_pointer(self):
        from app.services.publication.producer import _current

        publisher, _, game_id, release = demo.setup(self, self.public, self.scratch)

        def interleave(data, **kw):
            self.assertTrue((self.public / "r" / release / "index.html").is_file())
            response = self._post(self.admin, f"/admin/games/{game_id}/status", {"status": "quarantined"})
            self.assertEqual(response.status_code, 302)
            self.assertFalse((self.public / "r" / release).exists())
            return data

        publisher.checkpoint = interleave
        self.assertEqual(publisher.run(), "changed-during-checkpoint")
        self.assertEqual(_current(publisher.paths, publisher.signer), (None, {}))

    def test_pb9_written_admin_purge_removes_local_derived_bytes_and_keeps_upload(self):
        from app.db import get_db
        from app.services.publication.producer import _current

        publisher, clock, game_id, release = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        review = f"/admin/listings/{game_id}"
        response = self._post(self.admin, review, {**demo._form(self, review), "action": "purge",
                                                   "retention_reason": "Fixture written request"})
        self.assertEqual(response.status_code, 302)
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        self.assertEqual(_current(publisher.paths, publisher.signer)[0]["counts"]["listed"], 0)
        self.assertFalse(list(publisher.paths.private.rglob(release)))
        self.assertTrue(list((publisher.paths.private / "purge").glob("*.json")))
        with get_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM publication_revisions WHERE game_id=?", (game_id,)).fetchone()[0], 0)
        self.assertEqual(self.anon.get("/games/publisher-demo").status_code, 200)

    def test_pb12_privacy_rejects_email_and_sql_identifiers(self):
        from app.services.publication.files import PublicationError
        from app.services.publication.schemas import privacy

        for value in ({"title": "Ask me at teacher@example.test"}, {"owner_id": 4},
                      {"nested": [{"meta": {"book": "fixture"}}]}, {"public_id": "internal-key"}):
            with self.subTest(value=value), self.assertRaises(PublicationError):
                privacy(value)

    def test_pb11_publisher_exports_a_reviewed_signed_lesson_without_flask(self):
        import hashlib
        import json
        from unittest.mock import patch

        from app.db import get_db
        from app.services.publication.producer import _current
        from tests.test_lesson_moderation import LESSON_TEXT

        seed = self.scratch / "test-lesson-seed"
        seed.write_bytes(bytes(reversed(range(32))))
        self.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=("en",))
        self.enterContext(patch.dict("os.environ", {"LESSON_SIGNING_KID": "fixture", "LESSON_SIGNING_KEY_FILE": str(seed)}))
        private = self._post(self.alice, "/api/community/lesson-records",
                             {"source": "teacher-notes", "text": LESSON_TEXT})
        self.assertEqual(private.status_code, 201, private.get_data(as_text=True))
        selector = private.json["public_id"]

        def post(client, url, payload):
            return client.post(url, json=payload, headers={"X-CSRF-Token": self._csrf(client)})

        with get_db() as db:
            category = db.execute(
                "SELECT code FROM taxonomy_values WHERE facet='topic' AND status='live' ORDER BY id LIMIT 1"
            ).fetchone()["code"]
        submit = post(self.alice, "/api/community/lesson-records/list", {
            "id": selector, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
            "categories": [category], "credit": False
        })
        self.assertEqual(submit.status_code, 200, submit.get_data(as_text=True))
        with get_db() as db:
            revision = db.execute("""SELECT s.id AS submission_id,s.version_number AS version
                FROM lesson_submissions s JOIN lesson_library l ON l.lesson_id=s.lesson_id
                WHERE l.public_id=? AND s.state='pending'""", (submit.json["public_id"],)).fetchone()
        approved = post(self.admin, "/api/admin/lesson-reviews/action", {
            "public_id": submit.json["public_id"], "action": "list", "reason": "Fixture editorial review",
            "read": True, **dict(revision)
        })
        self.assertEqual(approved.status_code, 200, approved.get_data(as_text=True))
        publisher, clock, _, _ = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        manifest, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual(manifest["counts"]["shelf_lessons"], 1)
        entry = docs["lesson-shelves"][0]["shelves"][1]["entries"][0]
        ref = entry["lesson"]
        target = self.public / "catalogue" / "v4" / ref["path"]
        payload = target.read_bytes()
        self.assertEqual(ref["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(ref["bytes"], len(payload))
        self.assertTrue(json.loads(payload)["seal"]["sig"])
        self.assertNotIn(selector.encode(), payload)
        self.assertNotIn(b'"meta"', payload)

        from app.services.lesson_sharing import revoke
        with get_db() as db:
            revoke(db, "key", entry["key"])
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        latest, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual(latest["counts"]["shelf_lessons"], 0)
        self.assertEqual(docs["lessons-revoked"][0]["entries"][0]["id"], entry["key"])
        self.assertFalse(target.exists())

    def test_s04_share_only_revocation_removes_shelf_and_prior_generation(self):
        from app.db import get_db
        from app.services.lesson_sharing import revoke
        from app.services.publication.producer import _current
        import json

        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        demo.reviewed_lesson(self)
        publisher, clock, _, _ = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        manifest, docs = _current(publisher.paths, publisher.signer)
        docbase = self.public / "catalogue/v4"
        files = [entry["lesson"]["path"] for shelf in docs["lesson-shelves"][0]["shelves"]
                 for entry in shelf["entries"] if "lesson" in entry]
        shelf = docbase / files[0]
        share = json.loads(shelf.read_bytes())["share"]["id"]
        with get_db() as db:
            revoke(db, "share", share)
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        self.assertFalse(shelf.exists())
        self.assertFalse((docbase / "e" / manifest["epoch"] / "g/1/manifest.json").exists())

    def test_s05_newer_approved_creator_card_survives_its_games_withdrawal(self):
        from app.db import get_db
        from app.services.avatars import photo_path
        from app.services.publication.producer import _current
        from PIL import Image

        old_photo = "1" * 32 + ".webp"
        target = photo_path(self.alice_user["id"], old_photo)
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), "red").save(target)
        with get_db() as db:
            db.execute("UPDATE users SET avatar_path=?,display_name='First card' WHERE id=?",
                       (old_photo, self.alice_user["id"]))
        publisher, clock, _, _ = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        old, = (self.public / "a/alice").glob("*.webp")
        with get_db() as db:
            db.execute("UPDATE users SET avatar_path='',display_name='Second card' WHERE id=?",
                       (self.alice_user["id"],))
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "unchanged")
        self.assertTrue(old.is_file())
        self.assertEqual(_current(publisher.paths, publisher.signer)[1]["creators"][0]["entries"][0]["display_name"],
                         "First card")
        game, _ = demo.lesson_game(self)
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        self.assertFalse(old.exists())
        self._post(self.admin, f"/admin/games/{game}/status", {"status": "unpublished"}).close()
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        creator, = docs["creators"][0]["entries"]
        self.assertEqual((creator["display_name"], creator["avatar_url"]), ("Second card", None))
        self.assertFalse(old.exists())
        kept_game = docs["games"][0]["records"][0]["game_id"]
        review = f"/admin/listings/{kept_game}"
        self.assertEqual(self._post(self.admin, review,
            {**demo._form(self, review), "action": "revoke_card"}).status_code, 302)
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        record, = docs["games"][0]["records"]
        self.assertEqual(record["game_id"], kept_game)
        self.assertEqual((record["creator"]["display_name"], record["creator"]["avatar_url"]), ("alice", None))

    def test_s12_s31_supersession_and_rollback_switch_only_after_fresh_approval_and_render(self):
        from app.services.publication.producer import _current

        publisher, clock, game, original = demo.setup(self, self.public, self.scratch)

        def tick():
            clock[0] += timedelta(minutes=1)
            publisher.run()
            _, docs = _current(publisher.paths, publisher.signer)
            record, = docs["games"][0]["records"]
            return record["release"]["release_digest"]

        self.assertEqual(tick(), original)
        edit = f"/dashboard/games/{game}/edit"
        fixture = {"title": "Publisher demo", "licence_id": str(self._licence_id("cc-by-4")),
                   "ownership_attested": "1", "ingest_path": "paste"}
        with self._post(self.alice, edit, {**fixture, "action": "replace_code",
                   "html": "<!doctype html><html><body><button>New game</button></body></html>"}) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(tick(), original)
        _, second = demo.fixture_approval(self)
        self.assertNotEqual(second, original)
        self.assertEqual(tick(), second)
        self.assertTrue((self.public / "r" / original).is_dir())
        report = f"/games/publisher-demo/report?from=cbg&release={original}"
        self.assertEqual(self.anon.get(report).status_code, 200)
        self.assertEqual(self._post(self.anon, report, {"reason": "other", "details": "Synthetic old release report"}).status_code, 302)
        with self._post(self.alice, edit, {**fixture, "action": "rollback", "version_number": "1"}) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(tick(), second)
        demo.fixture_approval(self)
        self.assertEqual(tick(), original)
        self.assertTrue((self.public / "r" / original / "index.html").is_file())

    def test_lead_reapproval_time_advances_even_if_wall_clock_is_unchanged(self):
        from unittest.mock import patch

        from app.db import get_db
        from app.services import publication_queue as queue
        from app.services.publication.producer import _current
        from app.services.security import iso, parse_iso, utcnow

        instant = utcnow()
        with patch.object(queue, "iso", wraps=lambda when=None: iso(when or instant)), \
             patch.object(queue, "utcnow", return_value=instant, create=True):
            publisher, clock, game, _ = demo.setup(self, self.public, self.scratch)
            self.assertEqual(publisher.run(), "published")
            first = _current(publisher.paths, publisher.signer)[1]["games"][0]["records"][0]
            for status in ("unpublished", "published"):
                self.assertEqual(self._post(self.admin, f"/admin/games/{game}/status", {"status": status}).status_code, 302)
            clock[0] += timedelta(minutes=1)
            self.assertEqual(publisher.run(), "published")
            demo.fixture_approval(self)
            with get_db() as db:
                after = db.execute("SELECT approved_at FROM catalogue_listings WHERE game_id=?", (game,)).fetchone()[0]
            self.assertGreaterEqual(parse_iso(after), parse_iso(first["approval"]["approved_at"]) + timedelta(seconds=1))

    def test_s31_frozen_listing_survives_each_edit_until_a_new_approval(self):
        import json

        from app.db import get_db
        from app.services.publication.producer import _current

        publisher, clock, game, release = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        _, prior = _current(publisher.paths, publisher.signer)
        review = f"/admin/listings/{game}"
        form = demo._form(self, review)

        def frozen(form):
            fresh = demo._form(self, review)
            self.assertNotEqual(fresh["metadata_sha256"], form["metadata_sha256"])
            self.assertEqual(self._post(self.admin, review, {**form, "action": "approve"}).status_code, 409)
            clock[0] += timedelta(minutes=1)
            publisher.run()
            _, docs = _current(publisher.paths, publisher.signer)
            self.assertEqual(docs["games"], prior["games"])
            self.assertEqual(docs["search"], prior["search"])
            self.assertTrue((self.public / "r" / release / "index.html").exists())
            return fresh

        legitimate_edits = {"title": "A title edit", "summary": "A listing summary edit",
                            "description": "A longer description edit", "learning_objective": "A teaching goal edit",
                            "language_focus": "Mandarin vocabulary", "classroom_mode": "Teams",
                            "age_band": "8-10", "made_with": "Other",
                            "licence_id": self._licence_id("view-only")}
        for field, value in legitimate_edits.items():
            with self.subTest(field=field):
                with get_db() as db:
                    initial = db.execute(f"SELECT {field} FROM games WHERE id=?", (game,)).fetchone()[0]
                    db.execute(f"UPDATE games SET {field}=? WHERE id=?", (value, game))
                frozen(form)
                with get_db() as db:
                    db.execute(f"UPDATE games SET {field}=? WHERE id=?", (initial, game))
                form = demo._form(self, review)

        with get_db() as db:
            category = db.execute("SELECT id FROM categories WHERE is_active=1 ORDER BY id LIMIT 1").fetchone()[0]
            db.execute("INSERT INTO game_categories(game_id,category_id) VALUES (?,?)", (game, category))
        form = frozen(form)
        with get_db() as db:
            db.execute("INSERT INTO game_moments(game_id,moment) VALUES (?,?)", (game, "warmup"))
        form = frozen(form)
        with get_db() as db:
            validation = json.loads(db.execute("SELECT validation_json FROM game_versions WHERE game_id=?",
                                               (game,)).fetchone()[0])
            validation["content_languages"] = ["en", "zh"]
            db.execute("UPDATE game_versions SET validation_json=? WHERE game_id=?", (json.dumps(validation), game))
        frozen(form)

        for creation in ("interactive_activity", "game"):
            with get_db() as db:
                db.execute("UPDATE games SET creation_type=? WHERE id=?", (creation, game))
            clock[0] += timedelta(minutes=1)
            publisher.run()
            self.assertEqual(_current(publisher.paths, publisher.signer)[1]["games"], prior["games"])

    def test_s31_never_approved_rollback_keeps_the_frozen_release_until_render(self):
        import json
        from io import BytesIO

        from PIL import Image

        from app.db import get_db
        from app.routes.dashboard import _store_thumbnail
        from app.services import publication_queue as queue
        from app.services.publication.producer import _current
        from app.services.publication_inventory import digest, empty_terms

        publisher, clock, game, _ = demo.setup(self, self.public, self.scratch)

        def tick():
            clock[0] += timedelta(minutes=1)
            publisher.run()
            _, docs = _current(publisher.paths, publisher.signer)
            return docs["games"][0]["records"][0], docs["search"][0]["entries"][0]

        def decision(*, without_picture=False):
            review = f"/admin/listings/{game}"
            form = demo._form(self, review)
            with self._post(self.admin, review, {**form, "action": "approve",
                 "no_picture": "1" if without_picture else "", "start": "Start", "move": "Answer",
                 "play_step": "Reach the first question"}) as response:
                self.assertEqual(response.status_code, 302)
            return form

        def render():
            with get_db() as db:
                queue.write_lock(db)
                approved = db.execute("SELECT approved_sha256 FROM catalogue_listings WHERE game_id=?", (game,)).fetchone()[0]
                job = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game}",)).fetchone()[0]
                self.assertTrue(queue.render_result(db, game, approved, json.loads(job)["job_id"], True))

        original, _ = tick()
        edit = f"/dashboard/games/{game}/edit"
        common = {"title": "Publisher demo", "licence_id": str(self._licence_id("cc-by-4")),
                  "ownership_attested": "1", "ingest_path": "paste"}
        for label in ("Never approved version", "Later approved version"):
            with self._post(self.alice, edit, {**common, "action": "replace_code",
                 "html": f"<!doctype html><html><body><button>{label}</button></body></html>"}) as response:
                self.assertEqual(response.status_code, 302)
        self.assertEqual(tick()[0], original)
        decision(without_picture=True)
        self.assertEqual(tick()[0], original)
        render()
        later, _ = tick()
        self.assertEqual(later["release"]["version_number"], 3)
        with self._post(self.alice, edit, {**common, "action": "rollback", "version_number": "2"}) as response:
            self.assertEqual(response.status_code, 302)
        picture = BytesIO()
        Image.new("RGB", (32, 18), "#aa5533").save(picture, "PNG")
        path = _store_thumbnail(self._game("publisher-demo")["public_id"], picture.getvalue(), ".png")
        with get_db() as db:
            db.execute("UPDATE games SET thumbnail_path=? WHERE id=?", (path, game))
        self.assertEqual(tick()[0], later)
        form = decision()
        self.assertEqual(tick()[0], later)
        self.assertFalse((self.public / "c" / str(game) / (form["card_image_sha256"] + ".webp")).exists())
        render()
        final, search = tick()
        self.assertEqual(final["release"]["version_number"], 2)
        entry = self.public / "r" / final["release"]["release_digest"] / "index.html"
        self.assertIn("Never approved version", entry.read_text())
        image = final["media"]["card_image"]["sha256"]
        self.assertEqual(image, form["card_image_sha256"])
        self.assertEqual(digest((self.public / "c" / str(game) / (image + ".webp")).read_bytes()), image)
        self.assertEqual(search["c"], [])
        self.assertEqual(final["approval"]["search_terms_sha256"], digest(empty_terms(game)))

    def test_s31_status_round_trips_and_owner_republish_cannot_reuse_an_approval(self):
        from app.services.publication.producer import _current

        publisher, clock, game, release = demo.setup(self, self.public, self.scratch)

        def verify_count(count):
            clock[0] += timedelta(minutes=1)
            publisher.run()
            manifest, _ = _current(publisher.paths, publisher.signer)
            self.assertEqual(manifest["counts"]["listed"], count)
            self.assertEqual((self.public / "r" / release / "index.html").is_file(), bool(count))

        verify_count(1)
        edit = f"/dashboard/games/{game}/edit"
        form = {"title": "Publisher demo", "licence_id": str(self._licence_id("cc-by-4")),
                "ownership_attested": "1"}
        status = f"/admin/games/{game}/status"
        account = f"/admin/users/{self.alice_user['id']}/status"
        cases = (
            ((self.alice, edit, {**form, "action": "unpublish"}),
             (self.alice, edit, {**form, "action": "publish"})),
            ((self.admin, status, {"status": "quarantined"}),
             (self.admin, status, {"status": "published"})),
            ((self.admin, account, {"status": "suspended"}),
             (self.admin, account, {"status": "active"})),
        )
        for (client, path, down), (next_client, next_path, up) in cases:
            with self.subTest(action=down):
                self.assertEqual(self._post(client, path, down).status_code, 302)
                verify_count(0)
                self.assertEqual(self._post(next_client, next_path, up).status_code, 302)
                verify_count(0)
                demo.fixture_approval(self)
                verify_count(1)
        review = f"/admin/listings/{game}"
        self.assertEqual(self._post(self.admin, review, {**demo._form(self, review), "action": "block",
                                                       "reason": "unsafe"}).status_code, 302)
        verify_count(0)
        self.assertEqual(self._post(self.alice, edit, {**form, "action": "publish"}).status_code, 302)
        verify_count(0)

    def test_s31_failed_approval_render_never_exports_a_launchable_tree(self):
        import json

        from app.db import get_db
        from app.services import publication_queue as queue
        from app.services.publication.producer import _current

        publisher, _, game, release = demo.setup(self, self.public, self.scratch)
        with get_db() as db:
            queue.write_lock(db)
            approved = db.execute("SELECT approved_sha256 FROM catalogue_listings WHERE game_id=?", (game,)).fetchone()[0]
            job = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game}",)).fetchone()[0]
            db.execute("UPDATE catalogue_listings SET render_status='pending' WHERE game_id=?", (game,))
            db.execute("DELETE FROM publication_state WHERE state_key=?", (f"render-proof:{approved}",))
            self.assertTrue(queue.render_result(db, game, approved, json.loads(job)["job_id"], False))
        self.assertEqual(publisher.run(), "published")
        manifest, _ = _current(publisher.paths, publisher.signer)
        self.assertEqual(manifest["counts"]["listed"], 0)
        self.assertFalse((self.public / "r" / release).exists())
        self.app.config["PUBLICATION_FALLBACK_ENABLED"] = True
        self.app.extensions["publication_keyring"] = publisher.signer
        self.assertEqual(self.anon.get(f"/cbg-fallback/r/{release}/index.html",
                                       base_url="https://portal.classboardgames.com").status_code, 404)

    def test_s16_a_previously_listed_carousel_join_withdraws_real_export_bytes(self):
        from app.services.publication.producer import _current

        publisher, clock, game, release = demo.setup(self, self.public, self.scratch)
        self.assertEqual(publisher.run(), "published")
        path = self.public / "r" / release / "index.html"
        marker = b"denominator fractions"
        self.assertIn(marker, path.read_bytes())
        cover = self.public / "c" / str(game) / "fixture.webp"
        cover.parent.mkdir(parents=True, exist_ok=True)
        cover.write_bytes(marker)
        with self._post(self.admin, f"/admin/games/{game}/status", {"carousel": "1"}) as response:
            self.assertEqual(response.status_code, 302)
            self.assertNotIn("X-CBG-Withdrawal", response.headers)
        self.assertFalse(path.exists())
        self.assertFalse(cover.exists())
        clock[0] += timedelta(minutes=1)
        self.assertEqual(publisher.run(), "published")
        _, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual(docs["games"][0]["records"], [])
        self.assertEqual(docs["withdrawn"][0]["entries"][0]["game_id"], game)
        self.assertFalse(any(marker in file.read_bytes() for file in self.public.rglob("*") if file.is_file()))

    def test_pb10_old_render_receipt_does_not_satisfy_new_approval(self):
        from app.db import get_db
        from app.services.publication.producer import _candidates
        publisher, _, game_id, _ = demo.setup(self, self.public, self.scratch)
        with get_db() as db:
            # Model a fresh approval of identical bytes with a stale receipt still on disk.
            db.execute("UPDATE catalogue_listings SET render_status='pending' WHERE game_id=?", (game_id,))
            row, = _candidates(db).values()
            self.assertFalse(row["ready"])
        self.assertEqual(publisher.run(), "published")
        from app.services.publication.producer import _current
        self.assertEqual(_current(publisher.paths, publisher.signer)[0]["counts"]["listed"], 0)

    def test_d75_pre_ruling_approval_cannot_export_nonempty_terms(self):
        from app.db import get_db
        from app.services.publication_inventory import canonical, digest
        from app.services.publication.producer import _current

        publisher, _, game_id, release = demo.setup(self, self.public, self.scratch)
        old = canonical({"format": "cbg-search-terms/1", "game_id": game_id, "terms": ["fractions"]})
        with get_db() as db:
            db.execute("UPDATE publication_revisions SET terms_bytes=?,search_terms_sha256=? WHERE game_id=?",
                       (old, digest(old), game_id))
        self.assertEqual(publisher.run(), "published")
        manifest, docs = _current(publisher.paths, publisher.signer)
        self.assertEqual(manifest["counts"]["listed"], 0)
        self.assertEqual(docs["search"][0]["entries"], [])
        self.assertFalse((self.public / "r" / release).exists())
