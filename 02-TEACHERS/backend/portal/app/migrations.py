"""Versioned, idempotent schema migrations for ClassBoard Games Creator Portal.

How it works
------------
* Fresh databases use the v3.2 baseline followed by this migration ledger.
  Community, ratings, curriculum and activity tables (14–17), stars and comments (18), the Game
  carousel (19), lesson moments (20) and Game cartridges (21) are defined here for both dialects,
  keeping the retired migrator's schema-13 inspection contract frozen (schema.sql stays the v3.2 baseline).
* Databases created by earlier releases (the live Spaceship deployment included)
  are upgraded here, one numbered migration at a time.
* Applied versions are recorded in `schema_migrations`; each migration also
  defends itself (checks for existing columns) so replaying is safe even if the
  bookkeeping table was lost.

Adding a migration in a future release
--------------------------------------
1. Append a new entry to MIGRATIONS below with the next number.
2. Update schema.sql so fresh installs match the migrated shape.
3. Never renumber or delete an existing entry.
4. Keep both schema.sql and schema_mysql.sql aligned with the migrated shape.
5. Use the helpers below for dialect-specific inspection and idempotent indexes.
"""

from .services.security import iso


def _columns(db, table):
    if _dialect(db) == "mysql":
        return {
            r[0]
            for r in db.execute(
                """SELECT COLUMN_NAME FROM information_schema.COLUMNS
                   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?""",
                (table,),
            ).fetchall()
        }
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}


def _tables(db):
    if _dialect(db) == "mysql":
        return {
            r[0]
            for r in db.execute(
                """SELECT TABLE_NAME FROM information_schema.TABLES
                   WHERE TABLE_SCHEMA = DATABASE()"""
            ).fetchall()
        }
    return {
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def _dialect(db):
    return getattr(db, "dialect_name", "sqlite")


def _index_exists(db, table, name):
    if _dialect(db) == "mysql":
        row = db.execute(
            """SELECT 1 FROM information_schema.STATISTICS
               WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?
                 AND INDEX_NAME = ? LIMIT 1""",
            (table, name),
        ).fetchone()
        return bool(row)
    return any(r[1] == name for r in db.execute(f"PRAGMA index_list({table})").fetchall())


def _ensure_index(db, table, name, columns):
    """Create a known, code-owned index without dialect-specific IF syntax."""
    if _index_exists(db, table, name):
        return
    # All identifiers are constants declared in this module, never user input.
    db.execute(f"CREATE INDEX {name} ON {table}({columns})")


def _ensure_unique_index(db, table, name, columns):
    """Create a code-owned composite identity used by foreign keys."""
    if _index_exists(db, table, name):
        return
    db.execute(f"CREATE UNIQUE INDEX {name} ON {table}({columns})")


# --- individual migrations -------------------------------------------------

def _m001_auth_version(db):
    """users.auth_version — invalidates sessions after password reset."""
    if "auth_version" not in _columns(db, "users"):
        db.execute("ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1")


def _m002_licence_default_flag(db):
    """licences.is_default — one licence is preselected in the publish form."""
    if "is_default" not in _columns(db, "licences"):
        db.execute("ALTER TABLE licences ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0")
    # Open source by default: CC BY 4.0 is the recommended licence.
    row = db.execute("SELECT COUNT(*) FROM licences WHERE is_default = 1").fetchone()
    if row and row[0] == 0:
        db.execute("UPDATE licences SET is_default = 1 WHERE slug = 'cc-by-4'")


def _m003_game_thumbnails(db):
    """games.thumbnail_path — creator-uploaded card image."""
    if "thumbnail_path" not in _columns(db, "games"):
        column_type = "VARCHAR(1024) NULL" if _dialect(db) == "mysql" else "TEXT"
        db.execute(f"ALTER TABLE games ADD COLUMN thumbnail_path {column_type}")


def _m004_game_current_version(db):
    """games.current_version — explicit pointer at the live game_versions row."""
    if "current_version" not in _columns(db, "games"):
        db.execute("ALTER TABLE games ADD COLUMN current_version INTEGER NOT NULL DEFAULT 1")
        # Point every existing game at its highest stored version.
        db.execute(
            """UPDATE games SET current_version = (
                 SELECT COALESCE(MAX(version_number), 1)
                 FROM game_versions WHERE game_versions.game_id = games.id
               )"""
        )


def _m005_game_made_with(db):
    """games.made_with — which AI / tool the teacher built the game with."""
    if "made_with" not in _columns(db, "games"):
        column_type = (
            "VARCHAR(255) NOT NULL DEFAULT ''"
            if _dialect(db) == "mysql"
            else "TEXT NOT NULL DEFAULT ''"
        )
        db.execute(f"ALTER TABLE games ADD COLUMN made_with {column_type}")


def _m006_indexes(db):
    """Query-pattern indexes added in v3.0."""
    _ensure_index(db, "games", "idx_games_published", "status, published_at")
    _ensure_index(db, "games", "idx_games_featured", "featured, status")
    _ensure_index(db, "audit_events", "idx_audit_created", "created_at")


def _m007_accountability_and_query_indexes(db):
    """v3.2 legal acknowledgement fields and observed query indexes."""
    mysql = _dialect(db) == "mysql"
    user_columns = _columns(db, "users")
    if "terms_accepted_at" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN terms_accepted_at "
            + ("VARCHAR(40) NULL" if mysql else "TEXT")
        )
    if "terms_version" not in user_columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN terms_version "
            + ("VARCHAR(40) NULL" if mysql else "TEXT")
        )

    game_columns = _columns(db, "games")
    if "rights_attested_at" not in game_columns:
        db.execute(
            "ALTER TABLE games ADD COLUMN rights_attested_at "
            + ("VARCHAR(40) NULL" if mysql else "TEXT")
        )
    if "rights_attested_by" not in game_columns:
        # Existing MariaDB tables may use unsigned BIGINT ids.  Adding the
        # nullable id first is portable; fresh schema_mysql.sql also declares
        # its FK.  A site migrating an older MySQL schema may add that FK after
        # checking for historical orphan values.
        db.execute(
            "ALTER TABLE games ADD COLUMN rights_attested_by "
            + ("BIGINT UNSIGNED NULL" if mysql else "INTEGER REFERENCES users(id) ON DELETE SET NULL")
        )

    # Each index maps to a query already present in public.py/admin.py.
    _ensure_index(
        db, "games", "idx_games_published_featured",
        "status, featured, published_at",
    )
    _ensure_index(
        db, "games", "idx_games_published_popular",
        "status, play_count, published_at",
    )
    _ensure_index(
        db, "games", "idx_games_published_remixed",
        "status, remix_count, published_at",
    )
    _ensure_index(
        db, "games", "idx_games_owner_published",
        "owner_id, status, published_at",
    )
    _ensure_index(
        db, "reports", "idx_reports_status_created",
        "status, created_at",
    )
    _ensure_index(
        db, "reports", "idx_reports_game_reporter_status",
        "game_id, reporter_id, status",
    )


