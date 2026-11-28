#!/usr/bin/env python3
"""Check, in a real browser, that the screenshot worker starts a game before its picture.

Runs scripts/screenshot_browser.py with play on the made-up games in tests/fixtures/screenshot-play, one at a time.
Each of them draws a magenta square in its top-left corner only while it is being played. The check passes when every
game ends as expected: a picture with the square (play), or no picture for class-code, which needs a code only the
teacher knows.

Needs a Python with Playwright and its Chromium (it is not in the portal's lock):
  python scripts/verify_screenshot_play.py --python <venv>/bin/python --browsers <PLAYWRIGHT_BROWSERS_PATH> --output <dir>
"""
import argparse
import base64
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

PORTAL = Path(__file__).resolve().parents[1]
GAMES = PORTAL / "tests" / "fixtures" / "screenshot-play"
# What each made-up game must give: "play" is a picture that shows the magenta square.
EXPECTED = {
    "already-playing": ("as-loaded", "play"), "canvas-space-to-start": ("gameplay", "play"),
    "class-code": ("title", "no picture"), "countdown": ("gameplay", "play"),
    "difficulty-picker": ("gameplay", "play"), "ends-quickly": ("gameplay", "play"),
    "form-posts-away": ("gameplay", "play"), "form-start": ("gameplay", "play"),
    "how-to-play-modal": ("gameplay", "play"), "leaves-page": ("gameplay", "play"),
    "mandarin-start": ("gameplay", "play"),
    "multi-page": ("gameplay", "play"), "prompt-name": ("gameplay", "play"),
}


def shows_play(png):
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        red, green, blue = image.convert("RGB").getpixel((50, 50))
    return red > 220 and green < 40 and blue > 220


def run(python, browsers, name):
    job = {"root": str(GAMES / name), "entry": "index.html", "allow_remote": False, "play": True, "trial": True}
    with tempfile.TemporaryDirectory(prefix="cbg-play-check-") as temporary:
        environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": temporary, "TMPDIR": temporary,
                       "LANG": "en_US.UTF-8"}
        if browsers:
            environment["PLAYWRIGHT_BROWSERS_PATH"] = browsers
        started = time.monotonic()
        process = subprocess.run([python, "-B", str(PORTAL / "scripts" / "screenshot_browser.py")],
                                 input=json.dumps(job).encode(), capture_output=True, env=environment,
                                 cwd=temporary, timeout=120)
    lines = process.stderr.decode("utf-8", "replace").strip().splitlines()
    log = [json.loads(line[9:]) for line in lines if line.startswith("CBG_PLAY:")]
    outcome = next((item["outcome"] for item in reversed(log) if "outcome" in item), "none")
    image = base64.b64decode(process.stdout) if process.returncode == 0 else None
    result = "no picture" if image is None else ("play" if shows_play(image) else "menu")
    return {"game": name, "outcome": outcome, "picture": result, "seconds": round(time.monotonic() - started, 1),
            "failure": lines[-1] if process.returncode and lines else "",
            "actions": [item.get("action") for item in log if item.get("action")]}, image


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--browsers", default="")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results, failed = [], 0
    for name in sorted(EXPECTED):
        result, image = run(args.python, args.browsers, name)
        if image:
            (args.output / f"{name}.png").write_bytes(image)
        result["passed"] = (result["outcome"], result["picture"]) == EXPECTED[name]
        failed += not result["passed"]
        results.append(result)
        print(("ok   " if result["passed"] else "FAIL ") + json.dumps(result, ensure_ascii=False), flush=True)
    (args.output / "report.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(results) - failed} of {len(results)} made-up games as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
