"""Additive, portable schema for lesson review and teacher library activity."""


def _types(db):
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    return (
        "BIGINT UNSIGNED" if mysql else "INTEGER",
        "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY",
        " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else "",
    )


def create_moderation_tables(db):
    identifier, primary, tail = _types(db)
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_library(
        lesson_id {identifier} PRIMARY KEY, public_id VARCHAR(39) UNIQUE NOT NULL,
        owner_id {identifier} NOT NULL, version_number INTEGER NOT NULL,
        content_sha256 CHAR(64) NOT NULL, lesson_key CHAR(21) NOT NULL,
        public_share_id VARCHAR(25) UNIQUE,
        state VARCHAR(12) NOT NULL, review VARCHAR(8) NOT NULL DEFAULT 'none',
        board_ok INTEGER NOT NULL DEFAULT 0, title VARCHAR(120) NOT NULL,
        taught_in VARCHAR(8) NOT NULL, meanings_in VARCHAR(8) NOT NULL DEFAULT '',
        subject VARCHAR(24) NOT NULL DEFAULT 'general', summary VARCHAR(300) NOT NULL DEFAULT '',
        made_from VARCHAR(20) NOT NULL DEFAULT 'unknown', licence VARCHAR(16) NOT NULL DEFAULT 'platform-terms',
        use_30d INTEGER NOT NULL DEFAULT 0, merits INTEGER NOT NULL DEFAULT 0,
        worked_classes INTEGER NOT NULL DEFAULT 0, fits_native_mask BIGINT NOT NULL DEFAULT 0,
        age_min INTEGER NOT NULL, age_max INTEGER NOT NULL, level_text VARCHAR(24) NOT NULL DEFAULT '',
        credit_handle VARCHAR(40), categories TEXT NOT NULL, alignment TEXT,
        review_note VARCHAR(300), confirmed_at VARCHAR(40) NOT NULL,
        listed_at VARCHAR(40), updated_at VARCHAR(40) NOT NULL,
        report_shield_until VARCHAR(40), featured_rank INTEGER,
        FOREIGN KEY(lesson_id) REFERENCES game_cartridges(id) ON DELETE CASCADE,
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
    body = "MEDIUMTEXT" if getattr(db, "dialect_name", "sqlite") == "mysql" else "TEXT"
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_submissions(
        id {primary}, lesson_id {identifier} NOT NULL, version_number INTEGER NOT NULL,
        content_sha256 CHAR(64) NOT NULL, proposal {body} NOT NULL,
        state VARCHAR(12) NOT NULL, submitted_at VARCHAR(40) NOT NULL,
        reviewed_by {identifier}, reviewed_at VARCHAR(40), reason VARCHAR(300),
        UNIQUE (lesson_id, version_number),
        FOREIGN KEY(lesson_id) REFERENCES game_cartridges(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_contributors(
        user_id {identifier} PRIMARY KEY, trust VARCHAR(12) NOT NULL DEFAULT 'new',
        has_history INTEGER NOT NULL DEFAULT 0, listed_day CHAR(10),
        listed_today INTEGER NOT NULL DEFAULT 0, cleared_90d INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_reports(
        id {primary}, lesson_id {identifier} NOT NULL, version_number INTEGER NOT NULL,
        line_ref VARCHAR(40) NOT NULL DEFAULT '', reason VARCHAR(16) NOT NULL,
        note VARCHAR(500) NOT NULL DEFAULT '', reporter_id {identifier},
        reporter_hash CHAR(64) NOT NULL, network_hash CHAR(64) NOT NULL,
        reporter_kind VARCHAR(10) NOT NULL, check_agrees INTEGER NOT NULL DEFAULT 0,
        state VARCHAR(10) NOT NULL, outcome VARCHAR(300),
        caused_hold INTEGER NOT NULL DEFAULT 0, created_at VARCHAR(40) NOT NULL,
        decided_at VARCHAR(40), decided_by {identifier},
        UNIQUE(lesson_id,version_number,line_ref,reporter_hash)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_moderation_log(
        id {primary}, lesson_id {identifier} NOT NULL, version_number INTEGER NOT NULL,
        action VARCHAR(18) NOT NULL, actor_id {identifier}, reason VARCHAR(300) NOT NULL,
        created_at VARCHAR(40) NOT NULL
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_line_holds(
        lesson_id {identifier} NOT NULL, version_number INTEGER NOT NULL, line_ref VARCHAR(40) NOT NULL,
        reason VARCHAR(300) NOT NULL, actor_id {identifier} NOT NULL, created_at VARCHAR(40) NOT NULL,
        PRIMARY KEY(lesson_id,version_number,line_ref)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_copy_reviews(
        lesson_id {identifier} NOT NULL, version_number INTEGER NOT NULL,
        projection_sha256 CHAR(64) NOT NULL, source_ref VARCHAR(160) NOT NULL,
        source_hmac CHAR(64) NOT NULL, rights_basis VARCHAR(160) NOT NULL,
        reviewed_by {identifier} NOT NULL, reviewed_at VARCHAR(40) NOT NULL,
        PRIMARY KEY(lesson_id,version_number)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_rights_requests(
        id {primary}, public_id VARCHAR(39) NOT NULL, contact VARCHAR(254) NOT NULL,
        detail VARCHAR(1000) NOT NULL, state VARCHAR(12) NOT NULL DEFAULT 'open',
        created_at VARCHAR(40) NOT NULL, decided_at VARCHAR(40)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_shelf_seals(
        lesson_id {identifier} PRIMARY KEY, version_number INTEGER NOT NULL, share_id VARCHAR(32) NOT NULL,
        kid VARCHAR(32) NOT NULL, payload {body} NOT NULL, sealed_at VARCHAR(40) NOT NULL,
        FOREIGN KEY(lesson_id) REFERENCES game_cartridges(id) ON DELETE CASCADE
    ){tail}""")
    from .migrations import _ensure_index
    _ensure_index(db, "lesson_library", "idx_lesson_library_visibility", "state,review,board_ok")
    _ensure_index(db, "lesson_library", "idx_lesson_library_owner", "owner_id,updated_at")
    _ensure_index(db, "lesson_reports", "idx_lesson_reports_scope", "lesson_id,version_number,state")
    _ensure_index(db, "lesson_reports", "idx_lesson_reports_reporter", "reporter_hash,created_at")
    _ensure_index(db, "lesson_moderation_log", "idx_lesson_actions", "lesson_id,created_at")


def create_class_tables(db):
    identifier, primary, tail = _types(db)
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_use_receipts(
        lesson_id {identifier} NOT NULL, scope VARCHAR(8) NOT NULL, subject_hash CHAR(64) NOT NULL,
        used_on CHAR(10) NOT NULL, user_id {identifier},
        PRIMARY KEY(lesson_id,scope,subject_hash,used_on)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_merits(
        lesson_id {identifier} NOT NULL, user_id {identifier} NOT NULL, created_at VARCHAR(40) NOT NULL,
        PRIMARY KEY(lesson_id,user_id)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_saves(
        owner_id {identifier} NOT NULL, lesson_id {identifier} NOT NULL,
        version_number INTEGER NOT NULL, created_at VARCHAR(40) NOT NULL,
        PRIMARY KEY(owner_id,lesson_id),
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_collections(
        id {primary}, public_id CHAR(32) UNIQUE NOT NULL, owner_id {identifier} NOT NULL,
        title VARCHAR(120) NOT NULL, created_at VARCHAR(40) NOT NULL,
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_collection_items(
        collection_id {identifier} NOT NULL, lesson_id {identifier} NOT NULL,
        version_number INTEGER NOT NULL, created_at VARCHAR(40) NOT NULL,
        PRIMARY KEY(collection_id,lesson_id),
        FOREIGN KEY(collection_id) REFERENCES lesson_collections(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS teacher_classes(
        public_id CHAR(32) PRIMARY KEY, owner_id {identifier} NOT NULL,
        title VARCHAR(100) NOT NULL, grade VARCHAR(24), book VARCHAR(100), unit VARCHAR(32),
        pace VARCHAR(60), updated_at VARCHAR(40) NOT NULL,
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