def _m008_atomic_rate_limit_buckets(db):
    """Atomic fixed-window abuse counters; legacy event rows stay untouched."""
    if "rate_limit_buckets" not in _tables(db):
        if _dialect(db) == "mysql":
            db.execute(
                """CREATE TABLE rate_limit_buckets (
                     action VARCHAR(64) NOT NULL,
                     subject_hash CHAR(64) NOT NULL,
                     bucket_start BIGINT NOT NULL,
                     hit_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
                     updated_at VARCHAR(40) NOT NULL,
                     PRIMARY KEY (action, subject_hash, bucket_start),
                     INDEX idx_rate_buckets_start (bucket_start)
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
            )
        else:
            db.execute(
                """CREATE TABLE rate_limit_buckets (
                     action TEXT NOT NULL,
                     subject_hash TEXT NOT NULL,
                     bucket_start INTEGER NOT NULL,
                     hit_count INTEGER NOT NULL DEFAULT 0,
                     updated_at TEXT NOT NULL,
                     PRIMARY KEY (action, subject_hash, bucket_start)
                   )"""
            )
    _ensure_index(
        db, "rate_limit_buckets", "idx_rate_buckets_start", "bucket_start"
    )


def _m009_terminal_runs(db):
    """Ownership-bound Terminal runs and immutable snapshot metadata."""
    mysql = _dialect(db) == "mysql"
    # Bind every workspace to the actual owner of its game. The composite
    # parent identity is redundant with the games PK but is required by both
    # SQLite and MySQL for a composite ownership foreign key.
    _ensure_unique_index(db, "games", "uq_games_id_owner", "id, owner_id")
    tables = _tables(db)
    if "sandbox_runs" not in tables:
        if mysql:
            db.execute(
                """CREATE TABLE sandbox_runs (
                     id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
                     run_id VARCHAR(128) NOT NULL UNIQUE,
                     owner_id BIGINT UNSIGNED NOT NULL,
                     game_id BIGINT UNSIGNED NOT NULL,
                     user_subject VARCHAR(128) NOT NULL UNIQUE,
                     status ENUM(
                       'created','launching','running','sleeping','stopping','stopped',
                       'resetting','expired','failed'
                     ) NOT NULL DEFAULT 'created',
                     allowed_scopes_json LONGTEXT NOT NULL,
                     network_mode ENUM('off','packages') NOT NULL DEFAULT 'off',
                     capability_version INTEGER NOT NULL DEFAULT 1,
                     launch_kid VARCHAR(64) NOT NULL,
                     launch_jti_hash CHAR(64) NOT NULL UNIQUE,
                     launch_issued_at VARCHAR(40) NOT NULL,
                     launch_expires_at VARCHAR(40) NOT NULL,
                     max_expires_at VARCHAR(40) NOT NULL,
                     sandbox_id VARCHAR(191) NULL UNIQUE,
                     preview_token_hash CHAR(64) NULL UNIQUE,
                     r2_prefix VARCHAR(512) NULL,
                     session_generation INTEGER NOT NULL DEFAULT 1,
                     last_activity_at VARCHAR(40) NULL,
                     stopped_at VARCHAR(40) NULL,
                     failure_code VARCHAR(191) NULL,
                     created_at VARCHAR(40) NOT NULL,
                     updated_at VARCHAR(40) NOT NULL,
                     active_owner_id BIGINT UNSIGNED GENERATED ALWAYS AS (
                       CASE WHEN status IN (
                         'created','launching','running','sleeping','stopping','resetting'
                       ) THEN owner_id ELSE NULL END
                     ) STORED,
                     CONSTRAINT fk_sandbox_runs_owner
                       FOREIGN KEY (owner_id) REFERENCES users(id),
                     CONSTRAINT fk_sandbox_runs_game_owner
                       FOREIGN KEY (game_id, owner_id) REFERENCES games(id, owner_id),
                     CONSTRAINT chk_sandbox_runs_capability_version
                       CHECK (capability_version = 1),
                     CONSTRAINT chk_sandbox_runs_session_generation
                       CHECK (session_generation >= 1),
                     UNIQUE KEY uq_sandbox_runs_one_active_owner (active_owner_id),
                     UNIQUE KEY uq_sandbox_runs_identity (run_id, owner_id, game_id),
                     INDEX idx_sandbox_runs_game_created (game_id, created_at),
                     INDEX idx_sandbox_runs_status_expiry (status, max_expires_at),
                     INDEX idx_sandbox_runs_owner_created (owner_id, created_at)
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
            )
        else:
            db.execute(
                """CREATE TABLE sandbox_runs (
                     id INTEGER PRIMARY KEY AUTOINCREMENT,
                     run_id TEXT NOT NULL UNIQUE,
                     owner_id INTEGER NOT NULL REFERENCES users(id),
                     game_id INTEGER NOT NULL,
                     user_subject TEXT NOT NULL UNIQUE,
                     status TEXT NOT NULL DEFAULT 'created'
                       CHECK(status IN (
                         'created','launching','running','sleeping','stopping','stopped',
                         'resetting','expired','failed'
                       )),
                     allowed_scopes_json TEXT NOT NULL,
                     network_mode TEXT NOT NULL DEFAULT 'off'
                       CHECK(network_mode IN ('off','packages')),
                     capability_version INTEGER NOT NULL DEFAULT 1
                       CHECK(capability_version = 1),
                     launch_kid TEXT NOT NULL,
                     launch_jti_hash TEXT NOT NULL UNIQUE,
                     launch_issued_at TEXT NOT NULL,
                     launch_expires_at TEXT NOT NULL,
                     max_expires_at TEXT NOT NULL,
                     sandbox_id TEXT UNIQUE,
                     preview_token_hash TEXT UNIQUE,
                     r2_prefix TEXT,
                     session_generation INTEGER NOT NULL DEFAULT 1
                       CHECK(session_generation >= 1),
                     last_activity_at TEXT,
                     stopped_at TEXT,
                     failure_code TEXT,
                     created_at TEXT NOT NULL,
                     updated_at TEXT NOT NULL,
                     FOREIGN KEY (game_id, owner_id) REFERENCES games(id, owner_id),
                     UNIQUE(run_id, owner_id, game_id)
                   )"""
            )

    _ensure_unique_index(
        db,
        "sandbox_runs",
        "uq_sandbox_runs_identity",
        "run_id, owner_id, game_id",
    )

    if "sandbox_snapshots" not in _tables(db):
        if mysql:
            db.execute(
                """CREATE TABLE sandbox_snapshots (
                     id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
                     snapshot_id VARCHAR(128) NOT NULL UNIQUE,
                     run_id VARCHAR(128) NOT NULL,
                     owner_id BIGINT UNSIGNED NOT NULL,
                     game_id BIGINT UNSIGNED NOT NULL,
                     version_number INTEGER NOT NULL,
                     object_key VARCHAR(512) NOT NULL UNIQUE,
                     manifest_key VARCHAR(512) NOT NULL UNIQUE,
                     content_sha256 CHAR(64) NOT NULL,
                     byte_size BIGINT UNSIGNED NOT NULL DEFAULT 0,
                     file_count INTEGER UNSIGNED NOT NULL DEFAULT 0,
                     status ENUM('ready','failed','deleted') NOT NULL DEFAULT 'ready',
                     created_at VARCHAR(40) NOT NULL,
                     deleted_at VARCHAR(40) NULL,
                     CONSTRAINT fk_sandbox_snapshots_run_owner_game
                       FOREIGN KEY (run_id, owner_id, game_id)
                       REFERENCES sandbox_runs(run_id, owner_id, game_id),
                     CONSTRAINT chk_sandbox_snapshots_version CHECK (version_number >= 1),
                     CONSTRAINT chk_sandbox_snapshots_file_count CHECK (file_count <= 5000),
                     UNIQUE KEY uq_sandbox_snapshots_game_version (game_id, version_number),
                     INDEX idx_sandbox_snapshots_owner_created (owner_id, created_at),
                     INDEX idx_sandbox_snapshots_run_created (run_id, created_at)
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
            )
        else:
            db.execute(
                """CREATE TABLE sandbox_snapshots (
                     id INTEGER PRIMARY KEY AUTOINCREMENT,
                     snapshot_id TEXT NOT NULL UNIQUE,
                     run_id TEXT NOT NULL,
                     owner_id INTEGER NOT NULL,
                     game_id INTEGER NOT NULL,
                     version_number INTEGER NOT NULL CHECK(version_number >= 1),
                     object_key TEXT NOT NULL UNIQUE
                       CHECK(length(object_key) BETWEEN 1 AND 512),
                     manifest_key TEXT NOT NULL UNIQUE
                       CHECK(length(manifest_key) BETWEEN 1 AND 512),
                     content_sha256 TEXT NOT NULL CHECK(length(content_sha256) = 64),
                     byte_size INTEGER NOT NULL CHECK(byte_size >= 0),
                     file_count INTEGER NOT NULL CHECK(file_count >= 0 AND file_count <= 5000),
                     status TEXT NOT NULL DEFAULT 'ready'
                       CHECK(status IN ('ready','failed','deleted')),
                     created_at TEXT NOT NULL,
                     deleted_at TEXT,
                     FOREIGN KEY (run_id, owner_id, game_id)
                       REFERENCES sandbox_runs(run_id, owner_id, game_id),
                     UNIQUE(game_id, version_number)
                   )"""
            )

    if mysql:
        # All four indexes are created inline with their tables.  Assert their
        # names through the shared helper without attempting partial-index SQL.
        return
    if not _index_exists(db, "sandbox_runs", "uq_sandbox_runs_one_active_owner"):
        db.execute(
            """CREATE UNIQUE INDEX uq_sandbox_runs_one_active_owner
                 ON sandbox_runs(owner_id)
                 WHERE status IN (
                   'created','launching','running','sleeping','stopping','resetting'
                 )"""
        )
    _ensure_index(db, "sandbox_runs", "idx_sandbox_runs_game_created", "game_id, created_at")
    _ensure_index(db, "sandbox_runs", "idx_sandbox_runs_status_expiry", "status, max_expires_at")
    _ensure_index(db, "sandbox_runs", "idx_sandbox_runs_owner_created", "owner_id, created_at")
    _ensure_index(
        db,
        "sandbox_snapshots",
        "idx_sandbox_snapshots_owner_created",
        "owner_id, created_at",
    )
    _ensure_index(
        db,
        "sandbox_snapshots",
        "idx_sandbox_snapshots_run_created",
        "run_id, created_at",
    )


def _m010_profile_avatars(db):
    columns = _columns(db, "users")
    for name, size in (("avatar_key", 32), ("avatar_path", 64)):
        if name not in columns:
            kind = f"VARCHAR({size})" if _dialect(db) == "mysql" else "TEXT"
            db.execute(f"ALTER TABLE users ADD COLUMN {name} {kind} NOT NULL DEFAULT ''")


def _m011_creation_ecosystem(db):
    """Add capabilities without rewriting users, games, versions or stored bytes."""
    additions = {
        "users": {"profile_theme": (512, "{}")},
        "games": {"creation_type": (32, "game"), "learning_objective": (600, "")},
        "game_versions": {"runtime_type": (32, "hosted"), "external_url": (2048, "")},
    }
    for table, fields in additions.items():
        columns = _columns(db, table)
        for name, (size, default) in fields.items():
            if name not in columns:
                kind = f"VARCHAR({size})" if _dialect(db) == "mysql" else "TEXT"
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind} NOT NULL DEFAULT '{default}'")


def _m012_creator_covers(db):
    columns = _columns(db, "users")
    for name, size, default in (("cover_mode", 16, "board"), ("cover_path", 64, ""), ("cover_text", 240, "")):
        if name not in columns:
            kind = f"VARCHAR({size})" if _dialect(db) == "mysql" else "TEXT"
            db.execute(f"ALTER TABLE users ADD COLUMN {name} {kind} NOT NULL DEFAULT '{default}'")


def _m013_game_delete_tombstones(db):
    """Reserve deleted share URLs and track exact post-commit file cleanup."""
    if "game_delete_tombstones" not in _tables(db):
        if _dialect(db) == "mysql":
            db.execute(
                """CREATE TABLE game_delete_tombstones (
                     slug_sha256 CHAR(64) NOT NULL PRIMARY KEY,
                     public_id VARCHAR(64) NOT NULL UNIQUE,
                     game_id BIGINT UNSIGNED NOT NULL UNIQUE,
                     storage_cleanup ENUM('pending','complete') NOT NULL DEFAULT 'pending',
                     deleted_at VARCHAR(40) NOT NULL,
                     cleaned_at VARCHAR(40) NULL
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
            )
        else:
            db.execute(
                """CREATE TABLE game_delete_tombstones (
                     slug_sha256 TEXT PRIMARY KEY,
                     public_id TEXT NOT NULL UNIQUE,
                     game_id INTEGER NOT NULL UNIQUE,
                     storage_cleanup TEXT NOT NULL DEFAULT 'pending'
                       CHECK(storage_cleanup IN ('pending','complete')),
                     deleted_at TEXT NOT NULL,
                     cleaned_at TEXT
                   )"""
            )
    if "deleted_game_id" not in _columns(db, "reports"):
        field = "BIGINT UNSIGNED NULL" if _dialect(db) == "mysql" else "INTEGER"
        db.execute(f"ALTER TABLE reports ADD COLUMN deleted_game_id {field}")


def _m014_community_recipes_and_founders(db):
    """Add community tables; preserve all existing users, games and file references.

    The owner explicitly grants the founding seal to EVERY existing member.
    This one-time snapshot is independent of publication count and role.
    Linked recipe IDs deliberately survive deletion of a game: they must not
    become publicly visible standalone prompts through an ON DELETE SET NULL.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    short = "VARCHAR(255)" if mysql else "TEXT"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS community_recipes (
        id {pk}, owner_id {ident} NOT NULL, game_id {ident} UNIQUE,
        source_game_slug {short}, title {short} NOT NULL,
        summary TEXT NOT NULL, prompt {"MEDIUMTEXT" if mysql else "TEXT"} NOT NULL, notes TEXT NOT NULL,
        subject {short} NOT NULL, made_with {short} NOT NULL,
        game_language {short} NOT NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','published')),
        created_at {timestamp} NOT NULL, updated_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "community_recipes", "idx_recipe_owner", "owner_id")
    _ensure_index(db, "community_recipes", "idx_recipe_public", "status, updated_at, id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS creator_seals (
        user_id {ident} NOT NULL, seal VARCHAR(32) NOT NULL,
        granted_at {timestamp} NOT NULL, reason {short} NOT NULL,
        PRIMARY KEY(user_id, seal),
        CHECK(seal IN ('founding','curriculum','favourite'))
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS recognition_programme (
        id INTEGER PRIMARY KEY, founding_limit INTEGER NOT NULL,
        existing_members INTEGER NOT NULL, recorded_at {timestamp} NOT NULL
    ){tail}""")
    # If MariaDB DDL committed before an interruption, resume inserts without
    # duplicating awards. The migration ledger still controls completion.
    now = iso()
    for row in db.execute("SELECT id FROM users ORDER BY created_at, id").fetchall():
        if not db.execute("SELECT user_id FROM creator_seals WHERE user_id=? AND seal='founding'", (row[0],)).fetchone():
            db.execute("INSERT INTO creator_seals(user_id,seal,granted_at,reason) VALUES (?,'founding',?,'existing_member_at_revival')", (row[0], now))
    if not db.execute("SELECT id FROM recognition_programme WHERE id=1").fetchone():
        count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        db.execute("INSERT INTO recognition_programme(id,founding_limit,existing_members,recorded_at) VALUES (1,25,?,?)", (count, now))


def _m015_teacher_ratings(db):
    """Add teacher-rating tables. Existing tables and rows stay as they are.

    No foreign keys. Game deletion removes these rows in application code.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_plays (
        user_id {ident} NOT NULL,
        game_id {ident} NOT NULL,
        version_id {ident} NULL,
        first_played_at {timestamp} NOT NULL,
        last_played_at {timestamp} NOT NULL,
        PRIMARY KEY(user_id, game_id)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_ratings (
        id {pk},
        game_id {ident} NOT NULL,
        user_id {ident} NOT NULL,
        version_id {ident} NULL,
        recommend SMALLINT NOT NULL CHECK(recommend IN (0,1)),
        stars SMALLINT NULL CHECK(stars IS NULL OR stars BETWEEN 1 AND 5),
        age_band VARCHAR(16) NOT NULL DEFAULT '',
        comment VARCHAR(300) NOT NULL DEFAULT '',
        comment_lang VARCHAR(16) NOT NULL DEFAULT '',
        comment_status VARCHAR(12) NOT NULL DEFAULT 'none' CHECK(comment_status IN ('none','pending','visible','hidden')),
        status VARCHAR(12) NOT NULL DEFAULT 'active' CHECK(status IN ('active','hidden')),
        creator_reply VARCHAR(300) NOT NULL DEFAULT '',
        reply_at {timestamp} NULL,
        created_at {timestamp} NOT NULL,
        updated_at {timestamp} NOT NULL,
        UNIQUE(game_id, user_id)
    ){tail}""")
    _ensure_index(db, "game_ratings", "idx_rating_game_status", "game_id, status")
    _ensure_index(db, "game_ratings", "idx_rating_comment_updated", "comment_status, updated_at")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_rating_tags (
        rating_id {ident} NOT NULL,
        tag VARCHAR(32) NOT NULL,
        PRIMARY KEY(rating_id, tag)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_rating_totals (
        game_id {ident} NOT NULL PRIMARY KEY,
        rating_count INTEGER NOT NULL,
        recommend_count INTEGER NOT NULL,
        updated_at {timestamp} NOT NULL
    ){tail}""")


def _m016_curriculum_collections(db):
    """Add empty organisation tables only; never rewrite games or account data.

    References to games/recipes deliberately do not cascade: removal or changed
    visibility of a creation must not destroy a teacher's lesson organisation.
    Tree ownership and current publication permissions are checked on every read.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    longtext = "MEDIUMTEXT" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS curriculum_collections (
        id {pk}, public_id VARCHAR(32) NOT NULL UNIQUE,
        owner_id {ident} NOT NULL, parent_id {ident} NULL,
        title VARCHAR(120) NOT NULL, description {longtext} NOT NULL,
        kind VARCHAR(16) NOT NULL DEFAULT 'folder'
            CHECK(kind IN ('folder','curriculum','course','unit','collection')),
        subject VARCHAR(120) NOT NULL DEFAULT '', level VARCHAR(120) NOT NULL DEFAULT '',
        visibility VARCHAR(8) NOT NULL DEFAULT 'private' CHECK(visibility IN ('private','public')),
        archived SMALLINT NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
        position INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
        created_at {timestamp} NOT NULL, updated_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "curriculum_collections", "idx_collection_owner_parent", "owner_id,parent_id,position,id")
    _ensure_index(db, "curriculum_collections", "idx_collection_public", "parent_id,visibility,archived,updated_at")
    db.execute(f"""CREATE TABLE IF NOT EXISTS curriculum_items (
        id {pk}, collection_id {ident} NOT NULL,
        kind VARCHAR(12) NOT NULL CHECK(kind IN ('game','recipe','link','note','file')),
        game_id {ident} NULL, recipe_id {ident} NULL,
        title VARCHAR(120) NOT NULL DEFAULT '', body {longtext} NOT NULL,
        url VARCHAR(2048) NOT NULL DEFAULT '',
        file_key VARCHAR(255) NOT NULL DEFAULT '', file_name VARCHAR(180) NOT NULL DEFAULT '',
        file_size INTEGER NOT NULL DEFAULT 0, position INTEGER NOT NULL DEFAULT 0,
        removed SMALLINT NOT NULL DEFAULT 0 CHECK(removed IN (0,1)),
        created_at {timestamp} NOT NULL, updated_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "curriculum_items", "idx_collection_item_order", "collection_id,removed,position,id")


def _m017_game_activity(db):
    """Empty additive counters; do not infer starts from historical page opens."""
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_activity_daily (
        game_id {ident} NOT NULL, event VARCHAR(16) NOT NULL, day VARCHAR(10) NOT NULL,
        total INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(game_id,event,day), CHECK(event IN ('play_start','share_click'))
    ){tail}""")
    _ensure_index(db, "game_activity_daily", "idx_game_activity_chart", "event,day,game_id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_activity_receipts (
        game_id {ident} NOT NULL, event VARCHAR(16) NOT NULL, day VARCHAR(10) NOT NULL,
        receipt VARCHAR(64) NOT NULL, PRIMARY KEY(game_id,event,day,receipt),
        CHECK(event IN ('play_start','share_click'))
    ){tail}""")
    _ensure_index(db, "game_activity_receipts", "idx_game_activity_expiry", "day")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_publish_successes (
        game_id {ident} NOT NULL PRIMARY KEY, owner_id {ident} NOT NULL,
        published_at {timestamp} NOT NULL, returning_creator SMALLINT NOT NULL DEFAULT 0
            CHECK(returning_creator IN (0,1))
    ){tail}""")
    _ensure_index(db, "game_publish_successes", "idx_publish_success_owner", "owner_id,published_at")


