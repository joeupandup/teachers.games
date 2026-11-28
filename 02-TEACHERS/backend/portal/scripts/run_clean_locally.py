#!/usr/bin/env python3
"""Install and serve a new empty Teachers.games instance on loopback."""
import argparse
from pathlib import Path
import signal
from tempfile import TemporaryDirectory

from install_clean import install


def serve(root, port, *, request_handler=None):
    from werkzeug.serving import make_server

    origin = f"http://127.0.0.1:{port}"
    app = install(root, root / "clean.sqlite3", origin=origin, contacts=lambda: (
        "admin@example.test", "creator@example.test", "Local Creator"))
    return app, make_server("127.0.0.1", port, app, threaded=True, request_handler=request_handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="teachers-games-clean-") as name:
        root = Path(name).resolve()
        origin = f"http://127.0.0.1:{args.port}"
        _, server = serve(root, args.port)
        print(f"Teachers.games {origin}/")
        print(f"Private owner links: {root / 'owner-setup-links.txt'}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
