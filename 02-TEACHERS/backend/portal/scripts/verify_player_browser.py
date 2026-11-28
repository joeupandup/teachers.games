#!/usr/bin/env python3
"""Run Chromium checks against a temporary loopback-only Portal instance.

Requires Playwright for Node (CBG_PLAYWRIGHT_MODULE may name an installed
package directory). All accounts, game files, and database rows are synthetic.
The hostile fixture is planted after validation to test browser containment
independently of the HTML filter. The ZIP workflow goes through the real UI.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _png(width, height, rgb):
    """A plain one-colour PNG, a synthetic fixture picture."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    rows = (b"\x00" + bytes(rgb) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def main(browser_script="verify_player_browser.mjs"):
    from tests.test_security_remediation import SecurityRemediationTests
    from werkzeug.serving import WSGIRequestHandler, make_server

    fixture = SecurityRemediationTests()
    fixture.setUp()
    server = None
    try:
        with fixture.db() as db:
            from app.services.security import iso
            hashed = fixture.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (fixture.ids["creator"],))["password_hash"]
            fixture.execute(db, """INSERT INTO users
                (username,email,password_hash,display_name,role,status,email_verified_at,auth_version,created_at,updated_at)
                VALUES ('browserteacher','browserteacher@example.invalid',?,'Synthetic browser teacher','teacher','active',?,1,?,?)""",
                (hashed, iso(), iso(), iso()))
        published = fixture.create_game("Browser containment fixture")
        draft = fixture.create_game("Browser private fixture", action="draft")
        external = fixture.post(fixture.owner, "/dashboard/games/new", {
            "title":"Browser deferred embed", "ingest_path":"external", "runtime_type":"external_embed",
            "external_url":"https://example.com/classroom", "licence_id":str(fixture.licence),
            "action":"publish", "ownership_attested":"1"})
        if external.status_code != 302:
            raise AssertionError("Synthetic external fixture was not created")
        # The Game carousel, members only since 6 Nov 2026: a single-file game that carries the containment
        # probes, a package with modules and sound, and one that opens on its creator's site (left out of the
        # Class Cup with a note). They belong to another synthetic teacher, so the creator's portfolio and
        # laurels stay as they were, and the containment fixture stays an ordinary public game.
        from tests.test_security_remediation import HTML
        zip_path = Path(fixture.tmp.name) / "browser-game.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("game/index.html", """<!doctype html><html><head><link rel="stylesheet" href="style.css"></head><body>
<button id="zip-counter">0</button><script type="module" src="main.mjs"></script></body></html>""")
            archive.writestr("game/main.mjs", """import {step} from './engine.mjs';
