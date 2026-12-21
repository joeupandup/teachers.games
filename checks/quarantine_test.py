"""Teachers.games quarantine regression. Run this file with the portal's Python and -B.

Uses Flask test clients, a private temporary clean-local database and synthetic
uploads only. The loopback origin is a request header, no server is started.
"""
import hashlib
from html import escape
import json
import re
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit


PORTAL = Path(__file__).resolve().parents[1] / "02-TEACHERS/backend/portal"
ORIGIN = "http://127.0.0.1:52231"
TITLE = "Zebra Quill Classroom Quiz"
NOTE = "Private review 3315 <hold> & keep versions"


class QuarantineTest(unittest.TestCase):
    def setUp(self):
        # The clean installer requires an empty, owner-only directory outside the app.
        self.assertGreater(shutil.disk_usage(tempfile.gettempdir()).free, 5 * 1024**3)
        tmp = tempfile.TemporaryDirectory(prefix="teachers-quarantine-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "data"
        sys.path.insert(0, str(PORTAL))
        self.addCleanup(sys.path.remove, str(PORTAL))
        from scripts.install_clean import install
        self.app = install(self.root, self.root / "test.sqlite3", origin=ORIGIN,
                           contacts=lambda: ("admin@example.test", "teacher@example.test", "Demo Teacher"))
        from app import config
        from app.db import get_db, fetchone, fetchall, execute
        from app.services.security import hash_password, iso
        self.assertTrue(config.CLEAN_INSTANCE)
        self.assertEqual(Path(config.__file__).resolve().parents[1], PORTAL)
        self.assertEqual(config.STORAGE, self.root / "storage")
        self.db, self.one, self.all, self.write = get_db, fetchone, fetchall, execute
        self.password = secrets.token_urlsafe(32)
        password_hash = hash_password(self.password)
        with get_db() as db:
            now = iso()
            execute(db, "UPDATE users SET password_hash=?,auth_version=1", (password_hash,))
            for user, role in (("mod_z", "moderator"), ("reader_z", "teacher")):
                execute(db, """INSERT INTO users (username,email,password_hash,display_name,role,status,
                          email_verified_at,auth_version,created_at,updated_at)
                          VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                        (user, user + "@example.test", password_hash, user, role, now, now, now))
            self.ids = {row["username"]: row["id"] for row in fetchall(db, "SELECT id,username FROM users")}
            self.licence = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")["id"]
        self.guest = self.app.test_client()
        self.admin, self.moderator, self.owner, self.other = (
            self.login(name) for name in ("site_admin", "mod_z", "creator", "reader_z"))
        self.game = self.upload(TITLE)
        self.control = self.upload("Teal Sparrow Classroom Bingo")
        self.gid, self.slug = self.game["id"], self.game["slug"]
        self.status_url = f"/admin/games/{self.gid}/status"
        self.post(self.owner, f"/dashboard/games/{self.gid}/edit", {
            "action": "replace_code", "ingest_path": "paste", "ownership_attested": "1",
            "html": f"<!doctype html><html><head><title>{TITLE}</title></head><body>{TITLE} v2</body></html>",
        })
        self.game = self.current()
        self.assertEqual(self.game["current_version"], 2)

    def get(self, client, path):
        return client.get(path, base_url=ORIGIN)

    def post(self, client, path, data, expected=302, *, csrf=True):
        if csrf:
            with self.get(client, "/api/studio/state") as state:
                self.assertEqual(state.status_code, 200)
                data = {**data, "csrf_token": state.get_json()["csrf"]}
        with client.post(path, base_url=ORIGIN, data=data) as response:
            self.assertIn(response.status_code, (expected,) if isinstance(expected, int) else expected,
                          (path, response.status_code, response.get_data()[:140]))
            return response.headers.get("Location", "")

    def login(self, user):
        client = self.app.test_client()
        self.post(client, "/login", {"login": user, "password": self.password})
        with self.get(client, "/api/studio/state") as state:
            self.assertEqual(state.get_json()["user"]["username"], user)
        return client

    def upload(self, title):
        self.post(self.owner, "/dashboard/games/new", {
            "title": title, "summary": "Demo classroom activity", "ingest_path": "paste",
            "html": f"<!doctype html><html><head><title>{title}</title></head><body>{title}</body></html>",
            "licence_id": str(self.licence), "action": "publish", "ownership_attested": "1",
        })
        with self.db() as db:
            game = dict(self.one(db, "SELECT * FROM games WHERE title=?", (title,)))
        self.assertEqual(game["status"], "published")
        return game

    def current(self):
        with self.db() as db:
            return dict(self.one(db, "SELECT * FROM games WHERE id=?", (self.gid,)))

    def snapshot(self):
        with self.db() as db:
            versions = [dict(row) for row in self.all(db, """SELECT * FROM game_versions
                WHERE game_id=? ORDER BY version_number""", (self.gid,))]
        root = self.root / "storage" / "games" / self.game["public_id"]
        files = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in root.rglob("*") if p.is_file() and not p.name.startswith("._")}
        self.assertEqual(len(versions), 2)
        self.assertTrue(any(name.startswith("v1/") for name in files))
        self.assertTrue(any(name.startswith("v2/") for name in files))
        return versions, files

    def events(self):
        with self.db() as db:
            return [(row["actor_id"], row["action"], json.loads(row["meta_json"])) for row in self.all(
                db, """SELECT actor_id,action,meta_json FROM audit_events WHERE entity_type='game'
                       AND entity_id=? AND action IN ('admin.quarantine','admin.release') ORDER BY id""",
                (str(self.gid),))]

    def walk(self, client):
        """Look for this game's markers on open public routes and library and studio resources."""
        from app.clean_instance import shut_route
        args = dict(slug=self.slug, version=self.game["current_version"], name="index.html", asset_path="index.html", number=1, username="creator",
                    filename="picture.png", game_id=self.gid, item_id=1, collection_id="c1",
                    recipe_id=1, cartridge_id="x1", preview_handle="x1", preview_token="x1", token="x" * 32)
        paths = {"/?q=Zebra", "/games?q=Zebra", "/search?q=Zebra", "/api/profile/creator"}
        for rule in self.app.url_map.iter_rules():
            if "GET" not in rule.methods or rule.endpoint.split(".")[0] in ("admin", "dashboard", "static"):
                continue
            if shut_route(rule.rule, rule.endpoint, lessons_open=True, library_open=False,
                          game_party_open=False, search_index_open=False):
                continue
            if "resource" in rule.arguments:
                for resource in ("catalogue", "catalogue?q=Zebra", "suggest?q=Zebra", "popular", "moments",
                                 "recipes", "state", "game/" + self.slug, "game/" + self.slug + "/ratings",
                                 "game/" + self.slug + "/comments", "creators/creator", "home"):
                    paths.add(rule.rule.split("<")[0] + resource)
                continue
            paths.add(rule.build({key: args[key] for key in rule.arguments}, append_unknown=False)[1])
        markers = (TITLE.encode(), self.slug.encode(), self.game["public_id"].encode())
        hits = set()
        for path in sorted(paths):
            with self.get(client, path) as response:
                self.assertLess(response.status_code, 500, path)
                body = response.get_data()
                self.assertNotIn(NOTE.encode(), body, path)
                if response.status_code < 400 and any(marker in body for marker in markers):
                    hits.add(path)
        self.assertGreater(len(paths), 50)
        self.walk_size = len(paths)
        return hits

    def preview(self, client):
        with self.get(client, f"/games/{self.slug}/play") as page:
            self.assertEqual(page.status_code, 200)
            match = re.search(r'/player-preview/[^"\s<>]+', page.get_data(as_text=True))
            self.assertIsNotNone(match)
        with self.get(client, match[0]) as bootstrap:
            self.assertEqual(bootstrap.status_code, 302)
            handle = bootstrap.headers["Location"]
        with self.get(client, handle) as frame:
            self.assertEqual(frame.status_code, 200)
            self.assertIn(b"v2", frame.get_data())
        return handle

    def check_queue(self):
        queue = "/admin/games?status=quarantined"
        for staff in (self.admin, self.moderator):
            with self.get(staff, "/admin/games") as normal:
                self.assertEqual(normal.status_code, 200)
                self.assertNotIn(TITLE.encode(), normal.get_data())
                self.assertIn(self.control["title"].encode(), normal.get_data())
            with self.get(staff, queue) as page:
                self.assertEqual(page.status_code, 200)
                body = page.get_data()
                self.assertIn(TITLE.encode(), body)
                self.assertNotIn(self.control["title"].encode(), body)
                self.assertIn(escape(NOTE).encode(), body)
                self.assertNotIn(NOTE.encode(), body)
                self.assertIn(b"@mod_z", body)
                self.assertEqual(b'name="moderation" value="release"' in body, staff is self.admin)
        for query in ("zebra", "%40creator", "%23" + str(self.gid), "unrelated"):
            with self.get(self.admin, queue + "&q=" + query) as page:
                self.assertEqual(page.status_code, 200)
                self.assertEqual(TITLE.encode() in page.get_data(), query != "unrelated")
        for teacher in (self.owner, self.other):
            with self.get(teacher, queue) as denied:
                self.assertEqual(denied.status_code, 403)

    def test_quarantine_and_release(self):
        # Both the studio and server-rendered pages start from this avatar menu.
        for viewer in (self.admin, self.moderator, self.owner, self.other, self.guest):
            staff = viewer in (self.admin, self.moderator)
            for path in ("/", "/games", "/admin") if staff else ("/", "/games"):
                # Discover assigns a seed once. Only follow the same local catalogue path.
                if path == "/games":
                    with self.get(viewer, path) as initial:
                        self.assertEqual(initial.status_code, 302)
                        path = initial.headers["Location"]
                        target = urlsplit(path)
                        self.assertEqual((target.scheme, target.netloc, target.path), ("", "", "/games"))
                        params = parse_qs(target.query)
                        self.assertEqual(params["sort"], ["discover"])
                        self.assertTrue(params["seed"][0])
                with self.get(viewer, path) as response:
                    self.assertEqual(response.status_code, 200)
                    html = response.get_data(as_text=True)
                    self.assertEqual(html.count('class="staff-panel"'), int(staff))
                    if staff:
                        menu = html.split('class="account-panel"', 1)[1].split("</details>", 1)[0]
                        self.assertLess(menu.index('class="ap-head"'), menu.index('class="staff-panel"'))
                        self.assertLess(menu.index('class="staff-panel"'), menu.index("View my portfolio"))
                        self.assertIn('href="/admin?lang=en"', menu)
                        self.assertIn("Administration panel", menu)
                        self.assertIn('class="staff-quarantine"', menu)
        hold = dict(moderation="quarantine", serial=self.game["status_serial"],
                    version=self.game["current_version"], note=NOTE)
        for client in (self.guest, self.other):
            before = self.walk(client)
            self.assertIn("/api/library/catalogue", before)
            self.assertIn(f"/games/{self.slug}", before)
            self.assertIn(f"/play-frame/{self.slug}", before)
        snapshot = self.snapshot()
        for teacher in (self.owner, self.other):
            self.post(teacher, self.status_url, hold, 403)
        self.post(self.admin, self.status_url, hold, 400, csrf=False)
        self.post(self.admin, self.status_url, dict(hold, note="x" * 501), 400)
        self.post(self.admin, self.status_url, dict(hold, status="published"), 400)
        self.post(self.admin, self.status_url, dict(hold, version=hold["version"] + 1))
        self.post(self.admin, self.status_url, dict(hold, serial=hold["serial"] + 1))
        self.post(self.admin, self.status_url, {"status": "quarantined"})
        self.assertEqual(self.current()["status"], "published")
        self.assertEqual(self.events(), [])
        with self.db() as db:
            self.write(db, "UPDATE games SET featured=1 WHERE id=?", (self.gid,))
        self.post(self.moderator, self.status_url, hold)
        held = self.current()
        self.assertEqual(held["status"], "quarantined")
        self.assertEqual(held["featured"], 0)
        self.assertGreater(held["status_serial"], hold["serial"])
        event = (self.ids["mod_z"], "admin.quarantine", dict(previous="published", status="quarantined",
                                                           version=hold["version"], note=NOTE))
        self.assertEqual(self.events(), [event])
        self.check_queue()
        with self.get(self.moderator, "/admin/audit") as log:
            self.assertEqual(log.status_code, 403)
        with self.get(self.admin, "/admin/audit") as log:
            self.assertEqual(log.status_code, 200)
            self.assertIn(escape(NOTE).encode(), log.get_data())
            self.assertNotIn(NOTE.encode(), log.get_data())
        review = self.preview(self.admin)
        for client in (self.guest, self.other):
            self.assertFalse(self.walk(client))
            with self.get(client, "/api/library/catalogue") as page:
                self.assertIn(self.control["slug"].encode(), page.get_data())
        for client in (self.guest, self.other, self.owner):
            for path in (f"/games/{self.slug}", f"/games/{self.slug}/play", f"/games/{self.slug}/source",
                         f"/download/{self.slug}.html", f"/download/{self.slug}.zip",
                         f"/play-frame/{self.slug}", f"/api/studio/game/{self.slug}"):
                with self.get(client, path) as page:
                    self.assertEqual(page.status_code, 404, (path, page.status_code))
        for staff in (self.admin, self.moderator):
            with self.get(staff, f"/games/{self.slug}") as page:
                self.assertEqual(page.status_code, 200)
        with self.get(self.owner, "/api/studio/dashboard") as page:
            row = next(row for row in page.get_json()["games"] if row["id"] == self.gid)
            self.assertEqual(row["status"], "quarantined")
            self.assertNotIn("slug", row)
            self.assertNotIn(NOTE.encode(), page.get_data())
        for operation, fields in (("edit", {"action": "publish"}), ("edit", {"action": "save"}),
                                  ("edit", {"action": "replace_code"}),
                                  ("edit", {"action": "rollback", "version_number": "1"}),
                                  ("screenshot", {}), ("delete", {"confirm_title": TITLE})):
            path = f"/dashboard/games/{self.gid}/{operation}"
            with self.get(self.owner, path) as page:
                self.assertEqual(page.status_code, 404, path)
            self.post(self.owner, path, fields, (403, 404))
        self.post(self.owner, f"/dashboard/games/{self.gid}/copyright-note", {"note": "Test note"}, 403)
        release = dict(moderation="release", serial=held["status_serial"], version=held["current_version"])
        self.post(self.moderator, self.status_url, release, 403)
        self.post(self.admin, f"/admin/copyright/{self.gid}/through", {"check": "1"}, 409)
        # A second staff tab may still show the old Ban control. A temporary hold has no strike.
        self.post(self.admin, f"/admin/games/{self.gid}/ban", {"reason": "pictures"})
        with self.db() as db:
            self.assertFalse(self.one(db, "SELECT id FROM game_bans WHERE game_id=?", (self.gid,)))
        self.post(self.admin, self.status_url, dict(release, serial=hold["serial"]))
        self.post(self.admin, self.status_url, {"status": "published"})
        self.post(self.admin, self.status_url, hold)
        self.assertEqual(self.current()["status"], "quarantined")
        self.assertEqual(self.events(), [event])
        self.assertEqual(self.snapshot(), snapshot)
        self.post(self.admin, self.status_url, release)
        self.post(self.admin, self.status_url, hold)
        self.post(self.admin, self.status_url, release)
        restored = self.current()
        self.assertEqual(restored["status"], "unpublished")
        self.assertGreater(restored["status_serial"], held["status_serial"])
        self.assertEqual(self.events(), [event, (self.ids["site_admin"], "admin.release", dict(
            previous="quarantined", status="unpublished", version=hold["version"], note=""))])
        self.assertEqual(self.snapshot(), snapshot)
        for client in (self.guest, self.other):
            self.assertFalse(self.walk(client))
        with self.get(self.owner, f"/dashboard/games/{self.gid}/edit") as page:
            self.assertEqual(page.status_code, 200)
        with self.get(self.admin, review) as expired:
            self.assertEqual(expired.status_code, 404)
        # A second hold must invalidate both the owner's private preview and a staff preview from the first hold.
        previous_owner_link = self.preview(self.owner)
        self.post(self.admin, self.status_url, dict(hold, serial=restored["status_serial"]))
        self.assertEqual(self.current()["status"], "quarantined")
        for viewer, path in ((self.owner, previous_owner_link), (self.admin, review)):
            with self.get(viewer, path) as expired:
                self.assertEqual(expired.status_code, 404)
        self.assertEqual(self.snapshot(), snapshot)
        # Suspending the same teacher should hide the other game only. Neither
        # reactivation nor a release during suspension may republish this upload.
        account = f"/admin/users/{self.ids['creator']}/status"
        self.post(self.admin, account, {"status": "suspended"})
        self.assertEqual(self.current()["status"], "quarantined")
        self.post(self.admin, self.status_url, dict(release, serial=self.current()["status_serial"]))
        self.post(self.admin, account, {"status": "active"})
        self.assertEqual(self.current()["status"], "unpublished")
        with self.get(self.guest, "/api/library/catalogue") as catalogue:
            self.assertIn(self.control["slug"].encode(), catalogue.get_data())
            self.assertNotIn(self.slug.encode(), catalogue.get_data())
        self.assertEqual(self.snapshot(), snapshot)
        print(f"Verified {self.walk_size} public paths per visitor type at all three stages.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
