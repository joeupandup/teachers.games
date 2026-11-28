"""Passenger WSGI entry point for ClassBoard Games Creator Portal.

Handoff-authoritative: import the Flask app from wsgi as `application`.
Do not load passenger_wsgi.py from itself.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wsgi import app as application  # noqa: E402
