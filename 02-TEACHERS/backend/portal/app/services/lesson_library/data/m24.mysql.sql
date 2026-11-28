CREATE TABLE IF NOT EXISTS taxonomy_values (
  id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  facet VARCHAR(12) NOT NULL CHECK (facet IN ('subject','grade','band','level','skill','topic','grammar','phonics',
        'series','lesson_type','intent')),
  code VARCHAR(64) NOT NULL,
  parent_id INT UNSIGNED NULL,
  sort_order SMALLINT NOT NULL DEFAULT 0,
  label_en VARCHAR(120) NOT NULL,
  label_hant VARCHAR(120) NOT NULL,
  label_hans VARCHAR(120) NOT NULL DEFAULT '',
  status VARCHAR(8) NOT NULL DEFAULT 'live' CHECK (status IN ('live','hidden','retired')),
  extra_json VARCHAR(2000) NOT NULL DEFAULT '{}',
  updated_at VARCHAR(40) NOT NULL,
  UNIQUE KEY uq_tax (facet, code),
  KEY idx_tax_parent (parent_id, sort_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS taxonomy_terms (
  value_id INT UNSIGNED NOT NULL,
  term VARCHAR(120) NOT NULL,
  term_norm VARCHAR(240) COLLATE utf8mb4_bin NOT NULL,
  lang VARCHAR(8) NOT NULL,
  kind VARCHAR(12) NOT NULL CHECK (kind IN ('label','synonym','abbrev','search_only','member','cartridge','first_day')),
  weak TINYINT NOT NULL DEFAULT 0,
  added_by BIGINT UNSIGNED NULL,
  added_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (value_id, term_norm, kind),
  KEY idx_term (term_norm)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS search_word_rules (
  word_norm VARCHAR(120) COLLATE utf8mb4_bin NOT NULL,
  rule VARCHAR(10) NOT NULL CHECK (rule IN ('request','filler','cue','contrast','slip','pattern','protect','query_only')),
  facet VARCHAR(12) NOT NULL DEFAULT '',
  target VARCHAR(120) NOT NULL DEFAULT '',
  lang VARCHAR(8) NOT NULL,
  added_by BIGINT UNSIGNED NULL,
  added_at VARCHAR(40) NOT NULL DEFAULT '',
  PRIMARY KEY (word_norm, rule, facet)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS taxonomy_relations (
  a_id INT UNSIGNED NOT NULL,
  b_id INT UNSIGNED NOT NULL,
  weight DECIMAL(3,2) NOT NULL,
  PRIMARY KEY (a_id, b_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lesson_facets (
  value_id INT UNSIGNED NOT NULL,
  lesson_id BIGINT UNSIGNED NOT NULL,
  source VARCHAR(10) NOT NULL CHECK (source IN ('declared','confirmed','peer','editor','title','text','detector',
        'neighbour','inherited','declined')),
  strength DECIMAL(3,2) NOT NULL,
  in_title TINYINT NOT NULL DEFAULT 0,
  boost FLOAT NOT NULL DEFAULT 0,
  confirmed_by BIGINT UNSIGNED NULL,
  confirmed_at VARCHAR(40) NULL,
  PRIMARY KEY (value_id, lesson_id),
  KEY idx_shelf (value_id, boost),
  KEY idx_lesson (lesson_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lesson_facet_grades (
  value_id INT UNSIGNED NOT NULL,
  grade TINYINT UNSIGNED NOT NULL,
  boost FLOAT NOT NULL,
  lesson_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (value_id, grade, boost, lesson_id)
) ENGINE=InnoDB DEFAULT CHARSET=ascii;

CREATE TABLE IF NOT EXISTS lesson_alignments (
  lesson_id BIGINT UNSIGNED NOT NULL,
  n TINYINT UNSIGNED NOT NULL,
  series_id INT UNSIGNED NULL,
  publisher VARCHAR(16) NOT NULL DEFAULT '',
  series_text VARCHAR(80) NOT NULL DEFAULT '',
  market VARCHAR(16) NOT NULL DEFAULT '',
  book VARCHAR(12) NOT NULL DEFAULT '',
  unit SMALLINT NULL,
  source VARCHAR(10) NOT NULL CHECK (source IN ('declared','title','editor')),
  PRIMARY KEY (lesson_id, n),
  KEY idx_series (series_id, book, unit),
  KEY idx_pub (publisher, market, book, unit)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS unit_focus (
  series_id INT UNSIGNED NOT NULL,
  book VARCHAR(12) NOT NULL,
  unit SMALLINT NOT NULL,
  value_id INT UNSIGNED NOT NULL,
  source VARCHAR(8) NOT NULL CHECK (source IN ('derived','editor')),
  lessons SMALLINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (series_id, book, unit, value_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lesson_terms (
  term VARCHAR(64) NOT NULL PRIMARY KEY,
  df INT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS lesson_term_deletes (
  del VARCHAR(64) NOT NULL,
  term VARCHAR(64) NOT NULL,
  PRIMARY KEY (del, term)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE IF NOT EXISTS lesson_private_index (
  lesson_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  owner_id BIGINT UNSIGNED NOT NULL,
  version_number INT NOT NULL,
  doc_json MEDIUMTEXT NOT NULL,
  KEY idx_priv_owner (owner_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS search_zero_seen (
  week VARCHAR(8) NOT NULL,
  query_hash CHAR(64) NOT NULL,
  net_hash CHAR(64) NOT NULL,
  kind VARCHAR(8) NOT NULL CHECK (kind IN ('zero','low','unknown','fixed','pill_off','dym')),
  PRIMARY KEY (week, query_hash, net_hash, kind)
) ENGINE=InnoDB DEFAULT CHARSET=ascii;

CREATE TABLE IF NOT EXISTS search_zero_weekly (
  week VARCHAR(8) NOT NULL,
  query_norm VARCHAR(100) COLLATE utf8mb4_bin NOT NULL,
  kind VARCHAR(8) NOT NULL CHECK (kind IN ('zero','low','unknown','fixed','pill_off','dym')),
  nets SMALLINT UNSIGNED NOT NULL,
  hits INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (week, query_norm, kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS lesson_search_epoch (
        id INTEGER PRIMARY KEY, epoch BIGINT UNSIGNED NOT NULL DEFAULT 0,
        active_generation BIGINT UNSIGNED,
        CHECK (id=1)
    ) ENGINE=InnoDB DEFAULT CHARSET=ascii;

CREATE TABLE IF NOT EXISTS lesson_search_eligibility (
        public_id VARCHAR(39) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
        version_number INTEGER NOT NULL,
        projection_hash CHAR(64) NOT NULL,
        portal_visible INTEGER NOT NULL,
        board_visible INTEGER NOT NULL,
        epoch BIGINT UNSIGNED NOT NULL,
        KEY idx_lesson_eligibility_epoch (epoch)
    ) ENGINE=InnoDB DEFAULT CHARSET=ascii;

CREATE TABLE IF NOT EXISTS lesson_search_generations (
        sequence BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        epoch BIGINT UNSIGNED NOT NULL,
        format VARCHAR(30) NOT NULL,
        state VARCHAR(8) NOT NULL DEFAULT 'building',
        manifest_sha256 CHAR(64),
        byte_size BIGINT UNSIGNED NOT NULL DEFAULT 0,
        started_at VARCHAR(40) NOT NULL,
        ready_at VARCHAR(40),
        row_count INTEGER NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=ascii;
