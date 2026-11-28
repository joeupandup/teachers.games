# ClassBoard Games Creator Portal — v3.2

> **Required preservation policy:** [DATA_PRESERVATION.md](docs/DATA_PRESERVATION.md) governs this runbook. Older dates, example paths, and prior passing checks are not authority for the live data source.
>
> **CURRENT INCIDENT HOLD — 14 September 2026:** Joe cannot sign in with his expected password and reports two missing uploads. Until reconciled, no further cutover, data migration, or administrator creation. Read-only investigation, preservation backups, and local fixes may continue.
>
> This is an existing portal: no fresh beta, empty reset, or assumed zero-game baseline. Independently verify effective live database/storage configuration against expected users and known uploads. Restore-test paired database and all-version file backups outside the hosting account; reconcile IDs, ownership, preserved password hashes, and file-hash manifests. Accept existing login and known games before source retirement or link/DNS cutover. Preserve and reconcile post-cutover writes before any rollback.

Backend installation: [start here](docs/BACKEND_START_HERE.md), then use the [installer checklist](docs/BACKEND_INSTALLER_CHECKLIST.md).

Account/profile update: [8 September 2026 release notes](docs/ACCOUNT_PROFILE_UPDATE_2026-09-08.md) (historical local verification; not live preservation acceptance).

Dynamic Flask launch candidate for `https://portal.classboardgames.com/`,
initially hosted by Spaceship/cPanel Passenger in Singapore.

**Current state:** the dedicated portal hostname is configured, but the incident
above blocks preservation acceptance and further migration/cutover. Resolve the
effective live data source and known uploads before proceeding through the
[backend installer checklist](docs/BACKEND_INSTALLER_CHECKLIST.md).
Terminal execution remains disabled. Earlier launch/readiness and Terminal
documents are historical technical references; their `/upload` hosting layouts
are superseded by the new backend guide.

The later browser-ready ZIP and HTTPS-dependency candidate is recorded in
[`docs/PACKAGE_UPLOAD_CANDIDATE.md`](docs/PACKAGE_UPLOAD_CANDIDATE.md).

## Supported launch workflow

1. A teacher registers and verifies their email.
2. They paste one HTML game, load an `.html` file, or upload a browser-ready
   ZIP containing exactly one HTML document named `index.html`, plus its
   relative non-HTML assets.
3. They save a draft, choose a licence, attest publishing rights, and publish
   immediately or submit for review according to `PUBLISH_MODE`.
4. The platform stores an immutable version, plays it in the restricted player,
   and exposes permitted download/remix actions.

The local creator-ecosystem candidate adds public HTTPS creation links alongside
these hosted workflows, plus creation types, learning objectives and personalised
creator spaces. See [the evolution contract](docs/CREATOR_ECOSYSTEM.md) and
[release verification](docs/CREATOR_ECOSYSTEM_RELEASE_2026-09-21.md).
It still does not execute source-project builds or server-side programming languages. The staging Terminal handoff opens an
existing game owned by the signed-in teacher; it does not make Terminal output
publishable.

## URLs

| Context | URL |
|---|---|
| Local Flask | `http://127.0.0.1:5050/` |
| Spaceship Passenger target | `https://portal.classboardgames.com/` |
| Liveness target | `https://portal.classboardgames.com/health` |
| Dependency readiness target | `https://portal.classboardgames.com/health/ready` |
| Isolated staging Portal target | `https://portal-staging.classboardgames.com` |
| Staging identity target | `https://portal-staging.classboardgames.com/.well-known/classboard-terminal-staging.json` |
| Optional isolated player | set through `PLAYER_BASE_URL` only after validation |

The local process and both new Passenger portals run at `/`. Production and
staging have separate dedicated hostnames. `BASE_PATH` remains blank. Explicit
legacy `/upload` configuration is accepted for migration compatibility; follow
the new backend guide for all new installations.

Security regression (isolated clone / CI-safe):

```bash
bash scripts/run-security-gauntlet.sh
```

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements-lock.txt
cp .env.example .env
```

Use these local-only choices in `.env`:

```dotenv
CBG_DEV=1
CBG_ENVIRONMENT=production
SECRET_KEY=replace-with-a-long-development-only-secret
BASE_PATH=
PUBLIC_BASE_URL=http://127.0.0.1:5050
PORTAL_ORIGIN=
TERMINAL_ORIGIN=
TERMINAL_LAUNCH_ENABLED=0
LAUNCH_HMAC_KEYRING=
LAUNCH_HMAC_ACTIVE_KID=
MAX_GAME_PACKAGE_BYTES=52428800
DATABASE_URL=
SESSION_COOKIE_SECURE=0
MAIL_ENABLED=0
```

Then run:

```bash
python run.py
```

Registration deliberately remains unavailable when SMTP is not configured.
For an end-to-end registration test, use a controlled SMTP test account rather
than weakening that production behavior.

## Tests

```bash
CBG_SKIP_DOTENV=1 PYTHONDONTWRITEBYTECODE=1 \
  python -B -m unittest discover -s tests -v