def _m018_stars_and_comments(db):
    """Add game stars and per-game comments. Existing tables and rows stay as they are.

    Purely additive: four new, empty tables. A star is a single "I like this"
    mark (no 1-5 scale): one row per game per browser session or account, and a
    cached count per game. Rows point at games.id, which never changes when a
    game's slug, category, folder or catalogue position changes. No foreign keys,
    like migrations 14-17; game deletion removes these rows in application code.
    scripts/rollback_feedback_tables.py reverses this migration by dropping
    exactly these four tables and ledger row 18.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_stars (
        id {pk},
        game_id {ident} NOT NULL,
        voter_kind VARCHAR(8) NOT NULL CHECK(voter_kind IN ('account','visitor')),
        voter_hash VARCHAR(64) NOT NULL,
        user_id {ident} NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'active' CHECK(status IN ('active','hidden')),
        created_at {timestamp} NOT NULL,
        updated_at {timestamp} NOT NULL,
        UNIQUE(game_id, voter_hash)
    ){tail}""")
    _ensure_index(db, "game_stars", "idx_star_game_status", "game_id, status")
    _ensure_index(db, "game_stars", "idx_star_user", "user_id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_star_totals (
        game_id {ident} NOT NULL PRIMARY KEY,
        star_count INTEGER NOT NULL DEFAULT 0,
        updated_at {timestamp} NOT NULL
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_comments (
        id {pk},
        game_id {ident} NOT NULL,
        user_id {ident} NOT NULL,
        body VARCHAR(1000) NOT NULL,
        lang VARCHAR(16) NOT NULL DEFAULT '',
        status VARCHAR(12) NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','visible','hidden')),
        held_reason VARCHAR(16) NOT NULL DEFAULT '',
        report_count INTEGER NOT NULL DEFAULT 0,
        created_at {timestamp} NOT NULL,
        updated_at {timestamp} NOT NULL,
        moderated_at {timestamp} NULL,
        moderated_by {ident} NULL
    ){tail}""")
    _ensure_index(db, "game_comments", "idx_comment_game_status", "game_id, status, created_at")
    _ensure_index(db, "game_comments", "idx_comment_queue", "status, updated_at")
    _ensure_index(db, "game_comments", "idx_comment_user", "user_id, created_at")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_comment_reports (
        comment_id {ident} NOT NULL,
        reporter_hash VARCHAR(64) NOT NULL,
        reporter_kind VARCHAR(8) NOT NULL DEFAULT 'visitor' CHECK(reporter_kind IN ('account','visitor')),
        reason VARCHAR(16) NOT NULL CHECK(reason IN ('unkind','personal','spam','other')),
        created_at {timestamp} NOT NULL,
        PRIMARY KEY(comment_id, reporter_hash)
    ){tail}""")


