"""Cartridge-ready games (the owner's names, 7 Nov 2026): the one line a game declares, read once at upload.

A game that can play a teacher's Game cartridge says so in the head of its entry HTML::

    <meta name="classboard-cartridge" content="version=1; cards=4; pictures=yes">

and carries the CC0 helper (static/cartridges/classboard-cartridge.js, pasted inline). The line is read here when
a version is uploaded, never later and never by running anything: the first 64 KB of the entry file go through
html.parser, so a line inside a comment or a script never counts. The result is kept in the version's validation
metadata; existing versions are never rewritten. In version 1 only the owner's Game carousel games take cartridges,
and only while their current version is one an admin uploaded (cartridge_store.ready_games): a game that takes
cartridges receives teachers' words, so a new version from anyone else never starts receiving them unseen.
"""
import json
import re
from html.parser import HTMLParser

LINE = "classboard-cartridge"
HELPER_START = b"classboard-cartridge-helper v1 start"
HEAD_BYTES = 65_536
KEY = "classboard_cartridge"
# A line may ask for at most what one cartridge can hold (cartridges.LIMITS: 200 words, 100 sentences, 60
# questions), so every readable line can be met. gaps counts the sentences with a ___ gap.
NUMBERS = {"cards": (0, 200, 4), "sentences": (0, 100, 0), "gaps": (0, 100, 0), "questions": (0, 60, 0)}
SWITCHES = ("pictures", "meanings")
# What the owner's line shows of a ready game's needs (owner_check).
NEEDS = ("cards", "pictures", "meanings", "sentences", "gaps", "questions")


def parse_line(content):
    """The game's needs from the line's content, or None when it cannot be read.

    ``version`` must list 1; ``cards`` (0-200, default 4), ``sentences`` (0-100), ``gaps`` (0-100, sentences with a
    ___ gap) and ``questions`` (0-60) are the least the game needs; ``pictures`` and ``meanings`` are yes or no. A
    number above what a cartridge holds makes the line unreadable. Unknown keys are ignored, so later keys stay
    readable by this version."""
    if not isinstance(content, str) or len(content) > 300:
        return None
    spec = {"v": [], "cards": 4, "pictures": False, "meanings": False, "sentences": 0, "gaps": 0, "questions": 0}
    for part in content.split(";"):
        if not part.strip():
            continue
        key, sep, value = part.partition("=")
        key, value = key.strip().lower(), value.strip().lower()
        if not sep:
            return None
        if key == "version":
            numbers = [item.strip() for item in value.split(",")]
            if not all(item.isdigit() for item in numbers):
                return None
            spec["v"] = sorted({int(item) for item in numbers})
        elif key in NUMBERS:
            low, high, _ = NUMBERS[key]
            if not value.isdigit() or not low <= int(value) <= high:
                return None
            spec[key] = int(value)
        elif key in SWITCHES:
            if value not in ("yes", "no"):
                return None
            spec[key] = value == "yes"
    return spec if 1 in spec["v"] else None


class _FirstLine(HTMLParser):
    """The first classboard-cartridge meta of the page's head. A meta inside <noscript> or <template>, or after the
    head has ended (</head> or <body>), is not a line: a game could otherwise be marked ready without one in its head
    (outside review G-01, 18 Nov 2026). Comments and script text are never tags to html.parser. A page that leaves
    out the <head> tag still has a head until its body starts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = None
        self.body = False
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("noscript", "template"):
            self.hidden += 1
            return
        if tag == "body":
            self.body = True
            return
        if self.found is None and tag == "meta" and not self.body and not self.hidden:
            values = {name.lower(): value for name, value in attrs if name}
            if (values.get("name") or "").strip().lower() == LINE:
                self.found = values.get("content") or ""

    def handle_startendtag(self, tag, attrs):
        if tag not in ("noscript", "template", "body"):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("noscript", "template") and self.hidden:
            self.hidden -= 1
        elif tag == "head":
            self.body = True


def spec_from_html(head):
    """(state, spec) for an entry file's first bytes: ("missing", None), ("unreadable", None) or ("ok", spec)."""
    text = head.decode("utf-8", errors="replace") if isinstance(head, bytes) else str(head or "")
    parser = _FirstLine()
    try:
        parser.feed(text[:HEAD_BYTES])
        parser.close()
    except Exception:  # html.parser is forgiving; nothing found means nothing declared
        return "missing", None
    if parser.found is None:
        return "missing", None
    spec = parse_line(parser.found)
    return ("ok", spec) if spec else ("unreadable", None)


def _has_helper(path):
    """The helper's start mark anywhere in the entry file, read in pieces (single-file games can be large)."""
    tail = b""
    with open(path, "rb") as handle:
        while True:
            piece = handle.read(1 << 20)
            if not piece:
                return False
            if HELPER_START in tail + piece:
                return True
            tail = piece[-len(HELPER_START):]


