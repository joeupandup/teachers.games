"""Delivery of trusted portal resources only. Game files use separate endpoints."""
from functools import lru_cache
import gzip
import stat
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from flask import request, send_file
from werkzeug.security import safe_join

VERSIONED = (".css", ".js", ".mjs")
TEXT = VERSIONED + (".json", ".txt")
FONTS = "revival/assets/fonts/"
YEAR = 365 * 24 * 60 * 60


def _version(app, filename):
    """Bound the caches to real files inside the same directory Flask serves."""
    joined = safe_join(app.static_folder, filename)
    if not joined:
        return None
    path = Path(joined)
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return None
    except (OSError, ValueError):
        return None
    return path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=768)
def _digest(version):
    return sha256(version[0].read_bytes()).hexdigest()


@lru_cache(maxsize=128)
def _packed(version):
    raw = version[0].read_bytes()
    packed = gzip.compress(raw, compresslevel=9, mtime=0)
    if len(packed) >= len(raw):
        return None
    return packed, "gzip-" + sha256(packed).hexdigest()


def install(app):
    original = app.view_functions["static"]

    @app.url_defaults
    def fingerprint(endpoint, values):
        if endpoint != "static" or not app.config["LIGHT_FIRST_VISIT"]:
            return
        name = values.get("filename", "")
        if name.endswith(VERSIONED) and "v" not in values:
            version = _version(app, name)
            if version:
                values["v"] = _digest(version)[:20]

    def serve(filename):
        font = filename.startswith(FONTS) and filename.endswith(".woff2")
        if not app.config["LIGHT_FIRST_VISIT"] or not (font or filename.endswith(TEXT)):
            return original(filename=filename)
        version = _version(app, filename)
        if not version:
            return original(filename=filename)
        # Choose the representation before Flask evaluates If-None-Match.
        # Ranges (including If-Range) always address the original byte stream.
        packed = None
        if not font and "Range" not in request.headers and request.accept_encodings["gzip"] > 0:
            packed = _packed(version)
        if packed:
            body, tag = packed
            response = send_file(BytesIO(body), download_name=version[0].name, etag=tag,
                                 last_modified=version[4] / 1_000_000_000)
            response.headers["Content-Encoding"] = "gzip"
        else:
            response = original(filename=filename)
        if font:
            # Only trust the existing filename convention when the bytes agree.
            verified = filename.endswith("-" + _digest(version)[:12] + ".woff2")
        else:
            response.vary.add("Accept-Encoding")
            verified = (filename.endswith(VERSIONED) and "v" in request.args
                        and request.args.getlist("v") == [_digest(version)[:20]])
        # Old tabs still get a usable file. Never make a mismatched or stale URL
        # immutable, including when a release raced this request.
        if verified and response.status_code in (200, 206, 304) and _version(app, filename) == version:
            response.headers["Cache-Control"] = f"public, max-age={YEAR}, immutable"
        return response

    app.view_functions["static"] = serve