# Reversal contract for migration 18, used by scripts/rollback_feedback_tables.py.
FEEDBACK_TABLES = ("game_comment_reports", "game_comments", "game_star_totals", "game_stars")



def _m019_game_carousel(db):
    """The owner's selection of games for the Game carousel and the Class Cup (6 Nov 2026).

    Purely additive: one new, empty table. A row means an admin put that game in the
    carousel; deleting the row takes it out again. Rows point at games.id and use no
    foreign keys, like migrations 14-18; game deletion removes the row in application
    code. scripts/rollback_carousel_table.py reverses this migration by dropping exactly
    this table and ledger row 19.
    """
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_carousel (
        game_id {ident} NOT NULL PRIMARY KEY,
        added_by {ident} NULL,
        added_at {timestamp} NOT NULL
    ){tail}""")


# Reversal contract for migration 19, used by scripts/rollback_carousel_table.py.
CAROUSEL_TABLES = ("game_carousel",)


def _m020_game_moments(db):
    """Lesson moments (the owner's proposal, 7 Nov 2026): the moments of a lesson a game suits.

    Purely additive: one new, empty table, one row per game and moment (warmup, review, team, moving),
    written when a creator ticks them on the publish or edit form. Like migration 19 it uses no foreign
    keys; game deletion removes the rows in application code. scripts/rollback_moments_table.py reverses
    this migration by dropping exactly this table and ledger row 20.
    """
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_moments (
        game_id {ident} NOT NULL,
        moment VARCHAR(16) NOT NULL,
        PRIMARY KEY (game_id, moment)
    ){tail}""")
    _ensure_index(db, "game_moments", "idx_game_moments_moment", "moment,game_id")


