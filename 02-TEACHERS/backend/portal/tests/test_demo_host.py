"""Hosted demo settings refuse production origins and preserve the header boundary."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tests.test_seed_demo import PORTAL, environment


class DemoHostTests(unittest.TestCase):
    def test_d86_hosted_demo_profile_refuses_even_an_isolated_hostname(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            origin = "https://demo.example.test"
            settings = {"CBG_ENVIRONMENT": "demo", "CBG_SKIP_DOTENV": "1",
                        "CBG_DEMO_ROOT": directory, "CBG_DEMO_ORIGIN": origin, "PUBLIC_BASE_URL": origin,
                        "STORAGE_ROOT": str(root / "storage"), "DATABASE_PATH": str(root / "demo.sqlite3"),
                        "SECRET_KEY": "isolated-test-value-for-host-demo-mode"}
            command = [sys.executable, "-B", "-c", "from app import create_app; create_app()"]
            refused = subprocess.run(command, cwd=PORTAL, env=environment(**settings),
                                     capture_output=True, text=True, timeout=10)
            self.assertEqual(refused.returncode, 2, refused.stderr)
            self.assertIn("only through the local loopback runner", refused.stderr)
            self.assertEqual(list(root.iterdir()), [])

    def test_mariadb_grants_require_the_escaped_exact_database_and_no_roles(self):
        from scripts.install_mariadb import scoped_grants
        exact = r"GRANT ALL PRIVILEGES ON `acct\_tg\_clean`.* TO `acct_tg_clean`@`localhost`"
        usage = "GRANT USAGE ON *.* TO `acct_tg_clean`@`localhost` IDENTIFIED BY PASSWORD '*fixture'"
        for bad in (exact.replace("\\", ""), exact + " WITH GRANT OPTION",
                    exact.replace("acct\\_tg", "other\\_tg"), "GRANT `somerole` TO `acct_tg_clean`@`localhost`",
                    "GRANT SELECT ON *.* TO `acct_tg_clean`@`localhost`",
                    exact.replace("`localhost`", "`evil.test`")):
            with self.subTest(bad=bad):
                self.assertFalse(scoped_grants([usage, bad], "acct_tg_clean", "acct_tg_clean"))
        for host in ("localhost", "127.0.0.1", "%"):
            for password in (usage, usage.split(" IDENTIFIED")[0]):
                self.assertTrue(scoped_grants([line.replace("`localhost`", f"`{host}`") for line in (exact, password)],
                                              "acct_tg_clean", "acct_tg_clean"))
        self.assertFalse(scoped_grants([exact, exact.replace("acct\\_tg", "other\\_tg")],
                                      "acct_tg_clean", "acct_tg_clean"))

    def test_hosted_demo_play_headers_only_allow_the_demo_board_and_portal(self):
        from app.services.publication.files import PublicationError
        from app.services.publication.headers import apache

        play = "https://play.demo.example.test"
        with self.assertRaises(PublicationError):
            apache(play, play)
        with self.assertRaises(PublicationError):
            apache(play, play, demo=("https://demo.example.test", "https://classboardgames.com"))
        generated = apache(play, play, demo=("https://demo.example.test", "https://board.demo.example.test"))
        rules = generated[".htaccess"].decode()
        self.assertIn("frame-ancestors https://demo.example.test https://board.demo.example.test", rules)
        self.assertIn('X-Robots-Tag "noindex, nofollow"', rules)
        self.assertNotIn("https://classboardgames.com", rules)
