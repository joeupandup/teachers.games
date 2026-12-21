"""Structured, on-site classroom activities. Only trusted templates produce markup."""
import json
import re
import unicodedata

from ..db import fetchall, fetchone
from ..i18n import t
from .paper_copy import at

FORMATS = {
    "paper": "Pen and paper", "whiteboard": "Whiteboard", "speaking": "Speaking",
    "traditional": "Traditional games", "case_study": "Case studies",
}
# (minimum when publishing, maximum even for drafts)
FIELDS = {
    "title": (3, 120), "summary": (0, 220), "language_focus": (0, 100),
    "learning_objective": (1, 600), "students": (1, 80), "materials": (1, 600),
    "steps": (30, 6000), "prompts": (10, 6000), "scoring": (3, 3000),
}
MINUTES = {"prep_minutes": 0, "duration_minutes": 1}
KEYS = (*FIELDS, *MINUTES, "activity_format")
# This section is for plain text. No links, embedded markup or runtime choices.
_LINK = re.compile(
    r"(?i)(?:\b(?:https?|ftp|mailto|javascript)\s*:|data:[^,\s]+,|//[^\s/]|www\.|"
    r"(?<![\w-])(?:[a-z0-9-]+\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]+)\b|"
    r"(?:\d{1,3}\.){3}\d{1,3}\b|</?[a-z][a-z0-9-]*(?:\s+[^<>]*)?/?>)"
)


def read(values):
    return {key: values.get(key, "").replace("\r\n", "\n").replace("\r", "\n").strip() for key in KEYS}


def errors(data, *, publishing):
    problems = []
    if len(data["title"]) < 3:
        problems.append(t("val.titleMin3"))
    if any(len(data[k]) > limit for k, (_, limit) in FIELDS.items()):
        problems.append(at("Shorten the fields that exceed their limits."))
    if publishing and any(len(data[k]) < minimum for k, (minimum, _) in FIELDS.items() if k != "title"):
        problems.append(at("Include the objective, students, materials, steps, questions and answers."))
    if publishing and (len(data["steps"]) < 30 or len(data["prompts"]) < 10):
        problems.append(at("Use at least 30 characters for the steps and 10 for the questions or board text."))
    if data["activity_format"] not in FORMATS:
        problems.append(at("Choose an activity format."))
    for k, minimum in MINUTES.items():
        value = data[k]
        if not publishing and not value:
            continue
        if not re.fullmatch(r"[0-9]{1,3}", value) or not minimum <= int(value) <= 600:
            problems.append(at("Enter preparation and activity times in whole minutes."))
            break
    for k in FIELDS:
        # Inspect compatibility forms and invisible separators without changing classroom text.
        text = unicodedata.normalize("NFKC", data[k])
        text = "".join(c for c in text if unicodedata.category(c) != "Cf")
        if _LINK.search(text) or "\0" in text:
            problems.append(at("Include the full activity here. Remove links and HTML."))
            break
    return problems


def unpack(version):
    if not version or version["runtime_type"] != "hosted" or version["external_url"]:
        return None
    try:
        fields = json.loads(version["validation_json"])["paper"]
        if isinstance(fields, dict) and all(isinstance(fields.get(k), str) for k in KEYS):
            return {k: fields[k] for k in KEYS}
    except (ValueError, TypeError, KeyError):
        pass
    return None


def incomplete(db, game_id):
    """A general moderation action must never publish a partial draft."""
    row = fetchone(db, """SELECT g.ownership_attested,v.validation_json,v.runtime_type,v.external_url
        FROM games g LEFT JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
        WHERE g.id=? AND g.creation_type='paper'""", (game_id,))
    if not row:
        return False
    fields = unpack(row)
    return not row["ownership_attested"] or not fields or bool(errors(fields, publishing=True))


def card_facts(db, rows):
    ids = [r["id"] for r in rows if r["creation_type"] == "paper"]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    versions = fetchall(db, f"""SELECT v.game_id,v.runtime_type,v.external_url,v.validation_json
        FROM game_versions v JOIN games g ON v.game_id=g.id AND v.version_number=g.current_version
        WHERE g.id IN ({marks}) AND g.status='published'""", ids)
    return {v["game_id"]: {k: activity[k] for k in ("duration_minutes", "students")}
            for v in versions if (activity := unpack(v))}
