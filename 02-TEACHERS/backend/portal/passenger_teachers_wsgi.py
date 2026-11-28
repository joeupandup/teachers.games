"""Passenger entry point for the isolated Teachers.games install."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, create_app

if config.CBG_ENVIRONMENT != "clean":
    raise RuntimeError("This entry point requires the hosted Teachers.games clean profile.")

application = create_app()
