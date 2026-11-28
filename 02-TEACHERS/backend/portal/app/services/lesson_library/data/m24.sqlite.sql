CREATE TABLE IF NOT EXISTS taxonomy_values (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    facet VARCHAR(12) NOT NULL CHECK (facet IN ('subject','grade','band','level','skill','topic','grammar','phonics',
        'series','lesson_type','intent')),
    code VARCHAR(64) NOT NULL,
    parent_id INT NULL,
    sort_order SMALLINT NOT NULL DEFAULT 0,
    label_en VARCHAR(120) NOT NULL,
    label_hant VARCHAR(120) NOT NULL,
    label_hans VARCHAR(120) NOT NULL DEFAULT '',
    status VARCHAR(8) NOT NULL DEFAULT 'live' CHECK (status IN ('live','hidden','retired')),
    extra_json VARCHAR(2000) NOT NULL DEFAULT '{}',
    updated_at VARCHAR(40) NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_taxonomy_values_uq_tax ON taxonomy_values (facet, code);

CREATE INDEX IF NOT EXISTS idx_taxonomy_values_idx_tax_parent ON taxonomy_values (parent_id, sort_order);

CREATE TABLE IF NOT EXISTS taxonomy_terms (
    value_id INT NOT NULL,
    term VARCHAR(120) NOT NULL,
    term_norm VARCHAR(240)  NOT NULL,
    lang VARCHAR(8) NOT NULL,
    kind VARCHAR(12) NOT NULL CHECK (kind IN ('label','synonym','abbrev','search_only','member','cartridge','first_day')),
    weak TINYINT NOT NULL DEFAULT 0,
    added_by BIGINT NULL,
    added_at VARCHAR(40) NOT NULL,
    PRIMARY KEY (value_id, term_norm, kind)
);

CREATE INDEX IF NOT EXISTS idx_taxonomy_terms_idx_term ON taxonomy_terms (term_norm);

CREATE TABLE IF NOT EXISTS search_word_rules (
    word_norm VARCHAR(120)  NOT NULL,
    rule VARCHAR(10) NOT NULL CHECK (rule IN ('request','filler','cue','contrast','slip','pattern','protect','query_only')),
    facet VARCHAR(12) NOT NULL DEFAULT '',
    target VARCHAR(120) NOT NULL DEFAULT '',
    lang VARCHAR(8) NOT NULL,
    added_by BIGINT NULL,
    added_at VARCHAR(40) NOT NULL DEFAULT '',
    PRIMARY KEY (word_norm, rule, facet)
);

CREATE TABLE IF NOT EXISTS taxonomy_relations (
    a_id INT NOT NULL,
    b_id INT NOT NULL,
    weight DECIMAL(3,2) NOT NULL,
    PRIMARY KEY (a_id, b_id)
);

CREATE TABLE IF NOT EXISTS lesson_facets (
    value_id INT NOT NULL,
    lesson_id BIGINT NOT NULL,
    source VARCHAR(10) NOT NULL CHECK (source IN ('declared','confirmed','peer','editor','title','text','detector',
        'neighbour','inherited','declined')),
    strength DECIMAL(3,2) NOT NULL,
    in_title TINYINT NOT NULL DEFAULT 0,
    boost FLOAT NOT NULL DEFAULT 0,
    confirmed_by BIGINT NULL,
    confirmed_at VARCHAR(40) NULL,
    PRIMARY KEY (value_id, lesson_id)
);

CREATE INDEX IF NOT EXISTS idx_lesson_facets_idx_shelf ON lesson_facets (value_id, boost);

CREATE INDEX IF NOT EXISTS idx_lesson_facets_idx_lesson ON lesson_facets (lesson_id);

CREATE TABLE IF NOT EXISTS lesson_facet_grades (
    value_id INT NOT NULL,
    grade TINYINT NOT NULL,
    boost FLOAT NOT NULL,
    lesson_id BIGINT NOT NULL,
    PRIMARY KEY (value_id, grade, boost, lesson_id)
);

CREATE TABLE IF NOT EXISTS lesson_alignments (
    lesson_id BIGINT NOT NULL,
    n TINYINT NOT NULL,
    series_id INT NULL,
    publisher VARCHAR(16) NOT NULL DEFAULT '',
    series_text VARCHAR(80) NOT NULL DEFAULT '',
    market VARCHAR(16) NOT NULL DEFAULT '',
    book VARCHAR(12) NOT NULL DEFAULT '',
    unit SMALLINT NULL,
    source VARCHAR(10) NOT NULL CHECK (source IN ('declared','title','editor')),
    PRIMARY KEY (lesson_id, n)
);

CREATE INDEX IF NOT EXISTS idx_lesson_alignments_idx_series ON lesson_alignments (series_id, book, unit);

CREATE INDEX IF NOT EXISTS idx_lesson_alignments_idx_pub ON lesson_alignments (publisher, market, book, unit);

CREATE TABLE IF NOT EXISTS unit_focus (
    series_id INT NOT NULL,
    book VARCHAR(12) NOT NULL,
    unit SMALLINT NOT NULL,
    value_id INT NOT NULL,
    source VARCHAR(8) NOT NULL CHECK (source IN ('derived','editor')),
    lessons SMALLINT NOT NULL DEFAULT 0,
    PRIMARY KEY (series_id, book, unit, value_id)
);

CREATE TABLE IF NOT EXISTS lesson_terms (
    term VARCHAR(64) NOT NULL PRIMARY KEY,
    df INT NOT NULL
);

CREATE TABLE IF NOT EXISTS lesson_term_deletes (
    del VARCHAR(64) NOT NULL,
    term VARCHAR(64) NOT NULL,
    PRIMARY KEY (del, term)
);

CREATE TABLE IF NOT EXISTS lesson_private_index (
    lesson_id BIGINT NOT NULL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    version_number INT NOT NULL,
    doc_json MEDIUMTEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lesson_private_index_idx_priv_owner ON lesson_private_index (owner_id);

CREATE TABLE IF NOT EXISTS search_zero_seen (
    week VARCHAR(8) NOT NULL,
    query_hash CHAR(64) NOT NULL,
    net_hash CHAR(64) NOT NULL,
    kind VARCHAR(8) NOT NULL CHECK (kind IN ('zero','low','unknown','fixed','pill_off','dym')),
    PRIMARY KEY (week, query_hash, net_hash, kind)
);

CREATE TABLE IF NOT EXISTS search_zero_weekly (
    week VARCHAR(8) NOT NULL,
    query_norm VARCHAR(100)  NOT NULL,
    kind VARCHAR(8) NOT NULL CHECK (kind IN ('zero','low','unknown','fixed','pill_off','dym')),
    nets SMALLINT NOT NULL,
    hits INT NOT NULL DEFAULT 0,
    PRIMARY KEY (week, query_norm, kind)
);

CREATE TABLE IF NOT EXISTS lesson_search_epoch (
    id INTEGER PRIMARY KEY,
    epoch BIGINT NOT NULL DEFAULT 0,
    active_generation INTEGER,
    CHECK (id=1)
);

CREATE TABLE IF NOT EXISTS lesson_search_eligibility (
    public_id VARCHAR(39) PRIMARY KEY,
    version_number INTEGER NOT NULL,
    projection_hash CHAR(64) NOT NULL,
    portal_visible INTEGER NOT NULL,
    board_visible INTEGER NOT NULL,
    epoch BIGINT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lesson_eligibility_epoch ON lesson_search_eligibility (epoch);

CREATE TABLE IF NOT EXISTS lesson_search_generations (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    epoch BIGINT NOT NULL,
    format VARCHAR(30) NOT NULL,
    state VARCHAR(8) NOT NULL DEFAULT 'building',
    manifest_sha256 CHAR(64),
    byte_size BIGINT NOT NULL DEFAULT 0,
    started_at VARCHAR(40) NOT NULL,
    ready_at VARCHAR(40),
    row_count INTEGER NOT NULL
);
