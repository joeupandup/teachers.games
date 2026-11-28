> ClassBoard 2.1 role split: follow [root AGENTS.md](../../../AGENTS.md) and [CLAUDE.md](../../../CLAUDE.md). Claude works locally only; Codex owns Git pushes and GitHub Releases. Live hosting requires explicit owner go-ahead.

# Classboard creator portal: site isolation and data preservation

## Hosting browser

Owner update, 5 November 2026: all agent logins and browser work use **Google Chrome**, including Spaceship and hosting control panels. Brave is reserved for the owner; do not operate its tabs.

## Mandatory separation from school sites

Owner direction, 22 September 2026: **Classboard Games changes must ALWAYS
leave Wellesley unchanged.** Wellesley is a separate demo, not part of the
Classboard Games website. Every present/future school site and school subdomain
is a separate change and deployment scope, even on shared source or hosting.

This directory is the Classboard creator portal at `portal.classboardgames.com`.
It is not the Wellesley demo portal. Do not include Wellesley or another school
in a creator-portal translation, fix, configuration change or deployment unless
the owner explicitly names that school and the intended work. Keep school
pages, styling, locale state, assets, games, data, accounts, routing and deployed
behavior unchanged. Shared code, cookies, middleware and release machinery must
not transmit Classboard changes into school sites. Classboard release payloads
must exclude school files and hosts.

Read the enclosing
[site isolation playbook](../../../docs/SITE_ISOLATION_PLAYBOOK.md), and carry
this rule into every handoff. If a shared change cannot preserve school behavior,
stop that dependent change and continue independent work. A standalone copy of
this portal must retain this rule even if the enclosing playbook is unavailable.

## Original games and data preservation

Owner clarification, 21 September 2026: never alter original games. Report what
they actually contain and do. Do not add sounds/features, rebuild a game or
prepare/publish an edited copy or new version to resolve a platform support
report. Test platform behavior with separate synthetic fixtures. Taipei Dash's
original contains no audio; the proposed sound-added copy was rejected and must
not be published.

Read `docs/DATA_PRESERVATION.md` first for any deployment, database/storage change,
account repair, cleanup or rollback. It is the owner's standing instruction and
the mandatory prerequisite to the historical deployment runbooks in this repo.

- Identify the running service's effective environment, database and storage.
  Verify `CBG_ENV_FILE`, `DATABASE_URL`, `DATABASE_PATH`, `STORAGE_ROOT` and legacy
  roots with their real precedence; never select a source by pathname alone.
- Reconcile the source with known real accounts and uploaded games independently
  of the candidate snapshot. An unexplained zero, missing game/version/file,
  changed owner or failed existing login is a hard stop for dependent changes.
- Preserve credentials/roles/IDs/owners, complete game/version/source/asset files,
  database relationships and history. Code deployment never implies data reset,
  seed/fixture cleanup or password replacement. Never package live storage.
- Require a consistent database + storage backup, independent backup copy and
  restoration rehearsal. Compare exact inventories/file hashes and test existing
  login, play and download before source retirement or traffic cutover. Retain
  and reconcile post-cutover writes before any rollback.
- Incident update, 21 September: both missing games were reconciled and deployed
  after paired backups, off-host restores and insert-only rehearsals. Production
  Joe remains a teacher with his original credentials. Staging redirects to the
  canonical portal while its original data remains retained. Do not rerun the
  reconciliation. Saved-password acceptance was expressly deferred by the owner
  and is still unverified; do not reset credentials or claim login repair. Read
  `docs/RELEASE_2026-09-21.md` and the updated preservation policy before changes.
- `scripts/migrate_sqlite_mariadb.py` is retired for writes; read-only forensics
  remain useful. Do not run `--apply`, call write paths or execute an older copy
  from an operator kit/server/archive. There is no force/empty-beta exception.
- Missing evidence must be reported as missing. Never mark migration/recovery
  complete merely because a checksum, row count, test suite or health check passes.

Keep these rules in future handoffs and changes. Do not weaken them to pass a
deployment. Explicit authorization for a specific destructive action and a
reviewed recovery plan are required; broad project/deployment ownership is not
permission to discard user data.

## Cumulative product evolution

Owner direction, 22 September 2026: publishing is immediate. Production must use
`PUBLISH_MODE=immediate`; successfully published uploads must enter All Games,
their categories and creator pages without a pre-publication review queue. The
owner also authorized publication of existing games waiting in `pending_review`.
Keep deliberate drafts private and retain report, unpublish and quarantine tools
for moderation after publication. This changes the publishing workflow, not the
requirement to preserve accounts and original uploaded game files.

Owner direction, 21 September 2026: extend ClassBoard Games rather than replacing
working systems. Preserve pasted code, file/project uploads, hosting, the native
player/emulator, existing URLs and creator ownership. External AI creation URLs
are an additional provider-independent workflow. Read
`docs/CREATOR_ECOSYSTEM.md` when planning or implementing platform features.
Creator colours must allow full-spectrum custom values; presets are conveniences.
Introduce social features and richer layouts progressively. This direction does
not relax any data-preservation or live-deployment gate above.
