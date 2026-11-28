import ipaddress
import os
import tempfile
import unittest
from pathlib import Path


os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("SECRET_KEY", "v32-proxy-test-secret-long-enough")
os.environ.setdefault("SESSION_COOKIE_SECURE", "0")

from app.factory import create_app
from app import config
from app.db import fetchone, get_db
from app.services.rate_limit import check_rate_limit, client_ip


class TrustedProxyChainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = config.DB_PATH
        self.old_storage = config.STORAGE
        self.old_trust = config.TRUST_PROXY
        self.old_networks = list(config.TRUSTED_PROXY_NETWORKS)
        config.STORAGE = Path(self.temp.name)
        config.DB_PATH = config.STORAGE / "portal.sqlite3"
        config.TRUST_PROXY = True
        config.TRUSTED_PROXY_NETWORKS = [
            ipaddress.ip_network("10.0.0.0/8", strict=False),
            ipaddress.ip_address("127.0.0.1"),
        ]
        self.app = create_app()

    def tearDown(self):
        config.DB_PATH = self.old_db
        config.STORAGE = self.old_storage
        config.TRUST_PROXY = self.old_trust
        config.TRUSTED_PROXY_NETWORKS = self.old_networks
        self.temp.cleanup()

    def test_rightmost_untrusted_address_wins(self):
        with self.app.test_request_context(
            "/",
            environ_base={"REMOTE_ADDR": "10.0.0.1"},
            headers={"X-Forwarded-For": "198.51.100.77, 203.0.113.9, 10.2.3.4"},
        ):
            self.assertEqual(client_ip(), "203.0.113.9")

    def test_malformed_chain_falls_back_to_immediate_peer(self):
        with self.app.test_request_context(
            "/",
            environ_base={"REMOTE_ADDR": "10.0.0.1"},
            headers={"X-Forwarded-For": "not-an-ip, 203.0.113.9"},
        ):
            self.assertEqual(client_ip(), "10.0.0.1")

    def test_rate_limit_keys_are_fixed_size_and_not_personal_data(self):
        raw = "teacher.personal.address@example.test"
        with self.app.test_request_context(
            "/login", environ_base={"REMOTE_ADDR": "198.51.100.10"}
        ):
            allowed, _ = check_rate_limit("login", key=raw, limit=20, window_seconds=900)
        self.assertTrue(allowed)
        with get_db() as db:
            rows = db.execute(
                "SELECT subject_hash FROM rate_limit_buckets WHERE action = ?",
                ("login",),
            ).fetchall()
        self.assertEqual(len(rows), 2)  # one IP subject and one account subject
        self.assertTrue(all(len(row["subject_hash"]) == 64 for row in rows))
        self.assertTrue(all("teacher" not in row["subject_hash"] for row in rows))
        self.assertTrue(all(row["subject_hash"] != raw for row in rows))


if __name__ == "__main__":
    unittest.main()
