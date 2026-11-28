#!/usr/bin/env python3
"""Exercise the approval queue and local producer using synthetic, disposable data."""
import argparse
from datetime import timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

from tests import test_security_gauntlet_w2d_authz as authz

FIXTURE_KEY = bytes(range(32))
PLAY_ORIGIN = "https://play.example.test"
POINTER = "catalogue/v4/current.json"
KEY_NAME = "demo-hs256.key"
STANDARD = "starter.standard.questions"
LESSON_KID = "demo-lesson"
LESSON_SEED = bytes(reversed(range(32)))
LESSON_PUBLIC_KEY = "demo-lesson-ed25519-public.key"
NODE_VERIFIER = PORTAL / "tests/verify_publication_output.cjs"


def _form(fixture, path):
    with fixture.admin.get(path) as page:
        assert page.status_code == 200, page.status_code
        return dict(re.findall(r'type="hidden" name="([a-z_0-9]+)" value="([^"]*)"', page.get_data(as_text=True)))


def fixture_approval(fixture, slug="publisher-demo", *, inner_frames=(), approved_at=None, contact_files=()):
    from contextlib import nullcontext
    from unittest.mock import patch

    from app.db import get_db
    from app.services import publication_queue as queue
    from app.storage_paths import resolve_under_game_version

    game = fixture._game(slug)
    game_id = game["id"]
    with get_db() as db:
        version = db.execute("SELECT * FROM game_versions WHERE game_id=?", (game_id,)).fetchone()
        path = resolve_under_game_version(version["html_path"], game["public_id"], version["version_number"])
        (path.parent / "roster.csv").write_text("name\nprivatecsvmarkerfixture\n", encoding="utf-8")
    review = f"/admin/listings/{game_id}"
    with fixture._post(fixture.admin, review, {**_form(fixture, review), "action": "grant_trust"}) as result:
        assert result.status_code == 302, result.status_code
    fields = _form(fixture, review)
    controlled_clock = patch.object(queue, "utcnow", return_value=approved_at) if approved_at else nullcontext()
    with controlled_clock, fixture._post(fixture.admin, review, {
        **fields, "action": "approve", "no_picture": "1",
        "start": "Tap Start", "move": "Tap an answer", "play_step": "Reach the question",
        "contact_file": list(contact_files),
    }) as result:
        assert result.status_code == 302, result.status_code
    with get_db() as db:
        queue.write_lock(db)
        row = db.execute("SELECT approved_sha256 FROM catalogue_listings WHERE game_id=?", (game_id,)).fetchone()
        job = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game_id}",)).fetchone()
        assert queue.render_result(db, game_id, row["approved_sha256"], json.loads(job["value_bytes"])["job_id"],
                                   True, board_facts={"needs_3d": False, "reads": True, "own_pages": bool(inner_frames)},
                                   inner_frames=inner_frames)
    return game_id, fields["release_digest"]


def setup(fixture, public, scratch):
    from app import config
    from app.services.publication.files import Paths
    from app.services.publication.producer import Publisher
    from app.services.publication.records import Catalogue
    from app.services.publication.signing import Keyring
    from app.services.security import utcnow

    origin = Paths.from_settings({"public": public, "private": scratch / "private", "control": scratch / "control"},
                                 config.STORAGE)
    fixture.app.extensions["publication_paths"] = origin
    with fixture._create_game(fixture.alice, "Publisher demo", action="publish", attested=True, html=(
        "<!DOCTYPE html><html><head><title>Fractions</title></head><body>"
        "<button>Start fractions</button><p>Numerator denominator fractions</p></body></html>"
    )) as result:
        assert result.status_code == 302, result.status_code
    with fixture._create_game(fixture.bob, "Members fixture", action="publish", attested=True, html=(
        "<!DOCTYPE html><html><body><p>membersmarkerfixture</p></body></html>"
    )) as result:
        assert result.status_code == 302, result.status_code
    member = fixture._game("members-fixture")
    with fixture._post(fixture.admin, f"/admin/games/{member['id']}/status", {"carousel": "1"}) as result:
        assert result.status_code == 302, result.status_code
    game_id, release = fixture_approval(fixture)
    clock = [utcnow()]
    keyring = Keyring({"demo": FIXTURE_KEY}, "demo")
    publisher = Publisher(origin, keyring, Catalogue(PLAY_ORIGIN, "https://teachers.games"),
                          checkpoint=lambda data, **kw: data, additions=True, clock=lambda: clock[0])
    return publisher, clock, game_id, release


