"""Migration 27 DDL. The feature's worker and routes are registered separately."""

TABLES = ("lesson_voice_jobs", "lesson_voice_clips", "lesson_voice_packs", "lesson_voice_pack_lines", "lesson_voice_grants")


def apply(db):
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    blob = "MEDIUMBLOB" if mysql else "BLOB"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_voice_jobs (
        cartridge_id {ident} NOT NULL, version_number INTEGER NOT NULL, lesson_key VARCHAR(22) NOT NULL,
        recipe VARCHAR(40) NOT NULL, priority INTEGER NOT NULL, state VARCHAR(8) NOT NULL,
        queued_at VARCHAR(40) NOT NULL, lease_until VARCHAR(40), attempts INTEGER NOT NULL,
        reserved_bytes INTEGER NOT NULL, PRIMARY KEY(cartridge_id, version_number, recipe)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_voice_clips (
        recipe VARCHAR(40) NOT NULL, clip_key VARCHAR(20) NOT NULL, size_bytes INTEGER NOT NULL,
        payload {blob} NOT NULL, ms INTEGER NOT NULL, sha256 VARCHAR(64) NOT NULL,
        PRIMARY KEY(recipe, clip_key)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_voice_packs (
        recipe VARCHAR(40) NOT NULL, lesson_key VARCHAR(22) NOT NULL, sha256 VARCHAR(64) NOT NULL,
        size_bytes INTEGER NOT NULL, payload {blob} NOT NULL,
        PRIMARY KEY(recipe, lesson_key)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_voice_pack_lines (
        recipe VARCHAR(40) NOT NULL, lesson_key VARCHAR(22) NOT NULL, clip_key VARCHAR(20) NOT NULL,
        PRIMARY KEY(recipe, lesson_key, clip_key)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_voice_grants (
        cartridge_id {ident} NOT NULL, version_number INTEGER NOT NULL, recipe VARCHAR(40) NOT NULL,
        lesson_key VARCHAR(22) NOT NULL, audience VARCHAR(32) NOT NULL, expires VARCHAR(40),
        PRIMARY KEY(cartridge_id, version_number, recipe, audience)
    ){tail}""")
