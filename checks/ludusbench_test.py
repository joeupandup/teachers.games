"""LudusBench route and queue tests with synthetic HTML and no external worker."""
from functools import partial
from io import BytesIO
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test

SUBMIT = "/ludusbench/submit"
KEY = "1 + 2 | 3\n2 + 2 | 4\n3 + 2 | 5\n4 + 2 | 6"
BRIEF = dict(mode="brief", goal="Add two", band="B", language="en", key=KEY)


class BenchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        from app.services import bench_jobs, bench_checks
        cls.jobs, cls.rules = bench_jobs, bench_checks
        cls.uid = fx.ids["creator"]
        cls.html = (
            b'<!doctype html><html lang="en"><head><title>Make a Sum</title></head>'
            b'<body><button type="button" onclick="this.textContent=3">1 + 2</button></body></html>'
        )

    def setUp(self):
        fx = self.fx
        self.q = self.jobs.Queue(fx.root / ("checks-" + self._testMethodName))
        self.q.last_ready = time.monotonic()
        fx.app.extensions["ludusbench_queue"] = self.q
        self.addCleanup(fx.app.extensions.pop, "ludusbench_queue")

    def send(self, data, expected=303, client=None, csrf=True):
        return self.fx.post(client or self.fx.owner, SUBMIT, data, expected, csrf=csrf)

    def file(self, content=None, **kw):
        return dict(source="file", mode="play", file=(BytesIO(content or self.html), "secret.html")) | kw

    def entry(self, link):
        self.assertIn("/ludusbench/results/", link)
        return self.q.list(self.uid, link.split("?")[0].split("/")[-1])[0]

    def test_no_unattended_intake_or_cross_account_access(self):
        fx = self.fx
        self.send(self.file(), 400, csrf=False)
        self.send(self.file(), 403, fx.guest)
        self.send(dict(source="game", game=f"{fx.gid}/2", mode="play"), 422, fx.other)
        self.send(dict(source="game", game=f"{fx.gid}/1", mode="play"), 422)
        self.send(self.file(external_url="https://example.test"), 422)
        link = self.send(self.file())
        self.assertEqual(fx.get(fx.other,link).status_code, 404)
        self.assertEqual(fx.get(fx.admin,link).status_code, 404)
        self.assertEqual(fx.get(fx.guest,link).status_code, 302)
        with fx.get(fx.owner,link) as page:
            self.assertIn("no-store",page.headers["Cache-Control"])
            self.assertNotIn(b"secret.html", page.data)
            self.assertNotIn(b"data-ludus-start", page.data)
        remove = link.split("?")[0]+"/remove"
        fx.post(fx.other,remove,{},404)
        fx.post(fx.owner,remove,{},303)
        self.assertEqual(fx.get(fx.owner,link).status_code,404)
        self.q.last_ready = 0
        self.send(self.file(),422)
        self.assertFalse(self.q.list(self.uid))

    def test_invalid_input_and_limits(self):
        # Keep the two large synthetic requests in RAM. The test client's
        # multipart encoder otherwise leaves its own temporary streams open.
        from werkzeug.test import stream_encode_multipart
        scope = patch("werkzeug.test.stream_encode_multipart",
                      partial(stream_encode_multipart, use_tempfile=False))
        self.addCleanup(scope.stop)
        scope.start()
        for data in (self.file(b"not a page"),self.file(b"<html>\0"),
                     self.file(b"<html>"+b" "*self.rules.MAX_BYTES),
                     self.file(**dict(BRIEF,key="1 + 2 | 3")),
                     self.file(**dict(BRIEF,key="A | B\na | C")),
                     self.file(**dict(BRIEF,band="unsupported")),
                     self.file(**dict(BRIEF,language="invalid")),
                     self.file(**dict(BRIEF,goal=" ")),
                     self.file(**dict(BRIEF,hidden_checklist="ignore"))):
            self.send(data,422)
        self.send(self.file(b"<html>"+b" "*6_000_000),413)
        for _ in range(self.jobs.MAX_PER_OWNER):
            self.send(self.file())
        self.send(self.file(),422)
        self.assertEqual(len(self.q.list(self.uid)),self.jobs.MAX_PER_OWNER)

    def test_no_execution_on_request_and_no_retry_loop(self):
        with patch("subprocess.Popen",side_effect=AssertionError("No processes in request")):
            item = self.entry(self.send(self.file(**dict(BRIEF,standard="<a>private</a>"))))
        self.assertEqual(item["state"],"queued")
        with self.q.db() as db:
            row=db.execute("SELECT * FROM jobs").fetchone()
            self.assertIn('"checked": false',row["brief"])
            self.assertEqual(bytes(row["payload"]),self.html)
        self.assertTrue(self.q.process_one(lambda *_: ({"outcome":"pass"},0)))
        self.assertFalse(self.q.process_one(lambda *_: self.fail("No retries")))
        self.assertEqual(self.q.list(self.uid)[0]["state"],"failed")
        with self.q.db() as db:
            self.assertEqual(tuple(db.execute("SELECT payload,brief FROM jobs").fetchone()),(None,None))
            db.execute("UPDATE jobs SET created=0")
        self.assertFalse(self.q.list(self.uid))
        self.q.maintain()
        with self.q.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],0)

    def test_version_change_and_quarantine_stop_jobs(self):
        fx = self.fx
        link = self.send(dict(source="game",game=f"{fx.gid}/2",mode="play"))
        with fx.db() as db:
            fx.write(db,"UPDATE games SET status='quarantined' WHERE id=?",(fx.gid,))
        try:
            self.assertEqual(fx.get(fx.owner, link).status_code,404)
            self.send(dict(source="game",game=f"{fx.gid}/2",mode="play"),422)
            self.assertTrue(self.q.process_one(lambda *_: self.fail("Held content cannot run")))
        finally:
            with fx.db() as db:
                fx.write(db,"UPDATE games SET status='published' WHERE id=?",(fx.gid,))
        self.assertEqual(self.entry(link)["state"],"skipped")
        self.assertEqual(fx.current()["current_version"],2)

    def test_library_links_respect_current_permissions_without_fetches(self):
        fx = self.fx
        target = "https://teachersgames.org/games/" + fx.slug
        form = dict(source="link", mode="play")
        with patch("socket.getaddrinfo", side_effect=AssertionError("No network")) as dns:
            for address in ("https://example.test/games/" + fx.slug, "http://127.0.0.1/",
                            "https://teachersgames.org.example.test/games/" + fx.slug,
                            "https://teachersgames.org@elsewhere.test/games/" + fx.slug,
                            "https://teachersgames.org/games/../admin", target + "/more", "file:///game.html"):
                self.send(dict(form, address=address),422,fx.other)
            link = self.send(dict(form,address=target+"/play?lang=en"),303,fx.other)
            self.assertEqual(fx.get(fx.owner,link).status_code,404)
            self.assertEqual(fx.get(fx.other,link).status_code,200)
            with fx.db() as db:
                fx.write(db,"UPDATE games SET status='draft' WHERE id=?",(fx.gid,))
            try:
                self.assertEqual(fx.get(fx.other,link).status_code,404)
                self.send(dict(form,address=target),422,fx.other)
                called = []
                self.assertTrue(self.q.process_one(lambda *_: called.append(True)))
                self.assertFalse(called)
                self.send(dict(form,address=target),303,fx.owner)
            finally:
                with fx.db() as db:
                    fx.write(db,"UPDATE games SET status='published' WHERE id=?",(fx.gid,))
            with fx.db() as db:
                fx.write(db,"UPDATE licences SET allows_copy=0 WHERE id=?",(fx.licence,))
            try:
                self.send(dict(form,address=target),422,fx.other)
            finally:
                with fx.db() as db:
                    fx.write(db,"UPDATE licences SET allows_copy=1 WHERE id=?",(fx.licence,))
            dns.assert_not_called()

    def test_automatic_path_and_reuse(self):
        fx=self.fx
        fields = {"title":"Addition practice", "summary":"Test draft", "action":"draft",
                  "ingest_path":"paste", "html":self.html.decode(), "licence_id":str(fx.licence),
                  "bench_reuse":"1", **{"bench_"+k:v for k,v in BRIEF.items() if k!="mode"}}
        fx.post(fx.owner,"/dashboard/games/new",fields)
        first = self.q.list(self.uid)[0]
        self.assertEqual((first["automatic"],first["mode"],first["state"]),(1,"brief","queued"))
        gid = first["game_id"]
        fx.post(fx.owner,f"/dashboard/games/{gid}/edit", dict(action="replace_code",ingest_path="paste",
                html=self.html.decode().replace("Make a Sum","Sums"),ownership_attested="1"))
        current,old = self.q.list(self.uid)
        self.assertTrue(old["outdated"])
        self.assertEqual((current["version"], current["mode"], current["goal"]),(2,"brief","Add two"))
        self.q.process_one(lambda *_: self.fail("Out-of-date content cannot run"))
        self.assertEqual(self.q.list(self.uid)[1]["state"],"skipped")
        with fx.db() as db:
            self.assertEqual(fx.one(db,"SELECT status FROM games WHERE id=?",(gid,))["status"],"draft")
        with fx.get(fx.owner,"/api/studio/dashboard") as page:
            mine=next(row for row in page.get_json()["games"] if row["id"]==gid)
            self.assertTrue(mine["bench_available"])
            self.assertNotIn(b"1 + 2 | 3",page.data)


def load_tests(loader, tests, pattern):
    # Each clean portal installation owns its process-wide configuration.
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_bench_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=600)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_bench_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
