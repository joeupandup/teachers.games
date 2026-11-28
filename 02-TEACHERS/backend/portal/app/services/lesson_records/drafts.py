"""Immutable, owner-only edit sources for Lesson revisions."""
from . import format

FORMAT = "cbg-lesson-draft/1"
MAX_RAW_BYTES = 256 * 1024
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
FORM_FIELDS = frozenset({"ages", "from", "level", "mode", "source", "subject"})


def encode(result):
    return format.canonical_bytes({
        "format": FORMAT,
        "text": result["text"],
        "draft": result["draft"],
        "form": result["source_form"],
        "metadata": result["metadata"],
        "problems": result["problems"],
        "names": result["names"],
        "name_hold": result["name_hold"],
        "name_dismissible": result["name_dismissible"],
        "name_confirmed": result["names_confirmed"],
        "title_advice": result["title_advice"],
    })


def read(raw):
    data = format.strict_parse(raw, limit=MAX_SNAPSHOT_BYTES)
    if data.get("format") != FORMAT or not isinstance(data.get("text"), str):
        raise format.LessonFormatError("unreadable")
    return data


def create_snapshot_table(db):
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    identifier = "BIGINT UNSIGNED" if mysql else "INTEGER"
    content = "LONGTEXT" if mysql else "TEXT"
    engine = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_private_sources (
        version_id {identifier} NOT NULL PRIMARY KEY,
        source_json {content} NOT NULL,
        name_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(name_confirmed IN (0,1)),
        FOREIGN KEY(version_id) REFERENCES game_cartridge_versions(id) ON DELETE CASCADE
    ){engine}""")