# Reversal contract for migration 20, used by scripts/rollback_moments_table.py.
MOMENT_TABLES = ("game_moments",)


def _m021_game_cartridges(db):
    """Game cartridges (the owner's names, 7 Nov 2026): a teacher's private cartridges and their versions.

    Purely additive: two new, empty tables, and no foreign keys, like migrations 14-20. A cartridge row holds its
    title, cached counts and which version is current; every save inserts a new version row and versions are
    never changed or deleted, so a bad paste can never overwrite good work. Only 'private', 'active' and
    'archived' are used now; 'link', 'public', 'hidden' and 'pending' are reserved because SQLite cannot change a
    CHECK list without rebuilding the table. Nothing else reads these tables, and older code ignores them.
    scripts/rollback_cartridge_tables.py reverses this migration by dropping exactly these two tables and ledger
    row 21 (export first: the rows are teachers' private work).
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    longtext = "MEDIUMTEXT" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_cartridges (
        id {pk}, public_id VARCHAR(32) NOT NULL UNIQUE,
        owner_id {ident} NOT NULL,
        title VARCHAR(120) NOT NULL,
        summary_json VARCHAR(600) NOT NULL DEFAULT '{{}}',
        visibility VARCHAR(8) NOT NULL DEFAULT 'private' CHECK(visibility IN ('private','link','public')),
        status VARCHAR(12) NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived','hidden','pending')),
        current_version INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
        created_at {timestamp} NOT NULL, updated_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "game_cartridges", "idx_cartridge_owner", "owner_id,status,updated_at")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_cartridge_versions (
        id {pk}, cartridge_id {ident} NOT NULL,
        version_number INTEGER NOT NULL,
        format VARCHAR(32) NOT NULL,
        content_json {longtext} NOT NULL,
        content_sha256 CHAR(64) NOT NULL,
        byte_size INTEGER NOT NULL,
        created_by {ident} NOT NULL,
        created_at {timestamp} NOT NULL,
        UNIQUE(cartridge_id, version_number)
    ){tail}""")
    _ensure_index(db, "game_cartridge_versions", "idx_cartridge_version_author", "created_by")


