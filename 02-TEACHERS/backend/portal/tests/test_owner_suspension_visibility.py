"""D94: a suspended teacher's games leave every public page, and come back when the account is reinstated.

Black box on the clean profile: a made-up teacher posts a made-up game, then every GET route of the site that is
not shut, and every data resource the page script reads, is asked for while signed out and while signed in as
another teacher. Before the suspension the game is found; while suspended its title, address and storage id
appear nowhere; after reinstating it is found again.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

PORTAL = Path(__file__).resolve().parents[1]

WALK = r'''
import json, os, re, sys
from pathlib import Path
sys.path.insert(0, "tests")
from scripts.install_clean import install
from clean_route_table import ROUTES

root = Path(os.environ["CLEAN_TEST_ROOT"])
origin = "http://127.0.0.1:52231"
app = install(root, root / "own.sqlite3", origin=origin, contacts=lambda: (
    "admin@example.test", "creator@example.test", "Made-up Owner"))
from app.db import execute, fetchone, get_db
from app.services.security import hash_password, iso

PASSWORD = "Synthetic-walk-2026!"
with get_db() as db:
    now = iso()
    execute(db, "UPDATE users SET password_hash=?, auth_version=1 WHERE username='site_admin'", (hash_password(PASSWORD),))
    for name in ("zebra_teacher", "other_teacher"):
        execute(db, """INSERT INTO users (username,email,password_hash,display_name,role,status,email_verified_at,
                       auth_version,created_at,updated_at) VALUES (?,?,?,?,'teacher','active',?,1,?,?)""",
                (name, name + "@example.test", hash_password(PASSWORD), name.replace("_", " ").title(), now, now, now))
    licence = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")["id"]

def token(client, path):
    page = client.get(path, base_url=origin, follow_redirects=True)
    found = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert found, (path, page.status_code)
    return found.group(1).decode()

def signed_in(username):
    client = app.test_client()
    response = client.post("/login", base_url=origin, data={
        "login": username, "password": PASSWORD, "csrf_token": token(client, "/login")})
    assert response.status_code == 302, response.status_code
    return client

TITLE = "Zebra Marker Quiz Seven Seven Three One"
zebra = signed_in("zebra_teacher")
response = zebra.post("/dashboard/games/new", base_url=origin, data={
    "title": TITLE, "summary": "Zebra marker summary for the walk.", "ingest_path": "paste",
    "html": "<!doctype html><html><head><title>Zebra</title></head><body><h1>Zebra marker</h1></body></html>",
    "licence_id": str(licence), "action": "publish", "ownership_attested": "1",
    "csrf_token": token(zebra, "/dashboard/games/new")})
assert response.status_code in (200, 302), response.status_code
with get_db() as db:
    game = dict(fetchone(db, "SELECT * FROM games WHERE title=?", (TITLE,)))
    teacher = dict(fetchone(db, "SELECT * FROM users WHERE username='zebra_teacher'"))
assert game["status"] == "published", game["status"]
markers = [TITLE.encode(), game["slug"].encode(), game["public_id"].encode()]

kinds = {endpoint: kind for kind, endpoint, _methods, _rule in ROUTES}
values = {"slug": game["slug"], "asset_path": "index.html", "number": 1, "username": teacher["username"],
          "filename": "picture.png", "game_id": game["id"], "item_id": 1, "collection_id": "c1", "recipe_id": 1,
          "cartridge_id": "x1", "preview_handle": "x1", "preview_token": "x1"}
resources = ["catalogue", "catalogue?q=Zebra", "suggest?q=Zebra", "popular", "moments", "recipes", "state",
             "game/" + game["slug"], "game/" + game["slug"] + "/ratings", "game/" + game["slug"] + "/comments",
             "creators/" + teacher["username"], "profile-page/" + teacher["username"], "home"]
extra = ["/?q=Zebra", "/games?q=Zebra", "/search?q=Zebra", "/sitemap.xml", "/robots.txt",
         "/api/profile/" + teacher["username"], "/api/profile/page/" + teacher["username"]]

def walk(client, markers=markers):
    hits, asked = [], 0
    paths = []
    for rule in app.url_map.iter_rules():
        if "GET" not in rule.methods or kinds.get(rule.endpoint) == "shut":
            continue
        if rule.endpoint.split(".")[0] in ("admin", "dashboard", "static"):
            continue
        if rule.endpoint == "revival.library" or rule.rule.startswith(("/api/teacher-shares/", "/api/studio/")):
            paths.extend("/api/library/" + resource for resource in resources)
            continue
        missing = [name for name in rule.arguments if name not in values]
        assert not missing, (rule.rule, missing)
        paths.append(rule.build({name: values[name] for name in rule.arguments}, append_unknown=False)[1])
    for path in sorted(set(paths + extra)):
        response = client.get(path, base_url=origin)
        asked += 1
        body = response.get_data()
        if response.status_code < 400 and any(marker in body for marker in markers):
            hits.append(path)
    return hits, asked

admin = signed_in("site_admin")
other = signed_in("other_teacher")
before, asked = walk(app.test_client())
before_signed_in, _ = walk(other)

def set_status(status):
    response = admin.post(f"/admin/users/{teacher['id']}/status", base_url=origin, data={
        "status": status, "csrf_token": token(admin, "/admin/users")})
    assert response.status_code == 302, response.status_code

set_status("suspended")
during, _ = walk(app.test_client())
during_signed_in, _ = walk(other)
with get_db() as db:
    held = fetchone(db, "SELECT status FROM games WHERE id=?", (game["id"],))["status"]
set_status("active")
after, _ = walk(app.test_client())
with get_db() as db:
    restored = fetchone(db, "SELECT status FROM games WHERE id=?", (game["id"],))["status"]

# D94: a game with a maybe sign (a famous name) is shown only on its own pages and its teacher's pages.
QUIET = "Pikachu Zebra Quiet Marker"
zebra = signed_in("zebra_teacher")  # the suspension ended the old session
response = zebra.post("/dashboard/games/new", base_url=origin, data={
    "title": QUIET, "summary": "Quiet marker summary.", "ingest_path": "paste",
    "html": "<!doctype html><html><head><title>Q</title></head><body><h1>Quiet marker</h1></body></html>",
    "licence_id": str(licence), "action": "publish", "ownership_attested": "1",
    "csrf_token": token(zebra, "/dashboard/games/new")})
with get_db() as db:
    quiet = dict(fetchone(db, "SELECT * FROM games WHERE title=?", (QUIET,)))
    quiet_check = fetchone(db, "SELECT level, state FROM copyright_checks WHERE game_id=? ORDER BY id DESC LIMIT 1",
                           (quiet["id"],))
# Old enough for Today's game (it takes games a day old) and played enough for Popular now, like the clean game
# beside it, which must show in both lists (so the walk can see them).
from datetime import datetime, timedelta, timezone
week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
today = datetime.now(timezone.utc).date().isoformat()
with get_db() as db:
    for played in (quiet["id"], game["id"]):
        execute(db, "UPDATE games SET published_at=? WHERE id=?", (week_ago, played))
        execute(db, "INSERT INTO game_activity_daily (game_id, event, day, total) VALUES (?, 'play_start', ?, 50)",
                (played, today))
lists = {name: app.test_client().get("/api/library/" + name, base_url=origin).get_data()
         for name in ("popular", "catalogue?sort=newest")}
control = {name: game["slug"].encode() in body for name, body in lists.items()}
values.update(slug=quiet["slug"], game_id=quiet["id"])
resources[:] = ([r.replace(game["slug"], quiet["slug"]) for r in resources]
                + ["suggest?q=Pikachu", "catalogue?q=Pikachu", "catalogue?sort=newest", "popular"])
quiet_hits, _ = walk(app.test_client(), [QUIET.encode(), quiet["slug"].encode(), quiet["public_id"].encode()])
print(json.dumps({"control": control, "quiet_status": quiet["status"], "quiet_check": dict(quiet_check) if quiet_check else None,
                  "quiet_slug": quiet["slug"], "quiet_hits": quiet_hits}))
print(json.dumps({"asked": asked, "before": before, "before_signed_in": before_signed_in, "during": during,
                  "during_signed_in": during_signed_in, "after": after, "held": held, "restored": restored}))
'''


class OwnerSuspensionVisibilityTests(unittest.TestCase):
    def test_suspended_teachers_games_leave_every_public_page_and_come_back(self):
        scratch = tempfile.TemporaryDirectory(prefix="d94-walk-")
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve() / "data"
        root.mkdir(mode=0o700)
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
        env.update({"CLEAN_TEST_ROOT": str(root), "CBG_SKIP_DOTENV": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        outcome = subprocess.run([sys.executable, "-B", "-c", textwrap.dedent(WALK)], cwd=PORTAL, text=True,
                                 capture_output=True, env=env, timeout=600)
        self.assertEqual(outcome.returncode, 0, outcome.stderr[-4000:])
        import json
        lines = outcome.stdout.strip().splitlines()
        result = json.loads(lines[-1])
        quiet = json.loads(lines[-2])
        self.assertGreater(result["asked"], 40)
        # The walk can see the game: it is on its own page, in the catalogue data and in search.
        for expected in ("/api/library/game/", "/api/library/catalogue", "/games/"):
            self.assertTrue(any(path.startswith(expected) for path in result["before"]), (expected, result["before"]))
        self.assertTrue(result["before_signed_in"])
        self.assertEqual(result["during"], [], "A suspended teacher's game is still shown here")
        self.assertEqual(result["during_signed_in"], [], "A suspended teacher's game is still shown to teachers here")
        self.assertEqual(result["held"], "unpublished")
        self.assertEqual(result["restored"], "published")
        self.assertEqual(sorted(result["after"]), sorted(result["before"]))
        # A quiet game: live, but only on its own pages and its teacher's pages (D94).
        self.assertEqual(quiet["control"], {"popular": True, "catalogue?sort=newest": True},
                         "a clean, week-old, played game shows in Popular now and the list Today's game is drawn from")
        self.assertEqual(quiet["quiet_status"], "published")
        self.assertEqual(quiet["quiet_check"], {"level": "quiet", "state": "open"})
        slug = quiet["quiet_slug"]
        own = ("/games/" + slug, "/play-frame/" + slug, "/game-asset/" + slug, "/api/library/game/" + slug,
               "/published/" + slug, "/edit/" + slug, "/lesson-player/" + slug, "/player-preview/" + slug,
               "/download/" + slug, "/teachers/zebra_teacher", "/@zebra_teacher", "/api/profile/",
               "/api/library/creators/zebra_teacher", "/api/library/profile-page/zebra_teacher")
        self.assertTrue(any(path.startswith("/games/" + slug) for path in quiet["quiet_hits"]), quiet["quiet_hits"])
        self.assertEqual([path for path in quiet["quiet_hits"] if not path.startswith(own)], [],
                         "A quiet game is promoted here")


if __name__ == "__main__":
    unittest.main()
