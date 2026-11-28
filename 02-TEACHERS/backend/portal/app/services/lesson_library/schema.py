"""Additive migration and initial taxonomy values for the lesson library."""
from collections import defaultdict
import json
from pathlib import Path
import re

from ...db import fetchone
from ..security import iso
from . import lexicon, snorm

_DATA = Path(__file__).parent / "data"
_FACETS = {"subject", "grade", "band", "level", "skill", "topic", "grammar", "phonics",
           "series", "lesson_type", "intent"}
_MIGRATION_TABLE = re.compile(r"CREATE TABLE IF NOT EXISTS ([a-z_]+)")


def _dialect(db):
    return "mysql" if getattr(db, "dialect_name", "sqlite") == "mysql" else "sqlite"


def _statements(db):
    ddl = (_DATA / f"m24.{_dialect(db)}.sql").read_text(encoding="utf-8")
    return [statement.strip() for statement in ddl.split(";") if statement.strip()]


def tables(db):
    return [match[1] for sql in _statements(db) if (match := _MIGRATION_TABLE.match(sql))]


def migrate(db):
    for statement in _statements(db):
        db.execute(statement)
    db.execute("INSERT OR IGNORE INTO lesson_search_epoch(id,epoch) VALUES (1,0)")


def _tax_values():
    for raw_facet, data in lexicon.TAX["facets"].items():
        facet = {"textbook": "series", "chip_type": "lesson_type"}.get(raw_facet, raw_facet)
        if facet in _FACETS:
            for index, row in enumerate(data["values"]):
                yield facet, index, row
        if facet == "grade":
            for index, row in enumerate(data["bands"]):
                yield "band", index, row


def seed_taxonomy(db):
    """Load the published taxonomy once; keep any editor changes on later builds."""
    definitions = list(_tax_values())
    count = fetchone(db, "SELECT COUNT(*) FROM taxonomy_values")[0]
    if count >= len(definitions):
        return len(definitions)
    stamp = iso()
    pending_parents = []
    ids = {}
    for facet, order, row in definitions:
        code, label = row["id"], row["label"]
        existing = fetchone(db, "SELECT id FROM taxonomy_values WHERE facet=? AND code=?", (facet, code))
        if existing:
            ids[facet, code] = existing["id"]
            continue
        extra = {key: value for key, value in row.items() if key not in {"id", "label", "parent", "synonyms"}}
        cursor = db.execute("""INSERT INTO taxonomy_values
            (facet,code,sort_order,label_en,label_hant,label_hans,extra_json,updated_at)
            VALUES (?,?,?,?,?,?,?,?)""",
            (facet, code, order, label["en"], label["zh-TW"], label.get("zh-Hans", ""),
             json.dumps(extra, ensure_ascii=False, separators=(",", ":")), stamp))
        identity = cursor.lastrowid
        ids[facet, code] = identity
        if row.get("parent"):
            pending_parents.append((facet, row["parent"], identity))
        terms = defaultdict(set)
        for lang, key in (("en", "en"), ("zh-Hant", "zh-TW"), ("zh-Hans", "zh-Hans")):
            if label.get(key):
                terms["label"].add((lang, label[key]))
        for lang, sequence in row.get("synonyms", {}).items():
            for term in sequence:
                terms["synonym"].add(("en" if lang == "en" else "zh-Hant", term))
        for term in row.get("abbreviations", []):
            terms["abbrev"].add(("en" if term.isascii() else "zh-Hant", term))
        for kind, entries in terms.items():
            seen = set()
            for lang, term in sorted(entries):
                norm = snorm.normalize(term)
                if not norm or norm in seen:
                    continue
                seen.add(norm)
                db.execute("""INSERT INTO taxonomy_terms(value_id,term,term_norm,lang,kind,added_at)
                    VALUES (?,?,?,?,?,?)""", (identity, term, norm, lang, kind, stamp))
    for facet, parent, identity in pending_parents:
        if parent_id := ids.get((facet, parent)):
            db.execute("UPDATE taxonomy_values SET parent_id=? WHERE id=?", (parent_id, identity))
    return len(ids)
