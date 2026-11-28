#!/usr/bin/env python3
"""Supported local-development server for ClassBoard Games Creator Portal.

Local Flask runs at /. The historical /upload Passenger mount is retained
only for compatibility; it is not the new installation contract.

  Local:      http://127.0.0.1:5050/
  Production: https://portal.classboardgames.com/
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Local-only defaults BEFORE importing the app (process env already set wins).
os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("SESSION_COOKIE_SECURE", "0")
os.environ.setdefault("BASE_PATH", "")
os.environ.setdefault("CBG_SKIP_DOTENV", "0")

from app import config, create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    print("ClassBoard Games Creator Portal — local development")
    print("  Command:       python3 run.py")
    print("  Local URL:     http://127.0.0.1:5050/")
    print("  Health:        http://127.0.0.1:5050/health")
    print("  Production:    https://portal.classboardgames.com/  (Passenger only)")
    print("  Secrets:       portal/.env with CBG_DEV=1 and SECRET_KEY=...")
    app.run(host="127.0.0.1", port=5050, debug=bool(config.IS_DEV))
