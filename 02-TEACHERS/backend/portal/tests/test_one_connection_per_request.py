"""One database connection at a time, as the clean install's settings allow.

The clean installer gives each process one MariaDB connection and no overflow (scripts/install_clean.py writes
DB_POOL_SIZE 1). A request that asks for a second connection while it holds one waits for itself, and after ten
seconds the page fails. On the VPS practice run (29 Nov 2026) that was every game's play page. The test suite runs on
SQLite, where a second connection is always free, so these tests hand out connections the way the clean install
does: one at a time, and a second refused.

Merits, ratings and comments count each try in a transaction of their own, on purpose, while the request holds its
connection: every try counts, refused or not. So the VPS's service gives the one worker a spare connection
(DB_MAX_OVERFLOW=1 in deploy/vps/teachers-games.service). Their whole test classes run again below with connections
handed out as that allows: one, and one spare, never three.
"""
import os
import sqlite3
import sys
import threading
import traceback
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures  # noqa: E402
import test_ratings as ratings_tests  # noqa: E402
import test_stars_and_comments as merits_tests  # noqa: E402

_REAL_SQLITE_CONNECT = sqlite3.connect
_SITE_DB = os.path.join("app", "db.py")


class _Handed:
    """The connection a request holds; it tells the counter when it is handed back."""

    def __init__(self, conn, counter):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_counter", counter)

    def close(self):
        self._counter.open -= 1
        return self._conn.close()

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        setattr(self._conn, name, value)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)


class OneAtATime:
    """Stands in for app.db.connect: a second connection while one is held is refused, as a pool of one is."""

    def __init__(self, connect):
        self.connect, self.open, self.refused = connect, 0, []

    def __call__(self):
        if self.open:
            self.refused.append("".join(traceback.format_stack(limit=6)))
            raise RuntimeError("a second database connection while one is held (a pool of one waits for itself)")
        conn = self.connect()
        self.open += 1
        return _Handed(conn, self)


class OneConnectionPerRequestTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
            "title": "One connection", "ingest_path": "paste", "html": fixtures.HTML, "action": "publish",
            "ownership_attested": "1", "licence_id": str(self.fx.licence)})
        self.assertEqual(response.status_code, 302, response.data[:300])
        self.game = self.fx.game(int(response.location.split("/")[-2]))

    def open_with_one_connection(self, client, path, method="get", **kwargs):
        from app import db as app_db
        counter = OneAtATime(app_db.connect)
        with mock.patch.object(app_db, "connect", counter):
            try:
                response = getattr(client, method)(path, **kwargs)
            except RuntimeError:
                response = None
        self.assertEqual([], counter.refused, f"{path} asked for a second connection:\n" + "\n".join(counter.refused))
        self.assertIsNotNone(response)
        return response

    def test_a_visitor_plays_a_game_and_it_counts_once(self):
        path = "/games/" + self.game["slug"] + "/play"
        before = self.fx.game(self.game["id"])["play_count"]
        self.assertEqual(200, self.open_with_one_connection(self.fx.anon, path).status_code)
        self.assertEqual(before + 1, self.fx.game(self.game["id"])["play_count"])
        self.assertEqual(200, self.open_with_one_connection(self.fx.anon, path).status_code)
        self.assertEqual(before + 1, self.fx.game(self.game["id"])["play_count"], "the same browser counts once a day")

    def test_a_signed_in_teacher_plays_a_game_and_the_play_is_recorded(self):
        path = "/games/" + self.game["slug"] + "/play"
        self.assertEqual(200, self.open_with_one_connection(self.fx.owner, path).status_code)
        with self.fx.db() as db:
            plays = db.execute("SELECT COUNT(*) FROM games WHERE id = ? AND play_count > 0",
                               (self.game["id"],)).fetchone()[0]
        self.assertEqual(1, plays)

    def test_the_pages_of_a_first_visit_and_the_upload_form_need_one_connection(self):
        for client, path in ((self.fx.anon, "/"), (self.fx.anon, "/games"), (self.fx.anon, "/login"),
                             (self.fx.anon, "/games/" + self.game["slug"]), (self.fx.owner, "/dashboard"),
                             (self.fx.owner, "/dashboard/games/new")):
            with self.subTest(path=path):
                response = self.open_with_one_connection(client, path, follow_redirects=True)
                self.assertEqual(200, response.status_code)

    def test_posting_a_game_needs_one_connection(self):
        from app import db as app_db
        counter = OneAtATime(app_db.connect)
        with mock.patch.object(app_db, "connect", counter):
            response = self.fx.post(self.fx.owner, "/dashboard/games/new", {
                "title": "One connection, posted", "ingest_path": "paste", "html": fixtures.HTML,
                "action": "publish", "ownership_attested": "1", "licence_id": str(self.fx.licence)})
        self.assertEqual([], counter.refused, "\n".join(counter.refused))
        self.assertEqual(302, response.status_code, response.data[:300])


class AtMost:
    """Hands out the site's own connections (those app/db.py opens) at most `limit` at a time in each thread, as each
    worker process has its own pool; tests that send requests at once use threads for workers. It works at SQLite's
    own connect, so it holds while the fixtures reload app.db."""

    def __init__(self, limit):
        self.limit, self.refused, self.local = limit, [], threading.local()
        class Counted(sqlite3.Connection):
            def close(self):
                if not getattr(self, "_handed_back", False):
                    self._handed_back = True
                    self._pool_local.open -= 1
                return super().close()

        self.counted = Counted

    def connect(self, *args, **kwargs):
        caller = traceback.extract_stack(limit=2)[0].filename
        if "factory" in kwargs or not caller.endswith(_SITE_DB):
            return _REAL_SQLITE_CONNECT(*args, **kwargs)
        held = getattr(self.local, "open", 0)
        if held >= self.limit:
            self.refused.append("".join(traceback.format_stack(limit=8)))
            raise RuntimeError(f"more than {self.limit} database connections at once")
        conn = _REAL_SQLITE_CONNECT(*args, factory=self.counted, **kwargs)
        conn._pool_local = self.local  # handed back in the thread that took it
        self.local.open = held + 1
        return conn


class _VpsPool:
    """Runs a test class's every test with connections handed out as the VPS's service allows: one, and one spare."""

    LIMIT = 2

    def setUp(self):
        self._pool = AtMost(self.LIMIT)
        patcher = mock.patch("sqlite3.connect", self._pool.connect)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.assertEqual([], self._pool.refused, "".join(self._pool.refused[:1]))


class MeritsAndCommentsWithTheVpsPool(_VpsPool, merits_tests.StarAndCommentTests):
    """Merits (the cap), comments and their reports."""


class RatingsWithTheVpsPool(_VpsPool, ratings_tests.TeacherRatingTests):
    """A teacher's rating of a game."""


class TheSpareIsNeededTests(unittest.TestCase):
    def test_with_no_spare_a_merit_fails_so_the_check_above_can_fail(self):
        class NoSpare(_VpsPool, merits_tests.StarAndCommentTests):
            LIMIT = 1

        result = unittest.TestResult()
        NoSpare("test_visitor_must_play_first_and_keeps_one_star_per_browser").run(result)
        self.assertTrue(result.failures or result.errors, "one connection at a time should refuse a merit's counter")


if __name__ == "__main__":
    unittest.main()
