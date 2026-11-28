"""The prompt for Make a cartridge (the owner's names, 7 Nov 2026), in English and 國語, with the sample reply and
the empty template. Reviewed text kept in data/cartridge_prompts.json; no remote fetches, accounts or writes.
"""
import json
from functools import lru_cache
from pathlib import Path

from .revival_copy import messages


@lru_cache(maxsize=1)
def prompts():
    data = json.loads((Path(__file__).parent / "data/cartridge_prompts.json").read_text(encoding="utf-8"))
    data["zh-TW"]["body"] = data["zh-TW"]["body"].replace("[[lesson]]", messages("zh-TW")["Lesson"])
    return {key: value for key, value in data.items() if not key.startswith("_")}


@lru_cache(maxsize=1)
def lesson_prompts():
    return json.loads((Path(__file__).parent / "data/lesson_prompts.json").read_text(encoding="utf-8"))
