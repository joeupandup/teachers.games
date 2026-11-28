#!/usr/bin/env bash
# Nightly backup of Teachers.games on its own VPS (D96). It keeps the database and the private data folder for 14
# days on this server. The host keeps no backups of a VPS, so copy them off the server as well (INSTALL-ON-A-VPS.md).
# The data folder holds the site's settings and secret key, so each backup is as private as the server itself.
set -euo pipefail

BASE=/srv/teachers-games
DB_NAME=teachers_tg_clean
DEST="$BASE/backups/$(date -u +%Y-%m-%dT%H%M%SZ)"

umask 077
install -d -m 0700 "$DEST"
mariadb-dump --defaults-extra-file="$BASE/private/db-client.cnf" --single-transaction --quick \
  --routines --triggers "$DB_NAME" | gzip -9 > "$DEST/database.sql.gz"
tar -C "$BASE" -czf "$DEST/data.tar.gz" data
(cd "$DEST" && sha256sum database.sql.gz data.tar.gz > SHA256SUMS)
find "$BASE/backups" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +
echo "Backup: $DEST"
