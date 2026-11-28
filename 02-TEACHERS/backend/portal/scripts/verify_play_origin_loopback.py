#!/usr/bin/env python3
"""Run the generated rules in a disposable macOS Apache server on loopback."""
from http.client import HTTPConnection
from hashlib import sha256
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.publication.canary import inspect, install, matches
from app.services.publication.headers import BOARD, TABLE, release_headers

HOSTS = ("https://play.example.test", "https://alias.example.test")
DIGEST = "a" * 64
VOICE_BYTES = b'{"format":"cbg-voice-fixture"}'
VOICE_PATH = "/v/1/" + sha256(VOICE_BYTES).hexdigest() + ".json"
MODULES = ("mpm_event", "authz_core", "unixd", "log_config", "mime", "dir", "headers", "rewrite")


def proof(root, docroot, port):
    def request(origin, path, headers, method="GET"):
        client = HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            client.request(method, path, headers={"Host": origin.removeprefix("https://"), **headers})
            response = client.getresponse()
            return response.status, response.headers, response.read()
        finally:
            client.close()

    failures = inspect(docroot, *HOSTS, fetch=request)
    assert not failures, failures
    for origin in HOSTS:
        package = f"{origin}/r/{DIGEST}/"
        path = f"/r/{DIGEST}/"
        for name in ("index.html", "other.htm", "inner/help.html", "demo.mjs"):
            code, headers, _ = request(origin, path + name, {})
            assert code == 200, (origin, name, code)
            expected = release_headers(name, package, inner=name.startswith("inner/"))
            assert all(matches(headers, key, value) for key, value in expected.items()), (name, dict(headers))
            if name.endswith((".html", ".htm")):
                assert headers.get("ETag")
                code, headers_304, _ = request(origin, path + name, {"If-None-Match": headers["ETag"]})
                assert code == 304 and headers_304["Content-Security-Policy"] == headers["Content-Security-Policy"]
        for name in ("./index.html", "inner//help.html", "%2e%2e/index.html", "inner", "missing.html"):
            assert request(origin, path + name, {})[0] in {400, 403, 404}, name
        assert request(origin, path + "index.html", {}, "POST")[0] == 404
        for home in ("/", "/index.html"):
            status, headers, _ = request(origin, home, {})
            assert status == 200 and headers.get("Cache-Control") == "no-cache", (home, dict(headers))
            assert headers.get("Content-Security-Policy") == "default-src 'none'; style-src 'unsafe-inline'", home
        for reader in (*BOARD, "null", "https://unrelated.example.test"):
            code, headers, payload = request(origin, VOICE_PATH, {"Origin": reader})
            assert (code, payload) == (200, VOICE_BYTES)
            assert headers["Access-Control-Allow-Origin"] == (reader if reader in BOARD else None)
            assert headers["Content-Security-Policy"] == TABLE["inert"]
            assert headers["Cache-Control"] == TABLE["cache"]["voice"]
        assert request(origin, VOICE_PATH, {}, "POST")[0] == 404
    print("Loopback Apache passed two hosts, outer/inner and conditional responses, and exact voice-path CORS.")


def main():
    with TemporaryDirectory(prefix="cbg-b6-httpd-") as directory:
        root = Path(directory).resolve()
        docroot = root / "public"
        docroot.mkdir()
        install(docroot, *HOSTS)
        for name in ("index.html", "other.htm", "inner/help.html", "demo.mjs"):
            path = docroot / "r" / DIGEST / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Synthetic fixture", encoding="ascii")
        pack = docroot / VOICE_PATH.lstrip("/")
        pack.parent.mkdir(parents=True)
        pack.write_bytes(VOICE_BYTES)
        with socket.socket() as service:
            service.bind(("127.0.0.1", 0))
            port = service.getsockname()[1]
        conf = root / "httpd.conf"
        modules = "".join(f"LoadModule {name}_module /usr/libexec/apache2/mod_{name}.so\n" for name in MODULES)
        conf.write_text(f'ServerRoot "{root}"\nPidFile "{root}/pid"\nListen 127.0.0.1:{port}\n'
                        f'ServerName localhost\nErrorLog "{root}/errors"\n'
                        f'TypesConfig /etc/apache2/mime.types\nDocumentRoot "{docroot}"\n' + modules +
                        f'<Directory "{docroot}">\nAllowOverride All\nRequire all granted\n</Directory>\n')
        child = subprocess.Popen(["/usr/sbin/httpd", "-f", str(conf), "-DFOREGROUND"])
        try:
            for _ in range(40):
                try:
                    with socket.create_connection(("127.0.0.1", port), .1):
                        break
                except OSError:
                    sleep(.1)
            proof(root, docroot, port)
        except Exception:
            log = root / "errors"
            if log.exists():
                print("\n".join(log.read_text().splitlines()[-4:]), file=sys.stderr)
            raise
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)


if __name__ == "__main__":
    main()
