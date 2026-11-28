#!/usr/bin/env python3
"""Install an empty Teachers.games instance and make two one-time setup links."""
import argparse
from contextlib import closing
import fcntl
from getpass import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from urllib.parse import urlsplit

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))
# Import the identity helpers without loading app/__init__ or any local .env.
sys.path.insert(0, str(PORTAL / "app"))
import clean_instance as clean
from scripts import install_mariadb


def private_write(path, text):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(text)


def local_empty(path):
    if not path.exists():
        return
    if not clean.private_file(path):
        raise ValueError("The local database must be a new private file.")
    if not path.stat().st_size:
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise ValueError("The database is not empty. The old portal database is refused.")


def credentials(file, database):
    if not clean.DATABASE_NAME.fullmatch(database):
        raise ValueError("Name the separate database ending in _tg_clean. The old portal database is refused.")
    if not clean.private_file(file) or file.stat().st_size > 4096:
        raise ValueError("Use a private MariaDB connection credential file.")
    try:
        data = json.loads(file.read_text())
        url = install_mariadb.url(data)
        if set(data) != {"database", "user", "password"} or clean.dedicated_database(url)[0] != database:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("The local database credentials do not match the named clean database.") from None
    return data, url


def check_mariadb(data, *, empty=False, identity=None):
    import pymysql

    try:
        db = pymysql.connect(host="localhost", database=data["database"], user=data["user"],
                             password=data["password"], connect_timeout=3)
        with db, db.cursor() as cursor:
            cursor.execute("SELECT DATABASE(), CURRENT_USER()")
            database, account = cursor.fetchone()
            cursor.execute("SHOW GRANTS FOR CURRENT_USER")
            grants = [row[0] for row in cursor.fetchall()]
            if (database != data["database"] or account.split("@", 1)[0] != data["user"]
                    or not install_mariadb.scoped_grants(grants, database, data["user"])):
                raise ValueError("The MariaDB user must have rights only on the named Teachers.games database.")
            if identity is not None:
                cursor.execute("SELECT instance_id FROM teachers_clean_identity WHERE singleton = 1")
                row = cursor.fetchone()
                if not row or row[0] != identity:
                    raise ValueError("The database identity does not match Teachers.games. The old portal database is refused.")
            if empty:
                cursor.execute("""SELECT
                    (SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()) +
                    (SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()) +
                    (SELECT COUNT(*) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA=DATABASE()) +
                    (SELECT COUNT(*) FROM information_schema.EVENTS WHERE EVENT_SCHEMA=DATABASE())""")
                if cursor.fetchone()[0]:
                    raise ValueError("The database is not empty. The old portal database is refused.")
    except pymysql.MySQLError:
        raise ValueError("The named Teachers.games database could not be checked.") from None


def account_contacts(admin, creator, display_name):
    admin, creator = admin.strip().lower(), creator.strip().lower()
    if admin == creator or any(
        len(email) > 190 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) for email in (admin, creator)
    ):
        raise ValueError("Give two distinct, valid account e-mail addresses.")
    name = display_name.strip()
    if not 1 <= len(name) <= 80 or any(ord(char) < 32 for char in name):
        raise ValueError("The creator's display name must be between 1 and 80 characters.")
    return admin, creator, name


def configure(env):
    # This command has no dependency on an inherited app or developer .env.
    for key in tuple(os.environ):
        if key not in {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "TZ", "PYTHONDONTWRITEBYTECODE"}:
            del os.environ[key]
    os.environ.update(env)
    os.environ["CBG_SKIP_DOTENV"] = "1"


def create_identity(identity):
    from app.db import get_db

    with get_db() as db:
        db.execute("CREATE TABLE teachers_clean_identity (singleton INTEGER PRIMARY KEY, instance_id VARCHAR(64) NOT NULL)")
        db.execute("INSERT INTO teachers_clean_identity (singleton, instance_id) VALUES (1, ?)", (identity,))


def create_accounts(origin, contacts):
    from app.db import execute, get_db
    from app.services.security import expires_in, hash_token, iso, new_token

    admin, creator, name = contacts
    links = []
    with get_db() as db:
        now = iso()
        for username, email, display_name, role in (
            ("site_admin", admin, "Site Administrator", "admin"),
            ("creator", creator, name, "teacher"),
        ):
            user = execute(db, """INSERT INTO users
                (username, email, display_name, role, status, password_hash, email_verified_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)""",
                           (username, email, display_name, role, clean.NO_PASSWORD, now, now, now))
            token = new_token()
            execute(db, """INSERT INTO auth_tokens (user_id, purpose, token_hash, expires_at, created_at)
                           VALUES (?, 'password_reset', ?, ?, ?)""",
                    (user.lastrowid, hash_token(token), expires_in(1), now))
            links.append(f"{username}\n{origin}/set-first-password#token={token}")
    return "Each link expires in one hour and works once.\n\n" + "\n\n".join(links) + "\n"


