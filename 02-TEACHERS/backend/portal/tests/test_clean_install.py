"""D85 installation identity, launch defaults and first-password boundary."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest

PORTAL = Path(__file__).resolve().parents[1]


class CleanInstallTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="d85-clean-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / "data"
        self.root.mkdir(mode=0o700)

    def run_code(self, code, timeout=30, **extras):
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
        env.update({"CLEAN_TEST_ROOT": str(self.root), "CBG_SKIP_DOTENV": "1",
                    "PYTHONDONTWRITEBYTECODE": "1", **extras})
        return subprocess.run([sys.executable, "-B", "-c", textwrap.dedent(code)], cwd=PORTAL,
                              text=True, capture_output=True, env=env, timeout=timeout)

    def installed(self, code, timeout=30, **extras):
        outcome = self.run_code(textwrap.dedent('''
            import os
            from pathlib import Path
            from scripts.install_clean import install
            root = Path(os.environ["CLEAN_TEST_ROOT"])
            database = root / "own.sqlite3"
            origin = "http://127.0.0.1:52231"
            app = install(root, database, origin=origin, contacts=lambda: (
                "admin@example.test", "creator@example.test", "ClassBoard Games"))
        ''') + textwrap.dedent(code), timeout=timeout, **extras)
        self.assertEqual(outcome.returncode, 0, outcome.stderr)

    def test_wrong_database_is_refused_before_any_schema_or_storage_write(self):
        path = self.root / "own.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE existing_portal_record (id INTEGER)")
        path.chmod(0o600)
        before = path.read_bytes()
        outcome = self.run_code('''
            import os
            from pathlib import Path
            from scripts.install_clean import install
            root = Path(os.environ["CLEAN_TEST_ROOT"])
            install(root, root / "own.sqlite3", origin="http://127.0.0.1:52231", contacts=lambda: ())
        ''')
        self.assertNotEqual(outcome.returncode, 0)
        self.assertIn("The old portal database is refused.", outcome.stderr)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_d86_install_requires_the_owners_chosen_posting_name(self):
        outcome = self.run_code("""
            import os
            from pathlib import Path
            from scripts.install_clean import install
            root = Path(os.environ["CLEAN_TEST_ROOT"])
            install(root, root / "own.sqlite3", origin="http://127.0.0.1:52231",
                    contacts=lambda: ("admin@example.test", "creator@example.test", " "))
        """)
        self.assertNotEqual(outcome.returncode, 0)
        self.assertIn("creator's display name", outcome.stderr)
        self.assertFalse(list(self.root.iterdir()))

    def test_profiles_and_storage_cannot_be_exchanged(self):
        self.installed("")
        settings = self.root / "teachers.games.env"
        startup = "from app import create_app; create_app()"
        common = {"CBG_SKIP_DOTENV": "0", "CBG_ENV_FILE": str(settings)}
        for extras, message in (
            ({"CBG_ENVIRONMENT": "production"}, "old portal settings cannot use"),
            ({"CBG_ENVIRONMENT": "staging", "CBG_DEV": "0"}, "old portal settings cannot use"),
            ({"STORAGE_ROOT": str(self.root / "old-storage")}, "old portal storage is refused"),
            ({"PORTAL_ORIGIN": "https://portal.classboardgames.com"}, "exact Teachers.games HTTPS origin"),
            ({"CBG_PUBLICATION_SETTINGS": "should-not-read.json"}, "cannot use the old portal"),
            ({"DATABASE_PATH": str(self.root / "old.sqlite3")}, "installed private SQLite database"),
        ):
            with self.subTest(extras=extras):
                outcome = self.run_code(startup, **common, **extras)
                self.assertNotEqual(outcome.returncode, 0)
                self.assertIn(message, outcome.stderr)
        self.assertFalse((self.root / "old-storage").exists())
        self.assertFalse((self.root / "old.sqlite3").exists())
        with sqlite3.connect(self.root / "own.sqlite3") as db:
            db.execute("DELETE FROM teachers_clean_identity")
        outcome = self.run_code(startup, **common)
        self.assertNotEqual(outcome.returncode, 0)
        self.assertIn("old portal database is refused", outcome.stderr)

    def test_hosted_entrypoint_refuses_old_settings_before_database_access(self):
        outcome = self.run_code(
            "import passenger_teachers_wsgi", CBG_ENVIRONMENT="production",
            PUBLIC_BASE_URL="https://portal.classboardgames.com",
            PORTAL_ORIGIN="https://portal.classboardgames.com", SESSION_COOKIE_SECURE="1",
            SECRET_KEY="fixture-only-" + "Z" * 48,
            STORAGE_ROOT=str(self.root / "old-storage"), DATABASE_PATH=str(self.root / "old.sqlite3"),
        )
        self.assertNotEqual(outcome.returncode, 0)
        self.assertIn("requires the hosted Teachers.games clean profile", outcome.stderr)
        self.assertFalse(list(self.root.iterdir()))

    def test_hosted_clean_uses_exact_https_and_a_separate_cookie(self):
        outcome = self.run_code("""
            import json
            import os
            from pathlib import Path
            from scripts.install_clean import clean, private_write
            root = Path(os.environ["CLEAN_TEST_ROOT"])
            storage = root / "storage"
            storage.mkdir(mode=0o700)
            url = "mysql+pymysql://tester_tg_clean:fixture@localhost/tester_tg_clean"
            private_write(storage / clean.MARKER, json.dumps({
                "identity": "a" * 64, "storage": str(storage), "inode": clean.inode(storage),
                "database": clean.target(url, root / "unused.sqlite3"),
            }))
            os.environ.update(CBG_ENVIRONMENT="clean", TEACHERS_CLEAN_ROOT=str(root),
                PORTAL_ORIGIN=clean.ORIGIN, PUBLIC_BASE_URL=clean.ORIGIN, DATABASE_URL=url,
                DATABASE_PATH=str(root / "unused.sqlite3"), STORAGE_ROOT=str(storage),
                SECRET_KEY="fixture-only-" + "Z" * 48, SMTP_HOST="localhost", MAIL_LOG_ONLY="0")
            from app import config
            assert config.SESSION_COOKIE_NAME == "__Host-cbg_teachers_clean"
            assert config.SESSION_COOKIE_SECURE and config.SESSION_COOKIE_DOMAIN is None
            assert config.SESSION_COOKIE_PATH == "/"
            assert not config.MAIL_ENABLED and not config.CLEAN_SIGNUP_OPEN and not config.CLEAN_SEARCH_INDEX
            from werkzeug.test import Client
            from werkzeug.wrappers import Response
            http = Client(clean.only_origin(Response("fixture"), clean.ORIGIN))
            assert clean.ORIGIN == "https://teachersgames.org"  # D87: the first address; teachers.games is not served yet
            assert http.get("/", base_url="http://teachersgames.org").status_code == 400
            assert http.get("/", base_url="https://www.teachersgames.org").status_code == 400
            assert http.get("/", base_url="https://teachers.games").status_code == 400
            assert http.get("/", base_url=clean.ORIGIN).status_code == 200
        """)
        self.assertEqual(outcome.returncode, 0, outcome.stderr)

    def test_closed_defaults_reject_board_routes_and_create_no_content(self):
        self.installed('''
            from app.db import get_db
            from app.services.auth_service import register_user
            client = app.test_client()
            def get(path, **kwargs):
                return client.get(path, base_url=origin, **kwargs)
            assert get("/", headers={"Host": "www.teachersgames.org"}).status_code == 400
            assert get("/", headers={"Host": "teachers.games"}).status_code == 400
            assert get("/").headers["X-Robots-Tag"] == "noindex, nofollow"
            assert b"Disallow: /" in get("/robots.txt").data
            assert get("/sitemap.xml").status_code == 404
            assert b"Sign-up is closed for now." in get("/register").data
            assert b"Password reset by e-mail is unavailable" in get("/forgot-password").data
            # 28 Nov 2026 review: the two closed pages read in the page's language (they showed English on 國語 pages).
            import json
            zh = json.loads((Path(app.root_path) / "static/revival/locales/zh-TW.json").read_text(encoding="utf-8"))
            closed = get("/register?lang=zh-TW").data.decode()
            assert zh["Sign up"] in closed and zh["Sign-up is closed for now."] in closed, closed[-600:]
            assert "Sign-up is closed for now." not in closed and "<h1>Sign up</h1>" not in closed
            reset = get("/forgot-password?lang=zh-TW").data.decode()
            assert zh["Password reset"] in reset and zh["Password reset by e-mail is unavailable for now."] in reset
            assert "Password reset by e-mail is unavailable for now." not in reset
            for path in ("/send", "/admin/listings", "/g/2222", "/api/profile/page/classboard"):
                assert get(path).status_code == 404, path
            assert client.post("/api/public/v1/pairings", base_url=origin,
                               headers={"Origin": "https://classboardgames.com"}).status_code == 404
            assert "Access-Control-Allow-Origin" not in get("/api/library/catalogue",
                headers={"Origin": "https://classboardgames.com"}).headers
            with client.session_transaction(base_url=origin) as session:
                csrf = session["_csrf"]
            response = client.post("/register", base_url=origin, data={"csrf_token": csrf,
                "username": "other_teacher", "email": "other@example.test",
                "password": "FixtureOnly!42", "password2": "FixtureOnly!42", "accept": "1"})
            assert response.status_code == 403
            assert not register_user("other_teacher", "other@example.test", "FixtureOnly!42",
                                     terms_accepted=True)["ok"]
            with get_db() as db:
                assert db.execute("SELECT count(*) FROM users").fetchone()[0] == 2
                assert db.execute("SELECT count(*) FROM games").fetchone()[0] == 0
                assert db.execute("SELECT count(*) FROM categories").fetchone()[0] > 0
                assert db.execute("SELECT count(*) FROM licences").fetchone()[0] > 0
                assert db.execute("SELECT count(*) FROM publication_outbox").fetchone()[0] == 0
            assert not (root / "storage" / ".board-off").exists()
        ''')

    def test_d90_the_lesson_maker_is_open_and_the_library_and_game_party_are_closed(self):
        # The owner's master plan of 22 Nov (D87): Teachers.games holds teachers' own games, and the Game Party
        # belongs to ClassboardGames.com. His word the same evening (D90): a teacher builds their own lesson
        # here, with the same maker. The library of ready-made and listed lessons, sending a lesson to a board
        # and sharing one stay closed, so the site holds nothing its owner did not put there.
        self.installed('''
            from app import config
            assert config.CLEAN_LESSONS_OPEN and not config.CLEAN_LESSON_LIBRARY_OPEN and not config.CLEAN_GAME_PARTY_OPEN
            assert app.config["LESSONS_ENABLED"]
            settings = (root / "teachers.games.env").read_text()
            for line in ('TEACHERS_LESSONS_OPEN="1"', 'TEACHERS_LESSON_LIBRARY_OPEN="0"', 'TEACHERS_GAME_PARTY_OPEN="0"'):
                assert line in settings, line
            client = app.test_client()
            def get(path):
                return client.get(path, base_url=origin)
            for path in ("/library", "/library/lesson/abc", "/library/ready/standard/questions", "/library/rights",
                         "/library/categories.json", "/dashboard/lesson-listing", "/dashboard/lesson-organize",
                         "/send", "/class-cup", "/api/studio/carousel"):
                assert get(path).status_code == 404, (path, get(path).status_code)
            for path in ("/api/lesson-library/search", "/api/community/lesson-library/save",
                         "/api/community/lesson-records/list", "/api/community/lesson-records/share",
                         "/api/community/lesson-records/link", "/api/community/lesson-playlists",
                         "/api/public/v1/lessons/search", "/api/v1/pairings/send"):
                assert client.post(path, base_url=origin).status_code == 404, path
            home = get("/")
            assert home.status_code == 200
            page = home.get_data(as_text=True)
            assert 'data-lessons="1"' in page and 'data-lesson-library="0"' in page and 'data-game-party="0"' in page
            for gone in ("/class-cup", 'href="/library', "/library?", "lesson-organize", "lesson-listing",
                         "Lessons &amp; curricula", ">Lesson library<"):
                assert gone not in page, gone
            # The bar and the phone's menu: Full Curricula, with "Build your own lesson" under it.
            assert page.count('href="/make-a-lesson?lang=en">Build your own lesson</a>') == 2
            assert "/collections" in page and "/lessons" in page
            for path in ("/make-a-lesson", "/lessons", "/collections", "/make-a-game", "/api/studio/catalogue",
                         "/api/studio/lesson?games="):
                assert get(path).status_code == 200, (path, get(path).status_code)
            assert get("/dashboard/lessons").status_code == 302  # My lessons asks a visitor to sign in
            assert get("/games").status_code in (200, 302)  # the daily order adds its seed by a redirect
        ''')

    def test_d90_each_switch_opens_only_its_own_feature(self):
        self.installed("")
        started = '''
            from app import config, create_app
            app = create_app()
            origin = config.PUBLIC_BASE_URL
            client = app.test_client()
            def get(path):
                return client.get(path, base_url=origin)
            page = get("/").get_data(as_text=True)
        '''
        file = {"CBG_SKIP_DOTENV": "0", "CBG_ENV_FILE": str(self.root / "teachers.games.env")}
        cases = (
            ({"TEACHERS_LESSON_LIBRARY_OPEN": "1"}, '''
            assert config.CLEAN_LESSONS_OPEN and config.CLEAN_LESSON_LIBRARY_OPEN and not config.CLEAN_GAME_PARTY_OPEN
            assert get("/make-a-lesson").status_code == 200 and get("/library").status_code == 200
            assert get("/class-cup").status_code == 404
            assert 'data-lessons="1"' in page and 'data-lesson-library="1"' in page and 'data-game-party="0"' in page
            assert ">Lesson library<" in page and "/make-a-lesson" in page and "/class-cup" not in page
        '''),
            ({"TEACHERS_LESSONS_OPEN": "0", "TEACHERS_LESSON_LIBRARY_OPEN": "1"}, '''
            assert not config.CLEAN_LESSONS_OPEN and not config.CLEAN_LESSON_LIBRARY_OPEN  # no library without lessons
            assert not app.config["LESSONS_ENABLED"]
            for path in ("/make-a-lesson", "/dashboard/lessons", "/library", "/class-cup", "/api/studio/my-lessons"):
                assert get(path).status_code == 404, path
            assert 'data-lessons="0"' in page and 'data-lesson-library="0"' in page
            assert "/make-a-lesson" not in page and ">Lesson library<" not in page and "/collections" in page
        '''),
            ({"TEACHERS_GAME_PARTY_OPEN": "1"}, '''
            assert config.CLEAN_LESSONS_OPEN and not config.CLEAN_LESSON_LIBRARY_OPEN and config.CLEAN_GAME_PARTY_OPEN
            assert get("/class-cup").status_code in (200, 302) and get("/library").status_code == 404
            assert "/class-cup" in page and "/make-a-lesson" in page and ">Lesson library<" not in page
        '''),
        )
        for extras, checks in cases:
            with self.subTest(extras=extras):
                outcome = self.run_code(started + checks, **extras, **file)
                self.assertEqual(outcome.returncode, 0, outcome.stderr)

    # The owner's Choice A (28 Nov 2026): while sign-up is closed, no page the server sends asks a visitor to publish,
    # share a prompt or make an account (each leads to a closed door); a signed-in teacher keeps every way in. The old
    # pages the server sends first, before the page script draws its own, follow the same rule.
    CHOICE_A_PAGES = ("/", "/games?sort=newest", "/how-it-works", "/make-a-game", "/publish-guide", "/for-creators", "/recipes",
                      "/login", "/register", "/forgot-password", "/about", "/terms", "/privacy", "/school-it")
    SHUT_DOORS = r'href="[^"]*/(?:register|dashboard/games/new|recipes/new)[?#"]'

    def test_choice_a_no_invitation_to_publish_or_join_while_sign_up_is_closed(self):
        self.installed(f'''
            import re
            doors = re.compile({self.SHUT_DOORS!r})
            visitor = app.test_client()
            def get(client, path):
                response = client.get(path, base_url=origin)
                assert response.status_code == 200, (path, response.status_code)
                return response.get_data(as_text=True)
            for path in {self.CHOICE_A_PAGES!r}:
                page = get(visitor, path)
                assert 'data-signup="closed"' in page, path
                assert not doors.findall(page), (path, doors.findall(page))
                for words in (">Create account<", ">Post your game<", ">Publish a game<", ">Share a prompt<",
                              "New here? Create a free account", ">Start publishing<", ">Share your work<"):
                    assert words not in page, (path, words)
            # The creator, signed in, keeps them all.
            links = root / "owner-setup-links.txt"
            creator = [line.split("#token=")[1] for line in links.read_text().splitlines() if "#token=" in line][::-1][0]
            teacher = app.test_client()
            teacher.get("/set-first-password", base_url=origin)
            def post(path, data):
                with teacher.session_transaction(base_url=origin) as session:
                    csrf = session["_csrf"]
                return teacher.post(path, base_url=origin, data={{"csrf_token": csrf, **data}})
            password = "FixtureOnly!42"
            assert post("/set-first-password", {{"token": creator, "password": password, "password2": password}}).status_code == 303
            teacher.get("/login", base_url=origin)
            assert post("/login", {{"login": "creator", "password": password}}).status_code == 302
            home = get(teacher, "/")
            assert 'data-signup="closed"' in home
            for words in (">Post your game</a>", ">Publish a game</a>", ">Share a prompt</a>"):
                assert words in home, words
            assert 'href="/dashboard/games/new"' in get(teacher, "/publish-guide")
            assert ">Post your game</a>" in get(teacher, "/make-a-game")
        ''')

    def test_choice_a_an_open_sign_up_keeps_every_invitation(self):
        self.installed("")
        outcome = self.run_code('''
            import re
            from app import config, create_app
            assert config.CLEAN_INSTANCE and config.CLEAN_SIGNUP_OPEN
            app = create_app()
            origin = config.PUBLIC_BASE_URL
            visitor = app.test_client()
            def get(path):
                return visitor.get(path, base_url=origin).get_data(as_text=True)
            home = get("/")
            assert 'data-signup="open"' in home
            for words in (">Create account</a>", ">Post your game</a>", ">Publish a game</a>", ">Share a prompt</a>"):
                assert words in home, words
            assert 'href="/register"' in get("/login") and "New here? Create a free account" in get("/login")
            assert 'href="/register"' in get("/publish-guide")
            assert ">Post your game</a>" in get("/make-a-game")
        ''', CBG_SKIP_DOTENV="0", CBG_ENV_FILE=str(self.root / "teachers.games.env"), TEACHERS_SIGNUP_OPEN="1",
            MAIL_ENABLED="1", SMTP_HOST="localhost", SMTP_FROM="teachers@example.test")
        self.assertEqual(outcome.returncode, 0, outcome.stderr)

    def test_no_usable_password_expired_and_consumed_links_refuse_retry_is_read_only(self):
        self.installed('''
            from app.db import get_db
            from app.services.security import hash_token
            from app.clean_instance import NO_PASSWORD
            links = root / "owner-setup-links.txt"
            private = root / "teachers.games.env"
            for file in (links, private):
                assert file.stat().st_mode & 0o777 == 0o600
                assert "@example.test" not in file.read_text()
            before = {file: file.read_bytes() for file in (links, private, database)}
            def no_repeat():
                raise AssertionError("Installation requested contacts on its second run.")
            assert install(root, database, origin=origin, contacts=no_repeat) is None
            assert before == {file: file.read_bytes() for file in before}
            creator, admin = [line.split("#token=")[1] for line in links.read_text().splitlines()
                              if "#token=" in line][::-1]
            with get_db() as db:
                assert [row[0] for row in db.execute("SELECT password_hash FROM users")] == [NO_PASSWORD] * 2
                db.execute("UPDATE auth_tokens SET expires_at=? WHERE token_hash=?",
                           ("2000-01-01T00:00:00Z", hash_token(admin)))
            client = app.test_client()
            assert client.get("/set-first-password", base_url=origin).headers["Referrer-Policy"] == "no-referrer"
            def post(path, data):
                with client.session_transaction(base_url=origin) as session:
                    csrf = session["_csrf"]
                return client.post(path, base_url=origin, data={"csrf_token": csrf, **data})
            password = "FixtureOnly!42"
            assert post("/login", {"login":"creator", "password":password}).status_code == 200
            def claim(token):
                return post("/set-first-password", {"token":token, "password":password, "password2":password})
            assert claim(admin).status_code == 400
            assert claim(creator).status_code == 303
            client.get("/login", base_url=origin)
            assert claim(creator).status_code == 400
            assert post("/login", {"login":"creator", "password":password}).status_code == 302
        ''')

    def test_clean_admin_home_does_not_link_the_shut_lesson_library(self):
        self.installed('''
            from app.db import get_db
            from app.services.auth_service import persist_login_session
            from app import config
            assert app.config["LESSONS_ENABLED"]
            assert config.CLEAN_LESSONS_OPEN and not config.CLEAN_LESSON_LIBRARY_OPEN
            with get_db() as db:
                admin_id = db.execute("SELECT id FROM users WHERE username='site_admin'").fetchone()[0]
            client = app.test_client()
            with client.session_transaction(base_url=origin) as session:
                persist_login_session(session, admin_id)
            home = client.get("/admin", base_url=origin)
            assert home.status_code == 200
            assert b"/admin/lesson-reviews" not in home.data
            assert client.get("/admin/lesson-reviews", base_url=origin).status_code == 404
        ''')

    def test_shut_routes_reject_the_other_method_and_the_trailing_slash(self):
        self.installed('''
            client = app.test_client()
            bad = []
            for method, path in (
                ("POST", "/library"),
                ("POST", "/class-cup"),
                ("POST", "/g/2222"),
                ("GET", "/api/community/lesson-records/share"),
                ("GET", "/library/"),
                ("GET", "/send/"),
                ("GET", "/sitemap.xml/"),
                ("POST", "/sitemap.xml"),
            ):
                response = client.open(path, method=method, base_url=origin)
                if response.status_code != 404:
                    bad.append("%s %s %s %s" % (method, path, response.status_code, response.headers.get("Location", "")))
            for method, path, expect in (
                ("GET", "/library", 404),
                ("HEAD", "/library", 404),
                ("OPTIONS", "/library", 404),
                ("POST", "/send", 404),
                ("GET", "/about", 200),
                ("POST", "/about", 400),
                ("GET", "/about/", 404),
            ):
                response = client.open(path, method=method, base_url=origin)
                if response.status_code != expect:
                    bad.append("control %s %s %s" % (method, path, response.status_code))
            if bad:
                raise SystemExit("SHUT_GATE " + " | ".join(bad))
        ''', timeout=60)

    def test_every_clean_route_is_classed_open_shut_or_notice(self):
        self.installed('''
            import re
            import sys
            sys.path.insert(0, "tests")
            from clean_route_table import ROUTES
            live = []
            for rule in app.url_map.iter_rules():
                if rule.endpoint == "static":
                    continue
                methods = ",".join(sorted(rule.methods - {"HEAD", "OPTIONS"}))
                live.append((rule.endpoint, methods, rule.rule))
            expected = [(endpoint, methods, rule) for _kind, endpoint, methods, rule in ROUTES]
            missing = sorted(set(map(tuple, live)) - set(expected))
            extra = sorted(set(expected) - set(map(tuple, live)))
            assert not missing and not extra, "missing %s extra %s" % (missing[:6], extra[:6])
            classes = {}
            for kind, endpoint, _methods, _rule in ROUTES:
                classes.setdefault(endpoint, set()).add(kind)
            overlap = sorted(name for name, kinds in classes.items() if len(kinds) != 1)
            assert not overlap, overlap

            def fill(rule):
                def token(match):
                    body = match.group(1)
                    if body.startswith("int:"):
                        return "1"
                    return "no-such"
                return re.sub(r"<([^>]+)>", token, rule)

            client = app.test_client()
            bad = []
            for kind, endpoint, methods, rule in ROUTES:
                if kind != "shut":
                    continue
                path = fill(rule)
                method = methods.split(",")[0]
                response = client.open(path, method=method, base_url=origin)
                if response.status_code != 404:
                    bad.append("%s %s %s %s" % (method, path, response.status_code, endpoint))
            register = client.get("/register", base_url=origin)
            if register.status_code != 200 or b"Sign-up is closed for now." not in register.data:
                bad.append("register %s" % register.status_code)
            if "noindex" not in (register.headers.get("X-Robots-Tag") or ""):
                bad.append("register robots")
            forgot = client.get("/forgot-password", base_url=origin)
            if (forgot.status_code != 200
                    or b"Password reset by e-mail is unavailable for now." not in forgot.data):
                bad.append("forgot %s" % forgot.status_code)
            robots = client.get("/robots.txt", base_url=origin)
            if robots.status_code != 200 or robots.data != b"User-agent: *\\nDisallow: /\\n":
                bad.append("robots %s" % robots.status_code)
            if client.get("/about", base_url=origin).status_code != 200:
                bad.append("about")
            for path in ("/api/library/carousel", "/api/studio/carousel"):
                response = client.get(path, base_url=origin)
                if response.status_code != 404:
                    bad.append("%s %s" % (path, response.status_code))
            if bad:
                raise SystemExit("ROUTE_CLASS " + " | ".join(bad[:12]))
        ''', timeout=60)
