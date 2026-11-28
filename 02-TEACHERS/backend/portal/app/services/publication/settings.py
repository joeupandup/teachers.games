"""Load the producer's explicit local settings and private catalogue keyring."""
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from ... import config
from .files import Paths, PublicationError
from .signing import Keyring


def settings():
    name = os.environ.get("CBG_PUBLICATION_SETTINGS")
    return json.loads(Path(name).read_bytes()) if name else None


def paths(values):
    return Paths.from_settings(values, config.STORAGE)


def origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.port or parsed.username is not None
            or value != f"https://{parsed.hostname}"):
        raise PublicationError("An exact HTTPS origin is required.")
    return value


def keyring(values, roots):
    path = Path(values["keyring"]).resolve()
    if (path.is_relative_to(roots.public) or path.stat().st_mode & 0o077):
        raise PublicationError("The keyring must be private and outside the play origin.")
    payload = json.loads(path.read_bytes())
    keys = {kid: base64.b64decode(value, validate=True) for kid, value in payload["keys"].items()}
    return Keyring(keys, payload["active"],
                   forbidden=(config.SECRET_KEY.encode(), *(value.encode() for value in config.LAUNCH_HMAC_KEYRING.values())))
