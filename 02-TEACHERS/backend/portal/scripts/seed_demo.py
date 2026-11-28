#!/usr/bin/env python3
"""Seed a new, isolated Teachers.games demo through the portal's own routes."""
import argparse
from contextlib import contextmanager
from base64 import b64encode
import fcntl
from html import unescape
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import demo_content as content, shelf_sources

PLAY_FIXTURE_ORIGIN = "https://127.0.0.1"

PEOPLE = {"lin_editor": "Lin", "classboard": "ClassBoard Games", "mei_teacher": "Mei", "wei_teacher": "Wei", "ana_teacher": "Ana"}
PRODUCTION_SETTINGS = ("DATABASE_URL", "DATABASE_PATH", "STORAGE_ROOT", "CBG_ENV_FILE",
                       "CBG_PUBLICATION_SETTINGS", "ADMIN_BOOTSTRAP_PASSWORD", "CBG_ENVIRONMENT", "TEACHERS_CLEAN_ROOT")


class Refusal(ValueError):
    pass


def loopback_origin(value):
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::([1-9][0-9]{0,4}))?", value or "")
    if not match or match[1] and int(match[1]) > 65535:
        raise Refusal("The demo can serve only at an exact HTTP loopback origin.")
    return value


def refuse_clean(database, storage):
    if (storage / ".teachers-games-clean.json").exists():
        raise Refusal("The clean Teachers.games storage cannot be seeded.")
    if database.is_file() and database.stat().st_nlink == 1 and database.stat().st_size:
        from contextlib import closing

        with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as reader:
            if reader.execute("SELECT 1 FROM sqlite_master WHERE name='teachers_clean_identity'").fetchone():
                raise Refusal("The clean Teachers.games database cannot be seeded.")