import './audio.mjs';
window.moduleReady=true; let n=0; document.querySelector('button').onclick=e=>e.target.textContent=String(n+=step);""")
            archive.writestr("game/engine.mjs", "export const step=2;")
            archive.writestr("game/style.css", "button{color:rgb(10,20,30)}")
            audio_fixture = ROOT / "tests" / "fixtures" / "player-audio"
            archive.write(audio_fixture / "audio.mjs", "game/audio.mjs")
            for extension in ("wav", "mp3", "ogg"):
                archive.write(audio_fixture / f"tone.{extension}", f"game/sounds/tone.{extension}")
        cup_teacher = fixture.login("browserteacher")
        cup_forms = (
            {"title": "Browser cup fixture", "ingest_path": "paste", "html": HTML},
            {"title": "Browser cup audio fixture", "ingest_path": "static_zip", "html": "",
             "package": (io.BytesIO(zip_path.read_bytes()), "browser-game.zip")},
            {"title": "Browser cup away fixture", "ingest_path": "external", "runtime_type": "external_launch",
             "external_url": "https://example.com/cup-away"},
            # A text-only lesson can reach the original helper when the game needs no pictures.
            {"title": "Browser cartridge fixture", "ingest_path": "paste", "html": __import__("tests.test_cartridge_ready",
             fromlist=["FIXTURE_GAME"]).FIXTURE_GAME.replace("pictures=yes", "pictures=no")},
        )
        # The cartridge-ready game is an admin's own upload: in version 1 only versions an admin uploads take cartridges.
        cartridge_admin = fixture.login("operator")
        with fixture.post(cartridge_admin, "/dashboard/games/new", {
            "title": "Browser lesson preview sandbox", "ingest_path": "paste",
            "html": (ROOT / "tests/fixtures/lesson-ready-preview.html").read_text(encoding="utf-8"),
            "licence_id": str(fixture.licence), "action": "publish", "ownership_attested": "1",
        }) as response:
            if response.status_code != 302:
                raise AssertionError("The synthetic lesson preview fixture was not created.")
        for form in cup_forms:
            uploader = cartridge_admin if form["title"] == "Browser cartridge fixture" else cup_teacher
            with fixture.post(uploader, "/dashboard/games/new", {
                **form, "licence_id": str(fixture.licence), "action": "publish", "ownership_attested": "1"}) as response:
                if response.status_code != 302:
                    raise AssertionError(f"Synthetic Class Cup fixture was not created: {form['title']}")
        with fixture.db() as db:
            from app.services.security import iso
            cup_games = [dict(fixture.fetchone(db, "SELECT * FROM games WHERE title=?", (form["title"],)))
                         for form in cup_forms]
            for game in cup_games:
                fixture.execute(db, "INSERT INTO game_carousel (game_id, added_by, added_at) VALUES (?,?,?)",
                                (game["id"], fixture.ids["operator"], iso()))
        cup_game = cup_games[0]
        with fixture.db() as db:
            # Quick starts (7 Nov 2026): two public games and a carousel game suit a team game, one public
            # game a warm-up; the draft's ticks never count. Review and Get moving have no games.
            for title, moments in (("Browser containment fixture", ("warmup", "team")), ("Browser deferred embed", ("team",)),
                                   ("Browser cup fixture", ("team",)), ("Browser private fixture", ("team", "review"))):
                game_id = fixture.fetchone(db, "SELECT id FROM games WHERE title=?", (title,))["id"]
                for moment in moments:
                    fixture.execute(db, "INSERT INTO game_moments (game_id, moment) VALUES (?,?)", (game_id, moment))
            # One week-old public game has a picture, so the board starts on it and the Spin check sees the board
            # change pictures when the reel stops on a game without one.
            from app.routes.dashboard import _store_thumbnail
            pictured = fixture.fetchone(db, "SELECT id, public_id FROM games WHERE title=?", ("Browser containment fixture",))
            fixture.execute(db, "UPDATE games SET thumbnail_path=? WHERE id=?",
                            (_store_thumbnail(pictured["public_id"], _png(160, 90, (37, 99, 235)), ".png"), pictured["id"]))
            for title, colour in (("Browser cup fixture", (14, 123, 91)), ("Browser cartridge fixture", (149, 72, 25))):
                pictured_card = fixture.fetchone(db, "SELECT id, public_id FROM games WHERE title=?", (title,))
                fixture.execute(db, "UPDATE games SET thumbnail_path=? WHERE id=?",
                                (_store_thumbnail(pictured_card["public_id"], _png(160, 90, colour), ".png"), pictured_card["id"]))
            fixture.execute(db, """UPDATE games SET language_focus='Vocabulary'
                             WHERE title IN ('Browser containment fixture','Browser cup fixture','Browser cartridge fixture')""")
            fixture.execute(db, "UPDATE games SET summary=? WHERE title='Browser cup fixture'",
                            ("A classroom-ready matching game with picture clues, turn-taking, and a second round.",))
            if browser_script == "verify_look_browser.mjs":
                fixture.execute(db, "UPDATE users SET status='suspended' WHERE username='moderator'")
                # The most played game says what it is about, so Popular now shows a description beside its
                # picture (owner, 22 Nov 2026).
                fixture.execute(db, "UPDATE games SET summary=? WHERE title='Browser cartridge fixture'",
                                ("Sort the picture cards into the right box, then check the answers together before the timer ends.",))
            # Two public games published a week ago, so the home page shows Today's game and its Spin
            # (a game published today waits a day). The carousel games keep today's date.
            from datetime import datetime, timedelta, timezone
            if browser_script == "verify_look_browser.mjs":
                fixture.execute(db, """INSERT INTO game_activity_daily (game_id, event, day, total)
                    SELECT id, 'play_start', ?, id + 10 FROM games WHERE status='published'""",
                                (datetime.now(timezone.utc).date().isoformat(),))
            fixture.execute(db, "UPDATE games SET published_at = ? WHERE title IN (?, ?)",
                            ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
                             "Browser containment fixture", "Browser deferred embed"))
        # Next class (7 Nov 2026): a public curriculum with two weeks, which the board links to a class.
        def folder_post(path, form):
            with fixture.post(fixture.owner, path, form) as response:
                if response.status_code not in (200, 201):
                    raise AssertionError(f"Synthetic curriculum was not created: {response.get_data(as_text=True)[:200]}")
                return response.get_json()

        def folder_revision(public_id):
            with fixture.owner.get(f"/api/studio/collections/{public_id}") as response:
                return str(response.get_json()["revision"])
        next_folder = folder_post("/api/community/collections", {"title": "Browser next class", "kind": "curriculum",
                                                                 "visibility": "public", "share_confirm": "1"})["public_id"]
        with fixture.db() as db:
            embed_id = fixture.fetchone(db, "SELECT id FROM games WHERE title=?", ("Browser deferred embed",))["id"]
        for title, game_id in (("Week 1", published["id"]), ("Week 2", embed_id)):
            week = folder_post("/api/community/collections", {"title": title, "kind": "folder", "parent": next_folder,
                                                              "revision": folder_revision(next_folder)})["public_id"]
            folder_post(f"/api/community/collections/{week}/items", {"kind": "game", "target_id": str(game_id),
                                                                    "revision": folder_revision(week)})
        for game in (published, draft, cup_game):
            root = fixture.config.STORAGE / "games" / game["public_id"] / "v1"
            (root / "index.html").write_text('''<!doctype html><html><body>
<button id="counter" onclick="this.textContent=String(++window.score)">0</button>
<button id="top" onclick="try {top.location='/__security_probe/top'} catch(e) {results.top=e.name}">Top</button>
<button id="popup" onclick="results.popup=window.open('/__security_probe/popup')===null">Popup</button>
<button id="fullscreen" onclick="document.body.requestFullscreen().then(()=>results.fullscreen=false,()=>results.fullscreen=true)">Fullscreen</button>
<button id="pointer" onclick="Promise.resolve(document.body.requestPointerLock()).then(()=>results.pointer=true,()=>results.pointer=false)">Pointer</button>
<form action="/__security_probe/form" method="post"><button id="submit">Submit</button></form>
<script>
window.score=0;window.results={};
for (const [name,fn] of Object.entries({
parent:()=>parent.document.body.innerHTML,
cookie:()=>document.cookie,
localStorage:()=>localStorage.setItem('cbg-probe','x'),
sessionStorage:()=>sessionStorage.setItem('cbg-probe','x')
})) {try {fn();results[name]=false} catch(e) {results[name]=true}}
fetch('/__security_probe/fetch').then(()=>results.fetch=false,()=>results.fetch=true);
try {navigator.serviceWorker.register('sw.js').then(()=>results.serviceWorker=false,()=>results.serviceWorker=true)}
catch(e) {results.serviceWorker=true}
</script></body></html>''')
            (root / "sw.js").write_text("self.addEventListener('fetch',()=>{});")
            (root / "late.js").write_text("window.lateLoaded=true;")
            (root / "hostile.svg").write_text('''<svg xmlns="http://www.w3.org/2000/svg"><script>window.svgExecuted=true</script><text x="0" y="20">SVG</text></svg>''')
        hits = []
        application = fixture.app.wsgi_app
        def record_probe(environ, start_response):
            path = environ.get("PATH_INFO", "")
            if path.startswith("/__security_probe/"):
                hits.append(path)
            return application(environ, start_response)
        fixture.app.wsgi_app = record_probe

        class QuietHandler(WSGIRequestHandler):
            def log_request(self, *args, **kwargs):
                pass
        server = make_server("127.0.0.1", 0, fixture.app, threaded=True, request_handler=QuietHandler)
        # Absolute public-corner links must resolve to this isolated fixture,
        # rather than the setup helper's generic http://localhost origin.
        base = f"http://127.0.0.1:{server.server_port}"
        fixture.config.PUBLIC_BASE_URL = base
        fixture.config.PORTAL_ORIGIN = base
        fixture.config.SHORT_PROFILE_URLS_ENABLED = False
        from app.services.lesson_seals import PureSigningKey
        fixture.app.config.update(
            LESSON_BOARD_LIVE=True,
            LESSON_BOARD_ORIGINS=(base,),
            LESSON_BOARD_LINK_ORIGIN=base,
            LESSON_CODE_SHARE=True,
            LESSON_PAIRED_PLAYLIST_SAVE=True,
            LESSON_SIGNER=("browser-test", PureSigningKey(bytes(range(32)))),
            LESSON_PAIR_SIGNER=("pair-browser", PureSigningKey(bytes(reversed(range(32))))),
        )
        marked = fixture.post(cup_teacher, "/api/community/lesson-records", {
            "source": "teacher-notes",
            "text": "LESSON\nTitle: Browser private contact fixture\nTaught in: English\nWORDS\n"
                    "Contact 0912 345 678\nEND LESSON",
        })
        if marked.status_code != 201:
            raise RuntimeError(f"Could not prepare the marked lesson fixture ({marked.status_code}).")
        fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        prepared = fixture.post(cup_teacher, "/api/community/lesson-records", {
            "source": "teacher-notes",
            "text": (
                "LESSON\nTitle: Browser weather lesson fixture\nTaught in: English\nWORDS\n"
                "cloud\nrain\nsnow\nfog\nthunder\nlightning\nEND LESSON"
            ),
        })
        if prepared.status_code != 201 or prepared.json["draft"]:
            raise RuntimeError("Could not create the synthetic browser listing candidate.")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = os.environ.copy()
        env.update(CBG_BROWSER_BASE=base, CBG_BROWSER_NEXT_FOLDER=next_folder,
                   CBG_BROWSER_ZIP=str(zip_path))
        completed = subprocess.run(["node", str(ROOT / "scripts" / browser_script)],
                                   env=env, text=True, capture_output=True, timeout=300)
        if completed.returncode:
            sys.stderr.write(completed.stderr)
            return completed.returncode
        result = json.loads(completed.stdout)
        result["unexpected_server_requests"] = hits
        if hits:
            raise AssertionError(f"Sandbox requests reached Portal: {hits}")
        print(json.dumps(result, indent=2))
        return 0
    finally:
        if server:
            server.shutdown()
            server.server_close()
        fixture.doCleanups()


if __name__ == "__main__":
    raise SystemExit(main())
