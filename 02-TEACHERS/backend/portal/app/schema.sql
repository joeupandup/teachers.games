-- ClassBoard Games Creator Portal — SQLite baseline schema (v3.2)
-- Fresh installs use this baseline plus app/migrations.py, including migrations 14–16.
-- Existing databases are upgraded by app/migrations.py (never edit live tables by hand).
-- Everything is IF NOT EXISTS so re-running is always safe.

PRAGMA foreign_keys = ON;

-- Tracks which numbered migrations have been applied to this database.
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  display_name TEXT NOT NULL DEFAULT '',
  bio TEXT NOT NULL DEFAULT '',
  avatar_key TEXT NOT NULL DEFAULT '',
  avatar_path TEXT NOT NULL DEFAULT '',
  profile_theme TEXT NOT NULL DEFAULT '{}',
  cover_mode TEXT NOT NULL DEFAULT 'board',
  cover_path TEXT NOT NULL DEFAULT '',
  cover_text TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'teacher' CHECK(role IN ('teacher','moderator','admin')),
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','active','suspended')),
  email_verified_at TEXT,
  auth_version INTEGER NOT NULL DEFAULT 1,
  terms_accepted_at TEXT,
  terms_version TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS auth_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  purpose TEXT NOT NULL CHECK(purpose IN ('email_verify','password_reset')),
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  ip TEXT,
  user_agent TEXT
);

CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS licences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  summary TEXT NOT NULL,
  allows_copy INTEGER NOT NULL DEFAULT 1,
  allows_remix INTEGER NOT NULL DEFAULT 1,
  requires_attribution INTEGER NOT NULL DEFAULT 1,
  is_default INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1
);

-- A game is the enduring public work. Its playable bytes live in game_versions.
CREATE TABLE IF NOT EXISTS games (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  public_id TEXT NOT NULL UNIQUE,          -- unguessable storage key (hex)
  slug TEXT NOT NULL UNIQUE,               -- public URL identity
  owner_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK(status IN ('draft','pending_review','published','unpublished','quarantined','archived')),
  licence_id INTEGER NOT NULL REFERENCES licences(id),
  ingest_path TEXT NOT NULL DEFAULT 'paste'
    CHECK(ingest_path IN ('paste','static_zip','source_project')),
  age_band TEXT NOT NULL DEFAULT '',
  language_focus TEXT NOT NULL DEFAULT '',
  classroom_mode TEXT NOT NULL DEFAULT '',
  made_with TEXT NOT NULL DEFAULT '',      -- which AI / tool created the game (free text)
  creation_type TEXT NOT NULL DEFAULT 'game',
  learning_objective TEXT NOT NULL DEFAULT '',
  thumbnail_path TEXT,                     -- stored image under storage/games/<public_id>/
  current_version INTEGER NOT NULL DEFAULT 1,  -- points at the live game_versions row
  featured INTEGER NOT NULL DEFAULT 0,
  play_count INTEGER NOT NULL DEFAULT 0,
  remix_count INTEGER NOT NULL DEFAULT 0,
  parent_game_id INTEGER REFERENCES games(id),
  root_game_id INTEGER REFERENCES games(id),
  ownership_attested INTEGER NOT NULL DEFAULT 0,
  rights_attested_at TEXT,
  rights_attested_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  published_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- Immutable per-release source snapshots. Publishing new code creates a new row;
-- old rows (and their files on disk) are never overwritten.
CREATE TABLE IF NOT EXISTS game_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  version_number INTEGER NOT NULL,
  changelog TEXT NOT NULL DEFAULT '',
  runtime_type TEXT NOT NULL DEFAULT 'hosted',
  external_url TEXT NOT NULL DEFAULT '',
  html_path TEXT,                          -- playable entry file on disk
  source_zip_path TEXT,                    -- original uploaded archive (if any)
  playable_entry TEXT NOT NULL DEFAULT 'index.html',
  file_count INTEGER NOT NULL DEFAULT 1,
  byte_size INTEGER NOT NULL DEFAULT 0,
  validation_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  UNIQUE(game_id, version_number)
);

CREATE TABLE IF NOT EXISTS game_categories (
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  PRIMARY KEY (game_id, category_id)
);

-- Durable URL reservation and post-commit storage cleanup state for a game
-- that its creator explicitly deleted. No title or original bytes are kept.
CREATE TABLE IF NOT EXISTS game_delete_tombstones (
  slug_sha256 TEXT PRIMARY KEY,
  public_id TEXT NOT NULL UNIQUE,
  game_id INTEGER NOT NULL UNIQUE,
  storage_cleanup TEXT NOT NULL DEFAULT 'pending'
    CHECK(storage_cleanup IN ('pending','complete')),
  deleted_at TEXT NOT NULL,
  cleaned_at TEXT
);

CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id INTEGER REFERENCES games(id) ON DELETE SET NULL,
  deleted_game_id INTEGER,                 -- minimal former game identity after creator deletion
  reporter_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  reason TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','reviewing','resolved','dismissed')),
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  resolved_by INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id INTEGER REFERENCES users(id),
  action TEXT NOT NULL,
  entity_type TEXT NOT NULL DEFAULT '',
  entity_id TEXT NOT NULL DEFAULT '',
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  ip TEXT NOT NULL DEFAULT '',
  rate_key TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- Atomic fixed-window counters used by v3.2. The older event table remains so
-- upgrades never destructively drop operational data.
CREATE TABLE IF NOT EXISTS rate_limit_buckets (
  action TEXT NOT NULL,
  subject_hash TEXT NOT NULL,
  bucket_start INTEGER NOT NULL,
  hit_count INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (action, subject_hash, bucket_start)
);

CREATE INDEX IF NOT EXISTS idx_rate_limits_lookup ON rate_limits(action, ip, created_at);
CREATE INDEX IF NOT EXISTS idx_rate_limits_key ON rate_limits(action, rate_key, created_at);
CREATE INDEX IF NOT EXISTS idx_rate_buckets_start ON rate_limit_buckets(bucket_start);
CREATE INDEX IF NOT EXISTS idx_games_status ON games(status);
CREATE INDEX IF NOT EXISTS idx_games_owner ON games(owner_id);
CREATE INDEX IF NOT EXISTS idx_games_slug ON games(slug);
CREATE INDEX IF NOT EXISTS idx_games_published ON games(status, published_at);
CREATE INDEX IF NOT EXISTS idx_games_featured ON games(featured, status);
CREATE INDEX IF NOT EXISTS idx_games_published_featured ON games(status, featured, published_at);
CREATE INDEX IF NOT EXISTS idx_games_published_popular ON games(status, play_count, published_at);
CREATE INDEX IF NOT EXISTS idx_games_published_remixed ON games(status, remix_count, published_at);
CREATE INDEX IF NOT EXISTS idx_games_owner_published ON games(owner_id, status, published_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_games_id_owner ON games(id, owner_id);
CREATE INDEX IF NOT EXISTS idx_versions_game ON game_versions(game_id);
CREATE INDEX IF NOT EXISTS idx_tokens_user ON auth_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events(created_at);
CREATE INDEX IF NOT EXISTS idx_reports_status_created ON reports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_reports_game_reporter_status ON reports(game_id, reporter_id, status);

-- Migration 9: ownership-bound Terminal workspaces and snapshot metadata.
CREATE TABLE IF NOT EXISTS sandbox_runs (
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
  capability_version INTEGER NOT NULL DEFAULT 1 CHECK(capability_version = 1),
  launch_kid TEXT NOT NULL,
  launch_jti_hash TEXT NOT NULL UNIQUE,
  launch_issued_at TEXT NOT NULL,
  launch_expires_at TEXT NOT NULL,
  max_expires_at TEXT NOT NULL,
  sandbox_id TEXT UNIQUE,
  preview_token_hash TEXT UNIQUE,
  r2_prefix TEXT,
  session_generation INTEGER NOT NULL DEFAULT 1 CHECK(session_generation >= 1),
  last_activity_at TEXT,
  stopped_at TEXT,
  failure_code TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (game_id, owner_id) REFERENCES games(id, owner_id),
  UNIQUE(run_id, owner_id, game_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_sandbox_runs_one_active_owner
  ON sandbox_runs(owner_id)
  WHERE status IN ('created','launching','running','sleeping','stopping','resetting');
CREATE INDEX IF NOT EXISTS idx_sandbox_runs_game_created
  ON sandbox_runs(game_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sandbox_runs_status_expiry
  ON sandbox_runs(status, max_expires_at);
CREATE INDEX IF NOT EXISTS idx_sandbox_runs_owner_created
  ON sandbox_runs(owner_id, created_at);

CREATE TABLE IF NOT EXISTS sandbox_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  snapshot_id TEXT NOT NULL UNIQUE,
  run_id TEXT NOT NULL,
  owner_id INTEGER NOT NULL,
  game_id INTEGER NOT NULL,
  version_number INTEGER NOT NULL CHECK(version_number >= 1),
  object_key TEXT NOT NULL UNIQUE CHECK(length(object_key) BETWEEN 1 AND 512),
  manifest_key TEXT NOT NULL UNIQUE CHECK(length(manifest_key) BETWEEN 1 AND 512),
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
);

CREATE INDEX IF NOT EXISTS idx_sandbox_snapshots_owner_created
  ON sandbox_snapshots(owner_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sandbox_snapshots_run_created
  ON sandbox_snapshots(run_id, created_at);
