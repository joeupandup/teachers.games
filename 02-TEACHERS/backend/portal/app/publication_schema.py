"""Additive release B ledger. Frozen install schemas remain at their original version."""

from .migrations import _columns, _dialect, _ensure_index

LEDGER = (22, "publication")
COLUMNS = {
    "games": {"status_serial": "BIGINT NOT NULL DEFAULT 0"},
    "users": {"status_serial": "BIGINT NOT NULL DEFAULT 0"},
    "reports": {"version_number": "INTEGER", "release_digest": "VARCHAR(64)"},
}
TABLES = (
    "publication_outbox",
    "catalogue_listings",
    "publication_revisions",
    "publication_state",
    "blocked_file_hashes",
)
TRIGGERS = {table: f"publication_{table}_status_serial" for table in ("games", "users")}


def apply(db):
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    auto = "BIGINT UNSIGNED AUTO_INCREMENT" if mysql else "INTEGER"
    blob = "LONGBLOB" if mysql else "BLOB"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    for table, additions in COLUMNS.items():
        existing = _columns(db, table)
        for name, declaration in additions.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

    db.execute(f"""CREATE TABLE IF NOT EXISTS publication_outbox (
        id {auto} PRIMARY KEY, kind VARCHAR(32) NOT NULL, target_id VARCHAR(100) NOT NULL,
        release_digest VARCHAR(64), reason VARCHAR(80) NOT NULL,
        created_at VARCHAR(40) NOT NULL, processed_at VARCHAR(40)
    ){tail}""")
    _ensure_index(db, "publication_outbox", "idx_pub_outbox_pending", "processed_at, id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS catalogue_listings (
        game_id {ident} PRIMARY KEY, state VARCHAR(24) NOT NULL,
        pending_sha256 VARCHAR(64), approved_sha256 VARCHAR(64), listed_sha256 VARCHAR(64),
        version_number INTEGER, release_digest VARCHAR(64), metadata_sha256 VARCHAR(64),
        card_image_sha256 VARCHAR(64), search_terms_sha256 VARCHAR(64), creator_card_sha256 VARCHAR(64),
        game_status_serial BIGINT, owner_status_serial BIGINT,
        decided_by {ident}, approved_at VARCHAR(40), render_status VARCHAR(24),
        remove_previous INTEGER NOT NULL DEFAULT 0
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS publication_revisions (
        revision_sha256 VARCHAR(64) PRIMARY KEY, game_id {ident} NOT NULL,
        version_number INTEGER NOT NULL, release_digest VARCHAR(64) NOT NULL,
        metadata_sha256 VARCHAR(64) NOT NULL, card_image_sha256 VARCHAR(64),
        search_terms_sha256 VARCHAR(64) NOT NULL, creator_card_sha256 VARCHAR(64) NOT NULL,
        metadata_bytes {blob} NOT NULL, manifest_bytes {blob} NOT NULL,
        terms_bytes {blob} NOT NULL, creator_card_bytes {blob} NOT NULL,
        picture_bytes {blob}, avatar_bytes {blob}, inventory_bytes {blob} NOT NULL,
        created_at VARCHAR(40) NOT NULL
    ){tail}""")
    _ensure_index(db, "publication_revisions", "idx_pub_revision_release", "game_id, release_digest")
    db.execute(f"""CREATE TABLE IF NOT EXISTS publication_state (
        state_key VARCHAR(160) PRIMARY KEY, epoch VARCHAR(32), generation BIGINT,
        manifest_sha256 VARCHAR(64), issued_at VARCHAR(40), max_game_id {ident},
        allocation_high_water {ident}, pid BIGINT, connection_id BIGINT,
        entry_point VARCHAR(24), started_at VARCHAR(40), deadline VARCHAR(40),
        value_bytes {blob}
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS blocked_file_hashes (
        sha256 VARCHAR(64) PRIMARY KEY, blocked_at VARCHAR(40) NOT NULL
    ){tail}""")

    for table, trigger in TRIGGERS.items():
        if mysql:
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {trigger} BEFORE UPDATE ON {table}
                FOR EACH ROW SET NEW.status_serial =
                    IF(NEW.status <> OLD.status, OLD.status_serial + 1, OLD.status_serial)""")
        else:
            # SQLite cannot assign to NEW. The guarded AFTER trigger runs in the
            # same statement and its inner update does not fire UPDATE OF status.
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {trigger} AFTER UPDATE OF status ON {table}
                FOR EACH ROW WHEN NEW.status <> OLD.status
                BEGIN
                    UPDATE {table} SET status_serial = OLD.status_serial + 1 WHERE id = NEW.id;
                END""")
