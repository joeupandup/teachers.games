#!/usr/bin/env python3
"""Walk a fresh Teachers.games install through real loopback HTTP in Chrome."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic

from run_clean_locally import serve
from shelf_sources import catalogue, cover

DEFAULT_SHELF = Path("/Volumes/Ringer/Webmastering/CLASSBOARD-TEACHERS-ECOSYSTEM")


def measured(app, uploads):
    """Measure just this browser rehearsal. Normal web responses carry no diagnostics."""
    from flask import request
    from app.routes import dashboard

    validate = dashboard._run_ingest_validation

    def validation(*args, **kwargs):
        started = monotonic()
        try:
            return validate(*args, **kwargs)
        finally:
            request.environ["cbg.validation.seconds"] = monotonic() - started

    dashboard._run_ingest_validation = validation
    application = app.wsgi_app

    def wsgi(environ, start_response):
        started = monotonic()

        def respond(status, headers, exc_info=None):
            if "cbg.validation.seconds" in environ:
                uploads.append({"bytes": int(environ["CONTENT_LENGTH"]),
                                "check_s": round(environ["cbg.validation.seconds"], 3),
                                "server_s": round(monotonic() - started, 3), "status": status})
            return start_response(status, headers, exc_info)
        return application(environ, respond)
    app.wsgi_app = wsgi


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_SHELF)
    args = parser.parse_args()
    env = {name: os.environ[name] for name in ("PATH", "HOME", "CBG_PLAYWRIGHT_MODULE", "CBG_BROWSER_CHANNEL")
           if name in os.environ}
    root = args.workspace
    hybrid = root / "01-CLASSBOARDGAMES/game-cartridges/debranded"
    records = catalogue(root)
    uploads = []
    inputs = []
    for slug, path, files in (("dolch", hybrid / "dolch/Super compression/index.html", None),
                              ("dice-game", hybrid / "dice-game", 87),
                              ("delve", hybrid / "delve/index.html", None),
                              ("wonder-windfall", hybrid / "wonder-windfall", 3)):
        if not path.exists() and slug == "delve":
            path, = path.parent.glob("*.html")
        image = cover(root, records[slug])
        inputs.append({"slug": slug, "title": records[slug]["title"], "summary": records[slug]["summary"],
                       "path": str(path), "image": str(image), "folder_files": files})

    from werkzeug.serving import WSGIRequestHandler

    class Quiet(WSGIRequestHandler):
        def log(self, *_args):
            pass

    with TemporaryDirectory(prefix="teachers-games-clean-walk-") as directory:
        scratch = Path(directory).resolve()
        app, server = serve(scratch, args.port, request_handler=Quiet)
        measured(app, uploads)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            links = [line.strip() for line in (scratch / "owner-setup-links.txt").read_text().splitlines()
                     if "#token=" in line]
            payload = {"base": f"http://127.0.0.1:{args.port}", "links": links, "sources": inputs,
                       "passwords": ["Walk!" + secrets.token_urlsafe(24) for _ in links]}
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], env=env,
                           input=json.dumps(payload), text=True, check=True)
        finally:
            server.shutdown()
            worker.join()
            server.server_close()
            print("POST measurements in order " + json.dumps(uploads), flush=True)
        from app.db import get_db

        with app.app_context(), get_db() as db:
            for name in ("catalogue_listings", "publication_outbox"):
                assert not db.execute("SELECT 1 FROM " + name + " LIMIT 1").fetchone(), name
            assert not app.extensions.get("publication_paths")
        print("No board listing, outbox event or publication roots.", flush=True)
    print("Local test copy removed.", flush=True)


if __name__ == "__main__":
    main()