def lesson_game(fixture):
    inner_path = "inner/help.html"
    template = (PORTAL / "tests/fixtures/lesson-ready-preview.html").read_text(encoding="utf-8")
    help_view = f"""<button id="game-help" type="button">How to play</button>
<div id="game-help-panel"></div>
<script>
document.getElementById('game-help').addEventListener('click', () => {{
  const frame = document.createElement('iframe');
  frame.title = 'How to play';
  frame.src = '{inner_path}';
  document.getElementById('game-help-panel').replaceChildren(frame);
}}, {{once: true}});
</script>"""
    entry = template.replace("</body>", help_view + "\n</body>")
    inner = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>How to play</title></head>
<body><h1>How to play</h1><p>Read the question aloud. Pick the next question when the class is ready.</p></body></html>"""
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("index.html", entry)
        archive.writestr(inner_path, inner)
    package.seek(0)
    with fixture._post(fixture.alice, "/dashboard/games/new", {
        "title": "Lesson questions fixture", "ingest_path": "static_zip",
        "package": (package, "lesson-questions.zip"), "licence_id": str(fixture._licence_id("cc-by-4")),
        "action": "publish", "ownership_attested": "1",
    }, content_type="multipart/form-data") as result:
        assert result.status_code == 302, result.status_code
    slug = "lesson-questions-fixture"
    game = fixture._game(slug)
    game_id = game["id"]
    with fixture._post(fixture.admin, f"/admin/games/{game_id}/lesson-trust",
                       {"version": "1", "trusted": "1"}) as result:
        assert result.status_code == 302, result.status_code
    return fixture_approval(fixture, slug, inner_frames=(inner_path,))



def reviewed_lesson(fixture, *, source="teacher-notes", review=True):
    from app.db import get_db
    from tests.test_lesson_moderation import LESSON_TEXT

    fixture.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=("en",))
    saved = fixture._post(fixture.alice, "/api/community/lesson-records", {"source": source, "text": LESSON_TEXT})
    assert saved.status_code == 201, saved.get_data(as_text=True)
    with get_db() as db:
        row = db.execute("SELECT * FROM game_cartridges WHERE public_id=?", (saved.json["public_id"],)).fetchone()
        category = db.execute("SELECT code FROM taxonomy_values WHERE facet='topic' AND status='live' ORDER BY id"
                              ).fetchone()["code"]
    if not review:
        return row

    def post(client, url, payload):
        result = client.post(url, json=payload, headers={"X-CSRF-Token": fixture._csrf(client)})
        assert result.status_code == 200, result.get_data(as_text=True)
        return result.json

    submission = post(fixture.alice, "/api/community/lesson-records/list", {
        "id": saved.json["public_id"], "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
        "categories": [category], "credit": False,
    })
    post(fixture.admin, "/api/admin/lesson-reviews/action", {
        "public_id": submission["public_id"], "action": "list", "reason": "Synthetic demo review",
        "read": True, "submission_id": submission["submission_id"], "version": submission["version"],
    })
    return row


def prepare_voice(fixture, row, scratch, *, grant=True):
    from app.db import get_db
    from app.services.lesson_records import format, store
    from app.services.lesson_voice import worker

    engine = worker.provider("stand-in", testing=True)
    with get_db() as db:
        lesson = store.read_version(db, row, 1)
        worker.enqueue(db, row, lesson, engine)
    assert worker.prepare_next(engine, lock_path=scratch / "voice.lock")
    with get_db() as db:
        if grant:
            assert worker.add_test_grant(db, row["id"], 1, format.lesson_key(lesson), "public", None, testing=True)
        pack = worker.granted_pack(db, row["id"], 1, "author", testing=True)
    assert pack
    return lesson, pack


def fixture_lesson_signer(scratch):
    seed = scratch / "lesson.seed"
    seed.write_bytes(LESSON_SEED)
    return patch.dict(os.environ, {"LESSON_SIGNING_KID": LESSON_KID, "LESSON_SIGNING_KEY_FILE": str(seed)})


def demonstrate(fixture, public, scratch, *, check=None, keep_published=False):
    from app.services.publication.operations import Checkpoints, LocalMonitor
    from app.services.publication.producer import _current

    publisher, clock, game_id, release = setup(fixture, public, scratch)
    publisher.checkpoint = Checkpoints(publisher.paths, publisher.signer, LocalMonitor(scratch / "monitor"),
                                      initialize=True, clock=lambda: clock[0])
    assert publisher.run() == "published"
    manifest, docs = _current(publisher.paths, publisher.signer)
    assert [item["game_id"] for item in docs["games"][0]["records"]] == [game_id]
    first_approval = docs["games"][0]["records"][0]["approval"]["approved_at"]
    assert publisher.run() == "unchanged"
    if check:
        check("Published", public, manifest, docs)
    if keep_published:
        return
    with fixture._post(fixture.admin, f"/admin/games/{game_id}/status", {"status": "unpublished"}) as result:
        assert result.status_code == 302 and result.headers.get("X-CBG-Withdrawal") is None, result.status_code
    assert not (public / "r" / release).exists(), "The approved tree remained after the admin request."
    clock[0] += timedelta(minutes=1)
    assert publisher.run() == "published"
    manifest, docs = _current(publisher.paths, publisher.signer)
    assert docs["games"][0]["records"] == []
    assert [item["game_id"] for item in docs["withdrawn"][0]["entries"]] == [game_id]
    if check:
        check("Withdrawn", public, manifest, docs)

    with fixture._post(fixture.admin, f"/admin/games/{game_id}/status", {"status": "published"}) as result:
        assert result.status_code == 302, result.status_code
    fixture_approval(fixture, approved_at=clock[0] + timedelta(seconds=1))
    # Acknowledge the change barrier against the already withdrawn generation.
    assert publisher.run() == "unchanged"
    lesson_id, lesson_release = lesson_game(fixture)
    clock[0] += timedelta(minutes=1)
    with fixture_lesson_signer(scratch):
        lesson = reviewed_lesson(fixture)
        _, pack = prepare_voice(fixture, lesson, scratch)
        assert publisher.run() == "published"
    manifest, docs = _current(publisher.paths, publisher.signer)
    listed = {record["game_id"]: record for record in docs["games"][0]["records"]}
    assert set(listed) == {game_id, lesson_id}
    assert listed[game_id]["approval"]["approved_at"] > first_approval
    ready = listed[lesson_id]["release"]
    assert ready["lesson"]["turn"] is True
    assert ready["inner_frames"] == ["inner/help.html"]
    assert (public / "r" / lesson_release / "inner" / "help.html").is_file()
    entry = (public / "r" / lesson_release / "index.html").read_text()
    assert "createElement('iframe')" in entry and "frame.src = 'inner/help.html'" in entry
    assert any(entry.get("ready") == STANDARD for shelf in docs["lesson-shelves"][0]["shelves"]
               for entry in shelf["entries"])
    assert (public / "v" / "1" / (pack["sha256"] + ".json")).read_bytes() == bytes(pack["payload"])
    if check:
        check("Lesson ready", public, manifest, docs)


def print_tree(title, public, manifest, _):
    print(f"{title} generation {manifest['generation']}")
    for path in sorted(public.rglob("*")):
        print(path.relative_to(public).as_posix() + ("/" if path.is_dir() else ""))


def snapshot(root, destination):
    """Retain immutable files via hard links as the live pointer advances."""
    destination.mkdir()
    for source in sorted(root.rglob("*")):
        target = destination / source.relative_to(root)
        if source.is_dir():
            target.mkdir()
        else:
            os.link(source, target, follow_symlinks=False)


def write_readme(root, manifests, argv):
    environment = ["CBG_SKIP_DOTENV=1"]
    if os.environ.get("CBG_AJV_ROOT"):
        environment.append("CBG_AJV_ROOT=" + os.environ["CBG_AJV_ROOT"])
    command = shlex.join(["env", *environment, sys.executable, "-B", str(Path(__file__).resolve()), *argv])
    generations = "\n".join(
        f"generation-{item['generation']}/    {item['kind']}, issued {item['issued_at']}, "
        f"{item['counts']['listed']} listed / {item['counts']['withdrawn']} withdrawn" for item in manifests)
    (root / "README.txt").write_text(
        "Synthetic ClassBoardGames.com sync fixture. Content terms are empty under D75.\n"
        "Every generation folder is a separate snapshot of the same play docroot. Serve one at a time.\n"
        f"Pinned play origin {PLAY_ORIGIN}. Use a loopback fixture transport for HTTP reads.\n"
        f"Pointer GET /{POINTER}. Resolve its manifest and manifest-relative blob paths under /catalogue/v4/.\n"
        f"HS256 kid demo. Read the raw 32-byte key from {KEY_NAME}, outside the docroot.\n"
        f"Epoch {manifests[0]['epoch']}.\n\n{generations}\n\n"
        "To test successive states, keep the sync job's state and switch the docroot in listed order.\n"
        "Use a fresh fixture or a fixture clock within the signed freshness window.\n"
        "Generation 3 offers the standard lesson plus a reviewed lesson with a synthetic voice pack.\n"
        f"Use Ed25519 kid {LESSON_KID} and the raw 32-byte public key {LESSON_PUBLIC_KEY} to verify its seal.\n"
        "The sealed share names the pack's hash and byte length. Fetch /v/1/<hash>.json.\n"
        "The lesson-ready game also offers a plain inner/help.html page.\n\n"
        f"Command used (run from {Path.cwd()}):\n{command}\n",
        encoding="utf-8")


def node_check_available():
    try:
        preflight = subprocess.run(["node", str(NODE_VERIFIER), "--check-dependency"],
                                   capture_output=True, timeout=5)
        return preflight.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save generation folders, key and README at a new path outside Git.")
    parser.add_argument("--check-node", action="store_true", help="Validate each generation with the offline Ajv verifier.")
    parser.add_argument("--keep-published", action="store_true", help="Only make generation 1.")
    args = parser.parse_args()
    if args.check_node and not node_check_available():
        parser.exit(2, "Node verification requires Node and local Ajv 8 (CBG_AJV_ROOT). Omit --check-node to run the Python demo.\n")
    if args.output:
        args.output = args.output.resolve()
        if args.output.exists() or any((p / ".git").exists() for p in args.output.parents):
            parser.error("Choose a new output path outside a Git workspace.")
        args.output.mkdir(parents=True)
        from app.services.publication.files import atomic

        atomic(args.output / KEY_NAME, FIXTURE_KEY, private=True)
        from app.services.lesson_seals import PureSigningKey

        atomic(args.output / LESSON_PUBLIC_KEY, PureSigningKey(LESSON_SEED).public_key_bytes)
    print("Synthetic local demo. Content terms are empty under D75.")
    fixture = authz._AuthzApp()
    manifests = []
    try:
        fixture.setUp()
        with TemporaryDirectory(dir=args.output.parent if args.output else None) as name:
            scratch = Path(name)
            public = scratch / "public"

            def show(title, root, manifest, docs):
                read_root = root
                if args.output:
                    read_root = args.output / f"generation-{manifest['generation']}"
                    snapshot(root, read_root)
                print_tree(title, read_root, manifest, docs)
                manifests.append(manifest)
                if args.check_node:
                    command = ["node", str(NODE_VERIFIER), str(read_root)]
                    if args.output:
                        command.extend(str(args.output / name) for name in (KEY_NAME, LESSON_PUBLIC_KEY))
                    subprocess.run(command, check=True, timeout=30)

            demonstrate(fixture, public, scratch, check=show, keep_published=args.keep_published)
            if args.output:
                write_readme(args.output, manifests, sys.argv[1:])
                print(f"Fixture saved to {args.output}")
    finally:
        fixture.doCleanups()
        if hasattr(fixture, "_tmp"):
            fixture.tearDown()


if __name__ == "__main__":
    main()
