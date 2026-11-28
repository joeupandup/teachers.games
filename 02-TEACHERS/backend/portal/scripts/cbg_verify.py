#!/usr/bin/env python3
"""Hash at most twenty seconds of published files without starting Flask."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.publication.files import PublicationError
from app.services.publication.locks import LockBusy
from app.services.publication.settings import paths, settings
from app.services.publication.verification import run


def main():
    try:
        config = settings()
        if not config:
            return 2
        state = run(paths(config))
        print(json.dumps(state))
        return 2 if state["mismatch"] else 0
    except LockBusy:
        return 1
    except (OSError, ValueError, PublicationError):
        return 2


if __name__ == "__main__":
    sys.exit(main())
