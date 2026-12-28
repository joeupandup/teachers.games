# Teachers.games on its own VPS (D96)

**Status: rehearsed, not yet run on the VPS.** On 29 Nov 2026 the lead ran every step below, and the checks of step
4, on a throwaway Ubuntu 24.04 on the lead's Mac (Docker). It ran on arm64, because systemd cannot start services
under the Mac's x86_64 emulation, so the two lines that tie the script to x86_64 were set aside there, and certbot was
a stand-in that answers the same HTTP check with a self-signed certificate. The exact hashed install of the lock ran
on its own on x86_64 Ubuntu 24.04: all 26 pins, jieba built from its source. The rehearsal found three faults, now
fixed: the database grant, which the installer refused; the play page, which waited for a second database
connection; and `unzip`, which a fresh server may lack. It also moved the installer after the certificate (step 3).
A recorder of second connections over the whole test suite then found four more places that take a second
connection by design: merits, ratings, comments and comment reports each count their tries in a transaction of
their own. The service now gives the worker that spare connection (step 3, "The service").
What it could not show is under "Not known until the server is up".

This is the same clean, empty Teachers.games as in `02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md`, on a
VPS instead of cPanel. The differences:
- **nginx and gunicorn** take the place of LiteSpeed and Passenger.
- **MariaDB** runs on the same machine.
- **Upkeep is ours:** updates, the firewall and backups.

Everything else stays as that guide says: no content, two owner accounts, sign-up, mail and indexing off, every job
off. Each step is one command of `setup-server.sh`, run as root from the release's `02-TEACHERS/backend/portal`
folder.

## 0. The order and the addresses (the owner)

- **The order.** The RackNerd 4 GB KVM VPS (Black Friday 2026):
  - location **Los Angeles DC03**, the nearest of the deal's locations to Taiwan;
  - system **Ubuntu 24.04 64 Bit**, because it comes with Python 3.12, which the site is tested on.

  Keep the root password to yourself. RackNerd's terms allow user uploads on a VPS for legal content. It keeps no
  backups, and it deletes the data at once when a service ends.
