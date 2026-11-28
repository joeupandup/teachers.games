#!/usr/bin/env python3
"""PB-17. Exercise an occupied lock and a killed lock holder on disposable SQLite."""
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

from scripts import demo_publish_locally as demo


HOLDER = """
from pathlib import Path
import sys
from app.services.publication.files import Paths
from app.services.publication.locks import file_lock, publication_lock

paths = Paths(*(Path(path) for path in sys.argv[1:]))
with file_lock(paths.control / "publisher.run.lock", 0), publication_lock(paths, "hung-fixture"):
    print("locked", flush=True)
    sys.stdin.buffer.read(1)
"""


def verify(fixture, root):
    from app.db import get_db
    from app.services.publication.locks import LockBusy, publication_lock

    publisher, _, game, release = demo.setup(fixture, root / "public", root)
    assert publisher.run() == "published"
    paths = publisher.paths
    args = [str(paths.public), str(paths.private), str(paths.control)]
    with subprocess.Popen([sys.executable, "-B", "-c", HOLDER, *args], cwd=PORTAL,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            ready, _, _ = select.select([child.stdout], [], [], 20)
            assert ready and child.stdout.readline() == b"locked\n"
            try:
                publisher.run()
            except LockBusy:
                pass
            else:
                raise AssertionError("A second run acquired the occupied run lock.")
            try:
                with publication_lock(paths, "second-fixture", seconds=0):
                    raise AssertionError("A second writer acquired the occupied publication lock.")
            except LockBusy:
                pass
            subprocess.run([PORTAL / "scripts/cbg-kill", *args, f"game {game}"], check=True, timeout=20)
            assert not (paths.public / "r" / release).exists()
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
    with get_db() as db:
        holder = db.execute("SELECT entry_point FROM publication_state WHERE state_key='lock-holder'").fetchone()
        assert holder["entry_point"] == "hung-fixture"
    with publication_lock(paths, "recovered-fixture", seconds=0) as db:
        holder = db.execute("SELECT entry_point FROM publication_state WHERE state_key='lock-holder'").fetchone()
        assert holder["entry_point"] == "recovered-fixture"
    with get_db() as db:
        assert db.execute("SELECT entry_point FROM publication_state WHERE state_key='lock-holder'").fetchone() is None


def main():
    fixture = demo.authz._AuthzApp()
    try:
        fixture.setUp()
        with TemporaryDirectory() as name:
            verify(fixture, Path(name))
        print("PB-17: occupied locks refused, emergency removal worked, and a killed holder was reclaimed.")
    finally:
        fixture.doCleanups()
        if hasattr(fixture, "_tmp"):
            fixture.tearDown()


if __name__ == "__main__":
    main()