# Reversal contract for migration 21, used by scripts/rollback_cartridge_tables.py (versions first).
CARTRIDGE_TABLES = ("game_cartridge_versions", "game_cartridges")



LESSON_DELIVERY_TABLES = ("lesson_codes", "lesson_seal_log", "lesson_pairings", "board_playlists", "lesson_trust")
LESSON_RECORD_TABLES = ("lesson_name_confirmations", "lesson_revocations", *LESSON_DELIVERY_TABLES)


def _m023_delivery(db):
    from .lesson_sharing_schema import create_sharing_tables
    create_sharing_tables(db)
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_trust(
        game_version_id {ident} PRIMARY KEY, granted_by {ident} NOT NULL,
        granted_at VARCHAR(40) NOT NULL
    ){tail}""")


def _m022_publication(db):
    from .publication_schema import apply

    apply(db)


def _m023_lesson_records(db):
    """Private per-version author review and the shared revocation ledger."""
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_name_confirmations (
        cartridge_id {ident} NOT NULL, version_number INTEGER NOT NULL,
        PRIMARY KEY (cartridge_id, version_number)
    ){tail}""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS lesson_revocations (
        kind VARCHAR(8) NOT NULL, target_id VARCHAR(100) NOT NULL, revoked_on VARCHAR(40) NOT NULL,
        PRIMARY KEY (kind, target_id)
    ){tail}""")
    _ensure_index(db, "lesson_revocations", "idx_lesson_revocations_date", "revoked_on")
    _m023_delivery(db)


