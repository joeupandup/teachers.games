#!/usr/bin/env python3
"""Read-only Unicode startup check; also safe as an lswsgi -m probe.

Run using the web worker's actual binary and startup environment. A successful
shell Python check alone says nothing about an embedded WSGI interpreter.
This module never imports the application or opens database/storage files.
"""
import json
import os
import sys


def check():
    sample = "遊戲-日本語-한국어-ไทย-Русский-עברית-العربية-हिन्दी-🎲-cafe\u0301"
    encoding = sys.getfilesystemencoding()
    try:
        encoded = os.fsencode(sample)
        supported = encoded == sample.encode("utf-8") and os.fsdecode(encoded) == sample
    except UnicodeError:
        supported = False
    return {
        "ok": supported,
        "filesystem_encoding": encoding,
        "utf8_mode": sys.flags.utf8_mode,
        "unicode_filename_roundtrip": supported,
    }


if __name__ == "__main__":
    result = check()
    print(json.dumps(result), flush=True)
    # Exit before an lswsgi request listener can start.
    raise SystemExit(0 if result["ok"] else 1)
