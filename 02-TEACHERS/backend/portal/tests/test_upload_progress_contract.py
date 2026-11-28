"""The upload progress script stays tied to the server limits and the ten locales."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
NEW_STRINGS = (
    "Checking.",
    "Uploading",
    "Upload progress",
    "{sent} of {total}",
    "{speed}/s",
    "about {n} s left",
    "about {n} min left",
    "estimating time…",
    "Uploading: {pct}%",
    "Checking your files",
    "Keep this page open",
    "All files sent. Checking and saving your game. Big projects can take up to a minute; please keep this page open.",
    "Upload cancelled. Your choices are still here.",
    "The connection dropped at {pct}%. We couldn't confirm whether your game was saved. Your form is still filled in. Check My games before trying again.",
    "This upload is larger than the server accepts (50 MB). Remove large videos or compress images, then try again.",
    "Your files arrived, but we couldn't confirm whether your game was saved. Check My games before trying again.",
    "You're offline. Reconnect, then try again.",
    "Try again",
    "This browser can't choose folders (for example on iPhone and iPad). Upload a ZIP instead.",
    "Your upload is still in progress.",
    "“{name}” is {size}. Each file must be under 25 MB.",
    "This upload is {size}. The limit is 50 MB. Remove large videos or compress images.",
    "This folder has {n} files. The limit is 5,000.",
)


def js_constant(source, name):
    match = re.search(rf"{name} = ([0-9* ]+);", source)
    if not match:
        raise AssertionError(name)
    value = 1
    for part in match.group(1).split("*"):
        value *= int(part.strip())
    return value


class UploadProgressContractTests(unittest.TestCase):
    def test_browser_limits_match_the_server_constants(self):
        from app.services.upload_limits import (
            EXTRACTED_GAME_MAX_FILES, GAME_PACKAGE_MAX_BYTES, INDIVIDUAL_FILE_MAX_BYTES)
        source = (ROOT / "app/static/revival/upload-progress.js").read_text(encoding="utf-8")
        self.assertEqual(js_constant(source, "GAME_PACKAGE_MAX_BYTES"), GAME_PACKAGE_MAX_BYTES)
        self.assertEqual(js_constant(source, "INDIVIDUAL_FILE_MAX_BYTES"), INDIVIDUAL_FILE_MAX_BYTES)
        self.assertEqual(js_constant(source, "EXTRACTED_GAME_MAX_FILES"), EXTRACTED_GAME_MAX_FILES)

    def test_page_loads_upload_progress_before_the_app(self):
        html = (ROOT / "app/templates/revival/page.html").read_text(encoding="utf-8")
        self.assertLess(html.index("revival/upload-progress.js"), html.index("revival/app.js"))

    def test_every_new_string_is_in_all_ten_locales(self):
        for lang in LOCALES:
            catalog = json.loads((ROOT / "app/static/revival/locales" / f"{lang}.json").read_text(encoding="utf-8"))
            missing = [key for key in NEW_STRINGS if key not in catalog or not str(catalog[key]).strip()]
            self.assertEqual(missing, [], lang)
