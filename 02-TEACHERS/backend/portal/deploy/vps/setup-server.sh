#!/usr/bin/env bash
# Teachers.games on its own VPS (D96): set up a fresh Ubuntu 24.04 server, one step at a time.
#
# Run each step as root, from the release's 02-TEACHERS/backend/portal folder, in this order:
#   bash deploy/vps/setup-server.sh system
#   bash deploy/vps/setup-server.sh ssh           # only after an SSH key login works; keep that session open
#   bash deploy/vps/setup-server.sh database
#   bash deploy/vps/setup-server.sh release /root/teachers-games   # a checkout of the repository, or an unpacked bundle
#   bash deploy/vps/setup-server.sh web teachersgames.org teachers.games
#       # the site's own address, then the ones that only forward to it (one, or a list); certbot asks the owner
#       # for an e-mail and the terms.
#       # "web teachersgames.org" alone serves one address; run it again later with more, and the site stays on HTTPS.
#   bash deploy/vps/setup-server.sh install       # the owner types the two accounts' e-mails and the posting name;
#       # after "web", because the two links it writes expire an hour later and open only at the address with HTTPS
#   bash deploy/vps/setup-server.sh start
#   bash deploy/vps/setup-server.sh backups
#   bash deploy/vps/setup-server.sh pictures      # optional: automatic pictures of games during play; "pictures off"
#   bash deploy/vps/setup-server.sh workers 2     # optional: the number of gunicorn workers (1 to 8; one at the start)
#   bash deploy/vps/setup-server.sh short-links <file>   # the evacuation: the old portal's short links, for nginx
#
# Each step checks what it needs first and can be run again. Nothing here prints a password or a key.
# The guide is INSTALL-ON-A-VPS.md beside this script.
set -euo pipefail

BASE=/srv/teachers-games
SITE_USER=teachers
DB_NAME=teachers_tg_clean          # the installer accepts only names ending in _tg_clean
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORTAL_IN_RELEASE=02-TEACHERS/backend/portal
SHORT_LINKS=/etc/nginx/teachers-games-short-links.map   # nginx-https.conf includes it; empty until the evacuation

say() { printf '\n== %s\n' "$*"; }
die() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }

checks() {
  [ "$(id -u)" -eq 0 ] || die "run this as root."
  # shellcheck disable=SC1091
  . /etc/os-release
  [ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = "24.04" ] || die "this is for Ubuntu 24.04 (found ${PRETTY_NAME:-unknown})."
  [ "$(dpkg --print-architecture)" = amd64 ] || die "the hashed package lock is for x86_64 (amd64) only."
}

site_origin() {
  # The one address the release serves, as written in app/clean_instance.py.
  sed -n 's/^ORIGIN = "https:\/\/\([^"]*\)"$/\1/p' "$BASE/release/$PORTAL_IN_RELEASE/app/clean_instance.py"
}

step_system() {
  say "Packages and their updates"
  export DEBIAN_FRONTEND=noninteractive
  # Keep the provider's own configuration files when a package update brings new ones, without stopping to ask.
  local keep=(-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)
  apt-get update
  apt-get -y "${keep[@]}" upgrade
  apt-get -y "${keep[@]}" install nginx mariadb-server python3.12-venv certbot ufw unattended-upgrades rsync curl openssl

  say "Automatic security updates"
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    > /etc/apt/apt.conf.d/20auto-upgrades

  say "Firewall: SSH, HTTP and HTTPS only"
  ufw allow OpenSSH
  ufw allow 'Nginx Full'
  ufw --force enable

  say "Swap of 2 GB, if the server has none"
  if [ -z "$(swapon --show --noheadings)" ]; then
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi

  say "The site's own user and folders"
  if ! id "$SITE_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$BASE" --no-create-home --shell /usr/sbin/nologin "$SITE_USER"
  fi
  install -d -o "$SITE_USER" -g "$SITE_USER" -m 0750 "$BASE"
  install -d -o "$SITE_USER" -g "$SITE_USER" -m 0700 "$BASE/private" "$BASE/backups"
  install -d -o root -g root -m 0755 "$BASE/releases" /var/www/acme
  # The data folder is made by the installer itself (private, owned by the site's user, empty).
}