def private_file(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as output:
        output.write(data)


def json_file(path, document):
    private_file(path, (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode())


@contextmanager
def target(database, storage, confirmed):
    if not confirmed:
        raise Refusal("Use --this-is-a-demo with new, dedicated database and storage paths.")
    if any(os.environ.get(key) for key in PRODUCTION_SETTINGS):
        raise Refusal("Clear the existing portal settings before starting a demo.")
    if database.is_symlink() or storage.is_symlink() or database.parent.resolve() != storage.parent.resolve():
        raise Refusal("Use distinct database and storage paths in the same private folder.")
    parent = database.parent.resolve(strict=True)
    database, storage = parent / database.name, parent / storage.name
    if (database == storage or parent.stat().st_uid != os.getuid() or parent.stat().st_mode & 0o077
            or parent.is_relative_to(content.ROOT) or parent.is_relative_to(content.SHARED_MAC)):
        raise Refusal("Use a separate demo folder owned by you with mode 0700.")
    refuse_clean(database, storage)
    reserved = {"demo-seed.lock", "demo-complete.json", "demo-passwords.json", "demo-settings.json",
                "demo-lesson.key", "demo-lesson-next.key", "demo.env", "demo-publisher.json", "demo-hs256.json", "play", "publication", "control", "checkpoint"}
    if database.name in reserved or storage.name in reserved:
        raise Refusal("Choose distinct filenames for the database and storage.")
    with os.fdopen(os.open(parent / "demo-seed.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = parent / "demo-complete.json"
        if done.is_file() and not done.is_symlink():
            receipt = json.loads(done.read_bytes())
            if (receipt["database"] == str(database) and receipt["storage"] == str(storage)
                    and database.is_file() and database.stat().st_ino == receipt["inode"] and storage.is_dir()):
                yield parent, database, storage, receipt
                return
            raise Refusal("Those paths do not match the completed demo.")
        if set(parent.iterdir()) - {database, storage, parent / "demo-seed.lock"}:
            raise Refusal("The demo folder must contain only the new database and storage paths.")
        if storage.exists() and (not storage.is_dir() or any(storage.iterdir())):
            raise Refusal("The demo storage must be empty.")
        if database.exists():
            if not database.is_file() or database.stat().st_nlink != 1:
                raise Refusal("Use an empty, unshared SQLite database file.")
            with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as db:
                if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    raise Refusal("The demo database must be empty.")
        storage.mkdir(mode=0o700, exist_ok=True)
        yield parent, database, storage, None


def settings(parent, database, storage, passwords, *, portal_origin="http://127.0.0.1"):
    loopback_origin(portal_origin)
    lesson_key = parent / "demo-lesson.key"
    private_file(lesson_key, secrets.token_bytes(32))
    next_key = parent / "demo-lesson-next.key"
    private_file(next_key, secrets.token_bytes(32))
    cfg = {"CBG_DEV": "1", "CBG_SKIP_DOTENV": "1", "SECRET_KEY": secrets.token_hex(48),
           "DATABASE_PATH": str(database), "STORAGE_ROOT": str(storage),
           "PUBLIC_BASE_URL": portal_origin, "SESSION_COOKIE_SECURE": "0",
           "ADMIN_BOOTSTRAP_USERNAME": "lin_editor", "ADMIN_BOOTSTRAP_EMAIL": "lin_editor@example.test",
           "MAIL_ENABLED": "0", "LESSON_SIGNING_KID": "owner-demo",
           "LESSON_SIGNING_KEY_FILE": str(lesson_key), "LESSON_NEXT_SIGNING_KID": "owner-demo-next",
           "LESSON_NEXT_SIGNING_KEY_FILE": str(next_key), "LESSON_LISTING": "review",
           "LESSON_APPROVED_LISTING_LANGUAGES": "en,zh-TW",
           "LESSON_BOARD_LIVE": "1", "LESSON_CODE_SHARE": "1"}
    json_file(parent / "demo-settings.json", cfg)
    return {**cfg, "ADMIN_BOOTSTRAP_PASSWORD": passwords["lin_editor"]}


def apply_settings(values):
    # No inherited deployment settings, .env, proxy or SMTP configuration.
    allowed = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG") if key in os.environ}
    os.environ.clear()
    os.environ.update(allowed | values)


def csrf(client):
    with client.get("/") as response:
        if response.status_code != 200:
            raise Refusal("The demo portal did not start normally.")
    with client.session_transaction() as session:
        return session["_csrf"]


def post(client, path, data):
    return client.post(path, data={**data, "csrf_token": csrf(client)})


def post_json(client, path, data):
    return client.post(path, json=data, headers={"X-CSRF-Token": csrf(client)})


def accounts(app, passwords):
    from app.services import auth_service

    tokens = {}

    def deliver(email, username, url, **_):
        tokens[username] = parse_qs(urlsplit(url).query)["token"][0]
        return {"ok": True}

    clients = {}
    with patch.object(auth_service, "mail_is_configured", return_value=True), patch.object(
        auth_service.mailer, "verification_email", side_effect=deliver
    ):
        for username, name in PEOPLE.items():
            client = clients[username] = app.test_client()
            password = passwords[username]
            if username != "lin_editor":
                with post(client, "/register", {"username": username, "email": username + "@example.test",
                          "display_name": name, "password": password, "password2": password, "accept": "1"}) as response:
                    if response.status_code != 302 or username not in tokens:
                        raise Refusal(f"Sign-up refused the demo account {name}.")
                client.get("/verify-email?token=" + tokens.pop(username)).close()
            with post(client, "/login", {"login": username, "password": password}) as response:
                if response.status_code != 302:
                    raise Refusal(f"Sign-in refused the demo account {name}.")
    return clients


def games(client, editor, workspace, small, refused, *, all_games=False, without=(), lesson_ready=None):
    from app.db import fetchall, get_db

    hybrid = workspace / "01-CLASSBOARDGAMES/game-cartridges/debranded"
    records = shelf_sources.catalogue(workspace)
    ready = lesson_ready if all_games and lesson_ready and lesson_ready.is_dir() else None
    sources = {item.slug: item for item in shelf_sources.sources(small, hybrid, ready)}
    selection = sources if all_games else content.DEFAULT_GAMES
    chosen = [sources[slug] for slug in selection if slug in sources and slug not in without]
    requested = {category["slug"]: category["name"] for source in chosen
                 for category in records.get(source.slug, {}).get("classification", {}).get("categories", [])}
    for slug, name in requested.items():
        post(editor, "/admin/categories", {"slug": slug, "name": name}).close()
    with get_db() as db:
        cats = {row["slug"]: row["id"] for row in fetchall(db, "SELECT id,slug FROM categories")}
        licence = db.execute("SELECT id FROM licences WHERE is_default=1").fetchone()[0]
    results = []
    for source in chosen:
        if not all_games and len(results) >= 12:
            break
        game = records.get(source.slug)
        if not game:
            refused.append(f"{source.slug} — The accepted catalogue has no title, summary and classification.")
            continue
        title = game["title"]
        categories = [str(cats[item["slug"]]) for item in game["classification"]["categories"]]
        try:
            cover = shelf_sources.cover(workspace, game)
            if cover is None:
                raise ValueError("The accepted catalogue does not name a card picture.")
            entry, bundle = source.upload()
            with cover.open("rb") as picture:
                fields = {"title": title, "summary": game["summary"], "categories": categories,
                          "action": "publish", "ownership_attested": "1", "licence_id": str(licence),
                          "thumbnail": (picture, cover.name)}
                if bundle is not None:
                    with bundle:
                        fields.update(ingest_path="static_zip", package=(bundle, source.slug + ".zip"))
                        response = post(client, "/dashboard/games/new", fields)
                else:
                    with entry.open("rb") as upload:
                        fields.update(ingest_path="paste", html_upload=(upload, entry.name))
                        response = post(client, "/dashboard/games/new", fields)
            with response:
                match = re.fullmatch(r"/dashboard/games/([0-9]+)/edit", response.headers.get("Location", ""))
                if response.status_code != 302 or not match:
                    errors = re.search(r'<ul class="error-list">(.*?)</ul>', response.get_data(as_text=True), re.S)
                    reasons = re.findall(r"<li>([^<]+)</li>", errors[1]) if errors else []
                    raise Refusal(" ".join(unescape(reason) for reason in reasons) or
                                  f"The upload was refused (HTTP {response.status_code}).")
                with get_db() as db:
                    published = db.execute("SELECT id,slug FROM games WHERE id=? AND status='published'",
                                           (int(match[1]),)).fetchone()
                if published:
                    results.append({"title": title, "source_slug": source.slug,
                                    "slug": published["slug"], "id": published["id"]})
        except (OSError, ValueError) as error:
            refused.append(f"{title} — {error if isinstance(error, ValueError) else 'The source or picture is missing.'}")
    return results


def lessons(clients, workspace, refused):
    from app.services.lesson_records.text import to_text

    examples = workspace / "03-SHARED/contracts/examples-lessons-v1.4"
    samples = [to_text(json.loads((examples / name).read_text())) for name in content.EXAMPLES]
    samples += [f"LESSON\nTitle: {title}\nTaught in: {lang}\n{section}\n{items}\nEND LESSON"
                for title, lang, section, items in content.LESSONS]
    samples.append("LESSON\nTitle: Tomorrow's warm-up\nTaught in: English\nWORDS\nEND LESSON")
    records = []
    teachers = [name for name in clients if name != "lin_editor"]
    root = "/api/community/lesson-records"
    for position, sample in enumerate(samples):
        owner = teachers[position % len(teachers)]
        title = re.search(r"^Title: (.+)$", sample, re.M)[1]
        data = {"source": "teacher-notes", "text": sample}
        with post(clients[owner], root + "/check", data) as response:
            checked = response.json if response.is_json else {}
            if response.status_code != 200:
                refused.append(f"{title} — The Lesson checker refused the request.")
                continue
        with post(clients[owner], root, data) as response:
            if response.status_code != 201:
                refused.append(f"{title} — The Lesson could not be saved (HTTP {response.status_code}).")
                continue
            saved = response.json
        records.append({"owner": owner, "title": title, "id": saved["public_id"],
                        "red": any(item.get("severity") == "red" for item in checked.get("problems", [])),
                        "draft": bool(checked.get("draft")), "text": sample})
    return records


def review_lessons(clients, records, refused):
    from app.db import fetchone, get_db

    listed = []
    with get_db() as db:
        category = fetchone(db, """SELECT code FROM taxonomy_values
            WHERE facet='topic' AND status='live' ORDER BY sort_order,id LIMIT 1""")["code"]
    candidates = [record for record in records if record["title"] in {"Weather words", "Animals around us"}]
    for record in candidates:
        if len(listed) == 2:
            break
        if record["red"] or record["draft"]:
            continue
        data = {"id": record["id"], "rights": True, "no_names": True, "credit": True,
                "ages": {"min": 7, "max": 10}, "categories": [category]}
        with post_json(clients[record["owner"]], "/api/community/lesson-records/list", data) as response:
            if response.status_code != 200:
                refused.append(f"{record['title']} — {response.json.get('error', 'Library submission refused.')}")
                continue
            public = response.json["public_id"]
        with get_db() as db:
            submission = fetchone(db, """SELECT s.id,s.version_number FROM lesson_submissions s
                JOIN lesson_library l ON l.lesson_id=s.lesson_id WHERE l.public_id=? AND s.state='pending'""", (public,))
        if not submission:
            refused.append(f"{record['title']} — No pending editor review.")
            continue
        with post_json(clients["lin_editor"], "/api/admin/lesson-reviews/action", {
             "public_id": public, "action": "list", "read": True,
             "submission_id": submission["id"], "version": submission["version_number"]}) as response:
            if response.status_code != 200:
                refused.append(f"{record['title']} — Editor review was refused.")
            else:
                listed.append(public)
    return listed


def curriculum(client, games, lessons, refused):
    def mutate(suffix, data):
        with post(client, "/api/community/collections" + suffix, data) as response:
            if response.status_code not in (200, 201):
                raise Refusal("The curriculum edit was refused.")
            return response.json["public_id"]

    def revision(key):
        with client.get("/api/studio/collections/" + key) as response:
            return response.json["revision"]

    try:
        root = mutate("", {"title": "Two weeks of classroom English", "kind": "curriculum",
                           "description": "Warm up, practise new words and finish with a class game.",
                           "visibility": "public", "share_confirm": "1", "subject": "English"})
        for i, title in enumerate(("Week 1 · Weather", "Week 2 · Animals"), start=1):
            week = mutate("", {"title": title, "kind": "unit", "parent": root, "revision": revision(root)})
            if len(games) >= i:
                mutate(f"/{week}/items", {"revision": revision(week), "kind": "game", "target_id": games[i-1]["id"]})
            lesson_title = ("Weather words", "Animals around us")[i-1]
            if lesson := next((record for record in lessons if record["title"] == lesson_title), None):
                mutate(f"/{week}/items", {"revision": revision(week), "kind": "note",
                                         "title": lesson_title, "body": lesson["text"]})
        return root
    except Refusal as error:
        refused.append(str(error))
        return None


def approve_games(editor, visitor, games, refused, *, all_games=False):
    from app.db import get_db
    from app.services import publication_queue as queue

    approved, waiting = [], []
    trust_granted = False
    preferred = {"sky-ring-race", "wonder-windfall"}
    candidates = sorted(games, key=lambda game: game["source_slug"] not in preferred)
    for game in candidates:
        if not all_games and len(approved) >= 4 and len(waiting) == 2:
            break
        game_id = game["id"]
        review = f"/admin/listings/{game_id}"
        with editor.get(review) as response:
            markup = response.get_data(as_text=True)
            fields = dict(re.findall(r'type="hidden" name="([a-z_0-9]+)" value="([^"]*)"', markup))
            inner = re.findall(r'href="[^"]+/_preview_session/[^"]+/(inner/[^"?]+)"', markup)
            # The seeded catalogue is a local fixture. Exercise the same approval
            # fields an editor uses without representing this as a real review.
            contacts = [unescape(name) for name in re.findall(r'name="contact_file" value="([^"]+)"', markup)]
        if not fields.get("review"):
            refused.append(f"{game['title']} — The revision could not be reviewed.")
            continue
        if not trust_granted:
            with post(editor, review, {**fields, "action": "grant_trust"}) as response:
                if response.status_code != 302:
                    refused.append("The editor could not grant the demo creator listing trust.")
                    return approved, waiting
            trust_granted = True
        flags = re.findall(r'<p role="status">([^<]+)</p>', markup)
        if not flags and len(waiting) < 2:
            waiting.append(game["slug"])
            continue
        if not all_games and len(approved) >= 4:
            continue
        with visitor.get("/play-frame/" + game["slug"]) as response:
            if response.status_code != 200:
                refused.append(f"{game['title']} — The demo player could not open the entry.")
                continue
        with post(editor, review, {**fields, "action": "approve", "start": "Open the title screen.",
                  "move": "Choose a card or answer.", "play_step": "Make the first class move.",
                  "contact_file": contacts}) as response:
            if response.status_code != 302:
                flags = re.findall(r'<p role="status">([^<]+)</p>', markup)
                reason = " ".join(unescape(flag) for flag in flags) or f"Board approval refused (HTTP {response.status_code})."
                refused.append(f"{game['title']} — {reason}")
                continue
        with get_db() as db:
            queue.write_lock(db)
            listing = db.execute("SELECT approved_sha256 FROM catalogue_listings WHERE game_id=?", (game_id,)).fetchone()
            job = db.execute("SELECT value_bytes FROM publication_state WHERE state_key=?", (f"render:{game_id}",)).fetchone()
            # This local-only receipt follows a real player load and queue validation. P6 is a separate deployment gate.
            if not listing or not job or not queue.render_result(db, game_id, listing[0], json.loads(job[0])["job_id"],
                      True, board_facts={"needs_3d": False, "reads": True, "own_pages": bool(inner)}, inner_frames=sorted(set(inner))):
                refused.append(f"{game['title']} — The local render receipt was refused.")
                continue
        approved.append(game["slug"])
    return approved, waiting


def publish(app, parent):
    from app.services.publication.operations import Checkpoints, LocalMonitor
    from app.services.publication.producer import Publisher
    from app.services.publication.records import Catalogue

    paths = app.extensions["publication_paths"]
    signer = app.extensions["publication_keyring"]
    checkpoint = Checkpoints(paths, signer, LocalMonitor(parent / "checkpoint"), initialize=True)
    with app.app_context():
        result = Publisher(paths, signer, Catalogue(PLAY_FIXTURE_ORIGIN, "https://teachers.games"),
                           checkpoint=checkpoint, additions=True).run()
    if result not in {"published", "unchanged"}:
        raise Refusal(f"The demo publisher returned {result}.")


def seed(database, storage, workspace, small, confirmed, *, publish_once=False,
         portal_origin="http://127.0.0.1", all_games=False, without=(),
         lesson_ready=shelf_sources.READY_MAC):
    loopback_origin(portal_origin)
    with target(database, storage, confirmed) as (parent, database, storage, completed):
        if completed is not None:
            return None, completed
        # Guarantee the required character classes without depending on the random token.
        passwords = {name: "Demo!" + secrets.choice("0123456789") + secrets.token_urlsafe(21) for name in PEOPLE}
        json_file(parent / "demo-passwords.json", passwords)
        values = settings(parent, database, storage, passwords, portal_origin=portal_origin)
        apply_settings(values)

        from app import config, create_app
        from app.db import fetchone, get_db
        from app.services.publication.files import Paths
        from app.services.publication.signing import Keyring

        app = create_app()
        os.environ.pop("ADMIN_BOOTSTRAP_PASSWORD", None)
        config.ADMIN_BOOTSTRAP_PASSWORD = ""
        from flask import abort, request

        @app.before_request
        def close_signups():
            if app.config.get("DEMO_SIGNUP_CLOSED") and request.endpoint == "auth.register":
                abort(404)

        paths = Paths.from_settings({"public": parent / "play", "private": parent / "publication",
                                     "control": parent / "control"}, storage)
        paths.prepare()
        for name in ("kill-log", "kill-list.txt"):
            private_file(paths.control / name, b"")
        key = secrets.token_bytes(32)
        keyring_file = parent / "demo-hs256.json"
        json_file(keyring_file, {"active": "demo", "keys": {"demo": b64encode(key).decode("ascii")}})
        json_file(parent / "demo-publisher.json", {**{name: str(value) for name, value in vars(paths).items()},
                  "keyring": str(keyring_file), "play_origin": PLAY_FIXTURE_ORIGIN,
                  "teacher_origin": "https://teachers.games", "local_monitor": str(parent / "checkpoint"),
                  "additions": False})
        app.extensions.update(publication_paths=paths, publication_keyring=Keyring({"demo": key}, "demo"))
        with get_db() as db:
            admin = fetchone(db, "SELECT id FROM users WHERE username='lin_editor'")
        if not admin:
            raise Refusal("The portal could not initialize the demo editor.")
        config.PUBLICATION_OWNER_ID = app.config["PUBLICATION_OWNER_ID"] = admin["id"]
        clients = accounts(app, passwords)
        app.config["DEMO_SIGNUP_CLOSED"] = True
        refused = []
        editor, visitor = clients["lin_editor"], app.test_client()
        posted = games(clients["classboard"], editor, workspace, small, refused,
                       all_games=all_games, without=without, lesson_ready=lesson_ready)
        records = lessons(clients, workspace, refused)
        listed = review_lessons(clients, records, refused)
        folder = curriculum(clients["mei_teacher"], posted, records, refused)
        with post_json(clients["mei_teacher"], "/api/community/lesson-playlists", {"playlist":
             {"format": "cbg-playlist/1", "title": "A quick class review", "length": "short", "party": False,
              "lesson": {"ready": "starter.standard.questions"}, "games": [game["slug"] for game in posted[:3]]}}) as response:
            playlist = response.json["id"] if response.status_code == 201 else None
        if not playlist:
            refused.append("The Playlist was refused.")
        approved, waiting = approve_games(editor, visitor, posted, refused, all_games=all_games)
        if publish_once:
            publish(app, parent)
        receipt = {"database": str(database), "inode": database.stat().st_ino, "storage": str(storage),
                   "people": list(PEOPLE), "games": posted, "lessons": [{k: v for k, v in r.items() if k != "text"} for r in records],
                   "listed_lessons": listed, "curriculum": folder, "playlist": playlist, "approved": approved,
                   "queued": waiting, "refused": refused}
        json_file(parent / "demo-complete.json", receipt)
        return app, receipt


def source_arguments(parser):
    default_workspace = content.SHARED_MAC if content.SHARED_MAC.is_dir() else content.ROOT
    parser.add_argument("--workspace", type=Path, default=default_workspace,
                        help="Read-only path to the game pictures, debranded games and accepted Lesson examples.")
    parser.add_argument("--lesson-ready-games", type=Path, default=shelf_sources.READY_MAC,
                        help="Read-only folder of the accepted Lesson-ready small builds.")
    parser.add_argument("--all-games", action="store_true", help="Try the whole owner's shelf.")
    parser.add_argument("--without", default="", help="Comma-separated source slugs to leave out.")
    parser.add_argument("--small-games", type=Path, default=content.SMALL_MAC,
                        help="Read-only path to Classroom-Games-v1.0.1.")


def print_summary(receipt):
    print("This is a disposable local test copy. Nothing was uploaded to a host.")
    print(f"{len(receipt['people'])} people, {len(receipt['games'])} games, {len(receipt['lessons'])} Lessons, "
          f"{len(receipt['listed_lessons'])} listed Lessons, {len(receipt['approved'])} board approvals.")
    print("File acknowledgements and render receipts are local stand-ins. A real board approval requires editorial review and the approval render.")
    for refusal in receipt["refused"]:
        print(refusal)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--this-is-a-demo", action="store_true")
    parser.add_argument("--publish-once", action="store_true", help="Build one signed demo catalogue.")
    source_arguments(parser)
    args = parser.parse_args()
    try:
        app, receipt = seed(args.database, args.storage, args.workspace, args.small_games, args.this_is_a_demo,
                            publish_once=args.publish_once, all_games=args.all_games, without=args.without.split(","),
                            lesson_ready=args.lesson_ready_games)
    except (Refusal, OSError, sqlite3.DatabaseError) as error:
        print(f"Demo refused. {error}", file=sys.stderr)
        return 2
    if app is None:
        print("This demo is already seeded.")
    else:
        print_summary(receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
