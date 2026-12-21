# Install Teachers.games clean

The owner's master plan of 22 Nov (decisions D85 to D87) puts Teachers.games on **`https://teachersgames.org` first**, with two owner accounts and no content at all. "Do not deploy the new platform to teachers.games yet": the domain teachers.games and its landing page are another domain and are left exactly as they are. The owner posts by hand after the install. The site's own player serves the games' files from the same address. Lessons (the Knowledge Chips) and the Game Party belong to ClassboardGames.com and are closed here. Leave `www.teachersgames.org` unmapped. If a request for that name reaches the Python app, it returns 400 without setting a session cookie. Keep the current landing page ready to restore until the owner signs off.

**On a VPS of its own (D96, 26 Nov):** follow `02-TEACHERS/backend/portal/deploy/vps/INSTALL-ON-A-VPS.md`. It builds on this guide: same clean install, same checks, with nginx and gunicorn in place of LiteSpeed and Passenger.

## 1. Pick the account and record the starting state

**Do.** With the owner signed in, identify the existing landing page of teachersgames.org in cPanel Domains. Record the current apex DNS records, TTL, TLS and document-root mapping for **teachersgames.org**. Copy the landing files, including any hidden configuration the landing page uses, to an account-private folder marked with the date. Keep the original document root available for a single rebind. Keep the copy out of every web root and verify it has the same files and hashes as the landing page.

| Hosting choice | What to do |
| --- | --- |
| Main account | Keep the DNS of teachersgames.org where it is. Make a distinct application directory, document root and data directory. The account has 20 entry processes shared by four existing Python apps. Ask the host for a one-worker Passenger cap for this app and an idle timeout. Its generated settings allow one pooled MariaDB connection per Python process and zero extra connections. Start with one owner session and a single large upload at a time. Watch entry processes, resident memory and I/O in **Resource Usage** before allowing concurrent traffic. |
| Second account | First verify account ownership, domain/Python support, TLS issuance, limits, database access, package architecture and file ownership there. Set up this app and an empty web root in that account. When ready, change only the apex web address of teachersgames.org to that account's web endpoint. Preserve existing non-web records and the recorded TTL. If the new host gives an IPv6 address, compare and change only the apex web AAAA record of teachersgames.org as well. Keep the original landing live at the old account for DNS rollback. |

**Check.** Compare the root of teachersgames.org to its landing copy. Check the main or second account's options, including whether a named domain can be pointed at an isolated Python app. Read the resource limits before selecting it.

**Undo.** Up to the cutover, leave the original mapping in place. After cutover, rebind teachersgames.org to its recorded landing root in the main account or restore its recorded apex web records in DNS for the second account. Check for the original landing over HTTPS once the recorded TTL has passed.

**Boundary.** This step is scoped to the domain teachersgames.org. Keep every other domain's mappings, DNS and files as they were, teachers.games among them.

## 2. Create the isolated app, data and MariaDB database

**Do.** In **Manage My Databases**, create one empty MariaDB database and one localhost user. Both full names, including the cPanel account prefix, must end in `_tg_clean`. Grant the user rights only to this database. The installer checks the account and the scope of its grants. Use an owner-only JSON connection file outside the data and web roots with fields `database`, `user` and `password`. Set mode 0600 with File Manager or `chmod 600 "$TG_DB_JSON"`. The value here is the MariaDB credential. The installer receives the two owner account addresses privately from its terminal prompt.

Choose canonical absolute paths outside every existing site. The examples use variables for paths chosen by the operator.

| Name | Purpose |
| --- | --- |
| `TG_APP` | Portal application root, containing `passenger_teachers_wsgi.py` |
| `TG_DATA` | Empty owned mode-0700 data directory, outside the application source and every web root |
| `TG_DOCROOT` | New web-facing root for this domain's Passenger mapping |
| `TG_DB` | Full name of the new MariaDB database |
| `TG_DB_JSON` | Private database connection file for the install command |
| `TG_DB_CLIENT` | Private MariaDB client option file for operator checks, mode 0600, set to the same database and user |

**What is uploaded** is one zip made on the Mac by `python -B scripts/make_host_bundle.py --out <new folder>` (from `02-TEACHERS/backend/portal`, on a committed checkout that has the asset files): the portal's code without its tests, the 512 asset files kept outside git, the contract schemas, this guide, `MANIFEST.sha256` and `RELEASE.json` with the commit. It holds no settings, no key, no data and no content. Unpack it into a private folder; `TG_APP` is its `teachers-games/02-TEACHERS/backend/portal`. The lead proved on 22 Nov that the unpacked bundle starts by itself and serves every page and static file (992 files, 35 MB, zip 24.8 MB at `ee796dd`).

