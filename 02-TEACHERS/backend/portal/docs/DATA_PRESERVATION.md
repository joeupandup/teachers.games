# Mandatory preservation of accounts and uploaded games

> **Companion standing rule — 22 September 2026:** Classboard changes must ALWAYS
> leave Wellesley and every current/future school site unchanged. They are
> separate change/deployment scopes even on shared source or hosting. Read the
> [site isolation playbook](../../../../docs/SITE_ISOLATION_PLAYBOOK.md).
> This adds site boundaries; every preservation gate below remains in force.

Owner's standing instruction, recorded 2026-09-14: users must not lose their
accounts or uploaded games because of a deployment, migration, cleanup or rollback.
This policy is required for every operator and agent working on this portal.
It applies to manual cPanel/FileZilla/terminal changes as well as scripted changes.
Historical runbooks, launch dates, release archives and convenience scripts do not
override it. A general request to deploy, fix or take over the project does not
authorize deleting data or starting over with an empty database.

## Current status — 21 September 2026

### Publishing decision — 22 September 2026

The owner explicitly removed pre-publication review and instructed that games
be playable immediately, with takedowns afterward if needed. Use
`PUBLISH_MODE=immediate` and publish the existing `pending_review` queue. This
authorization covers every pending game, independently of whether @SpringFairy
is Sabrina; that identity is not a prerequisite for this publication action.
Keep intentional drafts, previous takedowns and quarantined content private.
Preserve original game files, versions, ownership, credentials and audit history.
The publishing decision does not authorize deleting data-preservation safeguards.

### Original games must remain unaltered

The owner explicitly clarified: "never alter any original games" and "Only tell
the truth about them." Diagnose the actual uploaded content. Do not add missing
sound or other features, rebuild a game, or prepare/publish a modified copy or new
version as a workaround for a platform complaint. Use separate synthetic fixtures
to test the platform; keep all original game code and assets unchanged.

Taipei Dash's original upload contains no audio code or sound files. Its live
download matches the preserved original. The owner also reports no sound in the
original canvas. An agent-created sound-added preview was rejected and withdrawn;
it was never published and must not be deployed. The live game remains original.

### Reconciled production data

Both reported games are now live at `https://portal.classboardgames.com/` under
the existing production Joe teacher account. The owner explicitly deferred
saved-password acceptance and instructed deployment with games retained. No
password was reset or replaced. Password-based sign-in remains unverified; a
working existing browser session is not proof of password recovery.

The source and production stores were independently identified, captured with
complete storage, copied off-host, restored, and compared in full. A separate
insert-only reconciliation was rehearsed with rollback and applied under a
writer freeze. Existing production rows, credentials, roles and storage were
preserved. Source Joe was matched to production Joe by normalized email; the
original source account and its distinct credential hash remain in the retained
source and backups. Other source accounts retained their original credentials
and roles. Both games retain their original IDs, versions and exact file bytes.

Live browser checks exercised both games, both owner edit pages and Joe's teacher
permission boundary. Both public HTML and ZIP downloads match original uploads.
Staging and all five serving aliases now redirect to production; its original
database and storage remain intact. The reviewed reconciliation is complete and
must not be rerun. See `RELEASE_2026-09-21.md` and the private deployment record
for evidence, the final code release and retention/rollback instructions.

All preservation requirements below continue to apply. Never restore an older
snapshot over new production activity. The historical login incident remains
open only for password acceptance/recovery, which requires owner participation.

## Historical HOLD — account/data discrepancy recorded 14–15 September

Joe reports that the expected password fails and two previously uploaded games
are missing: **Taipei Dash** and a basic colour-display game whose exact title
is unknown. The selected migration snapshot contained one Joe account, zero
games and zero game versions. Copy/readback checks proved that the target matched
that selected snapshot; they did **not** prove it was the correct current source.
Deletion and recovery have not been established. No separate administrator was
created. Joe must remain a teacher.

The owner has confirmed these games were uploaded through
**portal-staging.classboardgames.com**. Investigate that service's effective
database, accounts, storage and backups first. The selected old main-site
`/upload` snapshot does not establish staging's contents. Separate account stores
could explain the login discrepancy. Read-only inspection on 15 September 2026
verified the actual staging worker uses MariaDB `qcaivmydmu_portal_staging` and
`/home/qcaivmydmu/staging-private/storage`. It contains four accounts and both
reported games, owned by staging Joe (ID 4). Production contains teacher joe
(ID 1) and zero games; the two Joe records have matching normalized email
fingerprints. An exact original Taipei Dash HTML copy has been recovered locally;
full paired backup, restoration and account reconciliation remain unverified.
A staging hostname, test setting or older "synthetic only"
runbook never makes real user content disposable. These preservation requirements
apply equally to user data in staging, production and retained older services.
Any later transfer must reconcile account identity and conflicting IDs/ownership
across both stores; never overwrite an account solely because usernames match.