def _m024_lesson_search(db):
    from .services.lesson_library import schema
    from .services.lesson_records import drafts
    from .services.lesson_own_confirmation import create_table

    schema.migrate(db)
    schema.seed_taxonomy(db)
    drafts.create_snapshot_table(db)
    create_table(db)


def _m025_lesson_library(db):
    from .lesson_library_schema import create_moderation_tables

    create_moderation_tables(db)


def _m026_lesson_classes(db):
    from .lesson_library_schema import create_class_tables

    create_class_tables(db)
    _ensure_index(db, "lesson_submissions", "idx_lesson_submission_queue", "state,submitted_at")
    _ensure_index(db, "lesson_library", "idx_lesson_library_key", "lesson_key,state")


def _m027_lesson_voice(db):
    from .services.lesson_voice import migration

    migration.apply(db)


def _m028_copyright(db):
    """Copyright on Teachers.games (D94, 26 Nov 2026): owner holds, bans, banned fingerprints and copyright checks.

    Purely additive: four new, empty tables, no foreign keys, like migrations 14-27. Existing rows are not
    changed at startup. A suspension made after this release hides the teacher's public games through
    game_owner_holds; an account suspended before it keeps its games as they are until staff suspend it
    again.
    - game_owner_holds: the published games an account suspension took down, so reinstating the account puts
      exactly those back.
    - game_bans: a game removed by staff, with the reason, who and when; lifting keeps the row.
    - banned_fingerprints: hashes of a banned game's pictures, sounds and fonts, so the same material is held
      when it comes back in another game.
    - copyright_checks: what the copyright check found in each uploaded version, and what staff decided.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    timestamp = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_owner_holds (
        game_id {ident} NOT NULL PRIMARY KEY,
        user_id {ident} NOT NULL,
        held_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "game_owner_holds", "idx_owner_holds_user", "user_id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_bans (
        id {pk},
        game_id {ident} NOT NULL,
        owner_id {ident} NOT NULL,
        reason VARCHAR(16) NOT NULL CHECK(reason IN ('copied_game','pictures','music','fonts','characters','other')),
        note VARCHAR(1000) NOT NULL DEFAULT '',
        status_before VARCHAR(16) NOT NULL DEFAULT '',
        banned_by {ident} NULL,
        banned_at {timestamp} NOT NULL,
        lifted_by {ident} NULL,
        lifted_at {timestamp} NULL
    ){tail}""")
    _ensure_index(db, "game_bans", "idx_game_bans_game", "game_id, lifted_at")
    _ensure_index(db, "game_bans", "idx_game_bans_owner", "owner_id, lifted_at")
    db.execute(f"""CREATE TABLE IF NOT EXISTS banned_fingerprints (
        id {pk},
        kind VARCHAR(8) NOT NULL CHECK(kind IN ('sha256','dhash')),
        value VARCHAR(64) NOT NULL,
        game_id {ident} NOT NULL,
        path VARCHAR(255) NOT NULL DEFAULT '',
        created_at {timestamp} NOT NULL,
        UNIQUE(kind, value, game_id)
    ){tail}""")
    _ensure_index(db, "banned_fingerprints", "idx_banned_fingerprints_value", "kind, value")
    db.execute(f"""CREATE TABLE IF NOT EXISTS copyright_checks (
        id {pk},
        game_id {ident} NOT NULL,
        version_number INTEGER NOT NULL,
        level VARCHAR(8) NOT NULL CHECK(level IN ('clear','quiet','held')),
        findings TEXT NOT NULL,
        state VARCHAR(10) NOT NULL DEFAULT 'open' CHECK(state IN ('open','cleared','banned','replaced')),
        wanted_status VARCHAR(16) NOT NULL DEFAULT '',
        teacher_note VARCHAR(1000) NOT NULL DEFAULT '',
        teacher_note_at {timestamp} NULL,
        decided_by {ident} NULL,
        decided_at {timestamp} NULL,
        created_at {timestamp} NOT NULL
    ){tail}""")
    _ensure_index(db, "copyright_checks", "idx_copyright_checks_game", "game_id, id")
    _ensure_index(db, "copyright_checks", "idx_copyright_checks_queue", "state, level, id")


# Tables of migration 28 (D94), for tests that list what startup adds.
COPYRIGHT_TABLES = ("game_owner_holds", "game_bans", "banned_fingerprints", "copyright_checks")


