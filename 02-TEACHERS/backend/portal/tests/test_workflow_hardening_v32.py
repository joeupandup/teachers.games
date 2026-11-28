"""Focused regressions for the v3.2 operational workflow hardening."""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _fresh_env(tmpdir):
    values = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "workflow.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "workflow-test-secret-key-long-enough!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "1",
        "SMTP_HOST": "smtp.test.local",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_FROM": "noreply@test.local",
        "SMTP_REQUIRE_STARTTLS": "1",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "RATE_WINDOW_SECONDS": "900",
        "RATE_LOGIN_PER_IP": "100",
        "RATE_REGISTER_PER_IP": "100",
        "RATE_RESET_PER_IP": "100",
        "RATE_RESEND_PER_IP": "100",
        "RESEND_COOLDOWN_SECONDS": "0",
        "TRUST_PROXY": "0",
        "CBG_SKIP_DOTENV": "1",
        "TERMS_VERSION": "workflow-terms-v1",
    }
    os.environ.update(values)
    for module in list(sys.modules):
        if module == "app" or module.startswith("app."):
            del sys.modules[module]


class WorkflowHardeningV32(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        return client.post(path, data=payload, **kwargs)

    def _create_user(self, username, role="teacher"):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    username,
                    f"{username}@example.com",
                    hash_password("SecurePass!23"),
                    username,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login(self, username, password="SecurePass!23", client=None):
        client = client or self.client
        response = self._post(
            "/login",
            {"login": username, "password": password},
            client=client,
        )
        response.close()
        return client

    def _licence_id(self):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]

    def _create_game(self, client, title, action="draft", attested=False):
        payload = {
            "title": title,
            "ingest_path": "paste",
            "html": "<!DOCTYPE html><html><body><button>Play</button></body></html>",
            "licence_id": str(self._licence_id()),
            "action": action,
        }
        if attested:
            payload["ownership_attested"] = "1"
        return self._post(
            "/dashboard/games/new",
            payload,
            client=client,
            content_type="multipart/form-data",
        )

    @staticmethod
    def _browser_zip(files):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return data.getvalue()

    def test_html_and_zip_ui_with_server_side_mode_enforcement(self):
        self._create_user("packageuser")
        client = self._login("packageuser")
        page = client.get("/dashboard/games/new")
        self.assertEqual(page.status_code, 200)
        body = page.get_data(as_text=True)
        page.close()
        self.assertIn('name="ingest_path" value="paste"', body)
        self.assertIn('name="ingest_path" value="static_zip"', body)
        self.assertIn('name="package"', body)
        self.assertNotIn('value="source_project"', body)

        for index, mode in enumerate(("source_project", "unknown"), start=1):
            payload = {
                "title": f"Rejected Package {index}",
                "ingest_path": mode,
                "html": "<html><body>valid browser HTML</body></html>",
                "licence_id": str(self._licence_id()),
                "action": "draft",
            }
            response = self._post(
                "/dashboard/games/new",
                payload,
                client=client,
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Choose a folder, a ZIP, pasted code, or an external creation URL", response.data)
            response.close()

        malformed = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Package 3",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (io.BytesIO(b"PK\x03\x04not-a-real-zip"), "game.zip"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(malformed.status_code, 200)
        self.assertIn(b"Not a valid ZIP archive", malformed.data)
        malformed.close()

        valid_zip = self._browser_zip({
            "index.html": "<!doctype html><html></html>",
        })
        mixed = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Package 4",
                "ingest_path": "static_zip",
                "html": "<!doctype html><html>must not be ignored</html>",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (io.BytesIO(valid_zip), "game.zip"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(mixed.status_code, 200)
        self.assertIn(b"not both", mixed.data)
        mixed.close()

        missing = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Package 5",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(missing.status_code, 200)
        self.assertIn(b"Choose a browser-ready .zip", missing.data)
        missing.close()

        wrong_extension = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Package 6",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (io.BytesIO(valid_zip), "game.tar"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(wrong_extension.status_code, 200)
        self.assertIn(b"uploaded as a .zip", wrong_extension.data)
        wrong_extension.close()

        from app.db import fetchone, get_db
        with get_db() as db:
            self.assertIsNone(
                fetchone(db, "SELECT id FROM games WHERE title LIKE 'Rejected Package%'")
            )

    def test_browser_ready_zip_publish_play_download_and_user_preservation(self):
        first = self._create_user("zipcreator")
        second = self._create_user("preservedpeer")
        client = self._login("zipcreator")
        archive_bytes = self._browser_zip({
            "dist/index.html": (
                "<!doctype html><html><head><link rel='stylesheet' href='assets/game.css'>"
                "<script src='https://cdn.example/game.js'></script></head>"
                "<body id='zip-game'><img src='assets/card.png'></body></html>"
            ),
            "dist/assets/game.css": (
                "@import url('https://cdn.example/theme.css'); body{color:navy}"
            ),
            "dist/assets/card.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 20,
            "dist/shared.js": "window.sharedVersion=1",
        })
        response = self._post(
            "/dashboard/games/new",
            {
                "title": "Browser Package",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
                "action": "publish",
                "package": (io.BytesIO(archive_bytes), "browser-game.zip"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        self.assertLess(len(response.headers.get("Set-Cookie", "")), 4096)
        redirect_target = response.headers["Location"]
        response.close()
        warning_page = client.get(redirect_target)
        self.assertIn(b"Remote HTTPS dependencies detected", warning_page.data)
        self.assertEqual(warning_page.data.count(b"Remote HTTPS dependencies detected"), 1)
        warning_page.close()

        from app.db import fetchall, fetchone, get_db
        from app.storage_paths import resolve_storage_path
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug = ?", ("browser-package",))
            version = fetchone(db, "SELECT * FROM game_versions WHERE game_id = ?", (game["id"],))
            users_before_restart = fetchall(db, "SELECT id, username FROM users ORDER BY id")
        self.assertEqual(game["ingest_path"], "static_zip")
        self.assertEqual(version["playable_entry"], "index.html")
        self.assertEqual(version["file_count"], 4)
        v1_html_path = resolve_storage_path(version["html_path"])
        v1_source_path = resolve_storage_path(version["source_zip_path"])
        v1_html_bytes = v1_html_path.read_bytes()
        self.assertTrue(v1_html_path.is_file())
        self.assertTrue(v1_source_path.is_file())
        self.assertEqual(v1_source_path.read_bytes(), archive_bytes)

        frame = self.app.test_client().get("/play-frame/browser-package")
        self.assertEqual(frame.status_code, 200)
        self.assertIn(b"zip-game", frame.data)
        self.assertIn("script-src 'unsafe-inline' 'self' https:", frame.headers["Content-Security-Policy"])
        frame.close()
        asset = self.app.test_client().get("/game-asset/browser-package/assets/game.css")
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"color:navy", asset.data)
        self.assertEqual(asset.headers.get("Cross-Origin-Resource-Policy"), "cross-origin")
        self.assertEqual(asset.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(asset.headers.get("Cache-Control"), "no-store")
        asset.close()
        visitor = self.app.test_client().get("/download/browser-package.zip")
        self.assertEqual(visitor.status_code, 302, "downloading needs a free account")
        visitor.close()
        downloaded = client.get("/download/browser-package.zip")
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.data, archive_bytes)
        downloaded.close()
        source_page = client.get("/games/browser-package/source")
        self.assertEqual(source_page.status_code, 200)
        self.assertIn(b"Entry HTML only", source_page.data)
        self.assertIn(b"Download complete package", source_page.data)
        self.assertNotIn(b"Copy full code", source_page.data)
        source_page.close()

        replacement_bytes = self._browser_zip({
            "index.html": (
                "<!doctype html><html><script src='shared.js'></script>"
                "<body id='zip-version-two'></body></html>"
            ),
            "game.js": "window.version=2",
            "shared.js": "window.sharedVersion=2",
        })
        replaced = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "replace_code",
                "ingest_path": "static_zip",
                "changelog": "ZIP version two",
                "ownership_attested": "1",
                "package": (io.BytesIO(replacement_bytes), "version-two.zip"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(replaced.status_code, 302)
        replaced.close()
        updated_frame = self.app.test_client().get("/play-frame/browser-package")
        self.assertIn(b"zip-version-two", updated_frame.data)
        updated_frame.close()
        updated_shared = self.app.test_client().get(
            "/game-asset/browser-package/shared.js"
        )
        self.assertIn(b"sharedVersion=2", updated_shared.data)
        self.assertEqual(updated_shared.headers.get("Cache-Control"), "no-store")
        updated_shared.close()
        with get_db() as db:
            updated_game = fetchone(db, "SELECT current_version, ingest_path FROM games WHERE id = ?", (game["id"],))
            version_count = fetchone(db, "SELECT COUNT(*) AS c FROM game_versions WHERE game_id = ?", (game["id"],))["c"]
            version_rows = fetchall(
                db,
                "SELECT * FROM game_versions WHERE game_id = ? ORDER BY version_number",
                (game["id"],),
            )
        self.assertEqual(updated_game["current_version"], 2)
        self.assertEqual(updated_game["ingest_path"], "static_zip")
        self.assertEqual(version_count, 2)
        self.assertEqual(resolve_storage_path(version_rows[0]["html_path"]).read_bytes(), v1_html_bytes)
        self.assertEqual(resolve_storage_path(version_rows[0]["source_zip_path"]).read_bytes(), archive_bytes)
        self.assertEqual(resolve_storage_path(version_rows[1]["source_zip_path"]).read_bytes(), replacement_bytes)

        rolled_back = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {"action": "rollback", "version_number": "1"},
            client=client,
        )
        self.assertEqual(rolled_back.status_code, 302)
        rolled_back.close()
        rollback_frame = self.app.test_client().get("/play-frame/browser-package")
        self.assertIn(b"zip-game", rollback_frame.data)
        rollback_frame.close()
        rollback_shared = self.app.test_client().get(
            "/game-asset/browser-package/shared.js"
        )
        self.assertIn(b"sharedVersion=1", rollback_shared.data)
        rollback_shared.close()
        rollback_download = client.get("/download/browser-package.zip")
        self.assertEqual(rollback_download.data, archive_bytes)
        rollback_download.close()

        third_bytes = self._browser_zip({
            "index.html": "<!doctype html><html><script src='shared.js'></script></html>",
            "shared.js": "window.sharedVersion=3",
        })
        third_payload = {
            "action": "replace_code",
            "ingest_path": "static_zip",
            "changelog": "Retry-safe version three",
            "ownership_attested": "1",
            "package": (io.BytesIO(third_bytes), "version-three.zip"),
        }
        with mock.patch(
            "app.routes.dashboard._insert_version_row",
            side_effect=RuntimeError("injected version-row failure"),
        ):
            with self.assertLogs(self.app.logger, level="ERROR"):
                failed_version = self._post(
                    f"/dashboard/games/{game['id']}/edit",
                    third_payload,
                    client=client,
                    content_type="multipart/form-data",
                )
        self.assertEqual(failed_version.status_code, 500)
        failed_version.close()
        from app import config
        version_three_dir = Path(config.STORAGE) / "games" / game["public_id"] / "v3"
        self.assertFalse(version_three_dir.exists())
        with get_db() as db:
            after_failure = fetchone(
                db,
                "SELECT current_version FROM games WHERE id = ?",
                (game["id"],),
            )
            after_failure_count = fetchone(
                db,
                "SELECT COUNT(*) AS c FROM game_versions WHERE game_id = ?",
                (game["id"],),
            )["c"]
        self.assertEqual(after_failure["current_version"], 1)
        self.assertEqual(after_failure_count, 2)

        version_three_dir.mkdir(parents=True)
        sentinel = version_three_dir / "pre-existing-sentinel.txt"
        sentinel.write_text("must survive", encoding="utf-8")
        with self.assertLogs(self.app.logger, level="ERROR"):
            occupied = self._post(
                f"/dashboard/games/{game['id']}/edit",
                {
                    **{key: value for key, value in third_payload.items() if key != "package"},
                    "package": (io.BytesIO(third_bytes), "version-three.zip"),
                },
                client=client,
                content_type="multipart/form-data",
            )
        self.assertEqual(occupied.status_code, 500)
        occupied.close()
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "must survive")
        sentinel.unlink()
        version_three_dir.rmdir()

        # Recovery evidence must exist before the staged directory becomes vN.
        # A handled install failure removes both exact marker-only state and the
        # temporary directory without touching any unmarked path.
        from app.routes import dashboard as dashboard_routes
        from app.services.game_validate import validate_zip_bytes
        install_observation = {"marker_before_rename": False}
        real_path_replace = Path.replace

        def _fail_final_install(path, target):
            if path.name.startswith(".v90-") and Path(target).name == "v90":
                install_observation["marker_before_rename"] = (
                    dashboard_routes._pending_marker_path(
                        game["public_id"], 90
                    ).is_file()
                )
                raise OSError("injected final install failure")
            return real_path_replace(path, target)

        direct_form = {"ingest_path": "static_zip", "html": ""}
        direct_validation = validate_zip_bytes(third_bytes, mode="static_zip")
        with mock.patch.object(Path, "replace", autospec=True, side_effect=_fail_final_install):
            with self.assertRaises(OSError):
                dashboard_routes._store_version_files(
                    game["public_id"],
                    90,
                    direct_form,
                    third_bytes,
                    direct_validation,
                )
        self.assertTrue(install_observation["marker_before_rename"])
        self.assertFalse(
            dashboard_routes._pending_marker_path(game["public_id"], 90).exists()
        )
        self.assertFalse(version_three_dir.parent.joinpath("v90").exists())

        # A failed delete must retain its marker so an operator or exact retry
        # can still identify the app-owned directory; successful cleanup then
        # removes both.
        cleanup_fingerprint = {"mode": "static_zip", "sha256": "0" * 64}
        cleanup_dir = version_three_dir.parent / "v91"
        cleanup_dir.mkdir()
        dashboard_routes._write_pending_marker(
            game["public_id"], 91, cleanup_fingerprint
        )
        cleanup_marker = dashboard_routes._pending_marker_path(game["public_id"], 91)
        with mock.patch.object(
            dashboard_routes.shutil,
            "rmtree",
            side_effect=OSError("injected cleanup failure"),
        ):
            self.assertFalse(
                dashboard_routes._remove_uncommitted_version(
                    game["public_id"], 91, cleanup_fingerprint
                )
            )
        self.assertTrue(cleanup_dir.is_dir())
        self.assertTrue(cleanup_marker.is_file())
        self.assertTrue(
            dashboard_routes._remove_uncommitted_version(
                game["public_id"], 91, cleanup_fingerprint
            )
        )
        self.assertFalse(cleanup_dir.exists())
        self.assertFalse(cleanup_marker.exists())

        # Simulate the MariaDB lost-ack case: COMMIT persists, then the client
        # receives an exception. The app must retain the immutable bytes and an
        # exact retry must reconcile the marked version rather than create v4.
        real_route_get_db = dashboard_routes.get_db

        class _CommitThenRaise:
            def __init__(self, raw):
                self.raw = raw

            def __getattr__(self, name):
                return getattr(self.raw, name)

            def commit(self):
                self.raw.commit()
                raise RuntimeError("injected lost commit acknowledgement")

        class _CommitThenRaiseContext:
            def __enter__(self):
                self.context = real_route_get_db()
                self.raw = self.context.__enter__()
                return _CommitThenRaise(self.raw)

            def __exit__(self, exc_type, exc, traceback):
                return self.context.__exit__(exc_type, exc, traceback)

        ambiguous_payload = {
            **{key: value for key, value in third_payload.items() if key != "package"},
            "package": (io.BytesIO(third_bytes), "version-three.zip"),
        }
        with mock.patch.object(
            dashboard_routes, "get_db", side_effect=lambda: _CommitThenRaiseContext()
        ):
            with self.assertLogs(self.app.logger, level="ERROR"):
                ambiguous = self._post(
                    f"/dashboard/games/{game['id']}/edit",
                    ambiguous_payload,
                    client=client,
                    content_type="multipart/form-data",
                )
        self.assertEqual(ambiguous.status_code, 500)
        ambiguous.close()
        self.assertTrue(version_three_dir.is_dir())
        pending_marker = version_three_dir.parent / ".v3.pending.json"
        self.assertTrue(pending_marker.is_file())
        with get_db() as db:
            ambiguous_state = fetchone(
                db,
                "SELECT current_version FROM games WHERE id = ?",
                (game["id"],),
            )
            ambiguous_count = fetchone(
                db,
                "SELECT COUNT(*) AS c FROM game_versions WHERE game_id = ?",
                (game["id"],),
            )["c"]
        self.assertEqual(ambiguous_state["current_version"], 3)
        self.assertEqual(ambiguous_count, 3)
        self.assertEqual((version_three_dir / "source.zip").read_bytes(), third_bytes)

        # Retry reconciliation must also verify the playable entry, not merely
        # the retained source archive. Missing playback bytes cannot be reported
        # as a successful exact retry.
        version_three_entry = version_three_dir / "index.html"
        held_entry = version_three_dir / ".index-held-for-test"
        version_three_entry.replace(held_entry)
        try:
            with get_db() as db:
                committed_game = fetchone(
                    db, "SELECT * FROM games WHERE id = ?", (game["id"],)
                )
                committed_version = fetchone(
                    db,
                    "SELECT * FROM game_versions WHERE game_id = ? AND version_number = 3",
                    (game["id"],),
                )
            self.assertFalse(
                dashboard_routes._committed_retry_matches(
                    committed_game,
                    committed_version,
                    dashboard_routes._version_fingerprint(direct_form, third_bytes),
                )
            )
        finally:
            held_entry.replace(version_three_entry)

        retried = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                **{key: value for key, value in third_payload.items() if key != "package"},
                "package": (io.BytesIO(third_bytes), "version-three.zip"),
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(retried.status_code, 302)
        retried.close()
        self.assertFalse(pending_marker.exists())
        with get_db() as db:
            retry_state = fetchone(
                db,
                "SELECT current_version, ingest_path FROM games WHERE id = ?",
                (game["id"],),
            )
            retry_count = fetchone(
                db,
                "SELECT COUNT(*) AS c FROM game_versions WHERE game_id = ?",
                (game["id"],),
            )["c"]
        self.assertEqual(retry_state["current_version"], 3)
        self.assertEqual(retry_state["ingest_path"], "static_zip")
        self.assertEqual(retry_count, 3)

        html_version = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": "<!doctype html><html><body id='html-version-four'></body></html>",
                "changelog": "Single HTML version four",
                "ownership_attested": "1",
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(html_version.status_code, 302)
        html_version.close()
        with get_db() as db:
            html_state = fetchone(
                db,
                "SELECT current_version, ingest_path FROM games WHERE id = ?",
                (game["id"],),
            )
        self.assertEqual((html_state["current_version"], html_state["ingest_path"]), (4, "paste"))

        rollback_to_zip = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {"action": "rollback", "version_number": "3"},
            client=client,
        )
        self.assertEqual(rollback_to_zip.status_code, 302)
        rollback_to_zip.close()
        with get_db() as db:
            zip_state = fetchone(
                db,
                "SELECT current_version, ingest_path FROM games WHERE id = ?",
                (game["id"],),
            )
        self.assertEqual((zip_state["current_version"], zip_state["ingest_path"]), (3, "static_zip"))

        remix_client = self.app.test_client()
        self._login("preservedpeer", client=remix_client)
        remixed = self._post(
            f"/dashboard/games/{game['id']}/remix-from",
            client=remix_client,
        )
        self.assertEqual(remixed.status_code, 302)
        remixed.close()
        with get_db() as db:
            remix = fetchone(
                db,
                "SELECT * FROM games WHERE parent_game_id = ? AND owner_id = ?",
                (game["id"], second["id"]),
            )
            remix_version = fetchone(
                db,
                "SELECT * FROM game_versions WHERE game_id = ?",
                (remix["id"],),
            )
        self.assertEqual(remix["ingest_path"], "static_zip")
        self.assertEqual(remix_version["file_count"], 2)
        self.assertEqual(
            resolve_storage_path(remix_version["source_zip_path"]).read_bytes(),
            third_bytes,
        )
        remix_download = remix_client.get(f"/download/{remix['slug']}.zip")
        self.assertEqual(remix_download.data, third_bytes)
        remix_download.close()

        # A normal application restart replays idempotent startup work against
        # the same database; it must not recreate or clear existing accounts.
        from app import create_app
        restarted = create_app()
        restarted.config.update(TESTING=True)
        with get_db() as db:
            users_after_restart = fetchall(db, "SELECT id, username FROM users ORDER BY id")
            still_owned = fetchone(db, "SELECT owner_id FROM games WHERE slug = ?", ("browser-package",))
            versions_after_restart = fetchall(
                db,
                "SELECT version_number FROM game_versions WHERE game_id = ? ORDER BY version_number",
                (game["id"],),
            )
            remix_after_restart = fetchone(
                db,
                "SELECT owner_id, parent_game_id FROM games WHERE id = ?",
                (remix["id"],),
            )
            audit_count = fetchone(
                db,
                "SELECT COUNT(*) AS c FROM audit_events WHERE entity_type = 'game'",
            )["c"]
        self.assertEqual(
            [(row["id"], row["username"]) for row in users_before_restart],
            [(row["id"], row["username"]) for row in users_after_restart],
        )
        self.assertEqual(still_owned["owner_id"], first["id"])
        self.assertIn(second["id"], [row["id"] for row in users_after_restart])
        self.assertEqual([row["version_number"] for row in versions_after_restart], [1, 2, 3, 4])
        self.assertEqual(remix_after_restart["owner_id"], second["id"])
        self.assertEqual(remix_after_restart["parent_game_id"], game["id"])
        self.assertGreaterEqual(audit_count, 1)

    def test_publish_transition_requires_and_records_attestation(self):
        user = self._create_user("attester")
        client = self._login("attester")
        created = self._create_game(client, "Attestation Draft")
        self.assertEqual(created.status_code, 302)
        created.close()

        from app.db import fetchone, get_db
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug = 'attestation-draft'")
        self.assertEqual(game["status"], "draft")
        self.assertEqual(game["ownership_attested"], 0)

        base = {
            "action": "publish",
            "title": game["title"],
            "licence_id": str(game["licence_id"]),
        }
        denied = self._post(f"/dashboard/games/{game['id']}/edit", base, client=client)
        self.assertEqual(denied.status_code, 200)
        self.assertIn(b"right to publish", denied.data)
        denied.close()
        with get_db() as db:
            self.assertEqual(
                fetchone(db, "SELECT status FROM games WHERE id = ?", (game["id"],))["status"],
                "draft",
            )

        accepted = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {**base, "ownership_attested": "1"},
            client=client,
        )
        self.assertEqual(accepted.status_code, 302)
        accepted.close()
        with get_db() as db:
            published = fetchone(db, "SELECT * FROM games WHERE id = ?", (game["id"],))
        self.assertEqual(published["status"], "published")
        self.assertEqual(published["ownership_attested"], 1)
        self.assertTrue(published["rights_attested_at"])
        self.assertEqual(published["rights_attested_by"], user["id"])

    def test_public_code_replacement_requires_fresh_attestation(self):
        self._create_user("versionrights")
        client = self._login("versionrights")
        response = self._create_game(client, "Rights Version", action="publish", attested=True)
        self.assertEqual(response.status_code, 302)
        response.close()

        from app.db import fetchone, get_db
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug = 'rights-version'")
        payload = {
            "action": "replace_code",
            "ingest_path": "paste",
            "html": "<html><body>NEW VERSION</body></html>",
            "changelog": "new rights-bearing release",
        }
        denied = self._post(
            f"/dashboard/games/{game['id']}/edit",
            payload,
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(denied.status_code, 200)
        self.assertIn(b"new game version", denied.data)
        denied.close()
        with get_db() as db:
            self.assertEqual(
                fetchone(db, "SELECT current_version FROM games WHERE id = ?", (game["id"],))["current_version"],
                1,
            )

        accepted = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {**payload, "ownership_attested": "1"},
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(accepted.status_code, 302)
        accepted.close()
        with get_db() as db:
            self.assertEqual(
                fetchone(db, "SELECT current_version FROM games WHERE id = ?", (game["id"],))["current_version"],
                2,
            )

    def test_invalid_catalog_ids_return_form_errors_not_500(self):
        self._create_user("catalogguard")
        client = self._login("catalogguard")
        invalid_new = self._post(
            "/dashboard/games/new",
            {
                "title": "Invalid Catalog",
                "ingest_path": "paste",
                "html": "<html><body>game</body></html>",
                "licence_id": "not-an-integer",
                "categories": ["also-bad", "999999"],
                "action": "draft",
            },
            client=client,
        )
        self.assertEqual(invalid_new.status_code, 200)
        self.assertIn(b"valid active licence", invalid_new.data)
        self.assertIn(b"available list", invalid_new.data)
        invalid_new.close()

        created = self._create_game(client, "Catalog Edit")
        created.close()
        from app.db import fetchone, get_db
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug = 'catalog-edit'")
        invalid_edit = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "save",
                "title": game["title"],
                "licence_id": "NaN",
                "categories": ["bogus"],
            },
            client=client,
        )
        self.assertEqual(invalid_edit.status_code, 200)
        self.assertIn(b"valid active licence", invalid_edit.data)
        invalid_edit.close()

    def test_password_change_revokes_other_browser_but_keeps_current(self):
        self._create_user("sessionguard")
        current_browser = self.app.test_client()
        other_browser = self.app.test_client()
        self._login("sessionguard", client=current_browser)
        self._login("sessionguard", client=other_browser)

        changed = self._post(
            "/settings/security",
            {
                "current_password": "SecurePass!23",
                "password": "NewSecure!45",
                "password2": "NewSecure!45",
            },
            client=current_browser,
        )
        self.assertEqual(changed.status_code, 302)
        changed.close()

        from app.db import fetchone, get_db
        with get_db() as db:
            user = fetchone(db, "SELECT auth_version FROM users WHERE username = 'sessionguard'")
        self.assertEqual(user["auth_version"], 2)
        self.assertEqual(current_browser.get("/dashboard").status_code, 200)
        rejected = other_browser.get("/dashboard", follow_redirects=False)
        self.assertEqual(rejected.status_code, 302)
        self.assertIn("/login", rejected.headers["Location"])
        rejected.close()

    def test_login_next_rejects_browser_normalized_external_paths(self):
        self._create_user("redirectguard")
        unsafe = ("/\\evil.example", "//evil.example", "https://evil.example", "/%5cevil.example")
        for candidate in unsafe:
            client = self.app.test_client()
            token = self._csrf(client)
            response = client.post(
                "/login",
                query_string={"next": candidate},
                data={
                    "csrf_token": token,
                    "login": "redirectguard",
                    "password": "SecurePass!23",
                },
            )
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.headers["Location"].endswith("/dashboard"))
            response.close()

        client = self.app.test_client()
        token = self._csrf(client)
        safe = client.post(
            "/login",
            query_string={"next": "/dashboard/games"},
            data={
                "csrf_token": token,
                "login": "redirectguard",
                "password": "SecurePass!23",
            },
        )
        self.assertEqual(safe.headers["Location"], "/dashboard/games")
        safe.close()

    def test_password_query_endpoint_removed(self):
        response = self.client.get("/password-strength?p=NeverLogThis!23")
        self.assertEqual(response.status_code, 404)
        response.close()

    def test_registration_persists_versioned_terms_acceptance(self):
        with mock.patch(
            "app.services.mailer.verification_email",
            return_value={"ok": True},
        ):
            response = self._post(
                "/register",
                {
                    "username": "termsuser",
                    "email": "terms@example.com",
                    "password": "SecurePass!23",
                    "password2": "SecurePass!23",
                    "accept": "1",
                },
            )
        self.assertEqual(response.status_code, 302)
        response.close()

        from app.db import fetchone, get_db
        from app.services.auth_service import TERMS_VERSION
        with get_db() as db:
            user = fetchone(db, "SELECT * FROM users WHERE username = 'termsuser'")
        self.assertTrue(user["terms_accepted_at"])
        self.assertEqual(user["terms_version"], TERMS_VERSION)

    def test_one_time_demo_cleanup_never_deletes_real_teacher_game(self):
        from app.db import execute, fetchone, get_db
        from app.services.security import iso

        owner = self._create_user("realteacher")
        now = iso()
        with get_db() as db:
            execute(
                db,
                "DELETE FROM site_settings WHERE key = 'legacy_demo_fixture_cleanup_v32'",
            )
            licence = fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")
            execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,status,licence_id,ingest_path,
                   created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    "real-colour-rush",
                    "colour-rush-demo",
                    owner["id"],
                    "Colour Rush Demo for My Class",
                    "draft",
                    licence["id"],
                    "paste",
                    now,
                    now,
                ),
            )

        from app import create_app
        create_app()
        with get_db() as db:
            game = fetchone(db, "SELECT id FROM games WHERE public_id = 'real-colour-rush'")
            marker = fetchone(
                db,
                "SELECT value FROM site_settings WHERE key = 'legacy_demo_fixture_cleanup_v32'",
            )
        self.assertIsNotNone(game)
        self.assertIsNotNone(marker)

    def test_moderator_cannot_manage_users_categories_or_audit(self):
        self._create_user("moduser", role="moderator")
        client = self._login("moduser")
        for allowed in ("/admin", "/admin/games", "/admin/reports"):
            response = client.get(allowed)
            self.assertEqual(response.status_code, 200, allowed)
            response.close()
        for forbidden in ("/admin/users", "/admin/categories", "/admin/audit"):
            response = client.get(forbidden)
            self.assertEqual(response.status_code, 403, forbidden)
            response.close()


if __name__ == "__main__":
    unittest.main()
