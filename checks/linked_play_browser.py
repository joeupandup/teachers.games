"""Optional local Chromium check. Serve synthetic linked pages in memory, with no remote requests."""
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

from PIL import Image


PORTAL = Path(__file__).resolve().parents[1] / "teachers-games/02-TEACHERS/backend/portal"
BASE = """<!doctype html><html><head><title>Math</title><style>
body{background:#123967;color:white;font:bold 60px sans-serif;text-align:center}button{background:pink;font:45px sans-serif;padding:32px;color:#115}#board{background:#275; padding:48px;border:8px solid gold}
</style></head><body>"""
MENU = """<h1>Space maths</h1><button onclick="document.querySelector('main').hidden=false;this.remove();document.querySelector('h1').remove();new Image().src='/interaction'">Play</button><main id="board" hidden><p>Which number comes after 9?</p><button>10</button> <button>11</button> <button>12</button></main>"""

def main():
    subprocess.run(["df", "-h", "."], check=True)
    if min(shutil.disk_usage(p).free for p in (".", Path.home())) < 5*1024**3:
        raise RuntimeError("Insufficient free space for a temporary browser profile")
    sys.path.insert(0, str(PORTAL / "scripts"))
    import screenshot_browser as browser
    job = dict(url="https://classroom.chatgpt.site/", allow_remote=True, linked=True,
               play=True, verify_gameplay=True, menu_ok=False)
    default = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    binary = os.environ.get("TEST_BROWSER", default if Path(default).is_file() else "")
    if binary:
        job["executable"] = binary

    def check(case, html, expected):
        calls = []

        def fetch(url, *, timeout, document):
            calls.append((url, document))
            assert url == job["url"] and document
            return 200, {"content-type": "text/html"}, (BASE + html + "</body></html>").encode()

        started = time.monotonic()
        with patch.object(browser, "fetch", side_effect=fetch):
            try:
                image = browser.capture(job)
                assert expected and time.monotonic()-started >= 3.7, case
                assert Image.open(BytesIO(image)).size == (1280, 720)
            except browser.GameNotStarted:
                assert not expected, case
        # A successful Play click tried to request an image. No outbound
        # access of any kind, including a GET, was permitted during play.
        assert calls == [(job["url"], True)], case
        print(case, "passed", flush=True)

    check("Start and reach a question", MENU, True)
    check("Sign-in wall", "<p>Sign in with Google</p>" + MENU, False)
    check("Article", "<article>" + MENU + "</article>", False)
    check("Unresolved menu", "<button>Start</button>", False)
    check("Form", "<form>" + MENU + "</form>", False)
    check("Navigation", "<button onclick=\"location.assign('/other')\">Play</button>", False)


if __name__ == "__main__":
    main()