def _m029_game_rooms(db):
    """The home room of each game in the Game Well (version 3.4, 22 Dec 2026).

    Purely additive: one new, empty table, one row per game, written when a teacher publishes or edits it.
    chosen is 1 when the teacher picked the room and 0 when the site matched the game's words. Like migration
    20 it uses no foreign keys; game deletion removes the row in application code. Games without a row still
    get a room when the Well asks for them (services/well_rooms.py). scripts/rollback_rooms_table.py reverses
    this migration by dropping exactly this table and ledger row 29.
    """
    mysql = _dialect(db) == "mysql"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS game_rooms (
        game_id {ident} NOT NULL PRIMARY KEY,
        room VARCHAR(40) NOT NULL,
        chosen {"TINYINT" if mysql else "INTEGER"} NOT NULL DEFAULT 0
    ){tail}""")
    _ensure_index(db, "game_rooms", "idx_game_rooms_room", "room,game_id")


# Reversal contract for migration 29, used by scripts/rollback_rooms_table.py.
ROOM_TABLES = ("game_rooms",)


def _m030_connector(db):
    """The tools that may post games for a teacher (version 3.5.4, 28 Dec 2026).

    Purely additive: two new, empty tables. A grant is one tool that one teacher allowed, with the teacher's
    auth_version of that moment: a changed password ends it. Its tokens are kept as SHA-256 only. Like migration 20
    they use no foreign keys. services/connections.py is the only code that reads or writes them;
    scripts/rollback_connector_tables.py reverses this migration by dropping exactly these tables and ledger row 30.
    """
    mysql = _dialect(db) == "mysql"
    pk = "BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ident = "BIGINT UNSIGNED" if mysql else "INTEGER"
    at = "VARCHAR(40)" if mysql else "TEXT"
    tail = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if mysql else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS connector_grants (
        id {pk},
        user_id {ident} NOT NULL,
        client_sha256 CHAR(64) NOT NULL,
        tool VARCHAR(80) NOT NULL,
        returns_to VARCHAR(255) NOT NULL,
        may_publish {"TINYINT" if mysql else "INTEGER"} NOT NULL DEFAULT 0,
        resource VARCHAR(255) NOT NULL,
        auth_version INTEGER NOT NULL,
        created_at {at} NOT NULL,
        used_at {at} NULL,
        ended_at {at} NULL,
        ended_why VARCHAR(20) NULL
    ){tail}""")
    _ensure_index(db, "connector_grants", "idx_connector_grants_user", "user_id,id")
    db.execute(f"""CREATE TABLE IF NOT EXISTS connector_tokens (
        token_sha256 CHAR(64) NOT NULL PRIMARY KEY,
        grant_id {ident} NOT NULL,
        kind VARCHAR(8) NOT NULL,
        challenge VARCHAR(64) NULL,
        redirect_uri TEXT NULL,
        expires_at {at} NOT NULL,
        used_at {at} NULL
    ){tail}""")
    _ensure_index(db, "connector_tokens", "idx_connector_tokens_grant", "grant_id,kind")
    _ensure_index(db, "connector_tokens", "idx_connector_tokens_expiry", "expires_at")


# Reversal contract for migration 30, used by scripts/rollback_connector_tables.py.
CONNECTOR_TABLES = ("connector_grants", "connector_tokens")


MIGRATIONS = [
    (1, "users_auth_version", _m001_auth_version),
    (2, "licence_default_flag", _m002_licence_default_flag),
    (3, "game_thumbnails", _m003_game_thumbnails),
    (4, "game_current_version", _m004_game_current_version),
    (5, "game_made_with", _m005_game_made_with),
    (6, "v30_indexes", _m006_indexes),
    (7, "v32_accountability_and_query_indexes", _m007_accountability_and_query_indexes),
    (8, "v32_atomic_rate_limit_buckets", _m008_atomic_rate_limit_buckets),
    (9, "terminal_runs_and_snapshots", _m009_terminal_runs),
    (10, "profile_avatars", _m010_profile_avatars),
    (11, "creation_ecosystem", _m011_creation_ecosystem),
    (12, "creator_covers", _m012_creator_covers),
    (13, "game_delete_tombstones", _m013_game_delete_tombstones),
    (14, "community_recipes_and_founders", _m014_community_recipes_and_founders),
    (15, "teacher_ratings", _m015_teacher_ratings),
    (16, "curriculum_collections", _m016_curriculum_collections),
    (17, "game_activity", _m017_game_activity),
    (18, "stars_and_comments", _m018_stars_and_comments),
    (19, "game_carousel", _m019_game_carousel),
    (20, "game_moments", _m020_game_moments),
    (21, "game_cartridges", _m021_game_cartridges),
    (22, "publication", _m022_publication),
    (23, "lesson_records", _m023_lesson_records),
    (24, "lesson_search", _m024_lesson_search),
    (25, "lesson_library", _m025_lesson_library),
    (26, "lesson_classes", _m026_lesson_classes),
    (27, "lesson_voice", _m027_lesson_voice),
    (28, "copyright", _m028_copyright),
    (29, "game_rooms", _m029_game_rooms),
    (30, "connector", _m030_connector),
]


def run_migrations(db):
    """Apply every unapplied migration in order. Called once at startup."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
             version INTEGER PRIMARY KEY,
             name TEXT NOT NULL,
             applied_at TEXT NOT NULL
           )"""
    )
    applied = {
        r[0] for r in db.execute("SELECT version FROM schema_migrations").fetchall()
    }
    # A Phase 2 installation may have the first 23 receipt without delivery tables.
    if 23 in applied and not set(LESSON_DELIVERY_TABLES) <= _tables(db):
        _m023_delivery(db)
    for version, name, fn in MIGRATIONS:
        if version in applied:
            continue
        fn(db)
        db.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?,?,?)",
            (version, name, iso()),
        )
    return [v for v, _, _ in MIGRATIONS if v not in applied]