def declared_validation(public_id, version, validation):
    """The version's validation metadata, with what its line declares when it has one. Never raises, so a
    cartridge line can never block a publish."""
    from ..storage_paths import StoragePathError, resolve_under_game_version
    try:
        if version.get("runtime_type", "hosted") != "hosted" or not version.get("html_path"):
            return validation
        entry = resolve_under_game_version(version["html_path"], public_id, version["version_number"])
        if entry.is_symlink() or not entry.is_file():
            return validation
        with open(entry, "rb") as handle:
            state, spec = spec_from_html(handle.read(HEAD_BYTES))
        if state == "missing":
            return validation
        helper = _has_helper(entry)
        return {**validation, KEY: {"format": 1, "ok": state == "ok" and helper, "line": state, "spec": spec, "helper": helper}}
    except (OSError, StoragePathError, TypeError, ValueError, KeyError):
        return validation


def _declared(version_row):
    try:
        value = json.loads(version_row["validation_json"] or "{}").get(KEY)
    except (TypeError, ValueError, AttributeError, KeyError, IndexError):
        return None
    return value if isinstance(value, dict) and value.get("format") == 1 else None


def spec_for(version_row):
    """The game's needs when its version declares a readable line and carries the helper, else None."""
    declared = _declared(version_row) if version_row else None
    if not declared or declared.get("ok") is not True:
        return None
    spec = declared.get("spec")
    return parse_line(";".join(f"{key}={value}" for key, value in _line_items(spec))) if isinstance(spec, dict) else None


def _line_items(spec):
    yield "version", ",".join(str(n) for n in spec.get("v", []) if isinstance(n, int))
    for key in NUMBERS:
        yield key, spec.get(key, NUMBERS[key][2])
    for key in SWITCHES:
        yield key, "yes" if spec.get(key) else "no"


def owner_check(version_row, in_carousel, admin_upload):
    """The one line the owner (and admins) see after a publish, or None when the version declares nothing:
    {"kind": "unreadable" | "no_helper" | "not_carousel" | "not_admin"}, or {"kind": "ready", "spec": {...}} with
    everything the game needs (NEEDS). ``admin_upload``: an account that is an active admin now uploaded it."""
    declared = _declared(version_row) if version_row else None
    if not declared:
        return None
    if declared.get("line") != "ok":
        return {"kind": "unreadable"}
    if not declared.get("helper"):
        return {"kind": "no_helper"}
    spec = spec_for(version_row)
    if not spec:
        # Read at upload, but not by today's rules (a limit has changed since): it takes no cartridges.
        return {"kind": "unreadable"}
    if not in_carousel:
        return {"kind": "not_carousel"}
    if not admin_upload:
        return {"kind": "not_admin"}
    return {"kind": "ready", "spec": {key: spec[key] for key in NEEDS}}


def fits(spec, summary):
    """Why a cartridge cannot play in a game, or None when it can (the same rule the Insert into dialog uses):
    words, then pictures, meanings, words with both, sentences, sentences with a gap and questions."""
    summary = summary or {}
    cards = spec.get("cards", 0)
    if summary.get("cards", 0) < cards:
        return {"kind": "cards", "count": cards}
    if spec.get("pictures") and summary.get("cards_with_emoji", 0) < cards:
        return {"kind": "pictures", "count": cards}
    if spec.get("meanings") and summary.get("cards_with_meaning", 0) < cards:
        return {"kind": "meanings", "count": cards}
    # Pictures and meanings: the words that have both (a summary saved before this count took the smaller of the two).
    # Its own kind, so she is told she lacks words with both, not words with meanings she already has.
    both = summary.get("cards_with_both", min(summary.get("cards_with_emoji", 0), summary.get("cards_with_meaning", 0)))
    if spec.get("pictures") and spec.get("meanings") and both < cards:
        return {"kind": "both", "count": cards}
    if summary.get("sentences", 0) < spec.get("sentences", 0):
        return {"kind": "sentences", "count": spec["sentences"]}
    if summary.get("gap_sentences", 0) < spec.get("gaps", 0):
        return {"kind": "gaps", "count": spec["gaps"]}
    if summary.get("questions", 0) < spec.get("questions", 0):
        return {"kind": "questions", "count": spec["questions"]}
    return None


def for_game(spec, cartridge, summary):
    """(why not, None) or (None, the cartridge as this game receives it), for a cartridge in the checked shape.

    The fits rule first. Then a game that needs pictures gets only the cards with a picture, and one that needs
    meanings only the cards with a meaning, so it never has to show a card it cannot draw; a topic left with no
    card and no sentence goes too."""
    reason = fits(spec, summary)
    if reason:
        return reason, None
    cards = [card for card in cartridge.get("cards", [])
             if (card.get("emoji") or not spec.get("pictures")) and (card.get("meaning") or not spec.get("meanings"))]
    if len(cards) < spec.get("cards", 0):
        # Enough words with pictures and enough with meanings, but too few with both (an older summary without
        # cards_with_both let fits pass): the same reason fits gives.
        return {"kind": "both", "count": spec["cards"]}, None
    used = {card.get("group") for card in cards} | {sentence.get("group") for sentence in cartridge.get("sentences", [])}
    return None, {**cartridge, "cards": cards, "groups": [group for group in cartridge.get("groups", []) if group in used]}
