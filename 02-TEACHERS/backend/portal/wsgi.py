"""WSGI application object for Passenger / production.

Passenger imports this module and uses `app` via passenger_wsgi.py:

    from wsgi import app as application

This file is not the supported local-development entrypoint.
For local development use:

    python3 run.py
    → http://127.0.0.1:5050/

Do not run `python wsgi.py` for day-to-day development.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402

app = create_app()
app.debug = False
app.config["DEBUG"] = False