In **Setup Python App**, provision CPython **3.12** for the new app only. Select `passenger_teachers_wsgi.py` with entry point `application`. This entry point refuses legacy and demo settings before starting the application. Install the hash-locked packages into this app's Linux virtual environment. Keep source-relative `03-SHARED/contracts` files and the release-delivered portal assets available alongside the app release. Verify the Linux x86_64 package graph with `python3.12 scripts/verify_linux_lock.py --output "$TG_WHEELS"` on the approved setup machine. Install the verified artifacts in the host's new environment with `python -m pip install --no-index --find-links "$TG_WHEELS" --require-hashes -r requirements-lock.txt`. Use a fresh private wheel directory and verify the host architecture matches. Keep the application stopped or its domain mapping on the landing page while preparing it.

**Check.** `mariadb --defaults-extra-file="$TG_DB_CLIENT" -e 'SELECT VERSION(), DATABASE(), CURRENT_USER(); SHOW GRANTS FOR CURRENT_USER; SHOW FULL TABLES;'` must show the new database and user, grants scoped to that database, and no tables or views. The installer also checks for events, routines and triggers. Check the app's Python version and installed package versions against the lock.

**Undo.** Remove this unstarted Python app, its virtual environment and its dedicated empty database and user if abandoning setup.

**Boundary.** The installer refuses database names outside the dedicated suffix and accepts only a private storage root bound to this installation. Stay inside the new app, user and paths when changing settings.

## 3. Run the clean install and the first migration

**Do.** From `TG_APP`, activate only the new app's Python environment. Run the installer when the owner will be available to use both links within an hour.

```sh
python -B scripts/install_clean.py --root "$TG_DATA" --database "$TG_DB" \
  --mariadb-credentials "$TG_DB_JSON"
```

Enter the two owner addresses at the no-echo prompts and ask the owner for the creator's posting name. The installer requires a name and supplies no default. Sign-in usernames are `site_admin` and `creator`. Use the printed paths to locate `teachers.games.env` and `owner-setup-links.txt`. Each is mode 0600. Leave them outside the web root. Open the links privately with the owner. The link contains a browser fragment, so it does not appear in an HTTP URL sent to the server. Run the command again against a completed installation only to confirm it reports completion. It does not issue replacement links. **If a link runs out unused, do not install again.** From the release of 5 Dec 2026 on, `scripts/issue_password_link.py` gives one account a fresh link, good for one hour and shown only in the terminal. Run it from `TG_APP` in a terminal, one account at a time (account 1 is `site_admin`, account 2 is `creator`): `CBG_ENV_FILE="$TG_DATA/teachers.games.env" python -B scripts/issue_password_link.py --account 1`. On a VPS, follow "If a set-up link ran out" in `deploy/vps/INSTALL-ON-A-VPS.md`.

The script writes the settings. In this new Python app's **Environment variables**, set just `CBG_ENV_FILE` to the absolute path of `teachers.games.env`. Clear inherited app-specific settings for this app. In particular, remove any bootstrap credentials, publication-control or publisher settings, legacy storage, alternate player, Terminal and screenshot service configuration. Leave mail, sign-up and indexing off.

| Generated settings | First-start values |
| --- | --- |
| `CBG_ENVIRONMENT`, `CBG_DEV`, `PUBLIC_BASE_URL`, `PORTAL_ORIGIN` | `clean`, `0`, and exact `https://teachersgames.org` for both origins |
| `TEACHERS_CLEAN_ROOT`, `STORAGE_ROOT`, `DATABASE_URL`, `DATABASE_PATH` | Private data root, its `storage` directory, dedicated localhost MariaDB locator, and an unused SQLite path inside the data root |
| `SECRET_KEY` | Random instance-specific session secret, generated privately |
| `SESSION_COOKIE_SECURE`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `1`, `1`, `0` |
| `TEACHERS_SIGNUP_OPEN`, `TEACHERS_SEARCH_INDEX`, `MAIL_ENABLED`, `AUTO_SCREENSHOTS_ENABLED` | `0`, `0`, `0`, `0` |
| `TEACHERS_LESSONS_OPEN`, `TEACHERS_LESSON_LIBRARY_OPEN`, `TEACHERS_GAME_PARTY_OPEN` | `1`, `0`, `0`: a teacher can build a lesson here with the same maker as ClassboardGames.com (decision D90). The library of ready-made and listed lessons, sending a lesson to a board, sharing one, and the Game Party stay closed (D87, D90): their pages answer 404 and no menu leads to them. The library opens only where lessons are open |
| Board work | No publication settings, play origin, job, catalogue or release directories |

**Check.** MariaDB DDL can commit partway through a failed migration. On the new schema, run `mariadb --defaults-extra-file="$TG_DB_CLIENT" -e 'SELECT version,name FROM schema_migrations ORDER BY version; SELECT COUNT(*) FROM users; SELECT COUNT(*) FROM games; SELECT COUNT(*) FROM game_cartridges;'`. Look for all migrations through `27 lesson_voice`, including `22 publication`, exactly two users and zero games (the table of the old lesson chips is empty and stays unused). Look for fixed licences and categories. Watch the actual MariaDB text indexes, status triggers, isolation and advisory-lock results. The driver-formatting tests and SQLite rehearsal cannot certify these.

