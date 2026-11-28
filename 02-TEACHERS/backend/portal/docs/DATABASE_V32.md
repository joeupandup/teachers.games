# Version 3.2 database and storage operations

> For the current two-host backend installation, follow [BACKEND_START_HERE.md](BACKEND_START_HERE.md) and [BACKEND_INSTALLER_CHECKLIST.md](BACKEND_INSTALLER_CHECKLIST.md). Historical paths and transfer examples below are not a ready-to-run migration plan.

## Operational target

Version 3.2 supports two database modes:

- SQLite through `DATABASE_PATH` for local development, automated tests, and a
  short-lived single-process fallback.
- MariaDB/MySQL through `DATABASE_URL` for the Spaceship Singapore production
  portal.

The Flask application, account data, licences, moderation records, and game
metadata are dynamic in both modes. Uploaded game bytes remain files and are
never executed by the database server.

For a public launch, use the cPanel-created MariaDB/MySQL database. SQLite WAL
reduces local lock contention but does not turn a shared SQLite file into the
platform's scalable production database.

## What changed

- `app/db.py` retains the existing `db.execute(sql, args)` API and adds a
  bounded SQLAlchemy connection pool for MariaDB/MySQL.
- Existing qmark parameters and the few SQLite insert/collation forms used by
  the routes are translated at the adapter boundary.
- `app/schema_mysql.sql` is the utf8mb4/InnoDB fresh-install schema.
- Numbered migrations now inspect both SQLite and `information_schema`.
- Migration 7 adds:
  - `users.terms_accepted_at`
  - `users.terms_version`
  - `games.rights_attested_at`
  - `games.rights_attested_by`
  - indexes matching current published-game and moderation queries
- Migration 8 adds atomic, hashed fixed-window rate-limit buckets so concurrent
  Passenger requests cannot all pass a count-then-insert race.
- `app/storage_paths.py` defines relative file keys while continuing to resolve
  legacy absolute Unix paths.

This adapter is intentionally narrow. New SQL must use qmark parameters and
portable SQL. Do not add SQLite-only functions, `PRAGMA` statements, or new
`INSERT OR ...` variants to routes.

## Spaceship/cPanel production setup

1. In cPanel, create a database and a dedicated database user. Grant that user
   privileges on this database only. Do not reuse the cPanel account password.
2. Install `portal/requirements-lock.txt` inside the cPanel Python application's
   virtual environment. SQLAlchemy and PyMySQL are required when
   `DATABASE_URL` is set.
3. Put the real settings in the private cPanel environment or the portal's
   private `.env`. Never add them to `.htaccess`, a deployment ZIP, a report,
   source control, or a screenshot.
4. Set a URL in this shape:

   ```dotenv
   DATABASE_URL=mysql+pymysql://CPANEL_USER:URL_ENCODED_PASSWORD@localhost:3306/CPANEL_DATABASE
   ```

   Spaces in a password become `%20`; `@`, `/`, `:`, `#`, `%`, and other URL
   punctuation must also be percent-encoded. The safe approach is to generate
   only the encoded password locally and paste it into cPanel. Do not print the
   final URL in logs.
5. Start conservatively:

   ```dotenv
   DB_POOL_SIZE=2
   DB_MAX_OVERFLOW=1
   DB_POOL_TIMEOUT_SECONDS=10
   DB_POOL_RECYCLE_SECONDS=240
   DB_CONNECT_TIMEOUT_SECONDS=10
   ```

   The possible connections are approximately `(pool size + overflow) × active
   Passenger processes`. Keep that total below the database user's cPanel
   connection limit. Reduce the pool before increasing it.
6. Restart the Passenger application. Startup creates the fresh schema,
   records migrations 1–10, and seeds licences/categories if empty. Migration 8 installs the atomic abuse-rate counter table; migration 9 adds
   Terminal metadata and migration 10 adds profile avatar fields.
7. Test registration, email verification, login, create draft, publish, browse,
   play, download, report, moderation, password reset, and rollback on staging
   before switching the public `/upload` mount.

`pool_pre_ping` checks a borrowed connection, `pool_recycle` avoids retaining a
connection beyond common shared-host idle timeouts, LIFO use keeps fewer idle
connections hot, and rollback-on-return prevents transaction state leaking
between requests.

