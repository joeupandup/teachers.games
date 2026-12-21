#!/usr/bin/env bash
# 19:00 UTC (03:00 in Taiwan).
# Nightly backup of Teachers.games on its own VPS (D96). It keeps the database and the private data folder for 14
# days on this server. The host keeps no backups of a VPS, so copy them off the server as well (INSTALL-ON-A-VPS.md).
# The data folder holds the site's settings and secret key, so each backup is as private as the server itself.
# The old portal's short links live in nginx alone (setup-server.sh, step short-links), so their list is kept too:
# without it a server built again from a backup answers 404 at every old /g/ link and printed QR code.
set -euo pipefail

BASE=/srv/teachers-games
DB_NAME=teachers_tg_clean
SHORT_LINKS=/etc/nginx/teachers-games-short-links.map
DEST="$BASE/backups/$(date -u +%Y-%m-%dT%H%M%SZ)"

umask 077
mkdir -p "$BASE/backups"
mkdir -m 0700 "$DEST"
mariadb-dump --defaults-extra-file="$BASE/private/db-client.cnf" --single-transaction --quick \
  --routines --triggers "$DB_NAME" | gzip -9 > "$DEST/database.sql.gz"
tar -C "$BASE" -czf "$DEST/data.tar.gz" data
kept=(database.sql.gz data.tar.gz)
if [ -s "$SHORT_LINKS" ]; then   # empty until the move
  cp "$SHORT_LINKS" "$DEST/short-links.map"
  kept+=(short-links.map)
fi
(cd "$DEST" && sha256sum "${kept[@]}" > .checksums && mv .checksums SHA256SUMS)
find "$BASE/backups" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} +
echo "Backup: $DEST"
