#!/usr/bin/env python3
"""Walk the owner demo locally, finish the fixture render and verify generation two."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import seed_demo


def main():
    from werkzeug.serving import WSGIRequestHandler, make_server

    browser_env = {key: os.environ[key] for key in ("PATH", "HOME", "CBG_PLAYWRIGHT_MODULE", "CBG_BROWSER_CHANNEL")
                   if key in os.environ}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    class Quiet(WSGIRequestHandler):
        def log(self, *_args):
            pass

    with TemporaryDirectory(prefix="owner-walk-") as dirpath:
        root = Path(dirpath)
        content = seed_demo.content
        workspace = content.SHARED_MAC if content.SHARED_MAC.is_dir() else content.ROOT
        app, receipt = seed_demo.seed(root / "portal.db", root / "storage", workspace, content.SMALL_MAC,
                                      True, publish_once=True, portal_origin=base)
        mark = monotonic()
        server = make_server("127.0.0.1", port, app, threaded=True, request_handler=Quiet)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            passwords = json.loads((root / "demo-passwords.json").read_bytes())
            payload = json.dumps({"base": base, "passwords": passwords, "receipt": receipt})
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))],
                           input=payload, text=True, env=browser_env, check=True)
        finally:
            server.shutdown()
            server.server_close()

        waiting = next(game for game in receipt["games"] if game["slug"] == receipt["queued"][0])
        from app.db import get_db
        from app.services import publication_queue as queue
        from app.services.publication.producer import _current

        with app.app_context(), get_db() as db:
            queue.write_lock(db)
            key = db.execute("SELECT approved_sha256 FROM catalogue_listings WHERE game_id=?",
                             (waiting["id"],)).fetchone()[0]
            job = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?",
                             (f"render:{waiting['id']}",)).fetchone()
            if not queue.render_result(db, waiting["id"], key, json.loads(job[0])["job_id"], True,
                                       board_facts={"needs_3d": False, "reads": True, "own_pages": False}):
                raise RuntimeError("The local receipt was refused.")
        # The producer coalesces generations for 30 seconds.
        sleep(max(0, 31 - (monotonic() - mark)))
        paths = app.extensions["publication_paths"]
        _, before = _current(paths, app.extensions["publication_keyring"])
        assert not any(item["slug"] == waiting["slug"] for item in before["games"][0]["records"])
        seed_demo.publish(app, root)
        manifest, after = _current(paths, app.extensions["publication_keyring"])
        assert any(item["slug"] == waiting["slug"] for item in after["games"][0]["records"])
        print(f"Editor — local render stand-in accepted. Signed generation {manifest['generation']} includes {waiting['title']}.")


if __name__ == "__main__":
    main()
