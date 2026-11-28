"""PB-4–PB-8, browser-facing negative controls and queue transitions."""
import json
import re
from urllib.parse import urlencode

from tests import test_security_gauntlet_w2d_authz as authz


class PublicationQueueTests(authz._AuthzApp):
    def setUp(self):
        super().setUp()
        self._create_game(self.alice, "Publication fixture", action="publish", attested=True).close()
        self.game = self._game("publication-fixture")
        self.path = f"/admin/listings/{self.game['id']}"
        self.app.config["PUBLICATION_OWNER_ID"] = self.alice_user["id"]

    def form(self, client=None):
        page = (client or self.mod).get(self.path)
        self.assertEqual(page.status_code, 200)
        fields = dict(re.findall(r'type="hidden" name="([a-z_0-9]+)" value="([^"]*)"', page.get_data(as_text=True)))
        self.assertIn("review", fields)
        return fields

    def decide(self, action, fields=None, client=None, **kwargs):
        return self._post(client or self.mod, self.path, {**(fields or self.form(client)),
                                                          "action": action, "start": "Start",
                                                          "move": "A move", "play_step": "First question", **kwargs})

    def db(self, query, args=()):
        from app.db import get_db
        with get_db() as db:
            cursor = db.execute(query, args)
            return [dict(row) for row in cursor.fetchall()] if query.startswith("SELECT") else None

    def listing(self):
        rows = self.db("SELECT * FROM catalogue_listings WHERE game_id=?", (self.game["id"],))
        return rows[0] if rows else {}

    def test_e24_record_email_refused_and_file_contacts_require_exact_review(self):
        from app.db import get_db
        from app.storage_paths import resolve_under_game_version

        self.db("UPDATE games SET description=? WHERE id=?", ("Contact someone@example.test", self.game["id"]))
        self.assertIn(b"email address", self.mod.get(self.path).data)
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 422)
        self.db("UPDATE games SET description='' WHERE id=?", (self.game["id"],))
        with get_db() as db:
            version = db.execute("SELECT * FROM game_versions WHERE game_id=?", (self.game["id"],)).fetchone()
            path = resolve_under_game_version(version["html_path"], self.game["public_id"], version["version_number"])
        old = path.read_bytes()
        path.write_bytes(old + b"\n<!-- Ask someone@example.test or +886 (02) 1234-5678 -->")
        fields = self.form()
        page = self.mod.get(self.path).get_data(as_text=True)
        self.assertIn("someone@example.test", page)
        self.assertIn("+886 (02) 1234-5678", page)
        self.assertIn('name="contact_file"', page)
        self.assertEqual(self.decide("approve", fields, no_picture="1").status_code, 422)
        self.assertEqual(self.decide("approve", fields, no_picture="1", contact_file="other.js").status_code, 422)
        path.write_bytes(path.read_bytes() + b"\n<!-- new evidence -->")
        self.assertEqual(self.decide("approve", fields, no_picture="1", contact_file=path.name).status_code, 409)
        self.assertEqual(self.decide("approve", no_picture="1", contact_file=[path.name, path.name]).status_code, 422)
        self.assertEqual(self.decide("approve", no_picture="1", contact_file=path.name).status_code, 302)
        row = self.db("SELECT meta_json FROM audit_events WHERE action='publication.approve'")[0]
        self.assertEqual(json.loads(row["meta_json"])["contact_files_reviewed"], [path.name])
        self.assertNotIn("example.test", row["meta_json"])

    def test_e24_packed_shapes_are_counted_separately_without_disclosing_the_bytes(self):
        from app.services.publication_inventory import contact_inventory

        evidence = contact_inventory('Packed: "l@oZN.UtR"\nAsk contact@example.test for help.')
        self.assertEqual(evidence["email"]["count"], 1)
        self.assertEqual(evidence["email"]["packed"], 1)
        first, = evidence["email"]["first"]
        self.assertEqual(first["line"], 2)
        self.assertEqual(first["value"], "contact@example.test")
        self.assertNotIn("oZN", json.dumps(evidence))
        pad = "xy!" * 64
        evidence = contact_inventory(f"{pad};x@example.test;{pad}='owner@example.test';{pad}")
        self.assertEqual(evidence["email"]["packed"], 1)
        self.assertEqual([item["value"] for item in evidence["email"]["first"]], ["owner@example.test"])

    def test_pb4_requires_staff_csrf_and_the_complete_tuple(self):
        for client, code in ((self.anon, 302), (self.alice, 403), (self.bob, 403)):
            self.assertEqual(client.get(self.path).status_code, code)
            self.assertEqual(self._post(client, self.path, {"action": "approve"}).status_code, code)
        fields = self.form()
        self.assertEqual(self.mod.post(self.path, data={"action": "approve"}).status_code, 400)
        for key in ("game_id", "version_number", "release_digest", "metadata_sha256",
                    "card_image_sha256", "search_terms_sha256", "creator_card_sha256"):
            self.assertEqual(self.decide("approve", {**fields, key: "fake"}).status_code, 409)
        self.assertFalse(self.listing().get("approved_sha256"))

    def test_pb4_metadata_and_creator_edits_refuse_all_stale_decisions(self):
        fields = self.form()
        self.db("UPDATE games SET summary='new' WHERE id=?", (self.game["id"],))
        for action in ("approve", "reject", "block"):
            self.assertEqual(self.decide(action, fields).status_code, 409)
        fields = self.form()
        self.db("UPDATE users SET display_name='changed' WHERE id=?", (self.alice_user["id"],))
        self.assertEqual(self.decide("approve", fields).status_code, 409)

    def test_pb5_carousel_never_appears_and_round_trip_needs_fresh_review(self):
        fields = self.form()
        admin_status = f"/admin/games/{self.game['id']}/status"
        self._post(self.admin, admin_status, {"carousel": "1"}).close()
        self.assertNotIn(b"Publication fixture", self.mod.get("/admin/listings").data)
        self.assertEqual(self.mod.get(self.path).status_code, 404)
        self.assertIn(self.decide("approve", fields).status_code, (404, 409))
        self._post(self.admin, admin_status, {"carousel": "0"}).close()
        self.assertEqual(self.decide("approve", fields).status_code, 409)

    def test_pb5_trust_is_required_and_word_lists_are_unnecessary(self):
        self.app.config.pop("PUBLICATION_OWNER_ID")
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 422)
        self.app.config["PUBLICATION_OWNER_ID"] = self.alice_user["id"]
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        self.assertTrue(self.listing()["approved_sha256"])

    def test_pb6_old_sql_round_trip_invalidates_approval_and_unchanged_status_does_not(self):
        fields = self.form()
        self.assertEqual(self.decide("approve", fields).status_code, 422)
        self.assertEqual(self.decide("approve", fields, no_picture="1").status_code, 302)
        approval = self.listing()["approved_sha256"]
        self.db("UPDATE games SET status=status WHERE id=?", (self.game["id"],))
        self.mod.get(self.path).close()
        self.assertEqual(self.listing()["approved_sha256"], approval)
        self.db("UPDATE users SET status='suspended' WHERE id=?", (self.alice_user["id"],))
        self.db("UPDATE users SET status='active' WHERE id=?", (self.alice_user["id"],))
        self.mod.get(self.path).close()
        self.assertEqual(self.listing()["approved_sha256"], approval)
        self.assertEqual(self.decide("approve", fields, no_picture="1").status_code, 409)
        from app.db import get_db
        from app.services.publication.producer import _candidates
        with get_db() as db:
            self.assertFalse(_candidates(db, reconcile=True))
        self.assertIsNone(self.listing()["approved_sha256"])

    def test_pb6_unsafe_block_can_quarantine_and_only_staff_can_reopen(self):
        self.assertEqual(self.decide("block", reason="unsafe", quarantine="1").status_code, 302)
        self.assertEqual(self.listing()["state"], "blocked")
        self.assertEqual(self.db("SELECT status FROM games WHERE id=?", (self.game["id"],))[0]["status"], "quarantined")
        self._post(self.admin, f"/admin/games/{self.game['id']}/status", {"status": "published"}).close()
        self.assertEqual(self.listing()["state"], "blocked")
        self.assertEqual(self._post(self.alice, self.path, {"action": "reopen"}).status_code, 403)

    def test_pb7_public_reports_require_csrf_and_a_known_public_digest(self):
        path = "/games/publication-fixture/report"
        self.assertEqual(self.anon.get(path).status_code, 200)
        fields = self.form()
        query = urlencode({"from": "cbg", "release": fields["release_digest"]})
        self.assertEqual(self.anon.get(path + "?" + query).status_code, 404)
        self.assertEqual(self.anon.post(path, data={"reason": "unsafe"}).status_code, 400)
        self.decide("approve", fields, no_picture="1").close()
        self.db("UPDATE catalogue_listings SET listed_sha256=approved_sha256 WHERE game_id=?", (self.game["id"],))
        self.assertEqual(self.anon.get(path + "?" + query).status_code, 200)
        self.assertEqual(self._post(self.anon, path + "?" + query, {"reason": "unsafe"}).status_code, 302)
        row = self.db("SELECT release_digest,version_number FROM reports")[0]
        self.assertEqual(row, {"release_digest": fields["release_digest"], "version_number": 1})

    def test_s08_s09_hold_targets_listed_digest_and_can_be_released_while_quarantined(self):
        from app.db import get_db
        from app.storage_paths import resolve_under_game_version

        approved = self.form()
        self.assertEqual(self.decide("approve", approved, no_picture="1").status_code, 302)
        self.db("UPDATE catalogue_listings SET listed_sha256=approved_sha256 WHERE game_id=?", (self.game["id"],))
        with get_db() as db:
            version = db.execute("SELECT * FROM game_versions WHERE game_id=?", (self.game["id"],)).fetchone()
            path = resolve_under_game_version(version["html_path"], self.game["public_id"], 1)
        path.write_bytes(path.read_bytes() + b"<p>New revision</p>")
        later = self.form(self.admin)
        self.assertNotEqual(later["release_digest"], approved["release_digest"])
        self.assertEqual(self.decide("hold", later, self.admin, retention_reason="Recorded reason").status_code, 302)
        rows = self.db("SELECT state_key FROM publication_state WHERE state_key LIKE 'legal-hold:%'")
        self.assertEqual(rows, [{"state_key": "legal-hold:" + approved["release_digest"]}])
        self.db("UPDATE games SET status='quarantined' WHERE id=?", (self.game["id"],))
        offline = self.form(self.admin)
        self.assertEqual(self.decide("release_hold", offline, self.admin, retention_reason="Clearance").status_code, 302)
        self.assertEqual(self.db("SELECT state_key FROM publication_state WHERE state_key LIKE 'legal-hold:%'"), [])

    def test_s22_rejecting_a_pending_revision_does_not_prevent_blocking_the_listing(self):
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        self.db("UPDATE catalogue_listings SET listed_sha256=approved_sha256 WHERE game_id=?", (self.game["id"],))
        self.db("UPDATE games SET summary='new pending text' WHERE id=?", (self.game["id"],))
        self.assertEqual(self.decide("reject").status_code, 302)
        self.assertIn(b'value="block"', self.mod.get(self.path).data)
        self.assertEqual(self.decide("block", reason="unsafe").status_code, 302)
        self.assertEqual(self.listing()["state"], "blocked")

    def test_s23_reopen_refuses_own_game_and_logs_revision_for_other_staff(self):
        self.assertEqual(self.decide("block", reason="other").status_code, 302)
        self.db("UPDATE users SET role='moderator' WHERE id=?", (self.alice_user["id"],))
        self.assertEqual(self.decide("reopen", client=self.alice).status_code, 403)
        self.assertEqual(self.decide("reopen").status_code, 302)
        audit = self.db("SELECT * FROM audit_events WHERE action='publication.reopen'")[0]
        self.assertIn(self.listing()["pending_sha256"], str(audit))

    def test_s24_reading_a_review_freezes_evidence_without_changing_the_listing(self):
        self.form()
        self.assertEqual(self.listing(), {})
        self.assertEqual(len(self.db("SELECT revision_sha256 FROM publication_revisions")), 1)
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        before = self.listing()
        self.db("UPDATE games SET status='quarantined' WHERE id=?", (self.game["id"],))
        self.db("UPDATE games SET status='published' WHERE id=?", (self.game["id"],))
        self.form()
        self.assertEqual(self.listing(), before)
        self.assertFalse(self.db("SELECT id FROM publication_outbox WHERE kind='withdraw'"))

    def test_s25_purge_and_hold_release_are_admin_only_and_require_written_reasons(self):
        for action in ("purge", "release_hold"):
            self.assertEqual(self.decide(action, retention_reason="Recorded").status_code, 403)
            self.assertEqual(self.decide(action, client=self.admin).status_code, 400)
        self.assertEqual(self.decide("hold", client=self.admin, retention_reason="Preserve").status_code, 302)
        self.assertEqual(self.decide("release_hold", client=self.admin, retention_reason="Release").status_code, 302)
        self.assertFalse(self.db("SELECT state_key FROM publication_state WHERE state_key LIKE 'legal-hold:%'"))
        self.assertEqual(len(self.db("SELECT id FROM audit_events WHERE action='publication.release_hold'")), 1)

    def test_s30_failed_new_render_cannot_rebind_the_old_listing_to_new_serials(self):
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        self.db("""UPDATE catalogue_listings SET listed_sha256=approved_sha256,approved_sha256=NULL,
            render_status='failed' WHERE game_id=?""", (self.game["id"],))
        self.db("UPDATE games SET status='quarantined' WHERE id=?", (self.game["id"],))
        self.db("UPDATE games SET status='published' WHERE id=?", (self.game["id"],))
        self.db("UPDATE games SET title='New revision' WHERE id=?", (self.game["id"],))
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        self.assertIsNone(self.listing()["listed_sha256"])
        self.assertTrue(self.listing()["approved_sha256"])

    def test_s28_closed_report_does_not_keep_superseded_frozen_bytes(self):
        from app.db import get_db
        from app.routes.api_play import SAFE_ASSET_EXT
        from app.services import publication_queue as queue

        old = self.form()
        game_id = self.game["id"]
        with get_db() as db:
            db.execute("""INSERT INTO reports(game_id,reason,details,status,created_at,release_digest)
                VALUES (?,'Other concern','fixture','resolved','2026-11-22',?)""", (game_id, old["release_digest"]))
            db.execute("UPDATE games SET title='Other revision' WHERE id=?", (game_id,))
            game = queue.game_context(db, game_id)
            version = queue.eligible_version(db, game)
            queue.sync_pending(db, game, queue.freeze(db, game, version, SAFE_ASSET_EXT))
        self.assertEqual(len(self.db("SELECT revision_sha256 FROM publication_revisions WHERE game_id=?", (game_id,))), 1)

    def test_pb8_written_admin_hold_blocks_purge(self):
        fields = self.form()
        self.assertEqual(self.decide("hold", fields, retention_reason="written", client=self.mod).status_code, 403)
        fields = self.form(self.admin)
        self.assertEqual(self.decide("hold", fields, client=self.admin).status_code, 400)
        self.assertEqual(self.decide("hold", fields, retention_reason="written", client=self.admin).status_code, 302)
        fields = self.form(self.admin)
        self.assertEqual(self.decide("purge", fields, retention_reason="written", client=self.admin).status_code, 409)

    def test_pb4_staff_preview_is_pinned_and_rehashes_every_asset(self):
        from app.storage_paths import resolve_under_game_version
        version = self.db("SELECT * FROM game_versions WHERE game_id=?", (self.game["id"],))[0]
        entry = resolve_under_game_version(version["html_path"], self.game["public_id"], 1)
        asset = entry.parent / "words.js"
        asset.write_text("const words = ['fixture answer'];")
        html = self.mod.get(self.path).get_data(as_text=True)
        preview = re.search(r'src="([^"]+/_preview_session/[^"]+/index.html)"', html)[1]
        url = preview.removesuffix("index.html") + "words.js"
        shown = self.mod.get(preview)
        self.assertEqual(shown.status_code, 200)
        # The listing review frames this page, so it names its framer: exactly 'self', and it carries no site form.
        # The review page itself, like every page that names no framer, refuses every frame (D101 follow-up).
        from app.factory import _frame_ancestors
        policy = shown.headers["Content-Security-Policy"]
        self.assertEqual(policy.split(";", 1)[0], "sandbox allow-scripts")
        self.assertEqual(_frame_ancestors(policy), "'self'")
        self.assertIn("form-action 'none';", policy)
        self.assertEqual(shown.headers["X-Frame-Options"], "SAMEORIGIN")
        review = self.mod.get(self.path)
        self.assertEqual(_frame_ancestors(review.headers["Content-Security-Policy"]), "'none'")
        self.assertEqual(review.headers["X-Frame-Options"], "DENY")
        self.assertEqual(self.bob.get(preview).status_code, 404)
        self.assertEqual(self.anon.get(preview).status_code, 404)
        self.db("UPDATE games SET current_version=2 WHERE id=?", (self.game["id"],))
        self.assertEqual(self.mod.get(url).data, asset.read_bytes())
        asset.write_text("const words = ['changed answer'];")
        self.assertEqual(self.mod.get(url).status_code, 404)

    def test_pb5_inventory_omits_private_data_and_flags_webrtc_and_remote(self):
        from app.storage_paths import resolve_under_game_version
        version = self.db("SELECT * FROM game_versions WHERE game_id=?", (self.game["id"],))[0]
        entry = resolve_under_game_version(version["html_path"], self.game["public_id"], 1)
        (entry.parent / "names.csv").write_text("name,email\nPupil,fixture@example.test")
        (entry.parent / "fixture.js").write_text('const marker = "RTCDataChannel"; const service = "https://fixture.example.test";')
        page = self.mod.get(self.path)
        self.assertIn(b"Possible name list", page.data)
        self.assertIn(b"WebRTC interface", page.data)
        self.assertIn(b"https://fixture.example.test", page.data)
        row = self.db("SELECT manifest_bytes,terms_bytes FROM publication_revisions")[0]
        self.assertNotIn(b"names.csv", row["manifest_bytes"])
        self.assertNotIn(b"Pupil", row["terms_bytes"])
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 422)

    def test_pb5_blocked_hash_is_flagged_for_a_distinct_game(self):
        self.assertEqual(self.decide("block", reason="unsafe").status_code, 302)
        self._create_game(self.alice, "Second publication fixture", action="publish", attested=True).close()
        other = self._game("second-publication-fixture")
        response = self.mod.get(f"/admin/listings/{other['id']}")
        self.assertIn(b"Matches a blocked file", response.data)

    def test_pb6_explicit_owner_only_exception_and_audit(self):
        self.db("UPDATE games SET owner_id=? WHERE id=?", (self.mod_user["id"], self.game["id"]))
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 403)
        self.app.config["PUBLICATION_OWNER_ID"] = self.mod_user["id"]
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        record = self.db("SELECT * FROM audit_events WHERE action='publication.approve'")[0]
        self.assertIn('"owner_self_approval": true', record["meta_json"])

    def test_pb6_render_failure_and_stale_worker_result_leave_revision_unlisted(self):
        import json

        from app.db import get_db
        from app.services import publication_queue as queue
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        game_id = self.game["id"]
        approved = self.listing()["approved_sha256"]
        job = self.db("SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game_id}",))[0]
        job_id = json.loads(job["value_bytes"])["job_id"]
        with self.app.app_context(), get_db() as db:
            queue.write_lock(db)
            self.assertFalse(queue.render_result(db, game_id, approved, "stale", True))
            self.assertTrue(queue.render_result(db, game_id, approved, job_id, False))
            self.assertFalse(queue.render_result(db, game_id, approved, job_id, True))
        listing = self.listing()
        self.assertEqual(listing["pending_sha256"], approved)
        self.assertIsNone(listing["approved_sha256"])
        self.assertIsNone(listing["listed_sha256"])
        self.assertEqual(listing["render_status"], "failed")

    def test_pb8_purge_is_a_pending_request_and_never_deletes_original(self):
        fields = self.form(self.admin)
        self.assertEqual(self.decide("purge", fields, client=self.admin, retention_reason="Fixture request").status_code, 302)
        self.assertEqual(self.listing()["state"], "blocked")
        events = self.db("SELECT kind,release_digest FROM publication_outbox WHERE kind='purge'")
        self.assertEqual(events, [{"kind": "purge", "release_digest": fields["release_digest"]}])
        self.assertEqual(self.mod.get("/games/publication-fixture").status_code, 200)

    def test_pb2_readiness_needs_the_publication_receipt_even_with_later_versions(self):
        self.assertEqual(self.anon.get("/health/ready").status_code, 200)
        self.db("INSERT INTO schema_migrations VALUES (99,'fixture_future','t')")
        self.assertEqual(self.anon.get("/health/ready").status_code, 200)
        self.db("DELETE FROM schema_migrations WHERE version=22")
        self.assertEqual(self.anon.get("/health/ready").status_code, 503)

    def test_pb4_cover_arrival_changes_review_and_binds_derivative(self):
        from io import BytesIO

        from PIL import Image

        from app.routes.dashboard import _store_thumbnail
        from app.services.publication_inventory import digest

        blank = self.form()
        self.assertEqual(blank["card_image_sha256"], "")
        buffer = BytesIO()
        Image.new("RGB", (32, 18), "#183ca0").save(buffer, "PNG")
        key = _store_thumbnail(self.game["public_id"], buffer.getvalue(), ".png")
        self.db("UPDATE games SET thumbnail_path=? WHERE id=?", (key, self.game["id"]))
        self.assertEqual(self.decide("approve", blank, no_picture="1").status_code, 409)
        new = self.form()
        row = self.db("SELECT picture_bytes FROM publication_revisions WHERE card_image_sha256=?",
                      (new["card_image_sha256"],))[0]
        self.assertEqual(digest(row["picture_bytes"]), new["card_image_sha256"])
        self.assertEqual(self.decide("approve", new).status_code, 302)

    def test_pb6_trust_and_creator_controls_are_audited_and_admin_only(self):
        self.app.config["PUBLICATION_OWNER_ID"] = self.admin_user["id"]
        for action in ("grant_trust", "revoke_trust", "revoke_card"):
            self.assertEqual(self.decide(action).status_code, 403)
        self.assertEqual(self.decide("grant_trust", client=self.admin).status_code, 302)
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        self.assertEqual(self.decide("revoke_card", client=self.admin).status_code, 302)
        self.assertEqual(self.decide("revoke_trust", client=self.admin).status_code, 302)
        self.assertIsNone(self.listing()["approved_sha256"])
        self.assertEqual(self.decide("approve", no_picture="1").status_code, 422)
        actions = self.db("SELECT action FROM audit_events WHERE action IN "
                          "('publication.grant_trust','publication.revoke_trust','publication.revoke_card')")
        self.assertEqual(len(actions), 3)

    def test_pb5_content_extraction_cannot_be_enabled_by_configuration(self):
        from unittest.mock import patch

        from app.services.publication_inventory import CONTENT_EXTRACTION_ENABLED, empty_terms

        self.assertIs(CONTENT_EXTRACTION_ENABLED, False)
        self.app.config["CONTENT_EXTRACTION_ENABLED"] = True
        self.app.extensions["publication_term_policy"] = (set(), set())
        with patch("app.services.publication_inventory.ContentTerms", side_effect=AssertionError("extraction ran")):
            review = self.mod.get(self.path)
            self.assertNotIn(b"Search terms", review.data)
            self.assertEqual(self.decide("approve", no_picture="1").status_code, 302)
        row = self.db("SELECT terms_bytes FROM publication_revisions")[0]
        self.assertEqual(row["terms_bytes"], empty_terms(self.game["id"]))
