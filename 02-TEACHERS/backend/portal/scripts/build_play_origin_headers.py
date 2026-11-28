#!/usr/bin/env python3
"""Generate or check the golden configuration for a local play origin."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.publication.canary import inspect, install
from app.services.publication.files import PublicationError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docroot", type=Path)
    parser.add_argument("--primary", required=True)
    parser.add_argument("--alias", required=True)
    parser.add_argument("--after-c2", action="store_true")
    parser.add_argument("--demo-portal")
    parser.add_argument("--demo-board")
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    if bool(args.demo_portal) != bool(args.demo_board):
        parser.error("Give both the separate demo portal and board origins.")
    demo = (args.demo_portal, args.demo_board) if args.demo_portal else None
    try:
        if args.probe:
            failures = inspect(args.docroot, args.primary, args.alias, transition=not args.after_c2, demo=demo)
            if failures:
                print(", ".join(sorted(failures)))
                return 1
        else:
            install(args.docroot, args.primary, args.alias, transition=not args.after_c2, demo=demo)
    except (OSError, PublicationError) as exc:
        parser.exit(2, str(exc) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
