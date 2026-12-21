"""Owner-supplied starter source, served without catalogue seeds or account writes."""
import base64
import hashlib
import io
from pathlib import Path
import re
import zipfile

from flask import abort, current_app, send_file


ROOT = Path(__file__).resolve().parents[1] / "starters" / "cbg-quiz"
ASSETS = frozenset({
    "cbg-screen.png", "cbg-wordmark.png", "check.webp", "cross.webp", "gem.webp",
    "heart.webp", "plus.webp", "rocket.webp", "shield.webp", "treasure.webp",
})
SOURCE_FILES = ("index.html", "README.txt", "USE-AND-EDIT.txt", *(
    "assets/" + name for name in sorted(ASSETS)))


def play():
    # Preserve the supplied HTML. Authorize its exact inline script rather than
    # relaxing the portal CSP or modifying any uploaded game's player policy.
    source = (ROOT / "index.html").read_bytes()
    scripts = re.findall(rb"<script>([\s\S]*?)</script>", source)
    hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(script).digest()).decode("ascii") + "'"
                      for script in scripts)
    script_sources = hashes or "'none'"
    head = current_app.extensions.get("teachers_starter_head")
    if head:
        # Add only platform metadata to the response. Keep all source bytes,
        # script hashes, the download and the game itself intact.
        page = source.replace(b"<style>", head() + b"<style>", 1)
        response = send_file(io.BytesIO(page), mimetype="text/html", max_age=0,
                             etag=hashlib.sha256(page).hexdigest())
    else:
        response = send_file(ROOT / "index.html", mimetype="text/html", max_age=0)
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; img-src 'self' data: blob:; style-src 'unsafe-inline'; "
        f"script-src {script_sources}; "
        "font-src 'self'; media-src 'self' data: blob:; connect-src 'none'; "
        "frame-src 'none'; worker-src 'none'; object-src 'none'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    )
    return response


def asset(filename):
    if filename not in ASSETS:
        abort(404)
    return send_file(ROOT / "assets" / filename)


def download():
    # The allowlist contains the starter only: never include user storage,
    # browser-saved questions, configuration, credentials or preview fixtures.
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in SOURCE_FILES:
            entry = zipfile.ZipInfo(name, date_time=(2026, 10, 9, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, (ROOT / name).read_bytes())
    package.seek(0)
    return send_file(package, mimetype="application/zip", as_attachment=True,
                     download_name="classboard-free-quiz-source.zip", max_age=0)
