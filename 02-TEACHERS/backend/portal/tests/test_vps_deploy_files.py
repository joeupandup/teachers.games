"""D96: Teachers.games on its own VPS. The files in deploy/vps must agree with the portal they serve.

nginx's request size, the proxy headers, gunicorn's address and the service's proxy settings each repeat a value the
portal decides. These tests keep them in step, and prove that the portal's rate limits read the visitor's address
from nginx on the same machine and from nowhere else.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

PORTAL = Path(__file__).resolve().parents[1]
VPS = PORTAL / "deploy" / "vps"


def directives(text, name):
    """Every value of one nginx directive, in order."""
    return [match.group(1).strip() for match in re.finditer(rf"^\s*{re.escape(name)}\s+([^;]+);", text, re.M)]


class VpsDeployFilesTests(unittest.TestCase):
    def setUp(self):
        self.https = (VPS / "nginx-https.conf").read_text(encoding="utf-8")
        self.http = (VPS / "nginx-http.conf").read_text(encoding="utf-8")
        self.unit = (VPS / "teachers-games.service").read_text(encoding="utf-8")
        self.setup = (VPS / "setup-server.sh").read_text(encoding="utf-8")
        self.gunicorn = {}
        exec(compile((VPS / "gunicorn.conf.py").read_text(encoding="utf-8"), "gunicorn.conf.py", "exec"), self.gunicorn)

    def test_nginx_accepts_exactly_the_portals_request_size(self):
        from app import config
        factory = (PORTAL / "app" / "factory.py").read_text(encoding="utf-8")
        self.assertIn('app.config["MAX_CONTENT_LENGTH"] = config.MAX_GAME_PACKAGE_BYTES + (3 * 1024 * 1024)', factory)
        self.assertEqual(directives(self.https, "client_max_body_size"),
                         [str(config.MAX_GAME_PACKAGE_BYTES + 3 * 1024 * 1024)])
        self.assertEqual(config.MAX_GAME_PACKAGE_BYTES + 3 * 1024 * 1024, 55_574_528)  # the guide's 53 MiB envelope

    def test_nginx_passes_requests_on_and_adds_no_headers_of_its_own(self):
        aliases = [(VPS / name).read_text(encoding="utf-8") for name in ("nginx-alias-http.conf", "nginx-alias-https.conf")]
        for text in [self.http, self.https] + aliases:
            self.assertEqual(directives(text, "add_header"), [])
        self.assertEqual(directives(self.https, "proxy_pass"), ["http://" + self.gunicorn["bind"]])
        headers = directives(self.https, "proxy_set_header")
        self.assertIn("Host $host", headers)
        self.assertIn("X-Forwarded-Proto $scheme", headers)
        # Replaced, never appended: a visitor cannot put an address of their choosing in front of the real one.
        self.assertIn("X-Forwarded-For $remote_addr", headers)
        self.assertNotIn("$proxy_add_x_forwarded_for", self.https)
        # Other names get nothing, www included.
        self.assertEqual(directives(self.https, "ssl_reject_handshake"), ["on"])
        self.assertEqual(directives(self.https, "return")[0], "444")
        self.assertEqual(directives(self.http, "return")[0], "444")

    def render(self, *args):
        return subprocess.run(["bash", str(VPS / "setup-server.sh"), "render", *args], capture_output=True, text=True)

    def test_a_second_address_only_forwards_to_the_site(self):
        out = self.render("https", "teachersgames.org", "teachers.games")
        self.assertEqual(out.returncode, 0, out.stderr)
        blocks = out.stdout.split("server {")[1:]
        second = [block for block in blocks if "server_name teachers.games;" in block]
        self.assertEqual(len(second), 2)  # plain HTTP and HTTPS
        for block in second:
            # It never reaches the site, which keeps answering at one exact address.
            self.assertNotIn("proxy_pass", block)
            self.assertEqual(directives(block, "return"), ["301 https://teachersgames.org$request_uri"])
        site = [block for block in blocks if "server_name teachersgames.org;" in block and "proxy_pass" in block]
        self.assertEqual(len(site), 1)
        # One certificate, named after the site's own address, covers both.
        self.assertEqual(set(re.findall(r"/etc/letsencrypt/live/([^/]+)/", out.stdout)), {"teachersgames.org"})
        self.assertNotIn("ALIAS", out.stdout)
        self.assertNotIn("DOMAIN", out.stdout)
        first = self.render("http", "teachersgames.org", "teachers.games")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("server_name teachers.games;", first.stdout)
        self.assertNotIn("proxy_pass", first.stdout)

    def test_one_address_leaves_no_placeholders_and_odd_addresses_are_refused(self):
        for stage in ("http", "https"):
            out = self.render(stage, "teachersgames.org")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn("ALIAS", out.stdout)
            self.assertNotIn("DOMAIN", out.stdout)
            self.assertNotIn("teachers.games", out.stdout)
        for odd in ("teachers.games;", "x y", "Teachers.Games", "teachersgames.org"):  # the last: the same one twice
            self.assertNotEqual(self.render("https", "teachersgames.org", odd).returncode, 0, odd)

    def test_running_web_again_keeps_the_site_on_https(self):
        # Once the certificate exists, "web" starts from the HTTPS settings, so a second run (to add the second
        # address later, say) leaves the site up while Let's Encrypt checks the names.
        self.assertIn('[ ! -s "/etc/letsencrypt/live/$domain/fullchain.pem" ] || stage=https', self.setup)
        self.assertIn('render "$stage" "$domain" "$alias" > "$conf.new"', self.setup)
        out = self.render("https", "teachersgames.org", "teachers.games")
        self.assertEqual(out.returncode, 0, out.stderr)
        plain = [block for block in out.stdout.split("server {")[1:] if re.search(r"^\s*listen 80;", block, re.M)]
        # That works only because each address's plain-HTTP block answers Let's Encrypt's checks.
        self.assertEqual(sorted(re.search(r"server_name (\S+);", block).group(1) for block in plain),
                         ["teachers.games", "teachersgames.org"])
        for block in plain:
            self.assertRegex(block, r"location \^~ /\.well-known/acme-challenge/ \{\s*root /var/www/acme;\s*\}")

    def test_gunicorn_listens_on_loopback_only_and_trusts_only_loopback(self):
        self.assertEqual(self.gunicorn["bind"], "127.0.0.1:8000")
        self.assertEqual(self.gunicorn["workers"], 1)
        self.assertEqual(self.gunicorn["forwarded_allow_ips"], "127.0.0.1")
        read_timeout = directives(self.https, "proxy_read_timeout")[0]
        self.assertEqual(read_timeout, f"{self.gunicorn['timeout']}s")

    def test_the_service_runs_the_guarded_entry_with_the_proxy_settings(self):
        self.assertIn("passenger_teachers_wsgi:application", self.unit)
        self.assertIn("-c deploy/vps/gunicorn.conf.py", self.unit)
        self.assertIn("Environment=TRUST_PROXY=1", self.unit)
        host = self.gunicorn["bind"].rsplit(":", 1)[0]
        self.assertIn(f"Environment=TRUSTED_PROXY_IPS={host}", self.unit)
        self.assertIn("Environment=CBG_ENV_FILE=/srv/teachers-games/data/teachers.games.env", self.unit)
        self.assertIn("ReadWritePaths=/srv/teachers-games/data", self.unit)
        self.assertIn("User=teachers", self.unit)

    def test_the_service_gives_the_worker_one_spare_database_connection(self):
        """Merits, ratings and comments count their tries in a transaction of their own while the request holds its
        connection (the practice run's recorder, 29 Nov 2026). The service's variable wins over the installer's 0."""
        self.assertIn("Environment=DB_MAX_OVERFLOW=1", self.unit)
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "teachers.games.env"
            settings.write_text('DB_POOL_SIZE="1"\nDB_MAX_OVERFLOW="0"\n', encoding="utf-8")
            env = {k: v for k, v in os.environ.items()
                   if k not in ("CBG_SKIP_DOTENV", "DB_POOL_SIZE", "DB_MAX_OVERFLOW")}
            env.update(CBG_ENV_FILE=str(settings), DB_MAX_OVERFLOW="1")
            found = subprocess.run([sys.executable, "-B", "-c",
                                    "from app import config; print(config.DB_POOL_SIZE, config.DB_MAX_OVERFLOW)"],
                                   cwd=PORTAL, env=env, check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(["1", "1"], found, "the file's pool of one, and the service's spare")

    def test_rate_limits_read_the_visitor_from_nginx_and_from_nowhere_else(self):
        from flask import Flask
        from app import config
        from app.services import rate_limit
        app = Flask(__name__)
        trusted = config.parse_trusted_proxy_ips("127.0.0.1")
        with mock.patch.object(config, "TRUST_PROXY", True), mock.patch.object(config, "TRUSTED_PROXY_NETWORKS", trusted):
            with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                          headers={"X-Forwarded-For": "198.51.100.4"}):
                self.assertEqual(rate_limit.client_ip(), "198.51.100.4")
            # A request that does not come from nginx on this machine cannot choose its address.
            with app.test_request_context(environ_base={"REMOTE_ADDR": "192.0.2.50"},
                                          headers={"X-Forwarded-For": "198.51.100.4"}):
                self.assertEqual(rate_limit.client_ip(), "192.0.2.50")
            # Even an appended chain gives the visitor's own address, never the one they wrote.
            with app.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                          headers={"X-Forwarded-For": "203.0.113.9, 198.51.100.4"}):
                self.assertEqual(rate_limit.client_ip(), "198.51.100.4")

    def test_the_lock_adds_only_gunicorn_and_playwright_to_the_portals_pins(self):
        # Playwright joined on 27 Nov 2026, for the picture worker's browser (the owner: pictures of play).
        lock = (PORTAL / "requirements-vps-lock.txt").read_text(encoding="utf-8")
        wanted = (PORTAL / "requirements-vps.txt").read_text(encoding="utf-8")
        lines = [line for line in lock.splitlines() if line.strip() and not line.startswith("#")]
        self.assertEqual(lines[0], "-r requirements-lock.txt")
        pins = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", lock, re.M)
        self.assertEqual(pins, re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)", wanted, re.M))
        self.assertEqual([name for name, _ in pins], ["gunicorn", "playwright"])
        self.assertGreaterEqual(len(re.findall(r"--hash=sha256:[0-9a-f]{64}", lock)), 3)
        main = (PORTAL / "requirements-lock.txt").read_text(encoding="utf-8")
        self.assertNotIn("gunicorn", main)
        self.assertNotIn("playwright", main)
        # Playwright's one dependency is already pinned for the server's machine.
        self.assertRegex(main, r'(?m)^greenlet==[^\n]*platform_machine == "x86_64"')

    def test_the_picture_worker_runs_as_the_site_with_its_own_limits_and_its_sandbox(self):
        unit = (VPS / "teachers-games-pictures.service").read_text(encoding="utf-8")
        timer = (VPS / "teachers-games-pictures.timer").read_text(encoding="utf-8")
        profile = (VPS / "apparmor-teachers-games-chromium").read_text(encoding="utf-8")
        environments = re.findall(r"^Environment=(.*)$", unit, re.M)
        self.assertIn("User=teachers", unit)
        self.assertIn("ExecStart=/srv/teachers-games/release/.venv/bin/python -B scripts/run_screenshots.py", unit)
        self.assertIn(re.search(r"^Environment=(CBG_ENV_FILE=.*)$", self.unit, re.M).group(1), environments)
        self.assertIn("AUTO_SCREENSHOT_BROWSERS_PATH=/srv/teachers-games/browsers", environments)
        for line in ("MemoryMax=1536M", "NoNewPrivileges=yes", "ProtectSystem=strict", "PrivateTmp=yes",
                     "ReadWritePaths=/srv/teachers-games/data"):
            self.assertIn(line, unit)
        self.assertIn("OnUnitInactiveSec=60s", timer)
        # systemd never stops a round before the worker's own last exit (240 + 60 + 15 seconds).
        self.assertGreater(int(re.search(r"^TimeoutStartSec=(\d+)$", unit, re.M).group(1)), 240 + 60 + 15)
        # The profile names exactly where the step puts the browser, and allows user namespaces only.
        self.assertIn("profile teachers-games-chromium /srv/teachers-games/browsers/chromium_headless_shell-*/"
                      "chrome-headless-shell-linux64/chrome-headless-shell flags=(unconfined) {", profile)
        self.assertEqual(re.findall(r"^  (\w+),$", profile, re.M), ["userns"])
        self.assertIn('browsers="$BASE/browsers"', self.setup)
        self.assertIn("--only-shell chromium", self.setup)
        for font in ("fonts-noto-core", "fonts-noto-cjk", "fonts-noto-color-emoji"):
            self.assertIn(font, self.setup)
        # The browser check runs with every property a worker round has, read from the unit itself.
        self.assertIn('done < <(grep -E "^($ROUND_PROPERTIES)=" "$unit")', self.setup)
        named = re.search(r"ROUND_PROPERTIES='([^']+)'", self.setup).group(1).split("|")
        for name in re.findall(r"^(\w+)=", unit[unit.index("[Service]"):], re.M):
            if name not in ("Type", "ExecStart", "TimeoutStartSec", "Nice"):
                self.assertIn(name, named)
        # Nothing turns Chromium's own sandbox off.
        browser = (PORTAL / "scripts" / "screenshot_browser.py").read_text(encoding="utf-8")
        self.assertIn('"chromium_sandbox": True', browser)
        for path in [VPS / name for name in os.listdir(VPS) if not name.startswith("._")] + [
                PORTAL / "scripts" / "screenshot_browser.py", PORTAL / "scripts" / "screenshot_play.py"]:
            self.assertNotIn("--no-sandbox", path.read_text(encoding="utf-8"))

    def test_the_setup_script_reads_the_releases_one_address_and_names_a_clean_database(self):
        from app import clean_instance
        for script in ("setup-server.sh", "backup.sh"):
            subprocess.run(["bash", "-n", str(VPS / script)], check=True)
        names = set(re.findall(r"^DB_NAME=(\S+)", self.setup, re.M)
                    + re.findall(r"^DB_NAME=(\S+)", (VPS / "backup.sh").read_text(encoding="utf-8"), re.M))
        self.assertEqual(len(names), 1)
        self.assertTrue(clean_instance.DATABASE_NAME.fullmatch(names.pop()))
        # The guard in "web" compares the address it is given with the one the release serves.
        pattern = re.search(r"sed -n '([^']+)'", self.setup).group(1)
        found = subprocess.run(["sed", "-n", pattern, str(PORTAL / "app" / "clean_instance.py")],
                               check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual(found, urlparse(clean_instance.ORIGIN).hostname)

    def test_the_database_grant_is_one_the_installer_accepts(self):
        """The VPS practice run (29 Nov 2026): with the name unescaped, the installer refused the database step's user.

        In a grant, _ matches any one character, so the step escapes the name; the installer checks the grants exactly
        as MariaDB 10.11 shows them."""
        from scripts.install_mariadb import scoped_grants
        name = re.search(r"^DB_NAME=(\S+)", self.setup, re.M).group(1)
        assignment = re.search(r"^\s*(local grant_scope=.*)$", self.setup, re.M).group(1)
        scope = subprocess.run(["bash", "-c", f'DB_NAME={name}\nf() {{ {assignment}; printf "%s" "$grant_scope"; }}\nf'],
                               check=True, capture_output=True, text=True).stdout
        self.assertEqual(scope, name.replace("_", "\\_"))
        self.assertIn("GRANT ALL PRIVILEGES ON \\`$grant_scope\\`.* TO '$DB_NAME'@'localhost';", self.setup)
        shown = [f"GRANT USAGE ON *.* TO `{name}`@`localhost` IDENTIFIED BY PASSWORD '*0123456789ABCDEF'",
                 f"GRANT ALL PRIVILEGES ON `{scope}`.* TO `{name}`@`localhost`"]
        self.assertTrue(scoped_grants(shown, name, name))
        # The grant as it was: every _ a wildcard. The installer refuses it.
        self.assertFalse(scoped_grants([shown[0], f"GRANT ALL PRIVILEGES ON `{name}`.* TO `{name}`@`localhost`"],
                                       name, name))


if __name__ == "__main__":
    unittest.main()