**Undo.** If a migration fails, stop this app and keep its private error and migration number for the lead. Leave the landing mapping in place. Check the MariaDB version and schema against that failure. Retry with a new private directory and a genuinely empty dedicated schema after agreement on the fix. Do not rerun into a partially migrated schema or clear an existing schema by name alone.

**Boundary.** The command checks the named local MariaDB account and empty schema before DDL, then binds the clean identity to its own database and storage. Use the dedicated client option file for every database check.

## 4. Serve Teachers.games and walk it

**Do.** Start only the new Python app and bind it to the HTTPS root of teachersgames.org. Confirm TLS for the apex and that Passenger receives the original apex Host and HTTPS WSGI scheme. Configure the host's HTTP-to-HTTPS redirect before the request reaches Python. In the separate account, make the recorded apex web DNS change after the app and TLS plan are ready. Keep the main account landing available for rollback. Leave `www.teachersgames.org` unconfigured and do not add a forwarding rule. In LiteSpeed and any proxy in front of it, let the portal receive its full **53 MiB (55,574,528 bytes)** multipart body envelope. The package limit itself is **50 MiB**. Confirm the host allows the complete upload plus synchronous validation; the loopback walk is in [the clean-start report](CLEAN-START-STATUS.md). Confirm idle and total request timeouts separately. Leave application jobs off, including publisher, verification, play-origin maintenance and screenshot jobs.

**Check.** `curl -fsS https://teachersgames.org/health/ready` must return `"ok":true` and true database, schema and storage checks. Run `curl -fsS https://teachersgames.org/robots.txt` and check `Disallow: /`. Check the response header `X-Robots-Tag: noindex, nofollow` and a 404 for the sitemap, the board endpoints, `/library` and `/class-cup`. The lesson maker, `/make-a-lesson`, is open (D90). Verify the session cookie is `__Host-cbg_teachers_clean`, Secure, HttpOnly, SameSite=Lax, Path=/, and has no Domain. Verify both accounts open their own setup links, set their passwords and sign in. Check that the admin can administer the portal, the creator can upload normally, and local play works. Review upload timing and Resource Usage with the owner before opening sign-up or indexing. Mail is unnecessary for these two existing accounts, game upload, curricula and Playlists. Verification, password reset by e-mail and notification delivery require a configured sender. Opening sign-up requires verified mail settings.

**Undo.** Stop only this new Python app. Restore the recorded landing root or the apex web records of teachersgames.org as described in step 1. When the owner has used both links, remove the private link file. Remove the installer-only credential artifact when the operator no longer needs it. Keep the live app's private settings.

**Boundary.** All checks target teachersgames.org or its named database. The local player uses this origin. Leave the old portal, all other sites and their host settings alone.

## 5. Removing the clean installation

**Do.** Restore the landing first. Stop this Python app and remove its domain mapping and jobs, if any were added. If the owner has created content, agree on preservation and export before removing it. With the owner's approval, remove this app and venv, this private root, the `_tg_clean` database and its user. Remove any private credentials for that account and only assets identified as belonging to this installation.

**Check.** The landing answers HTTPS. The cPanel app list, jobs, database users and filesystem show the new instance has gone. Verify the other applications' own mappings have not changed from the recorded start.

**Undo.** Before deleting content, keeping the stopped app and its private data allows the owner to resume this instance. After deletion, recovery depends on a tested private backup of this installation. The installer does not reuse a production database to recover it.

**Boundary.** Use the recorded names of this instance for each removal. Its application, database, user, domain mapping and paths are independent.

## Needs the hosting

- Run the first migration and readiness check against the real MariaDB version. Check text indexes, status triggers, lock acquisition and isolation.
- Check the LiteSpeed and proxy upload limits before opening the site. Record status, total elapsed time, peak worker memory and entry process use when the owner makes his own first large upload.
- Verify actual TLS, cookie attributes, error-page handling, response headers and the one-step landing restore in the selected account.
- Configure and test mail for this account only if the owner chooses a sender and asks for it.

## Not known until the host is read

- Account choice, the current apex DNS of teachersgames.org, TTL and document-root pairing, and the second account's host endpoint if selected.
- Actual MariaDB version, storage engine and grant syntax on the new account.
- The available CPython 3.12 build, Linux architecture, and whether the installed crypto backend supports Ed25519 for any future lesson seals.
- Per-app worker limits, account entry processes on the selected plan, memory, CPU, I/O, disk and inode quotas.
- Web/proxy body ceilings, read and total request deadlines, upload buffering, and whether cPanel exposes per-app overrides.