Latest owner instruction: recover **Taipei Dash** and make the existing saved
**Joe** credentials work on the new portal, keeping Joe a teacher. This authorizes
the targeted reconciliation once the actual source, account identity, conflicts,
backups and preservation checks are established; no repeated generic permission
is required. Preserve the existing staging password hash and verify compatibility
rather than replacing the password. The owner subsequently reported that the saved
password also fails on staging. Copying that hash cannot be presented as a login
repair; investigate the failure and obtain specific owner direction for any
credential recovery after preserving the baseline. An existing authenticated
browser session is not proof of successful password verification.
The owner no longer requires the colour game
to be transferred. Retain it in staging and backups: this is not deletion consent.
The owner reports games still visible on staging; the supplied screenshot shows
two hosted games, one creator and eight plays, without titles or account details.

Until reconciled, do not rerun migration, create a replacement/admin account,
reset Joe, overwrite storage, repoint the database, move traffic again or retire
another source. Read-only diagnosis, consistent backups, local code/doc repairs
and isolated rehearsals can continue. Use the confirmed staging upload URL and
known game identities to verify effective service configuration. Do not treat an
unavailable tool/session or a user not replying as evidence that data is absent.

The one-user/zero-game `scripts/migrate_sqlite_mariadb.py` utility is retired for
writes. Its current CLI and direct migration entry reject apply requests. Older
copies in immutable artifacts or on the server remain historical evidence and
must not be executed for writes. A reviewed replacement must satisfy this policy
and handle actual existing games; do not remove the block or add a bypass flag.

## 1. Establish the authoritative current source

Before selecting a database, storage directory or snapshot, record:

- The actual live domain/mount, hosting account, application root, release and
  running service configuration. Distinguish production, staging, old mounts,
  local development and reference copies. Inventory plausible alternate sources.
- The environment file actually loaded, process/selector overrides and their
  precedence. Inspect `CBG_ENV_FILE`, dotenv loading options, `DATABASE_URL`,
  `DATABASE_PATH`, `STORAGE_ROOT`, storage backend and `LEGACY_STORAGE_ROOTS`.
  A source tree's default or a saved `.htaccess` alone is insufficient.
- The effective connection identity: resolved SQLite database path or MariaDB
  server/database and restricted principal, plus schema version. Verify the
  connection used by the service without printing credentials or adding a public
  diagnostic endpoint. Do not import a startup factory that seeds/migrates data
  merely to inspect configuration.
- The effective storage/object locations for original uploads, game versions,
  playable files, thumbnails, source packages and other user assets, including
  configured legacy locations. A database without its corresponding files is
  not a complete source.

Independently corroborate the selected source with known production content:
existing account identities, known uploaded game IDs/titles/owners and URLs,
the live dashboard/catalogue or a verified previous production inventory. The
same candidate snapshot cannot be its own independent evidence. Reconcile all
owner reports of missing uploads. Ask for missing facts before dependent changes.
Do not invent expected counts or mark an empty result as a fresh installation.

## 2. Preserve a complete, restorable baseline

Record a timestamped private inventory before any data/configuration changes:

- All durable table counts and stable IDs, relationships, owners, statuses,
  current-version pointers, every version, licences/categories and audit history.
- Account IDs, authentication-hash equality, roles, verification/status and auth
  version. Compare sensitive values privately; never print password hashes or
  credentials. Do not silently drop users because they look like demo accounts.
- Every referenced game/source/asset file with relative path, byte count and
  SHA-256 (or equivalent independently verified object checksum), plus orphaned
  files for investigation. Check actual bytes, not only names, ETags or counts.
- Known existing games and accounts that must be exercised after restoration.
  Matching totals cannot detect one missing game replaced by another.

Use supported consistent database snapshots. For SQLite, preserve committed WAL
data with the online backup API or an established writer freeze; do not copy the
base file alone during writes or assume `immutable=1` can read live WAL state.
Pair the database with complete storage from a coordinated consistent point.

Keep backups private and outside every document root, with a separately protected
copy outside the hosting account. Verify the copy's checksums. Restore the database
and storage together into an isolated location, check database integrity and
relationships, and open/download known existing games. A successful export, file
hash, zero-error command or same-account copy is not a restore rehearsal.

Record the backup time, retention, recovery point and demonstrated restore result.
Maintain scheduled backups and restoration checks as an operational requirement;
configure any scheduling separately within the owner's authorization. Do not claim
they are running merely because this document requires them.

## 3. Keep releases independent of user data

Routine code updates retain the existing verified database and storage pointers.
Transfer only allowlisted application code to a separate release directory.
Exclude `.env`, live secrets, database files, `storage/`, uploads, backups and
fixtures from code archives. Never mirror/delete-sync a release across user data.