node --test tests/terminal-contract.test.mjs
python scripts/security_scan.py
PYTHONPYCACHEPREFIX=/tmp/portal-pycache \
  python -m compileall -q app scripts tests
git diff --check
```

Require zero failures/errors. Do not depend on a fixed test count: new release
gates may add suites without changing this command.

## Upload boundary

`MAX_GAME_PACKAGE_BYTES` is an immutable `50 * 1024 * 1024` byte boundary.
The server applies it to both standalone HTML and compressed browser-ready game
packages. Archive extraction is separately
bounded at 250 MiB, 5,000 files, 25 MiB per member, and a 100:1 compression
ratio. Browser labels and checks are advisory; server validation remains
authoritative.

## Isolated staging and Terminal integration

The staging integration is fail-closed and disabled by default. This candidate
also rejects `TERMINAL_LAUNCH_ENABLED=1` at startup until an authenticated
Terminal lifecycle reconciliation path is implemented in a later reviewed
release. It uses a
separate application directory, database, storage root, Flask secret, launch
HMAC keyring, and host-only `__Host-cbg_portal_staging` cookie. Production
launch remains disabled; the new production hostname is documented below.

See [`docs/STAGING_TERMINAL_INTEGRATION.md`](docs/STAGING_TERMINAL_INTEGRATION.md)
for the ordinary configuration, protected values, identity contract, launch
gate, verification procedure, and unresolved hosting blockers.

## Production essentials

- Passenger app root: private directory outside every domain document root
- application URL: dedicated production origin virtual host, path `/`
- startup file: `passenger_wsgi.py`
- entry point: `application`
- `BASE_PATH=` blank
- `PUBLIC_BASE_URL=https://portal.classboardgames.com`
- `CBG_ENVIRONMENT=production`
- `PORTAL_ORIGIN=https://portal.classboardgames.com`
- immutable `PORTAL_RELEASE` matching the deployed artifact
- `TERMINAL_ORIGIN=` and `TERMINAL_LAUNCH_ENABLED=0`
- `LAUNCH_HMAC_KEYRING=` and `LAUNCH_HMAC_ACTIVE_KID=`
- `MAX_GAME_PACKAGE_BYTES=52428800`
- strong, newly generated production `SECRET_KEY`
- MariaDB/MySQL `DATABASE_URL` recommended
- private, writable `STORAGE_ROOT` outside the public document root
- working SMTP required
- `SESSION_COOKIE_SECURE=1`
- `TRUST_PROXY=0` unless the immediate proxy is positively identified and
  allowlisted

Use cPanel's protected environment or a private `.env`; do not put secrets into
the shipped `upload/.htaccess`.

## Operations

- Installation and cutover: [`docs/BACKEND_INSTALLER_CHECKLIST.md`](docs/BACKEND_INSTALLER_CHECKLIST.md)
- Capacity, backups and recovery: [`docs/BACKEND_OPERATIONS.md`](docs/BACKEND_OPERATIONS.md)
- Account and infrastructure inventory: [`docs/BACKEND_WORKSHEET.md`](docs/BACKEND_WORKSHEET.md)
- Historical database schema reference: [`docs/DATABASE_V32.md`](docs/DATABASE_V32.md)
- Email: [`docs/EMAIL_SETUP.md`](docs/EMAIL_SETUP.md)
- Staging Terminal integration: [`docs/STAGING_TERMINAL_INTEGRATION.md`](docs/STAGING_TERMINAL_INTEGRATION.md)

Do not overwrite runtime storage during a code upgrade. The mandatory policy
requires a paired database/all-version storage backup, an off-account copy,
private restore verification, and accepted existing login/known games before
source retirement or cutover.

## Security remediation and regression gate

The complete workspace record is in the enclosing website's
`docs/security/SECURITY_REMEDIATION.md`; setup is in `docs/security/README.md`.
This Portal checkout has explicit CI scope via `scripts/run_security_tests.py`,
hashed application/audit dependencies, and real Chromium workflow checks via
`scripts/verify_player_browser.py`. The workspace gate also verifies the actual
deployable Worker and Engine; do not replace missing source with fixtures.
