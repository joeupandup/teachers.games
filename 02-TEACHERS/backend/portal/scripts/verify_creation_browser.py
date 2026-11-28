#!/usr/bin/env python3
"""Chrome workflow checks with synthetic local data and mocked external pages."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from tests.test_security_remediation import SecurityRemediationTests
    from werkzeug.serving import make_server, WSGIRequestHandler

    fixture = SecurityRemediationTests()
    fixture.setUp()
    server = None
    try:
        fixture.create_game("Native classroom game")
        class Quiet(WSGIRequestHandler):
            def log(self, *args, **kwargs):
                pass
        server = make_server("127.0.0.1", 0, fixture.app, threaded=True, request_handler=Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        result = subprocess.run(
            ["node", str(ROOT / "scripts/verify_creation_browser.mjs")],
            env={**os.environ, "CBG_BROWSER_BASE": f"http://127.0.0.1:{server.server_port}"},
            capture_output=True, text=True, timeout=150,
        )
        if result.returncode:
            print(result.stderr, file=sys.stderr)
            return result.returncode
        print(json.dumps(json.loads(result.stdout), indent=2))
        return 0
    finally:
        if server:
            server.shutdown()
            server.server_close()
        fixture.doCleanups()


if __name__ == "__main__":
    raise SystemExit(main())
