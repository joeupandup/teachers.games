#!/usr/bin/env python3
"""Local-only CDP transport rehearsal with disposable synthetic game files.

This proves Playwright's remote protocol/interception path, not Cloudflare
account compatibility. It never imports the app, opens live storage or reads a
real browser profile. Run Cloudflare's explicit --check separately after setup.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image

from screenshot_browser import capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="cbg-cdp-proof-") as temporary:
        root = Path(temporary)
        profile, game = root / "profile", root / "game"
        profile.mkdir()
        game.mkdir()
        (game / "index.html").write_text('''<!doctype html><link rel="stylesheet" href="style.css">
<div id="proof"></div><img src="tile.png"><script src="game.js"></script>''')
        (game / "style.css").write_text('body{margin:0;background:#000080}#proof{width:200px;height:200px}img{position:absolute;left:300px;top:0;width:100px;height:100px}')
        (game / "game.js").write_text("if(typeof RTCPeerConnection==='undefined' && typeof WebTransport==='undefined')document.getElementById('proof').style.background='#00ff00';")
        Image.new("RGB", (100, 100), "#ff0000").save(game / "tile.png")
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in game.iterdir()}
        process = subprocess.Popen([args.executable, "--headless=new", "--remote-debugging-port=0",
            "--user-data-dir=" + str(profile), "--no-first-run", "--disable-background-networking",
            "--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 12
            port_file = profile / "DevToolsActivePort"
            while not port_file.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if not port_file.exists():
                raise RuntimeError("Disposable local CDP browser did not start.")
            port, websocket = port_file.read_text().splitlines()[:2]
            cdp = {"endpoint": "ws://127.0.0.1:" + port + websocket, "headers": {}}
            preflight = capture({"preflight": True, "cdp": cdp})
            result = capture({"root": str(game), "entry": "index.html", "allow_remote": False, "cdp": cdp})
            image = Image.open(io.BytesIO(result)).convert("RGB")
            assert image.size == (1280, 720)
            assert image.getpixel((50, 50)) == (0, 255, 0), "Script or peer-network restriction missing"
            assert image.getpixel((350, 50)) == (255, 0, 0), "Private image asset was not fulfilled"
            assert image.getpixel((600, 500)) == (0, 0, 128), "Private stylesheet was not fulfilled"
            after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in game.iterdir()}
            assert before == after, "Original fixture bytes changed"
            print(json.dumps({"local_cdp_transport": True, "private_multifile_assets": True,
                              "offline_context": True, "original_bytes_unchanged": True,
                              "preflight_png_bytes": len(preflight), "image_bytes": len(result),
                              "cloudflare_account_verified": False}))
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