## Existing SQLite data

Setting `DATABASE_URL` selects MariaDB/MySQL; it does not copy an existing
SQLite database automatically. Cross-database copying during application boot
would be unsafe because it could partially duplicate accounts or publications.

For an initial empty/public-beta launch, create a fresh MariaDB database. If
real production records must be retained, use a one-time, audited transfer with
the application offline:

1. Back up the SQLite file and the complete storage directory together.
2. Verify the SQLite backup with `PRAGMA integrity_check`.
3. Create an empty MariaDB database and let v3.2 install its schema.
4. Transfer tables in foreign-key order while retaining ids:
   `users`, `categories`, `licences`, `games`, `auth_tokens`, `sessions`,
   `game_versions`, `game_categories`, `reports`, `audit_events`,
   `site_settings`. Do not transfer ephemeral `rate_limits` or
   `rate_limit_buckets`; start abuse windows clean at the controlled cutover.
5. Reset each MariaDB `AUTO_INCREMENT` above the imported maximum id.
6. Compare row counts and ownership/version relationships.
7. Resolve every stored game path and exercise a sample of old versions.
8. Keep the original database and file backup until post-launch validation is
   complete.

Do not use a generic SQLite SQL dump directly: SQLite DDL, collations,
autoincrement syntax, and conflict syntax are not a MariaDB migration format.

## Accountability migration

Fresh MariaDB installs declare `games.rights_attested_by` as a foreign key to
`users.id`. Migration 7 adds it as a nullable id on an older MariaDB schema but
does not blindly add a foreign-key constraint: historical orphan values must be
checked first. SQLite receives a nullable reference directly.

The workflow must write the timestamp and actor when rights are attested and
the terms timestamp/version when registration terms are accepted. Existing
rows remain null rather than inventing historical consent.

## Storage portability and R2 readiness

The initial Spaceship release uses `STORAGE_BACKEND=local`. New database values
should be keys such as:

```text
games/4f06c8d1/v1/index.html
games/4f06c8d1/thumbnail.png
sources/4f06c8d1/v1.zip
```

Use `path_for_database(path, preserve_legacy_absolute=False)` before a new path
is stored and `resolve_storage_path(value)` before local file access. The latter
continues to read older absolute rows under the current `STORAGE_ROOT`.
Traversal keys and arbitrary absolute server paths are rejected. During a
controlled server-root move, `LEGACY_STORAGE_ROOTS` may temporarily list exact
former storage roots; do not set it to `/`, a home directory, or a broad cPanel
account root.

Route integration points, if they have not already been converted in the final
merge, are:

- writes in `app/routes/dashboard.py`: `_insert_version_row`, thumbnail writes,
  and remix version insertion;
- reads in `app/routes/api_play.py`: player entry, game asset, thumbnail, source
  archive, and download handlers;
- reads in `app/routes/public.py`: source display/download paths;
- cleanup code that combines a database path with `config.STORAGE`.

Do not set `STORAGE_BACKEND=r2` in v3.2. The configuration fails closed because
an R2 adapter, private upload flow, immutable object versioning, and backup
procedure must be installed and tested together. Relative keys make that later
move possible without rewriting every row.

## Backup and recovery minimum

- Take automated database backups outside the web root.
- Back up database and local storage as one release snapshot; metadata without
  game bytes is not a playable archive.
- Encrypt off-server backups and retain at least one copy outside the Spaceship
  account.
- Test restoration to a staging database and staging storage root.
- Record the schema migration versions and application release in the backup
  manifest.
- Never regard an untested backup as a recovery plan.

## Cloudflare boundary

Cloudflare may proxy the public HTTP host and later serve immutable R2 objects,
but the MariaDB service must not be exposed through Cloudflare or the public
internet. Keep database traffic local/private to the Spaceship application.
Cloudflare does not replace database backups or the uploaded-code sandbox.

## Verification status

The v3.2 automated checks cover SQLite startup/migration, SQL translation,
sqlite3-compatible row behavior, pool configuration, MySQL schema structure,
URL credential redaction, and storage traversal protections.

No live MariaDB server is bundled in this workspace. Therefore the production
dialect is unit-tested, not integration-tested against the exact Spaceship
server version. A staging connection and complete workflow test are mandatory
before launch.
