"""Reviewed editorial links, shared by portal HTML and the ClassBoard-only builder.

No remote fetches, accounts, game files, or database writes are needed.
"""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def guide():
    return json.loads((Path(__file__).parent / "data/make_game_tools.json").read_text(encoding="utf-8"))
