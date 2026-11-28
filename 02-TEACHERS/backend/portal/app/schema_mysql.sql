-- ClassBoard Games Creator Portal — MariaDB/MySQL baseline schema (v3.2)
-- Fresh databases use this baseline plus app/migrations.py (including 14–16).
-- Existing databases use numbered migrations. This file retains the reviewed v3.2 baseline.
-- Time values remain ISO-8601 UTC strings so application comparisons behave the
-- same way on SQLite and MariaDB. All active-code files remain outside the DB.

CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER NOT NULL PRIMARY KEY,
  name VARCHAR(191) NOT NULL,
  applied_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(191) NOT NULL UNIQUE,
  email VARCHAR(191) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  display_name VARCHAR(255) NOT NULL DEFAULT '',
  bio VARCHAR(2000) NOT NULL DEFAULT '',
  avatar_key VARCHAR(32) NOT NULL DEFAULT '',
  avatar_path VARCHAR(64) NOT NULL DEFAULT '',
  profile_theme VARCHAR(512) NOT NULL DEFAULT '{}',
  cover_mode VARCHAR(16) NOT NULL DEFAULT 'board',
  cover_path VARCHAR(64) NOT NULL DEFAULT '',
  cover_text VARCHAR(240) NOT NULL DEFAULT '',
  role ENUM('teacher','moderator','admin') NOT NULL DEFAULT 'teacher',
  status ENUM('pending','active','suspended') NOT NULL DEFAULT 'pending',
  email_verified_at VARCHAR(40) NULL,
  auth_version INTEGER NOT NULL DEFAULT 1,
  terms_accepted_at VARCHAR(40) NULL,
  terms_version VARCHAR(40) NULL,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  last_login_at VARCHAR(40) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS auth_tokens (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT UNSIGNED NOT NULL,
  purpose ENUM('email_verify','password_reset') NOT NULL,
  token_hash VARCHAR(191) NOT NULL UNIQUE,
  expires_at VARCHAR(40) NOT NULL,
  used_at VARCHAR(40) NULL,
  created_at VARCHAR(40) NOT NULL,
  CONSTRAINT fk_auth_tokens_user
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_tokens_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sessions (
  id VARCHAR(191) NOT NULL PRIMARY KEY,
  user_id BIGINT UNSIGNED NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  expires_at VARCHAR(40) NOT NULL,
  ip VARCHAR(64) NULL,
  user_agent VARCHAR(1000) NULL,
  CONSTRAINT fk_sessions_user
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_sessions_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS categories (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  slug VARCHAR(191) NOT NULL UNIQUE,
  name VARCHAR(255) NOT NULL,
  description VARCHAR(1000) NOT NULL DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0,
  is_active TINYINT UNSIGNED NOT NULL DEFAULT 1,
  INDEX idx_categories_active_sort (is_active, sort_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS licences (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  slug VARCHAR(191) NOT NULL UNIQUE,
  name VARCHAR(255) NOT NULL,
  summary VARCHAR(1000) NOT NULL,
  allows_copy TINYINT UNSIGNED NOT NULL DEFAULT 1,
  allows_remix TINYINT UNSIGNED NOT NULL DEFAULT 1,
  requires_attribution TINYINT UNSIGNED NOT NULL DEFAULT 1,
  is_default TINYINT UNSIGNED NOT NULL DEFAULT 0,
  is_active TINYINT UNSIGNED NOT NULL DEFAULT 1
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS games (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  public_id VARCHAR(64) NOT NULL UNIQUE,
  slug VARCHAR(191) NOT NULL UNIQUE,
  owner_id BIGINT UNSIGNED NOT NULL,
  title VARCHAR(255) NOT NULL,
  summary VARCHAR(1000) NOT NULL DEFAULT '',
  description MEDIUMTEXT NOT NULL,
  status ENUM('draft','pending_review','published','unpublished','quarantined','archived')
    NOT NULL DEFAULT 'draft',
  licence_id BIGINT UNSIGNED NOT NULL,
  ingest_path ENUM('paste','static_zip','source_project') NOT NULL DEFAULT 'paste',
  age_band VARCHAR(191) NOT NULL DEFAULT '',
  language_focus VARCHAR(191) NOT NULL DEFAULT '',
  classroom_mode VARCHAR(191) NOT NULL DEFAULT '',
  made_with VARCHAR(255) NOT NULL DEFAULT '',
  creation_type VARCHAR(32) NOT NULL DEFAULT 'game',
  learning_objective VARCHAR(600) NOT NULL DEFAULT '',
  thumbnail_path VARCHAR(1024) NULL,
  current_version INTEGER NOT NULL DEFAULT 1,
  featured TINYINT UNSIGNED NOT NULL DEFAULT 0,
  play_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
  remix_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
  parent_game_id BIGINT UNSIGNED NULL,
  root_game_id BIGINT UNSIGNED NULL,
  ownership_attested TINYINT UNSIGNED NOT NULL DEFAULT 0,
  rights_attested_at VARCHAR(40) NULL,
  rights_attested_by BIGINT UNSIGNED NULL,
  published_at VARCHAR(40) NULL,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  CONSTRAINT fk_games_owner FOREIGN KEY (owner_id) REFERENCES users(id),
  CONSTRAINT fk_games_licence FOREIGN KEY (licence_id) REFERENCES licences(id),
  CONSTRAINT fk_games_parent FOREIGN KEY (parent_game_id) REFERENCES games(id),
  CONSTRAINT fk_games_root FOREIGN KEY (root_game_id) REFERENCES games(id),
  CONSTRAINT fk_games_rights_user
    FOREIGN KEY (rights_attested_by) REFERENCES users(id) ON DELETE SET NULL,
  INDEX idx_games_status (status),
  INDEX idx_games_owner (owner_id),
  INDEX idx_games_published (status, published_at),
  INDEX idx_games_featured (featured, status),
  INDEX idx_games_published_featured (status, featured, published_at),
  INDEX idx_games_published_popular (status, play_count, published_at),
  INDEX idx_games_published_remixed (status, remix_count, published_at),
  INDEX idx_games_owner_published (owner_id, status, published_at),
  UNIQUE KEY uq_games_id_owner (id, owner_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS game_versions (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  game_id BIGINT UNSIGNED NOT NULL,
  version_number INTEGER NOT NULL,
  changelog VARCHAR(2000) NOT NULL DEFAULT '',
  runtime_type VARCHAR(32) NOT NULL DEFAULT 'hosted',
  external_url VARCHAR(2048) NOT NULL DEFAULT '',
  html_path VARCHAR(1024) NULL,
  source_zip_path VARCHAR(1024) NULL,
  playable_entry VARCHAR(1024) NOT NULL DEFAULT 'index.html',
  file_count INTEGER NOT NULL DEFAULT 1,
  byte_size BIGINT UNSIGNED NOT NULL DEFAULT 0,
  validation_json LONGTEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  created_by BIGINT UNSIGNED NULL,
  CONSTRAINT fk_versions_game
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
  CONSTRAINT fk_versions_creator FOREIGN KEY (created_by) REFERENCES users(id),
  UNIQUE KEY uq_game_version (game_id, version_number),
  INDEX idx_versions_game (game_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS game_categories (
  game_id BIGINT UNSIGNED NOT NULL,
  category_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (game_id, category_id),
  CONSTRAINT fk_game_categories_game
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
  CONSTRAINT fk_game_categories_category
    FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Minimal durable URL reservation and post-commit cleanup state. No game
-- title, source, or version bytes are retained in this table.
CREATE TABLE IF NOT EXISTS game_delete_tombstones (
  slug_sha256 CHAR(64) NOT NULL PRIMARY KEY,
  public_id VARCHAR(64) NOT NULL UNIQUE,
  game_id BIGINT UNSIGNED NOT NULL UNIQUE,
  storage_cleanup ENUM('pending','complete') NOT NULL DEFAULT 'pending',
  deleted_at VARCHAR(40) NOT NULL,
  cleaned_at VARCHAR(40) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS reports (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  game_id BIGINT UNSIGNED NULL,
  deleted_game_id BIGINT UNSIGNED NULL,
  reporter_id BIGINT UNSIGNED NULL,
  reason VARCHAR(255) NOT NULL,
  details TEXT NOT NULL,
  status ENUM('open','reviewing','resolved','dismissed') NOT NULL DEFAULT 'open',
  created_at VARCHAR(40) NOT NULL,
  resolved_at VARCHAR(40) NULL,
  resolved_by BIGINT UNSIGNED NULL,
  CONSTRAINT fk_reports_game
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE SET NULL,
  CONSTRAINT fk_reports_reporter
    FOREIGN KEY (reporter_id) REFERENCES users(id) ON DELETE SET NULL,
  CONSTRAINT fk_reports_resolver FOREIGN KEY (resolved_by) REFERENCES users(id),
  INDEX idx_reports_status_created (status, created_at),
  INDEX idx_reports_game_reporter_status (game_id, reporter_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  actor_id BIGINT UNSIGNED NULL,
  action VARCHAR(191) NOT NULL,
  entity_type VARCHAR(191) NOT NULL DEFAULT '',
  entity_id VARCHAR(191) NOT NULL DEFAULT '',
  meta_json LONGTEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  CONSTRAINT fk_audit_actor FOREIGN KEY (actor_id) REFERENCES users(id),
  INDEX idx_audit_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS site_settings (
  `key` VARCHAR(191) NOT NULL PRIMARY KEY,
  `value` TEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rate_limits (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  action VARCHAR(64) NOT NULL,
  ip VARCHAR(64) NOT NULL DEFAULT '',
  rate_key VARCHAR(191) NOT NULL DEFAULT '',
  created_at VARCHAR(40) NOT NULL,
  INDEX idx_rate_limits_lookup (action, ip, created_at),
  INDEX idx_rate_limits_key (action, rate_key, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rate_limit_buckets (
  action VARCHAR(64) NOT NULL,
  subject_hash CHAR(64) NOT NULL,
  bucket_start BIGINT NOT NULL,
  hit_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
  updated_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (action, subject_hash, bucket_start),
  INDEX idx_rate_buckets_start (bucket_start)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Migration 9: ownership-bound Terminal workspaces and snapshot metadata.
CREATE TABLE IF NOT EXISTS sandbox_runs (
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
    CASE
      WHEN status IN ('created','launching','running','sleeping','stopping','resetting')
      THEN owner_id
      ELSE NULL
    END
  ) STORED,
  CONSTRAINT fk_sandbox_runs_owner FOREIGN KEY (owner_id) REFERENCES users(id),
  CONSTRAINT fk_sandbox_runs_game_owner
    FOREIGN KEY (game_id, owner_id) REFERENCES games(id, owner_id),
  CONSTRAINT chk_sandbox_runs_capability_version CHECK (capability_version = 1),
  CONSTRAINT chk_sandbox_runs_session_generation CHECK (session_generation >= 1),
  UNIQUE KEY uq_sandbox_runs_one_active_owner (active_owner_id),
  UNIQUE KEY uq_sandbox_runs_identity (run_id, owner_id, game_id),
  INDEX idx_sandbox_runs_game_created (game_id, created_at),
  INDEX idx_sandbox_runs_status_expiry (status, max_expires_at),
  INDEX idx_sandbox_runs_owner_created (owner_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sandbox_snapshots (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
