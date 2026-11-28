"""Creator-confirmed deletion against isolated SQLite and storage fixtures."""
import hashlib
import contextlib
import io
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class DeleteGameTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def delete_url(self, game):
        return f"/dashboard/games/{game['id']}/delete"

    def root(self, game):
        return self.fx.config.STORAGE / "games" / game["public_id"]

    def test_only_owner_with_csrf_and_exact_current_title_can_delete(self):
        game = self.fx.create_game(title="Original creator work")
        root = self.root(game)
        original = (root / "v1" / "index.html").read_bytes()
        moderator = self.fx.login("moderator")
        admin = self.fx.login("operator")
        self.assertEqual(self.fx.anon.get(self.delete_url(game)).status_code, 302)
        for client in (moderator, admin):
            self.assertEqual(client.get(self.delete_url(game)).status_code, 404)
            self.assertEqual(self.fx.post(client, self.delete_url(game), {
                "confirm_title": game["title"]
            }).status_code, 404)
        self.assertEqual(self.fx.owner.get(self.delete_url(game)).status_code, 200)
        self.assertEqual(self.fx.owner.post(self.delete_url(game), data={
            "confirm_title": game["title"]
        }).status_code, 400)
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": "Original creator work "
        }).status_code, 302)
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])
        self.assertEqual((root / "v1" / "index.html").read_bytes(), original)

        response = self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("/dashboard/games", response.location)
        with self.fx.db() as db:
            self.assertIsNone(self.fx.fetchone(db, "SELECT id FROM games WHERE id=?", (game["id"],)))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_versions WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit_events WHERE action='game.delete' AND entity_id=?", (str(game["id"]),)).fetchone()[0], 1)
            tombstone = self.fx.fetchone(db, "SELECT * FROM game_delete_tombstones WHERE game_id=?", (game["id"],))
            self.assertEqual(tombstone["slug_sha256"], hashlib.sha256(game["slug"].encode()).hexdigest())
            self.assertEqual(tombstone["storage_cleanup"], "complete")
        self.assertFalse(root.exists())
        self.assertEqual(self.fx.anon.get(f"/games/{game['slug']}").status_code, 404)
        self.assertEqual(self.fx.anon.get(f"/games/{game['slug']}/play").status_code, 404)
        self.assertEqual(self.fx.anon.get(f"/download/{game['slug']}.html").status_code, 404)

    def test_deletes_all_own_versions_and_thumbnail_but_no_other_game_or_report(self):
        game = self.fx.create_game(title="Delete all versions")
        other = self.fx.create_game(title="Keep another game")
        other_file = self.root(other) / "v1" / "index.html"
        other_digest = hashlib.sha256(other_file.read_bytes()).hexdigest()
        edit = f"/dashboard/games/{game['id']}/edit"
        self.assertEqual(self.fx.post(self.fx.owner, edit, {
            "action": "replace_code", "ingest_path": "paste", "html": fixtures.HTML + "<!--v2-->",
            "ownership_attested": "1"
        }).status_code, 302)
        thumb = self.root(game) / "cover.png"
        thumb.write_bytes(b"synthetic cover bytes")
        state_dir = self.fx.config.STORAGE / "logs" / "automatic-screenshots"
        state_dir.mkdir(parents=True, exist_ok=True)
        state = state_dir / f"{game['public_id']}-v2.json"
        state.write_text('{"state":"queued"}')
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE games SET thumbnail_path=? WHERE id=?",
                            (f"games/{game['public_id']}/cover.png", game["id"]))
            self.fx.execute(db, "INSERT INTO reports(game_id,reason,created_at) VALUES (?,?,?)",
                            (game["id"], "Fixture report", "2026-09-26T00:00:00Z"))
            report_id = db.execute("SELECT MAX(id) FROM reports").fetchone()[0]

        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 302)
        self.assertFalse(self.root(game).exists())
        self.assertFalse(state.exists())
        with self.fx.db() as db:
            report = self.fx.fetchone(db, "SELECT game_id,deleted_game_id FROM reports WHERE id=?", (report_id,))
            self.assertIsNone(report["game_id"])
            self.assertEqual(report["deleted_game_id"], game["id"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_versions WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games WHERE id=?", (other["id"],)).fetchone()[0], 1)
        self.assertEqual(hashlib.sha256(other_file.read_bytes()).hexdigest(), other_digest)
        admin = self.fx.login("operator")
        self.assertIn(f"#{game['id']}", admin.get("/admin/reports").get_data(as_text=True))

    def test_remixes_block_parent_delete_and_child_delete_updates_count(self):
        parent = self.fx.create_game(title="Parent creation")
        self.assertEqual(self.fx.post(self.fx.owner, f"/dashboard/games/{parent['id']}/remix-from").status_code, 302)
        with self.fx.db() as db:
            child = dict(self.fx.fetchone(db, "SELECT * FROM games WHERE parent_game_id=?", (parent["id"],)))
        self.assertEqual(self.fx.owner.get(self.delete_url(parent)).status_code, 200)
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(parent), {
            "confirm_title": parent["title"]
        }).status_code, 409)
        self.assertTrue(self.root(parent).exists())
        self.assertTrue(self.root(child).exists())
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(child), {
            "confirm_title": child["title"]
        }).status_code, 302)
        self.assertEqual(self.fx.game(parent["id"])["remix_count"], 0)
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(parent), {
            "confirm_title": parent["title"]
        }).status_code, 302)

    def test_terminal_record_blocks_deletion(self):
        game = self.fx.create_game(title="Terminal bound game")
        with self.fx.db() as db:
            self.fx.execute(db, """INSERT INTO sandbox_runs
                (run_id,owner_id,game_id,user_subject,status,allowed_scopes_json,
                 launch_kid,launch_jti_hash,launch_issued_at,launch_expires_at,
                 max_expires_at,created_at,updated_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("delete-fixture-run", game["owner_id"], game["id"], "delete-fixture-user",
                 "stopped", "[]", "fixture", "a" * 64, "2026-09-26T00:00:00Z",
                 "2026-09-26T01:00:00Z", "2026-09-26T02:00:00Z",
                 "2026-09-26T00:00:00Z", "2026-09-26T00:00:00Z"))
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 409)
        self.assertTrue(self.root(game).exists())
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])

    def test_unsafe_storage_blocks_deletion(self):
        game = self.fx.create_game(title="Protected storage")
        other = self.fx.create_game(title="Other storage")
        source = self.root(other) / "v1" / "index.html"
        link = self.root(game) / "not-owned.html"
        link.symlink_to(source)
        page = self.fx.owner.get(self.delete_url(game)).get_data(as_text=True)
        self.assertIn("delete-game-panel", page)
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 409)
        self.assertTrue(link.is_symlink())
        self.assertTrue(source.exists())
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])

    def test_reference_to_another_games_file_blocks_deletion(self):
        game = self.fx.create_game(title="Path check target")
        other = self.fx.create_game(title="Path check neighbor")
        neighbor_file = self.root(other) / "v1" / "index.html"
        neighbor_hash = hashlib.sha256(neighbor_file.read_bytes()).hexdigest()
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET html_path=? WHERE game_id=?",
                            (str(neighbor_file), game["id"]))
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 409)
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])
        self.assertEqual(hashlib.sha256(neighbor_file.read_bytes()).hexdigest(), neighbor_hash)

    def test_missing_hosted_original_blocks_deletion(self):
        game = self.fx.create_game(title="Missing original fixture")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET html_path=NULL WHERE game_id=?",
                            (game["id"],))
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 409)
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])
        self.assertTrue(self.root(game).exists())

    def test_permanent_delete_removes_ratings_tags_totals_and_plays(self):
        game = self.fx.create_game(title="Rated creation to delete")
        other = self.fx.create_game(title="Rated creation to keep")
        now = "2026-10-07T12:00:00Z"
        with self.fx.db() as db:
            for row, user_id in ((game, self.fx.ids["moderator"]), (other, self.fx.ids["operator"])):
                version_id = self.fx.fetchone(db, "SELECT id FROM game_versions WHERE game_id=?", (row["id"],))["id"]
                self.fx.execute(db, """INSERT INTO game_plays
                    (user_id,game_id,version_id,first_played_at,last_played_at) VALUES (?,?,?,?,?)""",
                    (user_id, row["id"], version_id, now, now))
                cursor = self.fx.execute(db, """INSERT INTO game_ratings
                    (game_id,user_id,version_id,recommend,age_band,comment,comment_lang,comment_status,
                     status,creator_reply,created_at,updated_at)
                    VALUES (?,?,?,1,'5-7','Clear on the board.','en','visible','active','',?,?)""",
                    (row["id"], user_id, version_id, now, now))
                self.fx.execute(db, "INSERT INTO game_rating_tags(rating_id,tag) VALUES (?,?)",
                                (cursor.lastrowid, "pupils_loved"))
                self.fx.execute(db, """INSERT INTO game_rating_totals
                    (game_id,rating_count,recommend_count,updated_at) VALUES (?,?,?,?)""",
                    (row["id"], 1, 1, now))
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 302)
        with self.fx.db() as db:
            for table in ("game_plays", "game_ratings", "game_rating_totals"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_rating_tags").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_ratings WHERE game_id=?", (other["id"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_plays WHERE game_id=?", (other["id"],)).fetchone()[0], 1)

    def test_title_changed_after_confirmation_page_requires_new_exact_title(self):
        game = self.fx.create_game(title="Old visible title")
        self.assertEqual(self.fx.owner.get(self.delete_url(game)).status_code, 200)
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE games SET title=? WHERE id=?",
                            ("New visible title", game["id"]))
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": "Old visible title"
        }).status_code, 302)
        self.assertTrue(self.root(game).exists())
        self.assertEqual(self.fx.game(game["id"])["title"], "New visible title")
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": "New visible title"
        }).status_code, 302)
        self.assertFalse(self.root(game).exists())

    def test_edit_page_exposes_delete_for_published_and_archived_games(self):
        game = self.fx.create_game(title="Visible delete control")
        edit = f"/dashboard/games/{game['id']}/edit"
        for status in ("published", "archived"):
            with self.subTest(status=status):
                with self.fx.db() as db:
                    self.fx.execute(db, "UPDATE games SET status=? WHERE id=?", (status, game["id"]))
                page = self.fx.owner.get(edit).get_data(as_text=True)
                self.assertIn('id="delete-game-request"', page)
                self.assertIn(f'action="{self.delete_url(game)}"', page)
                self.assertIn('form="delete-game-request"', page)
                self.assertIn("Delete game permanently", page)
                confirmation = self.fx.owner.get(self.delete_url(game))
                self.assertEqual(confirmation.status_code, 200)
                self.assertIn('name="confirm_title"', confirmation.get_data(as_text=True))

    def test_database_failure_preserves_original_directory_and_row(self):
        from app.routes import dashboard

        game = self.fx.create_game(title="Rollback fixture")
        original = (self.root(game) / "v1" / "index.html").read_bytes()
        with mock.patch.object(dashboard, "audit", side_effect=RuntimeError("synthetic DB failure")):
            response = self.fx.post(self.fx.owner, self.delete_url(game), {
                "confirm_title": game["title"]
            })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])
        self.assertEqual((self.root(game) / "v1" / "index.html").read_bytes(), original)

    def test_post_commit_purge_failure_warns_and_retains_private_retry_tree(self):
        from app.routes import dashboard

        game = self.fx.create_game(title="Pending cleanup fixture")
        with mock.patch.object(dashboard.shutil, "rmtree", side_effect=OSError("synthetic cleanup failure")):
            response = self.fx.post(self.fx.owner, self.delete_url(game), {
                "confirm_title": game["title"]
            })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.root(game).exists())
        with self.fx.db() as db:
            self.assertIsNone(self.fx.fetchone(db, "SELECT id FROM games WHERE id=?", (game["id"],)))
        pending = self.root(game).parent / ".pending-deletion"
        self.assertEqual(len(list(pending.glob(game["public_id"] + "-*"))), 1)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT storage_cleanup FROM game_delete_tombstones WHERE game_id=?",
                                         (game["id"],))["storage_cleanup"], "pending")
        listing = self.fx.owner.get(response.location).get_data(as_text=True)
        self.assertIn("file cleanup needs operator attention", listing.lower())
        from app.db import get_db
        from app.services.automatic_screenshots import worker_lock
        with self.fx.app.app_context(), worker_lock(), get_db() as db:
            dashboard._finish_pending_game_deletion(db, game["public_id"])
        self.assertEqual(list(pending.glob(game["public_id"] + "-*")), [])
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT storage_cleanup FROM game_delete_tombstones WHERE game_id=?",
                                         (game["id"],))["storage_cleanup"], "complete")

    def test_external_creation_without_local_files_can_be_deleted(self):
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "External creation fixture", "ingest_path": "external",
            "external_url": "https://example.com/game", "runtime_type": "external_launch",
            "creation_type": "game", "learning_objective": "Practice words.",
            "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1",
        })
        self.assertEqual(response.status_code, 302)
        game = self.fx.game(int(response.location.split("/")[-2]))
        self.assertFalse(self.root(game).exists())
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 302)
        self.assertEqual(self.fx.anon.get(f"/games/{game['slug']}").status_code, 404)

    def test_games_kind_symlink_cannot_delete_another_storage_tree(self):
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "Aliased storage fixture", "ingest_path": "external",
            "external_url": "https://example.com/aliased", "runtime_type": "external_launch",
            "creation_type": "game", "learning_objective": "Practice words.",
            "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1",
        })
        self.assertEqual(response.status_code, 302)
        game = self.fx.game(int(response.location.split("/")[-2]))
        storage = self.fx.config.STORAGE
        foreign = storage / "sources" / game["public_id"]
        foreign.mkdir(parents=True)
        canary = foreign / "keep.txt"
        canary.write_bytes(b"another storage tree")
        games = storage / "games"
        games.rmdir()
        games.symlink_to(storage / "sources", target_is_directory=True)
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
            "confirm_title": game["title"]
        }).status_code, 409)
        self.assertEqual(canary.read_bytes(), b"another storage tree")
        self.assertEqual(self.fx.game(game["id"])["title"], game["title"])

    def test_deleted_share_slug_is_never_assigned_to_a_new_game(self):
        former = self.fx.create_game(title="Keep old shared link dead")
        self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(former), {
            "confirm_title": former["title"]
        }).status_code, 302)
        replacement = self.fx.create_game(title="Keep old shared link dead")
        self.assertNotEqual(replacement["slug"], former["slug"])
        self.assertEqual(self.fx.anon.get(f"/games/{former['slug']}").status_code, 404)
        self.assertEqual(self.fx.anon.get(f"/games/{replacement['slug']}").status_code, 200)

    def test_operator_retry_is_dry_run_and_requires_exact_deleted_identity(self):
        from app.routes import dashboard
        from scripts import retry_game_delete_cleanup as retry

        game = self.fx.create_game(title="Operator retry fixture")
        with mock.patch.object(dashboard.shutil, "rmtree", side_effect=OSError("synthetic cleanup failure")):
            self.assertEqual(self.fx.post(self.fx.owner, self.delete_url(game), {
                "confirm_title": game["title"]
            }).status_code, 302)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(retry.main(["--game-id", str(game["id"]),
                                         "--public-id", game["public_id"]]), 0)
        self.assertIn('"storageCleanup": "pending"', output.getvalue())
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT storage_cleanup FROM game_delete_tombstones WHERE game_id=?",
                                         (game["id"],))["storage_cleanup"], "pending")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(retry.main(["--game-id", str(game["id"] + 1),
                                         "--public-id", game["public_id"], "--apply"]), 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(retry.main(["--game-id", str(game["id"]),
                                         "--public-id", game["public_id"], "--apply"]), 0)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT storage_cleanup FROM game_delete_tombstones WHERE game_id=?",
                                         (game["id"],))["storage_cleanup"], "complete")

    def test_additive_delete_migration_preserves_existing_report_rows(self):
        from app.migrations import _m013_game_delete_tombstones

        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE reports(id INTEGER PRIMARY KEY, game_id INTEGER, reason TEXT)")
            db.execute("INSERT INTO reports(id,game_id,reason) VALUES (7,42,'Preserve report')")
            _m013_game_delete_tombstones(db)
            _m013_game_delete_tombstones(db)
            row = db.execute("SELECT id,game_id,deleted_game_id,reason FROM reports WHERE id=7").fetchone()
            self.assertEqual(row, (7, 42, None, "Preserve report"))
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("game_delete_tombstones", names)


if __name__ == "__main__":
    unittest.main()
