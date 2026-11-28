"""Schema for version-pinned exports, private pairing and Playlist approval."""


def create_sharing_tables(db):
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY"
    identifier = "BIGINT UNSIGNED" if mysql else "INTEGER"
    body = "MEDIUMTEXT" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_codes(
        code CHAR(9) PRIMARY KEY,
        share_id VARCHAR(32) NOT NULL UNIQUE,
        lesson_id {identifier} NOT NULL,
        version_number INTEGER NOT NULL,
        lesson_key VARCHAR(64) NOT NULL,
        created_on VARCHAR(40) NOT NULL,
        revoked_on VARCHAR(40)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_seal_log(
        id {pk}, owner_id {identifier} NOT NULL, lesson_id {identifier} NOT NULL,
        version_number INTEGER NOT NULL, share_id VARCHAR(32) NOT NULL,
        lesson_key VARCHAR(64) NOT NULL, kid VARCHAR(32) NOT NULL,
        channel VARCHAR(20) NOT NULL, sealed_at VARCHAR(40) NOT NULL
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_pairings(
        pair_hash CHAR(64) PRIMARY KEY, code_hash CHAR(64) UNIQUE, claim_hash CHAR(64) UNIQUE,
        claim_by VARCHAR(40) NOT NULL, expires_at VARCHAR(40) NOT NULL,
        owner_id {identifier}, phone_session VARCHAR(191), phone_auth_version INTEGER,
        delivery {body}, saved INTEGER NOT NULL DEFAULT 0,
        pending_id CHAR(32), pending_payload {body}, pending_until VARCHAR(40),
        proposal_day CHAR(10), proposal_count INTEGER NOT NULL DEFAULT 0, confirmed_id CHAR(32),
        FOREIGN KEY(phone_session) REFERENCES sessions(id) ON DELETE CASCADE
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS board_playlists(
        public_id CHAR(32) PRIMARY KEY, owner_id {identifier} NOT NULL,
        title VARCHAR(160) NOT NULL, payload {body} NOT NULL, created_at VARCHAR(40) NOT NULL,
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    ){tail}""")
    from .migrations import _ensure_index
    _ensure_index(db, "lesson_codes", "idx_lesson_code_active", "lesson_id,revoked_on")
    _ensure_index(db, "lesson_seal_log", "idx_lesson_seals_owner_time", "owner_id,sealed_at")
    _ensure_index(db, "lesson_seal_log", "idx_lesson_seals_lesson", "lesson_id")
    _ensure_index(db, "lesson_pairings", "idx_lesson_pairings_expiry", "expires_at")
    _ensure_index(db, "lesson_pairings", "idx_lesson_pairings_phone_session", "phone_session")
    _ensure_index(db, "board_playlists", "idx_board_playlists_owner", "owner_id,created_at")
