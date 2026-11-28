#!/usr/bin/env python3
"""Run K47/K48 through upload, the exact revision inventory and the loopback player."""
import argparse
from contextlib import ExitStack
from html import unescape
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import seed_demo, shelf_sources


def table(rows, observations):
    header = ["# The owner's shelf through the real gates", "",
              "Original uploads are read in place. The published copy is isolated and temporary.",
              "Approval is the static inventory verdict. It grants no real board approval.",
              "Chrome blocks traffic outside loopback. The browser column covers the first screen.",
              "Sky Sort is excluded by D77. Dolch uses Super compression.", "",
              "| Game | Source | Upload verdict and warnings | Approval inventory | Browser |",
              "| --- | --- | --- | --- | --- |"]
    for row in rows:
        fields = [*row[:4], observations.get(row[4], "—")]
        header.append("| " + " | ".join(str(value).replace("|", "&#124;").replace("\n", " ") for value in fields) + " |")
    return "\n".join(header) + "\n"


def upload(client, root, source, title, licence, record):
    from app.db import get_db

    with ExitStack() as stack:
        picture = shelf_sources.cover(root, record)
        fields = {"title": title, "action": "publish", "ownership_attested": "1", "licence_id": licence}
        if picture and picture.is_file():
            fields["thumbnail"] = (stack.enter_context(picture.open("rb")), picture.name)
        single, bundle = source.upload()
        if bundle is None:
            fields.update(ingest_path="paste", html_upload=(stack.enter_context(single.open("rb")), single.name))
        else:
            fields.update(ingest_path="static_zip", package=(stack.enter_context(bundle), source.slug + ".zip"))
        response = stack.enter_context(seed_demo.post(client, "/dashboard/games/new", fields))
        match = re.fullmatch(r"/dashboard/games/([0-9]+)/edit", response.headers.get("Location", ""))
        if not match:
            html = response.get_data(as_text=True)
            errors = re.search(r'<ul class="error-list">(.*?)</ul>', html, re.S)
            messages = re.findall(r"<li>([^<]+)</li>", errors[1]) if errors else []
            return None, "Refused. " + (" ".join(map(unescape, messages)) or f"HTTP {response.status_code}")
        with get_db() as db:
            game = db.execute("SELECT id, slug FROM games WHERE id=?", (int(match[1]),)).fetchone()
            validation = db.execute("SELECT validation_json FROM game_versions WHERE game_id=?", (game["id"],)).fetchone()
        return dict(game), "Accepted. " + " ".join(json.loads(validation[0]).get("warnings", ()))


def audit(args, scratch):
    from werkzeug.serving import WSGIRequestHandler, make_server

    browser_env = {name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR", "CBG_PLAYWRIGHT_MODULE", "CBG_BROWSER_CHANNEL")
                   if name in os.environ}
    password = "Demo!" + secrets.token_urlsafe(24)
    storage = scratch / "storage"
    values = seed_demo.settings(scratch, scratch / "portal.db", storage, {"lin_editor": password})
    seed_demo.apply_settings(values)
    from app import create_app
    from app.db import get_db

    app = create_app()
    client = app.test_client()
    with seed_demo.post(client, "/login", {"login": "lin_editor", "password": password}) as response:
        if response.status_code != 302:
            raise RuntimeError("Could not sign in the isolated editor.")
    with get_db() as db:
        licence = str(db.execute("SELECT id FROM licences WHERE is_default=1").fetchone()[0])
    catalogue = shelf_sources.catalogue(args.workspace)
    rows, playable = [], []
    for source in shelf_sources.sources(args.small, args.hybrid, args.lesson_ready):
        title = catalogue.get(source.slug, {}).get("title", source.folder.name)
        try:
            game, verdict = upload(client, args.workspace, source, title, licence, catalogue.get(source.slug))
        except (OSError, ValueError) as error:
            game, verdict = None, f"Refused. {error}"
        approval = "—"
        if game:
            with client.get(f"/admin/listings/{game['id']}") as response:
                status = response.status_code
                view = response.get_data(as_text=True)
                visible_issues = [unescape(item) for item in re.findall(r'<p role="status">([^<]+)</p>', view)]
            with get_db() as db:
                receipt = db.execute("SELECT inventory_bytes FROM publication_revisions WHERE game_id=?",
                                     (game["id"],)).fetchone()
            flags = list(dict.fromkeys([*json.loads(receipt[0])["flags"], *visible_issues])) if receipt else [
                f"No frozen inventory (HTTP {status})"]
            approval = "Refused. " + ", ".join(flags) if flags else "Passed"
            if not flags:
                playable.append(game["slug"])
        rows.append((title, source.group, verdict, approval, game["slug"] if game else ""))
        args.output.write_text(table(rows, {}))
        print(source.slug, verdict[:135], approval, flush=True)

    class Quiet(WSGIRequestHandler):
        def log(self, *_args):
            pass

    server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    input_path, output_path = scratch / "browser-input.json", scratch / "browser-output.json"
    input_path.write_text(json.dumps(playable))
    try:
        subprocess.run(["node", str(Path(__file__).with_name("audit_shelf_browser.cjs")),
                        f"http://127.0.0.1:{server.server_port}", str(input_path), str(output_path)], env=browser_env, check=True)
    finally:
        server.shutdown()
        server.server_close()
        observations = json.loads(output_path.read_bytes()) if output_path.exists() else {}
        args.output.write_text(table(rows, observations))
    print(f"{len(rows)} checked, {sum(row[2].startswith('Accepted') for row in rows)} uploaded, "
          f"{len(playable)} passed the inventory, {list(observations.values()).count('Opened')} opened")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--small", type=Path, required=True)
    parser.add_argument("--hybrid", type=Path, required=True)
    parser.add_argument("--lesson-ready", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Write the audit to a new path.")
    with TemporaryDirectory(prefix="shelf-audit-") as directory:
        audit(args, Path(directory))


if __name__ == "__main__":
    main()
