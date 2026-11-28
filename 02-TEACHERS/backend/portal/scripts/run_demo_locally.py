#!/usr/bin/env python3
"""Build and serve a new Teachers.games owner demo on loopback."""
import argparse
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import seed_demo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    seed_demo.source_arguments(parser)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    from werkzeug.serving import make_server

    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with TemporaryDirectory(prefix="teachers-games-demo-") as directory:
        root = Path(directory).resolve()
        try:
            app, receipt = seed_demo.seed(root / "demo.sqlite3", root / "storage",
                                          args.workspace, args.small_games, True, publish_once=True,
                                          portal_origin=f"http://127.0.0.1:{args.port}",
                                          all_games=args.all_games, without=args.without.split(","),
                                          lesson_ready=args.lesson_ready_games)
        except (seed_demo.Refusal, OSError) as error:
            print(f"Demo refused. {error}", file=sys.stderr)
            return 2

        seed_demo.print_summary(receipt)
        server = make_server("127.0.0.1", args.port, app, threaded=True)
        print(f"Teachers.games demo http://127.0.0.1:{args.port}/")
        print(f"Private passwords {root / 'demo-passwords.json'}")
        print(f"Signed catalogue {root / 'play/catalogue/v4/current.json'}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    print("Local test copy removed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