def install(root, database, *, origin=clean.ORIGIN, credential_file=None, contacts):
    root = root.absolute()
    if root.resolve() != root or root == PORTAL or root.is_relative_to(PORTAL) or PORTAL.is_relative_to(root):
        raise ValueError("Use a separate private data directory outside the application's source.")
    if credential_file is None:
        local = urlsplit(origin)
        if (local.scheme != "http" or local.hostname != "127.0.0.1"
                or not local.port or origin != f"http://127.0.0.1:{local.port}"):
            raise ValueError("SQLite clean installs are for loopback rehearsals only.")
        db_path = Path(database).absolute()
        if db_path.parent != root or db_path.suffix != ".sqlite3" or db_path.is_symlink():
            raise ValueError("Explicitly name the private .sqlite3 file inside the new data directory.")
        database_url = ""
    else:
        if origin != clean.ORIGIN:
            raise ValueError(f"The hosted clean installation serves only {clean.ORIGIN}.")
        data, database_url = credentials(credential_file.absolute(), database)
        db_path = root / "unused.sqlite3"

    storage = root / "storage"
    completion = root / ".installed"
    settings = root / "teachers.games.env"
    links_file = root / "owner-setup-links.txt"
    if not root.exists():
        root.mkdir(mode=0o700)
    if not clean.private_directory(root):
        raise ValueError("The Teachers.games data directory must be private and owned by this user.")
    lock = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if clean.private_file(completion):
            identity = clean.identity(root, storage, database_url, db_path)
            if completion.read_text().strip() == identity and clean.private_file(settings):
                if database_url:
                    check_mariadb(data, identity=identity)
                else:
                    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as reader:
                        clean.check_database(reader, identity)
                return None
            raise ValueError("The completed install does not match the named database and storage.")
        if "app.config" in sys.modules:
            raise ValueError("Run a new installation in its own process.")
        if database_url:
            check_mariadb(data, empty=True)
        else:
            local_empty(db_path)
        if set(root.iterdir()) - {db_path}:
            raise ValueError("The private data directory and storage must be empty.")
        admin, creator, name = account_contacts(*contacts())
        if not database_url and not db_path.exists():
            private_write(db_path, "")
        storage.mkdir(mode=0o700)
        nonce = secrets.token_hex(32)
        private_write(storage / clean.MARKER, json.dumps({
            "identity": nonce, "storage": str(storage), "inode": clean.inode(storage),
            "database": clean.target(database_url, db_path),
        }) + "\n")
        env = {
            "CBG_ENVIRONMENT": "clean" if database_url else "clean-local",
            "CBG_DEV": "0" if database_url else "1",
            "PUBLIC_BASE_URL": origin,
            "PORTAL_ORIGIN": origin,
            "TEACHERS_CLEAN_ROOT": str(root),
            "STORAGE_ROOT": str(storage),
            "DATABASE_PATH": str(db_path),
            "DATABASE_URL": database_url,
            "SECRET_KEY": secrets.token_hex(48),
            "TEACHERS_SIGNUP_OPEN": "0",
            "TEACHERS_SEARCH_INDEX": "0",
            # D87: Lessons (Knowledge Chips) and the Game Party belong to ClassboardGames.com.
            "TEACHERS_LESSONS_OPEN": "1",
            "TEACHERS_LESSON_LIBRARY_OPEN": "0",
            "TEACHERS_GAME_PARTY_OPEN": "0",
            "MAIL_ENABLED": "0",
            "AUTO_SCREENSHOTS_ENABLED": "0",
            "DB_POOL_SIZE": "1",
            "DB_MAX_OVERFLOW": "0",
            "SESSION_COOKIE_SECURE": "1" if database_url else "0",
        }
        configure(env)
        create_identity(nonce)
        from app import create_app
        app = create_app()
        private_write(links_file, create_accounts(origin, (admin, creator, name)))
        private_write(settings, "".join(f"{key}={json.dumps(value, ensure_ascii=False)}\n" for key, value in env.items()))
        private_write(completion, nonce + "\n")
        return app
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--database", required=True, help="Explicit name of the dedicated empty MariaDB database")
    parser.add_argument("--mariadb-credentials", type=Path, required=True)
    parser.add_argument("--creator-name", help="Creator display name. Prompt privately when omitted.")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Run this from a private terminal. The account addresses are requested without echo.")
    try:
        app = install(args.root, args.database, credential_file=args.mariadb_credentials, contacts=lambda: (
            getpass("Administrator e-mail: "), getpass("Creator e-mail: "),
            args.creator_name if args.creator_name is not None else input("Creator display name: ")))
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Install refused. {error}", file=sys.stderr)
        return 2
    except Exception:
        print("The clean installation failed. Check the isolated database and restore it to empty before retrying.", file=sys.stderr)
        return 2
    if app is None:
        print("This Teachers.games installation is already complete.")
    else:
        print(f"Private settings: {args.root / 'teachers.games.env'}")
        print(f"Private owner links: {args.root / 'owner-setup-links.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