- **The addresses** (the owner, 26 Nov: "can we do both?"; 27 Nov: the site's own address is teachersgames.org).
  - **The site lives at teachersgames.org.** A release serves exactly one address, written in
    `app/clean_instance.py`, and that is already teachersgames.org, so nothing in the code changes.
    `setup-server.sh web` refuses any other address for the site.
  - **teachers.games forwards every page there,** permanently and path for path: teachers.games/teachers/x opens
    teachersgames.org/teachers/x. It never reaches the site itself, so sign-in and the site's checks keep working at
    the one address.
  - **The teachers.games landing page goes away** once teachers.games points here; the owner's plan of 22 Nov (D87)
    had kept it. He chooses when, because he changes the DNS himself (step 3).

## 1. First login, with a key (the owner at the keyboard)

On the Mac, `ssh-copy-id root@SERVER_IP` (the owner types the root password), then `ssh root@SERVER_IP` must log in
without a password. Only then:

```sh
bash deploy/vps/setup-server.sh ssh
```

This turns password logins off. Keep that session open, and check that a second login with the key works before
closing it.

## 2. The release on the server

- **From the repository.** Once the `teachers.games` repository exists on GitHub, clone it on the server, for
  example into `/root/teachers-games`. A private repository needs a read-only deploy key for this server.
- **Until then, the host bundle.** Make it on the Mac with `python -B scripts/make_host_bundle.py --out <new folder>`,
  copy the zip up with `scp`, and unzip it. A fresh server may have no `unzip`: run
  `apt-get update && apt-get install -y unzip` first. The release is its `teachers-games` folder. It holds the VPS
  files too.

## 3. The steps, in order

```sh
cd <release>/02-TEACHERS/backend/portal
bash deploy/vps/setup-server.sh system      # packages, automatic security updates, firewall, swap, the site's user
bash deploy/vps/setup-server.sh database    # an empty teachers_tg_clean database and user; private credentials
bash deploy/vps/setup-server.sh release <release>
```

**Then the DNS (the owner, at the registrar),** for teachersgames.org and teachers.games:
- **A day ahead, lower each name's TTL,** for example to 300 seconds, so the change reaches everyone within
  minutes.
- **Point each one's A record at the server's IP.** If a name has an AAAA record, point it at the server's IPv6
  address or remove it. Otherwise some visitors, and Let's Encrypt's check, may still reach the old host.
- **Note each old record and its TTL first,** so that it can be put back, and keep every other record as it was,
  mail included.
- **`www`:** www.teachersgames.org stays without a record, and this server answers no `www` name. If
  www.teachers.games has a record today, it keeps showing the old page until the owner changes it.
- **Both now, or teachers.games later.** Let's Encrypt checks both names in the one `web` run below, so both must
  point here first. To keep the teachers.games page a while longer, run `web teachersgames.org` now and the command
  below later. The site stays on HTTPS during that second run.

```sh
# The site, and teachers.games forwarding to it, with one certificate for both.
# certbot asks for an e-mail address and for agreement to Let's Encrypt's terms: the owner answers.
bash deploy/vps/setup-server.sh web teachersgames.org teachers.games
# Only now, with the certificate issued and the Mac reaching this server at teachersgames.org (a 502 until
# "start" is fine; the old host's page is not): the two links the installer writes expire an hour later.
bash deploy/vps/setup-server.sh install    # the clean installer: the owner types the two accounts' e-mails and the posting name
bash deploy/vps/setup-server.sh start      # the service, then /health/ready on the machine itself
bash deploy/vps/setup-server.sh backups    # nightly backups, and one at once
```

**What each part does:**
- **The installer.** It writes `/srv/teachers-games/data/teachers.games.env` and `owner-setup-links.txt`, both private.
  Each link works once and expires an hour after the install, and it opens only at teachersgames.org with its
  certificate. That is why the installer runs after `web`: run before the DNS change, a slow DNS change could outlast
  the links. If a link runs out unused, nothing is installed again: see "If a set-up link ran out" below. A
  certificate proves only that Let's Encrypt sees the new address: check the Mac does too, with
  `curl -sI https://teachersgames.org` (nginx answers, 502 until `start`), before running the installer. Open the
  links privately with the owner as soon as `start` answers. Until `start`, the address answers 502 for a few minutes.
- **The service.** It runs gunicorn as the user `teachers`, with one worker, on `127.0.0.1:8000` only. It reads its
  settings from that file. Two lines let the portal's rate limits take the visitor's address from nginx on the same
  machine and from nowhere else: `TRUST_PROXY=1` and `TRUSTED_PROXY_IPS=127.0.0.1`. A third, `DB_MAX_OVERFLOW=1`,
  gives the worker one spare database connection over the file's 0: merits, ratings and comments count each try
  in a transaction of their own while the request holds its connection, and with no spare they waited for
  themselves.
- **nginx.**
  - It serves teachersgames.org over HTTPS, and redirects plain HTTP there.
  - teachers.games, over either, forwards to the same page at teachersgames.org.
  - It accepts the portal's full request size: 55,574,528 bytes, which is 50 MiB of game and 3 MiB of form.
  - It sends every request on unchanged, apart from the forwarding headers, and adds no headers of its own.
  - It answers no other name; `www` stays unmapped.

## 4. Checks, before the owner uses the links

Run the checks of the main guide's step 4:
- `curl -fsS https://teachersgames.org/health/ready` gives `"ok":true`;
- `robots.txt` says `Disallow: /`, and `X-Robots-Tag` is `noindex, nofollow`;
- the closed pages answer 404;
- the `__Host-cbg_teachers_clean` cookie is Secure, HttpOnly, SameSite=Lax, has Path=/ and no Domain.

Then three checks for the proxy, which Passenger did not need:

1. **The cookie is Secure.** This proves the portal sees HTTPS through nginx.
2. **Two visitors are counted apart.** Run a failed sign-in from the Mac and one from another network, for example a
   phone on mobile data. Then run
   `mariadb --defaults-extra-file=/srv/teachers-games/private/db-client.cnf -e "SELECT action, COUNT(DISTINCT subject_hash) FROM rate_limit_buckets GROUP BY action"`.
   The sign-in action shows three subjects: one for each address, and one for the name both tried.
3. **A made-up address is ignored.** Run one more failed sign-in from the Mac, sending
   `-H "X-Forwarded-For: 203.0.113.9"`. The count stays the same, because nginx replaces that header with the real
   address.

Also:
- once teachers.games points here, `curl -sI https://teachers.games/teachers/x` answers `301` with
  `location: https://teachersgames.org/teachers/x`, and so does `http://teachers.games/teachers/x`;
- `https://www.teachersgames.org` finds nothing;
- `ssh` with a password is refused;
- `ufw status` shows only SSH, 80 and 443.

At the owner's first large upload, note the time it takes, and the memory from `systemctl status teachers-games` and
`free -m`.

### If a set-up link ran out

This happened after the sitting of 29 Nov: both links ran out unused. The accounts stay as they are. Nothing is
installed again, and no database is emptied. From the release of 5 Dec on, every release has the tool for it.

1. Back up first: `systemctl start teachers-games-backup.service`, then check the newest backup's `SHA256SUMS`.
2. One account at a time, in a terminal (`ssh -t`): the tool refuses to write a link into a pipe or a file.
   Account 1 is `site_admin`, account 2 is `creator`.

   ```sh
   cd /srv/teachers-games/release/02-TEACHERS/backend/portal
   runuser -u teachers -- env CBG_ENV_FILE=/srv/teachers-games/data/teachers.games.env PYTHONDONTWRITEBYTECODE=1 \
     /srv/teachers-games/release/.venv/bin/python -B scripts/issue_password_link.py --account 1
   ```

3. The owner opens the link at once, in a private window, sets the password and signs in. The link works once and
   runs out after an hour. While it is live, the tool makes no second link for that account. Then account 2.
4. Remove the old links file: `shred -u /srv/teachers-games/data/owner-setup-links.txt`.

The tool shows the account's number, role and state, never its name or address. It writes one line to the audit
history.

## 5. Updates and new releases

- **System security updates** install themselves. When `/var/run/reboot-required` exists, reboot at a quiet hour.
- **A new release:** `setup-server.sh release <new release>`, then `systemctl restart teachers-games`. The site applies
  its own database migrations when it starts, under a MariaDB lock, as on Spaceship.
- **Going back:** point `/srv/teachers-games/release` at the previous folder in `/srv/teachers-games/releases`, then
  restart. A release that has migrated the database needs the database backup from before it.

## 6. Backups

- **On the server.** Every night at about 19:00 UTC (03:00 in Taiwan), `/srv/teachers-games/backups/<time>/` gets
  `database.sql.gz`, `data.tar.gz` and `SHA256SUMS`, and `short-links.map` once nginx has a list of old short links
  (section 9). Each is kept for 14 days. The data folder holds the site's secret key and settings, so a backup must
  stay as private as the server.
- **Daily on the PC.** Follow [the sitting page](DAILY-COPY.md). The PC keeps 30 verified copies.
- **Off the server** (RackNerd keeps no copy). From the Mac:
  `rsync -a root@SERVER_IP:/srv/teachers-games/backups/ ~/TeachersGamesBackups/`. These copies are not encrypted: keep
  that folder out of every cloud drive. The owner chooses where else copies go, and only encrypted ones go there. Not on
  Spaceship: its terms forbid keeping backups on the account.
- **Restoring,** as root, with a backup of this site's own. **Copy its folder first** to a place that only root can read,
  for example `/root/restore`. Step 1 makes one more backup, and each new backup clears away those in
  `/srv/teachers-games/backups` that are older than 14 days: the one you came for may be among them. Stand in the copy,
  and go on only if `sha256sum -c SHA256SUMS` passes. Tried on 12 Dec 2026 on the practice server, with made-up data, by
  these very lines:
  1. **Stop the service, and keep it off:** a restart of the server must not open a half-restored site. If automatic
     pictures are on, their worker goes off too, because it writes to the same database and folder
     (`systemctl disable --now teachers-games-pictures.timer`, then `systemctl stop teachers-games-pictures.service`).
     If a site still stands there, take one more backup of it: what was written since the last one is nowhere else. If
     that ends with an error, find out why first: step 2 drops the database as it stands.

     ```bash
     systemctl disable --now teachers-games
     systemctl start teachers-games-backup.service
     ```

  2. **The database,** emptied and loaded again. Its user and that user's rights stay.

     ```bash
     mariadb -e "DROP DATABASE teachers_tg_clean; CREATE DATABASE teachers_tg_clean CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
     zcat database.sql.gz | mariadb --defaults-extra-file=/srv/teachers-games/private/db-client.cnf
     ```

  3. **The data folder,** with its owner and modes. One that still stands there is moved aside first. Unpacked over it,
     files made after the backup would stay among the restored ones, and a game with a newer version among them could
     never take another.

     ```bash
     [ ! -e /srv/teachers-games/data ] || mv /srv/teachers-games/data "/srv/teachers-games/data.before-restore-$(date -u +%Y%m%dT%H%M%SZ)"
     tar -C /srv/teachers-games -xpzf data.tar.gz
     ```

  4. **Make the restored folder this machine's own.** Two lines in it belong to the place it came from. The marker in the
     storage folder holds the old folder's own number on the disk, and the site refuses to start while it differs ("The
     installed Teachers.games storage or database does not match"). The settings file holds the database password of the
     machine the backup was made on. These lines renew both and show neither. They change nothing that is right already:

     ```bash
     cd /srv/teachers-games/release/02-TEACHERS/backend/portal/scripts
     runuser -u teachers -- /srv/teachers-games/release/.venv/bin/python -B - <<'RENEW'
     import json, pathlib, re
     import install_mariadb
     base = pathlib.Path("/srv/teachers-games")
     storage, settings = base / "data/storage", base / "data/teachers.games.env"
     marker = storage / ".teachers-games-clean.json"
     record = json.loads(marker.read_text())
     record["inode"] = [storage.stat().st_dev, storage.stat().st_ino]
     own = json.loads((base / "private/db.json").read_text())
     line = "DATABASE_URL=" + json.dumps(install_mariadb.url(own))
     text, found = re.subn(r"(?m)^DATABASE_URL=.*$", lambda old: line, settings.read_text())
     assert found == 1, "the settings file must name one database"
     marker.write_text(json.dumps(record) + "\n")
     settings.write_text(text)
     print("renewed: the marker's number and the database line")
     RENEW
     ```

     Never do this to make the site take a storage folder that did not come from this site's own backup.
  5. **Start the service.** `/health/ready` answers, and a game opens. If the pictures' worker went off in step 1, it
     comes back now: `systemctl enable --now teachers-games-pictures.timer`.

     ```bash
     systemctl enable --now teachers-games
     ```

  **On another machine** the steps `system`, `ssh`, `database` and `release` come first, as in section 3, with the release
  that the lost server ran or a newer one. Bring the backup there from the Mac, into a folder that only root can read.
  The lines of 2, 3 and 4 above then take the place of `install`. After them come `web` (with every address that forwards
  to the site), `start`, `short-links <the backup's short-links.map>` if the backup holds one, `backups`, and `pictures`
  if they were on. nginx keeps the old short links itself, and `web` makes an empty list: without the step `short-links`
  every old `/g/` link and printed QR code answers 404, though the site is healthy. The database user keeps the password
  that the step `database` gave it: the nightly backup there uses the same one. Tried the same day on a second practice
  server that had never seen the site: from one backup and this guide, the teachers signed in, the games played and the
  old short links forwarded. Not tried: a real second server, with its DNS change and its real certificate.

### The first month

From the portal on the server, with permission to read the server logs, certificate and backups, run
`python3 -B deploy/vps/daily_look.py`. It checks the past day. For a weekly look give the last check time,
for example `python3 -B deploy/vps/daily_look.py --since 2026-12-12T19:00:00Z`. Use a UTC offset. The last
line and exit status agree. **All well.** means 0. **Look at** names what needs attention and returns 1.

The backup is due by 20:00 UTC and its PC receipt by 21:00 UTC. A visit alone proves no delivery.
A 72-hour gap in receipts also raises a warning. Check disk space below 5 GiB or 10% free and renew a
certificate with 14 whole days or less left. Check all new errors. Only the latest three times and categories
are shown. The report counts errors in the service journal and nginx logs, including rotated nginx logs,
and groups the five most frequent missing paths. User-chosen paths, query strings and raw messages stay
private. Counts cover the logs still retained. Use this read-only check daily in week one and weekly thereafter
only with the owner's agreement. A successful report never replaces a practice restore.

## 7. Undo

- **Before the DNS change** nothing is public. Stop with `systemctl disable --now teachers-games`.
- **After it:** put back both names' old records with their TTLs, then stop the service and remove
  `/etc/nginx/sites-enabled/teachers-games`.
- **Removing the server's data** needs the owner's approval, as in the main guide's step 5.

## 8. Automatic pictures of games (optional)

The owner, 27 Nov 2026: a game's picture is taken during play, not of its menu. The site works the same without this
step. A teacher can always add their own picture, and theirs always wins.

**First, the wording.** Run this step only once the upload page's wording for automatic pictures has the owner's
approval and is in the release. Today that page says the title screen becomes the picture, which this step makes
untrue.

```sh
bash deploy/vps/setup-server.sh pictures       # "pictures off" stops it again; pictures already made stay
```

**What the step does:**
- **Fonts** for every script a game may use: Latin, Cyrillic, Thai, Vietnamese, Mandarin, Japanese, Korean and emoji.
- **The browser:** Playwright's Chrome Headless Shell for the pinned Playwright (1.65.2), from Playwright's own
  download site, with the system libraries it needs. It lives in `/srv/teachers-games/browsers`.
- **Its sandbox:** Ubuntu 24.04 lets a program create user namespaces only under an AppArmor profile, and Chromium's
  sandbox needs them. One profile, `apparmor-teachers-games-chromium`, allows that for this browser alone.
- **A check first:** the browser is started once under exactly the worker's conditions (its user, limits and file
  protections, read from the worker's own unit file). It never runs without its sandbox: if the check fails, the
  step stops and pictures stay off.
- **The worker:** a round a minute after the last one ended (`teachers-games-pictures.timer`), as the site's user,
  with at most 1.5 GB of memory and two processors, one game at a time.

**How a picture is made:** the worker opens a new or changed game in its offline browser and starts it as a player
would. It presses Start, Play, Go or OK (in the site's ten languages), types a name where one is asked, waits out a
countdown, then takes its picture during play. A game it cannot start gets no automatic picture
(`AUTO_SCREENSHOT_MENU_PICTURES=0`).

**The network:** a published game may load files from other HTTPS sites, as it does in the player. The worker then
fetches them from this server, through a guard that refuses this server's own and private addresses. Drafts fetch
nothing.

**Check:** `journalctl -u teachers-games-pictures` shows each round's result, for example `{"saved": 1, ...}`. A new
game shows its picture within a few minutes.

## 9. More workers, more forwarding addresses, and the old portal's short links

- **Workers.** The site starts with one gunicorn worker. `setup-server.sh workers <n>` (1 to 8) writes
  `TEACHERS_WEB_WORKERS` into the private settings file and restarts the site; `workers 1` goes back. Every worker
  is its own process with its own database connections: one and one spare as installed, so `n` workers hold at
  most `2 x n` of MariaDB's connections. Choose the number with `scripts/evacuation/class_test.py`, at a quiet hour.
- **More forwarding addresses.** `setup-server.sh web <the site's address> <address> <address> ...` takes a list.
  Each one only forwards, path for path, to the site's own address, and the one certificate covers them all.
- **The old portal's short links (the evacuation).** nginx reads a list, `/etc/nginx/teachers-games-short-links.map`,
  that is empty until the move. `scripts/evacuation/forwarding.py` writes the list from the frozen copy, and
  `setup-server.sh short-links <file>` puts it in place: it refuses any line that is not one short link and one
  plain `/games/<slug>` path, keeps the list that was in place beside it, asks nginx before it reloads, and then
  asks nginx itself until a listed link forwards. A listed `/g/<code>` answers 302 to its game's page; any other
  goes to the site as before. To go back, the step prints the one line that restores the previous list.
- **The Game Well's own address, gamewell.teachers.games.** It does not forward: the same app serves the Game Well
  there. It has a certificate and an nginx file of its own, and one setting: `GAME-WELL-ADDRESS.md`.

The tools of the move itself are described in `scripts/evacuation/README.md`.

## Not known until the server is up

- **nginx 1.24 and the certificate:** that `nginx -t` accepts the config, and that the certificate is issued.
- **Adding teachers.games later:** that a second `web` run keeps the site on HTTPS while certbot adds the name. In the
  rehearsal, with the stand-in certbot, the site answered all 15 checks made during that run.
- **MariaDB 10.11:** in the rehearsal, the installer's first migration made 92 tables and the 2 status triggers, and a
  backup restored into a spare database gave the same.
- **The service's file protections** (`ProtectSystem=strict`): in the rehearsal the site started, both accounts set
  their passwords and signed in, and the creator posted a small made-up game that then played. A large upload was not
  tried.
- **Uploads:** their timing and memory. A small game took a quarter of a second in the rehearsal. The number of workers
  comes from the class test (section 9); look at the server's memory once more after the owner's first large upload.
- **What the rehearsal could not show:** the real certificate; the x86_64 build of anything but the packages; the
  2 GB swap file (the stand-in already had swap); the firewall against the outside world.
- **The picture worker's browser:** that Chrome Headless Shell starts with its sandbox under the AppArmor profile, and
  its timing and memory on four processors without a graphics card. On the lead's Mac most games took 8 to 25
  seconds, and a heavy 3D game about 70. If the step's browser check fails, look first at `NoNewPrivileges` in
  `teachers-games-pictures.service`, which can keep the AppArmor profile from attaching (not verified here).
  Dropping it for this one unit is acceptable. Turning the browser's sandbox off never is.
- **Speed:** from the lead's Mac in Taiwan, RackNerd's Los Angeles test address answered in about 148 ms (29 Nov
  2026), so a new visitor's first page starts arriving after about a third of a second. The VPS itself is
  measured once it is up.
- **The packages: jieba** is published only as source, so the server builds it from its pinned source.
  - The main lock's Linux wheel check (`scripts/verify_linux_lock.py`) has failed on it since commit `9692a55`.
  - For the same reason, the main guide's install from pre-checked packages (`--no-index --find-links`) cannot
    install it.