step_ssh() {
  say "SSH: keys only"
  [ -s /root/.ssh/authorized_keys ] || die "no SSH key is set up for root; add the owner's key and log in with it first."
  printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin prohibit-password\n' \
    > /etc/ssh/sshd_config.d/10-teachers-games.conf
  sshd -t
  systemctl reload ssh
  echo "Done. Keep this session open and check that a new SSH login with the key still works."
}

step_database() {
  local credentials="$BASE/private/db.json" client="$BASE/private/db-client.cnf"
  if [ -e "$credentials" ]; then
    say "The database and its credentials exist already; nothing to do"
    return
  fi
  say "MariaDB: one empty database and one local user, both named $DB_NAME"
  local password
  password="$(openssl rand -hex 24)"
  # In a grant, _ in a database name matches any one character, so teachers_tg_clean would also cover a database
  # named teachersXtgYclean. The installer refuses such a grant (scoped_grants in scripts/install_mariadb.py), so the
  # name is escaped there, as cPanel does.
  local grant_scope="${DB_NAME//_/\\_}"
  # Fed through standard input, so the password never appears in the process list.
  mariadb <<SQL
CREATE DATABASE \`$DB_NAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER '$DB_NAME'@'localhost' IDENTIFIED BY '$password';
GRANT ALL PRIVILEGES ON \`$grant_scope\`.* TO '$DB_NAME'@'localhost';
SQL
  (
    umask 077
    DB_NAME="$DB_NAME" DB_PASSWORD="$password" python3 - "$credentials" "$client" <<'PY'
import json, os, sys
credentials, client = sys.argv[1:3]
name, password = os.environ["DB_NAME"], os.environ["DB_PASSWORD"]
with open(credentials, "x", encoding="utf-8") as handle:
    json.dump({"database": name, "user": name, "password": password}, handle)
# [client] is read by mariadb and mariadb-dump; only the mariadb shell knows "database".
with open(client, "x", encoding="utf-8") as handle:
    handle.write(f"[client]\nuser={name}\npassword={password}\n\n[mysql]\ndatabase={name}\n")
PY
  )
  chown "$SITE_USER:$SITE_USER" "$credentials" "$client"
  chmod 600 "$credentials" "$client"
  echo "Credentials: $credentials (for the installer) and $client (for checks and backups), both private."
}

step_release() {
  local source="${1:-}"
  [ -n "$source" ] || die "name the release: a checkout of the teachers.games repository, or an unpacked host bundle."
  source="$(cd "$source" && pwd)"
  [ -f "$source/$PORTAL_IN_RELEASE/passenger_teachers_wsgi.py" ] \
    && [ -f "$source/$PORTAL_IN_RELEASE/requirements-vps-lock.txt" ] \
    || die "$source is not a Teachers.games release with the VPS files."
  local stamp target
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  target="$BASE/releases/$stamp"

  say "Copying the release to $target (read-only for the site)"
  install -d -o root -g root -m 0755 "$target"
  rsync -a --exclude '.git' --exclude '__pycache__' --exclude '._*' --exclude '.DS_Store' \
    --chown=root:root --chmod=D755,F644 "$source"/ "$target"/

  say "Python 3.12 environment from the hashed lock"
  python3.12 -m venv "$target/.venv"
  "$target/.venv/bin/python" -m pip install --no-input --require-hashes \
    -r "$target/$PORTAL_IN_RELEASE/requirements-vps-lock.txt"
  "$target/.venv/bin/python" -m pip check

  ln -sfn "$target" "$BASE/release"
  echo "Release $stamp is now current. If the site is already running: systemctl restart teachers-games"
  echo "The previous releases stay in $BASE/releases; to go back, point $BASE/release at one and restart."
}

step_install() {
  local portal="$BASE/release/$PORTAL_IN_RELEASE"
  [ -d "$portal" ] || die "install a release first (step: release)."
  [ -f "$BASE/private/db.json" ] || die "create the database first (step: database)."
  say "The clean install. The owner types the two accounts' e-mail addresses and the creator's posting name."
  cd "$portal"
  runuser -u "$SITE_USER" -- env PYTHONDONTWRITEBYTECODE=1 "$BASE/release/.venv/bin/python" -B \
    scripts/install_clean.py --root "$BASE/data" --database "$DB_NAME" \
    --mariadb-credentials "$BASE/private/db.json"
}

valid_address() {
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]
}

render_aliases() {
  # The settings of the addresses that only forward to the site, printed. "$3" holds the names already used.
  local stage="$1" domain="$2" seen=" $3 " alias
  shift 3
  for alias in "$@"; do
    [ -n "$alias" ] || continue
    valid_address "$alias" || die "$alias is not a plain address."
    [ "$alias" != "$domain" ] || die "the second address must differ from the first."
    case "$seen" in *" $alias "*) die "$alias is named twice." ;; esac
    seen="$seen$alias "
    printf '\n'
    sed -e "s/ALIAS/$alias/g" -e "s/DOMAIN/$domain/g" "$HERE/nginx-alias-$stage.conf"
  done
}

render() {
  # The nginx settings for one stage ("http" or "https"), printed: the site's own address, and if given, the
  # addresses that only forward to it. Needs no root, so the tests can read exactly what a server would get.
  local stage="$1" domain="$2"
  shift 2
  valid_address "$domain" || die "$domain is not a plain address."
  sed "s/DOMAIN/$domain/g" "$HERE/nginx-$stage.conf"
  render_aliases "$stage" "$domain" "" "$@"
}

check_short_links() {
  # The evacuation's list of short links, as scripts/evacuation/forwarding.py writes it. Every line must be one
  # short link (any letter case) and one plain /games/<slug> path, and nothing else: nginx would take any other
  # line as it stands, and send visitors wherever it says. Needs no root, so the tests can try it.
  local file="${1:-}" line number=0 entries=0 codes=" " code
  local entry='^~\*\^/g/([23456789abcdefghjkmnpqrstuvwxyz]{4,15})\$ /games/[a-z0-9][a-z0-9-]{0,79};$'
  [ -n "$file" ] && [ -f "$file" ] && [ ! -L "$file" ] || die "name the file of short links."
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    case "$line" in ""|"#"*) continue ;; esac
    [[ "$line" =~ $entry ]] || die "line $number of the short links is not one short link and one /games/<slug> path."
    code="${BASH_REMATCH[1]}"
    case "$codes" in *" $code "*) die "line $number of the short links names a short link a second time." ;; esac
    codes="$codes$code "
    entries=$((entries + 1))
  done < "$file"
  echo "$entries short link(s), each to a plain /games/<slug> path."
}

step_web() {
  local domain="${1:-}" alias="${2:-}" origin stage=http more=() other
  [ -n "$domain" ] || die "name the site's address, for example teachersgames.org."
  # After the site's own address and the first forwarding address: any further forwarding addresses.
  [ "$#" -le 2 ] || more=("${@:3}")
  origin="$(site_origin)"
  [ "$domain" = "$origin" ] \
    || die "this release serves only $origin (app/clean_instance.py). Another address needs a code change, on the owner's word."
  local names=(-d "$domain") conf=/etc/nginx/sites-available/teachers-games
  [ -z "$alias" ] || names+=(-d "$alias")
  for other in ${more[@]+"${more[@]}"}; do names+=(-d "$other"); done
  # The list of the old portal's short links: empty until the evacuation puts one there (step: short-links).
  [ -e "$SHORT_LINKS" ] || install -m 0644 /dev/null "$SHORT_LINKS"
  # Run again once the site has its certificate (to add the second address, say), the site stays on HTTPS while
  # Let's Encrypt checks the names: the HTTPS settings answer its checks on plain HTTP, for both addresses. Until the
  # certificate holds the second address, that address forwards over plain HTTP but warns over HTTPS.
  [ ! -s "/etc/letsencrypt/live/$domain/fullchain.pem" ] || stage=https

  say "nginx ($stage), so that Let's Encrypt can check ${domain}${alias:+ and $alias}${more[*]+ ${more[*]}}"
  # Written aside first: a mistyped address stops here and leaves the working settings as they were.
  render "$stage" "$domain" "$alias" > "$conf.new"
  [ "${#more[@]}" -eq 0 ] || render_aliases "$stage" "$domain" "$alias" "${more[@]}" >> "$conf.new"
  mv "$conf.new" "$conf"
  ln -sfn "$conf" /etc/nginx/sites-enabled/teachers-games
  rm -f /etc/nginx/sites-enabled/default
  nginx -t
  systemctl reload nginx

  say "The certificate. certbot asks for an e-mail address and for agreement to Let's Encrypt's terms: the owner answers."
  certbot certonly --webroot -w /var/www/acme --cert-name "$domain" --expand "${names[@]}" \
    || die "no new certificate. Check that ${domain}${alias:+ and $alias} point at this server, then run this step again."
  install -d /etc/letsencrypt/renewal-hooks/deploy
  printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
  chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx

  say "nginx, HTTPS"
  render https "$domain" "$alias" > "$conf.new"
  [ "${#more[@]}" -eq 0 ] || render_aliases https "$domain" "$alias" "${more[@]}" >> "$conf.new"
  mv "$conf.new" "$conf"
  nginx -t
  systemctl reload nginx
}

step_short_links() {
  # The evacuation: put the list of the old portal's short links where nginx reads it. The list in place is
  # kept beside it, so that going back is one move.
  local file="${1:-}"
  check_short_links "$file"
  grep -q "include $SHORT_LINKS;" /etc/nginx/sites-available/teachers-games 2>/dev/null \
    || die "nginx does not read a list of short links yet: run the web step of this release first."
  say "The old portal's short links, for nginx"
  [ ! -e "$SHORT_LINKS" ] || cp -p "$SHORT_LINKS" "$SHORT_LINKS.previous"
  install -m 0644 "$file" "$SHORT_LINKS.new"
  mv "$SHORT_LINKS.new" "$SHORT_LINKS"
  if ! nginx -t; then
    [ ! -e "$SHORT_LINKS.previous" ] || cp -p "$SHORT_LINKS.previous" "$SHORT_LINKS"
    die "nginx refused the list; the list that was in place is back."
  fi
  systemctl reload nginx
  # nginx takes a moment to hand over to the new list. Ask it, on this machine, until a listed link forwards.
  local origin first answer=""
  origin="$(site_origin)"
  first="$(sed -n 's/^~\*\^\(\/g\/[0-9a-z]*\)\$ .*/\1/p' "$SHORT_LINKS" | head -1)"
  if [ -n "$first" ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      answer="$(curl -sk -o /dev/null -w '%{http_code}' --resolve "$origin:443:127.0.0.1" "https://$origin$first" || true)"
      [ "$answer" != 302 ] || break
      sleep 1
    done
    [ "$answer" = 302 ] || die "the list is in place, but a listed short link answers $answer here, not 302."
    echo "A listed short link answers 302 on this machine."
  fi
  echo "In place. To go back: cp -p $SHORT_LINKS.previous $SHORT_LINKS && nginx -t && systemctl reload nginx"
}

step_start() {
  [ -f "$BASE/data/teachers.games.env" ] || die "run the clean install first (step: install)."
  say "The site's service"
  install -m 0644 "$HERE/teachers-games.service" /etc/systemd/system/teachers-games.service
  systemctl daemon-reload
  systemctl enable --now teachers-games
  local origin
  origin="$(site_origin)"
  say "Ready check, on this machine"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS -H "Host: $origin" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/health/ready; then
      echo
      return
    fi
    sleep 2
  done
  systemctl --no-pager --lines=30 status teachers-games || true
  die "the site did not answer /health/ready; read: journalctl -u teachers-games"
}

step_backups() {
  say "Nightly backups on this server (copy them off it too: see the guide)"
  install -m 0644 "$HERE/teachers-games-backup.service" /etc/systemd/system/teachers-games-backup.service
  install -m 0644 "$HERE/teachers-games-backup.timer" /etc/systemd/system/teachers-games-backup.timer
  systemctl daemon-reload
  systemctl enable teachers-games-backup.timer
  systemctl restart teachers-games-backup.timer
  systemctl start teachers-games-backup.service
  ls -l "$BASE/backups"
}

# The PC never joins the site group. Its one key can only run this fixed reader.
step_copy_key() {
  local home=/var/lib/tg-copy pub="${1:-}" key kind body
  [ -f "$pub" ] && [ "$(wc -l < "$pub")" -le 1 ] || die "provide one public key file"
  read -r kind body _ < "$pub" || die "need one line ending in a newline"
  [[ "$kind" = ssh-ed25519 && "$body" =~ ^[a-zA-Z0-9+/]{68}$ ]] || die "expected a new Ed25519 public key"
  key="$kind $body"
  ssh-keygen -l -f - <<< "$key" || die "invalid public key"
  if ! id tg-copy >/dev/null 2>&1; then
    useradd --system --home-dir "$home" --no-create-home --shell /bin/sh tg-copy
  fi
  [ "$(getent passwd tg-copy | cut -d: -f6-7)" = "$home:/bin/sh" ] || die "unexpected account"
  install -d -o root -g root -m 0755 "$home" "$home/.ssh"
  install -o root -g root -m 0644 "$HERE/copy_gate.py" /usr/local/lib/teachers-copy.py
  touch /var/log/teachers-games-fetch.log
  chown "$SITE_USER" /var/log/teachers-games-fetch.log
  chmod 0600 /var/log/teachers-games-fetch.log
  local rule
  rule=$(mktemp /etc/sudoers.d/.tg-copy.XXXXXX)
  echo 'tg-copy ALL=(teachers) NOPASSWD: /usr/bin/python3 -I /usr/local/lib/teachers-copy.py' > "$rule"
  chmod 0440 "$rule"
  visudo -cf "$rule"
  mv "$rule" /etc/sudoers.d/tg-copy
  printf 'restrict,command="/usr/bin/sudo -n -u teachers /usr/bin/python3 -I /usr/local/lib/teachers-copy.py" %s\n' "$key" > "$home/.ssh/authorized_keys"
  chmod 0644 "$home/.ssh/authorized_keys"
  sshd -t
  say "Only this PC key can now fetch. Compare the server fingerprint on the PC."
  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
}

step_workers() {
  # The number of gunicorn workers, kept in the site's private settings file (deploy/vps/gunicorn.conf.py reads
  # it). Each worker holds up to DB_POOL_SIZE + DB_MAX_OVERFLOW database connections: one and one spare as
  # installed, so n workers take at most 2 x n of MariaDB's connections (151 as Ubuntu installs it).
  local count="${1:-}" settings="$BASE/data/teachers.games.env" origin
  [[ "$count" =~ ^[1-8]$ ]] || die "name the number of workers, from 1 to 8."
  [ -f "$settings" ] || die "run the install first (step: install)."
  say "gunicorn workers: $count"
  if grep -q '^TEACHERS_WEB_WORKERS=' "$settings"; then
    sed -i "s/^TEACHERS_WEB_WORKERS=.*/TEACHERS_WEB_WORKERS=\"$count\"/" "$settings"
  else
    printf 'TEACHERS_WEB_WORKERS="%s"\n' "$count" >> "$settings"
  fi
  chown "$SITE_USER:$SITE_USER" "$settings" && chmod 600 "$settings"
  systemctl restart teachers-games
  origin="$(site_origin)"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS -H "Host: $origin" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/health/ready; then
      echo
      echo "Workers now: $(pgrep -c -P "$(systemctl show -p MainPID --value teachers-games)" || true). One worker again: setup-server.sh workers 1"
      return
    fi
    sleep 2
  done
  die "the site did not answer /health/ready; read: journalctl -u teachers-games"
}

# The properties a worker round runs with, read from its own unit file, so the browser check below runs under
# exactly the same conditions as every round.
ROUND_PROPERTIES='User|Group|WorkingDirectory|Environment|UMask|NoNewPrivileges|PrivateTmp|ProtectSystem|ProtectHome|ReadWritePaths|MemoryMax|CPUQuota|TasksMax|ProtectKernelTunables|ProtectKernelModules|ProtectControlGroups'

step_pictures() {
  # Optional, after "start" (the owner, 27 Nov 2026): automatic pictures of games, taken during play by the
  # worker's own browser on this server. The site works the same without it; a teacher can always add a picture.
  local release="$BASE/release" browsers="$BASE/browsers" settings="$BASE/data/teachers.games.env"
  local unit=/etc/systemd/system/teachers-games-pictures.service
  [ -f "$settings" ] || die "run the clean install first (step: install)."
  if [ "${1:-on}" = off ]; then
    say "Automatic pictures off: the worker stops; pictures already made stay"
    systemctl disable --now teachers-games-pictures.timer 2>/dev/null || true
    sed -i 's/^AUTO_SCREENSHOTS_ENABLED=.*/AUTO_SCREENSHOTS_ENABLED="0"/' "$settings"
    chown "$SITE_USER:$SITE_USER" "$settings" && chmod 600 "$settings"
    systemctl restart teachers-games
    return
  fi
  [ "${1:-on}" = on ] || die "pictures takes nothing, or off."
  "$release/.venv/bin/python" -c "import playwright" 2>/dev/null \
    || die "this release has no Playwright: make it again from requirements-vps-lock.txt (step: release)."

  say "Fonts, so a game's text shows in every script: Latin, Cyrillic, Thai, Vietnamese, Mandarin, Japanese, Korean, emoji"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -y install fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji fonts-liberation
  fc-cache -f >/dev/null

  say "The worker's browser: Playwright's Chrome Headless Shell for its pinned version, and the libraries it needs"
  install -d -o root -g root -m 0755 "$browsers"
  PLAYWRIGHT_BROWSERS_PATH="$browsers" "$release/.venv/bin/python" -m playwright install --with-deps --only-shell chromium
  chmod -R a+rX "$browsers"
  find "$browsers" -path '*/chrome-headless-shell-linux64/chrome-headless-shell' -type f | grep -q . \
    || die "the browser did not install."

  say "Chromium's own sandbox: one AppArmor profile lets this browser make its user namespaces on Ubuntu 24.04"
  install -m 0644 "$HERE/apparmor-teachers-games-chromium" /etc/apparmor.d/teachers-games-chromium
  apparmor_parser -r /etc/apparmor.d/teachers-games-chromium

  say "The browser check, as a worker round runs: the site's user, the same limits, the sandbox required"
  install -m 0644 "$HERE/teachers-games-pictures.service" "$unit"
  install -m 0644 "$HERE/teachers-games-pictures.timer" /etc/systemd/system/teachers-games-pictures.timer
  systemctl daemon-reload
  local properties=() line
  while IFS= read -r line; do
    properties+=(-p "$line")
  done < <(grep -E "^($ROUND_PROPERTIES)=" "$unit")
  # The check never starts the browser without its sandbox: if it fails, pictures stay off.
  systemd-run --wait --pipe --collect --quiet "${properties[@]}" \
    "$release/.venv/bin/python" -B scripts/run_screenshots.py --check \
    || die "the worker's browser did not start with its sandbox. Automatic pictures stay off."

  say "Automatic pictures on: the site's setting, then a worker round a minute after the last"
  sed -i 's/^AUTO_SCREENSHOTS_ENABLED=.*/AUTO_SCREENSHOTS_ENABLED="1"/' "$settings"
  grep -q '^AUTO_SCREENSHOTS_ENABLED="1"$' "$settings" || die "the setting is missing from $settings."
  chown "$SITE_USER:$SITE_USER" "$settings" && chmod 600 "$settings"
  systemctl restart teachers-games
  systemctl enable --now teachers-games-pictures.timer
  echo "Each round's result: journalctl -u teachers-games-pictures. Off again: setup-server.sh pictures off"
}

main() {
  local step="${1:-}"
  shift || true
  if [ "$step" = render ]; then
    render "$@"
    return
  fi
  if [ "$step" = check-short-links ]; then
    check_short_links "$@"
    return
  fi
  checks
  case "$step" in
    system) step_system ;;
    ssh) step_ssh ;;
    database) step_database ;;
    release) step_release "$@" ;;
    install) step_install ;;
    web) step_web "$@" ;;
    start) step_start ;;
    backups) step_backups ;;
    copy-key) step_copy_key "$@" ;;
    pictures) step_pictures "$@" ;;
    workers) step_workers "$@" ;;
    short-links) step_short_links "$@" ;;
    *) die "name a step: system, ssh, database, release, install, web, start, backups, copy-key, pictures, workers or short-links." ;;
  esac
}

main "$@"
