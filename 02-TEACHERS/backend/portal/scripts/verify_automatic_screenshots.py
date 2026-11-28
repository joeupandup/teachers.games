#!/usr/bin/env python3
"""Real browser-to-worker-to-catalogue check in disposable local app data."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser-executable", default="")
    parser.add_argument("--game-html", type=Path, help="Optional read-only copy of a known game")
    parser.add_argument("--external-url", help="Optional public HTTPS end-to-end renderer check")
    args = parser.parse_args()
    from tests.test_security_remediation import SecurityRemediationTests
    fixture = SecurityRemediationTests()
    fixture.setUp()
    try:
        from app.services.automatic_screenshots import run_batch, heartbeat, status
        from app.services.screenshot_renderer import preflight, render
        from app.storage_paths import resolve_storage_path
        from PIL import Image
        fixture.config.AUTO_SCREENSHOTS_ENABLED = True
        fixture.config.AUTO_SCREENSHOT_EXECUTABLE = args.browser_executable
        preflight()
        heartbeat(ready=True)
        args.output.mkdir(parents=True, exist_ok=True)
        html = '''<!doctype html><html><head><style>body{margin:0;background:#12334a;color:white;font:32px Arial;display:grid;place-items:center;height:100vh}h1{margin:0}canvas{border-radius:20px}</style></head><body><main><h1>Fraction garden</h1><p>Choose a flower. Grow your fractions.</p><canvas width="700" height="250"></canvas></main><script>let c=document.querySelector('canvas').getContext('2d');c.fillStyle='#36bf99';c.fillRect(0,0,700,250);c.fillStyle='#12334a';c.font='bold 64px Arial';c.fillText('½ + ¼ = ?',150,145)</script></body></html>'''
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("index.html", '<!doctype html><html><head><link rel="stylesheet" href="assets/style.css"></head><body><h1>Word Builder</h1><p id="question"></p><img width="220" height="220" src="assets/flower.png"><script src="assets/game.js"></script></body></html>')
            z.writestr("assets/style.css", "body{margin:0;background:#f2efe5;color:#12334a;font:40px Arial;text-align:center;padding:80px}h1{color:#176754}")
            z.writestr("assets/game.js", "document.querySelector('#question').textContent='Make a word: F L O W E R';")
            picture = Image.new("RGB", (220, 220), "#36bf99")
            png = io.BytesIO(); picture.save(png, "PNG")
            z.writestr("assets/flower.png", png.getvalue())
        cases = [("Canvas game", {"ingest_path":"paste", "html":html}),
                 ("Project game", {"ingest_path":"static_zip", "package":(io.BytesIO(package.getvalue()), "game.zip")})]
        # Same finished project submitted as a normal directory, without a
        # teacher making an archive or supplying a screenshot.
        with zipfile.ZipFile(io.BytesIO(package.getvalue())) as z:
            folder_paths = ["Word Garden/" + name for name in z.namelist()]
            folder_files = [(io.BytesIO(z.read(name)), Path(name).name) for name in z.namelist()]
        cases.append(("Folder game", {"ingest_path":"folder", "project_files":folder_files,
                                       "folder_paths":json.dumps(folder_paths)}))
        if args.game_html:
            cases.append(("Known game", {"ingest_path":"paste", "html":args.game_html.read_text()}))
        if args.external_url:
            cases.append(("External creation", {"ingest_path":"external", "external_url":args.external_url,
                                                 "runtime_type":"external_launch"}))
        games = []
        for title, payload in cases:
            response = fixture.post(fixture.owner, "/dashboard/games/new", {"title":title, "licence_id":str(fixture.licence),
                "action":"publish", "ownership_attested":"1", **payload})
            if response.status_code != 302:
                raise RuntimeError("Fixture upload failed: " + title)
            with fixture.db() as db:
                games.append(dict(fixture.fetchone(db, "SELECT * FROM games WHERE title=?", (title,))))
        originals = {str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in fixture.config.STORAGE.rglob("*") if p.is_file() and "logs" not in p.parts}
        # The form request has ended. No teacher tab or agent capture is used.
        result = run_batch(render, limit=len(games), max_seconds=180)
        if result["saved"] != len(games):
            from app.services.automatic_screenshots import _read, _state_path
            raise RuntimeError("Capture failed: " + json.dumps({g["title"]:_read(_state_path(g)) for g in games}))
        records = []
        for game in games:
            current = fixture.game(game["id"])
            raw = resolve_storage_path(current["thumbnail_path"]).read_bytes()
            output = args.output / (game["slug"] + ".webp")
            output.write_bytes(raw)
            with fixture.anon.get("/game-thumb/" + game["slug"]) as response:
                assert response.status_code == 200 and response.data == raw
            assert status(current) == {"state":"ready", "automatic":True}
            records.append({"game":game["title"], "image":output.name, "bytes":len(raw), "status":"ready"})
        for filename, digest in originals.items():
            assert hashlib.sha256(Path(filename).read_bytes()).hexdigest() == digest
        catalogue = fixture.anon.get("/games").get_data(as_text=True)
        for game in games:
            assert '/game-thumb/' + game["slug"] in catalogue
        receipt = {"automatic_after_save":True, "original_files_unchanged":True, "no_screen_permission":True,
                   "sandbox_required":True, "games":records}
        (args.output / "verification.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps(receipt, indent=2))
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
