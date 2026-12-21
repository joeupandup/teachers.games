"""Build the client from its pinned sources for a local preview or a direct stream."""
import base64
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WORLD = HERE.parents[1] / "3D.Portal.Game/GameWell-1.0.13"
WORLD_SUMS = "d10215e5a9c8ffb5cb979a6e7f87f9d1103427caab214f1917d225d80a6dc71a"


def inputs():
    raw = (WORLD / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != WORLD_SUMS:
        raise ValueError("Unexpected Game Well release")
    for line in raw.decode().splitlines():
        digest, name = line.split("  ", 1)
        if name.startswith("app/") and name.endswith((".js", ".json", ".css", ".html", "teachers-games-reward.png")):
            path = WORLD / name
            if path.resolve() != path or sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("Changed Game Well source " + name)


@lru_cache(maxsize=1)
def compile_files():
    subprocess.run(["df","-h","."], cwd=HERE, stdout=sys.stderr, check=True)
    if any(shutil.disk_usage(p).free < 5*1024**3 for p in (HERE, Path.home())):
        raise OSError("Less than 5 GB free")
    inputs()
    node = shutil.which("node") or "/usr/local/bin/node"
    out = subprocess.check_output([node, "tooling/build.mjs"], cwd=HERE, timeout=100)
    data = json.loads(out)
    for name in data:
        if not re.fullmatch(r"[A-Za-z0-9_/-][A-Za-z0-9._/-]+", name) or any(
                not part or part.startswith(".") for part in name.split("/")):
            raise ValueError("Invalid compiled asset")
    return {name: base64.b64decode(body, validate=True) for name, body in data.items()}
