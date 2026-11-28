#!/usr/bin/env python3
"""Check package Fetch boundaries in Chrome against the actual player paths."""
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_folder_upload import FolderUploadTests

CHECK = '''
async function read(address) {
  try { return await (await fetch(address)).text(); } catch { return "blocked"; }
}
Promise.all([
  read("inside.json"),
  read(URL.createObjectURL(new Blob(["object URL"]))),
  read(location.origin + "/outside-package.json"),
  read(location.origin.replace("127.0.0.1", "localhost") + "/outside-package.json")
]).then(outcomes => document.body.dataset.outcomes = JSON.stringify(outcomes));
'''


SCRIPT = '<!doctype html><p>Package fixture</p><script>' + CHECK + '</script>'


def main():
    from flask import Flask, Response, request
    from werkzeug.serving import WSGIRequestHandler, make_server

    fixture = FolderUploadTests()
    fixture.setUp()
    servers = []
    try:
        from app.services.publication.headers import release_headers

        files = [("index.html", SCRIPT.encode()), ("inside.json", b'{"package":true}')]
        for title, action in (("Network proof public", "publish"), ("Network proof draft", "draft")):
            with fixture.post(files, title=title, action=action) as response:
                if response.status_code != 302:
                    raise RuntimeError(f"The {action} fixture upload failed.")
            game = fixture.latest()
            if action == "publish":
                public = game
            else:
                draft = game
        admin = fixture.fx.login("operator")
        with admin.get(f"/admin/listings/{public['id']}") as response:
            if response.status_code != 200:
                raise RuntimeError("Could not open the staff inventory.")
        account_cookie = fixture.fx.app.config["SESSION_COOKIE_NAME"]

        class Quiet(WSGIRequestHandler):
            def log(self, *_args):
                pass

        app = Flask(__name__)
        release = "/r/" + "a" * 64 + "/"
        assets = {"index.html": SCRIPT, "check.js": CHECK, "inside.json": '{"package":true}'}

        @app.get("/wrapper")
        def wrapper():
            return f'<iframe sandbox="allow-scripts" src="{release}index.html"></iframe>'

        @app.get(release + "<name>")
        def file(name):
            if name not in assets:
                return Response(status=404)
            origin = request.host_url.rstrip("/")
            policy = release_headers(name, origin + release, allow=(origin,))
            return Response(assets[name], headers=policy)

        for instance in (fixture.fx.app, app):
            server = make_server("127.0.0.1", 0, instance, threaded=True, request_handler=Quiet)
            servers.append(server)
            Thread(target=server.serve_forever, daemon=True).start()
        origin, play = (f"http://127.0.0.1:{server.server_port}" for server in servers)
        input_data = {"origin": origin, "play": play, "public": public, "draft": draft,
                      "cookie": account_cookie, "owner": fixture.fx.owner.get_cookie(account_cookie).value,
                      "admin": admin.get_cookie(account_cookie).value}
        subprocess.run(["node", str(Path(__file__).with_name("probe_shelf_network.cjs"))],
                       input=json.dumps(input_data), text=True, check=True)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        fixture.doCleanups()


if __name__ == "__main__":
    main()