No implicit `DROP`, `TRUNCATE`, table replacement, destructive reseed, demo cleanup,
account recreation, password reset or data-folder replacement is part of deploy.
Do not switch to a newly created empty database because the application starts
successfully there. Do not resolve a count discrepancy by deleting extra records.
Keep originals intact and investigate unexpected additions as well as omissions.

A necessary destructive operation needs the exact affected records/files, a
specific recovery plan, and the owner's explicit authorization for that operation.
Approval of hosting access, a code deployment or creation of a dedicated database
does not provide that authorization. Routine reversible work that meets these
requirements does not need repeated generic permission requests.

## 4. Rehearse migration and prove preservation

Rehearse against the verified complete baseline in isolation before production
changes. Review transformations explicitly: every durable source row and file must
be represented, with any intended change separately explained and authorized.
Pin input identity, schema and inventories; refuse drift or unsupported content.

Verify full source/target ID sets, ownership, all versions, current pointers,
statuses, relationships, account fields and actual file checksums. Row counts are
necessary but insufficient. Do not infer success from an empty target, a matching
hash of the chosen input, schema validation, test fixtures or a healthy homepage.

Use existing account credentials through an authorized login to the restored or
isolated candidate. Confirm known existing private/published games can be found,
opened, played (including sound after interaction), edited as permitted and
downloaded with preserved bytes. Do not reset the password to conceal a failed
preservation check. Verify role boundaries and retained administrator identities.
Synthetic new games supplement these checks; they cannot replace existing content.

## 5. Cut over without losing concurrent writes

Prepare and verify the candidate while the current system remains recoverable.
Define a short writer freeze or a proven change-capture/reconciliation method.
Include application workers, background jobs, APIs, uploads and administrative
writes. Reconcile the final source with the rehearsal baseline; if it changed,
refresh/rehearse the affected transfer rather than ignoring the differences.

Only after the preservation, restoration and existing-user/game checks pass may
database/storage pointers, Passenger startup, DNS, redirects or homepage links
move to the candidate. A health check alone is never a cutover gate. Avoid two
independent writable portals. Perform immediate live existing-account/game checks
and keep the old source recoverable for the documented retention period.

## 6. Roll back without discarding new activity

Before rollback, stop/reconcile candidate writes and take a consistent candidate
database + storage snapshot. Inventory every account, upload, edit and version
created since cutover. Use compatible code rollback against retained data when
possible; otherwise review and reconcile those changes before restoring older
data. Do not blindly reconnect an older snapshot or restart the old app while a
new app still accepts independent writes. Preserve both sides if uncertain.

## 7. Hard stop conditions and evidence

Stop dependent migration/cutover/source-retirement work when any of these occurs:

- The effective production database/storage identity is unknown or contradictory.
- A user reports content that the selected source does not contain, including the
  current two-game report. Unexpected zero or fewer records is never accepted.
- Any durable ID, owner, account field, version, relationship, referenced file or
  checksum cannot be reconciled; an existing account cannot log in or game cannot
  play/download; a backup/restore check fails or is untested.
- Writers or post-cutover changes cannot be accounted for; required hosting/tool
  access is unavailable; the only evidence comes from local demo/test data.

Record which gate failed and preserve the evidence. Do not suppress an error,
remove a guard, invent evidence, downgrade the expected data, use an older script
or seek a different route merely to obtain a green result.

For each release, keep a private evidence record with: source identity and effective
configuration; independent expected content; source inventory; backup locations
and verified restoration; candidate release/schema; full row/file comparison;
existing-account/game acceptance; write-freeze/reconciliation evidence; cutover
checks; rollback/retention plan; unresolved discrepancies. Put only nonsecret
summaries and references in the repository or handoff. A reviewer must be able to
trace each assertion to its observation, not a checklist tick or operator guess.

Do not mark the incident resolved or the migration accepted until existing users
and their expected content are reconciled. State what remains unverified. These
rules and the retired-script guard reduce risk; documentation cannot guarantee
zero future failures or remotely disable already copied tools. The current
missing-game/login incident still requires investigation and recovery evidence.

## Verification of the safeguards

`tests/test_sqlite_mariadb_migration.py` must prove that write/resume requests are
rejected before source/credential reads or target access, including direct Python
calls. The retired helper must have no remaining executable write branch and no
force flag or environment override.

Startup preservation regressions must prove that existing accounts, demo-shaped
games, every version and source/asset bytes survive unmarked and repeated startup.
Usernames/titles/slugs alone must never authorize automatic deletion. Keep the
legacy cleanup marker only for compatibility with older code; it is not evidence
that user content should be removed.

The Portal CI runner discovers `tests/test_*.py` through unittest discovery. Run
the focused regressions after editing these safeguards, then the Portal scope for
startup changes:

```sh
python -B scripts/run_security_tests.py --scope portal --summary /ABSOLUTE/PRIVATE/portal-test-summary.json
```

Passing local tests verifies these code paths, not live data recovery or deployment
authorization. Keep historical artifacts unchanged and disclose whether the new
safeguards have actually reached the running server.
