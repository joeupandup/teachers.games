# Architecture — ClassBoard Games Creator Portal v3.2

**Decision date:** 8 August 2026  
**Target:** dynamic portal at `https://classboardgames.com/upload/`  
**Initial host:** Spaceship Singapore, cPanel/LiteSpeed Passenger, Python 3.12

## Product invariant

ClassBoard Games hosts the actual game code. A teacher publishes one HTML
document or a browser-ready ZIP, not a URL to a temporary
ChatGPT/Claude/Gemini page. Teacher code is treated as untrusted data and is
never executed by the server.

ZIP uploads must already be built for a browser and contain exactly one HTML
document, named `index.html`, at the root or in one wrapper folder. The server
never installs dependencies or runs a
build command. `source_project` remains a historical database value and is not
an accepted publishing mode.

## System context

```text
                                      optional exact player origin
Browser  <---- HTTPS ---->  Portal  ------------------------------> Player
                             |   \
                             |    `-- short-lived signed POST ---> Terminal
                             | parameterized SQL
                             v
                         MariaDB/MySQL
                             |
                             | relative storage keys
                             v
                     private local file storage
```

- The portal is a server-rendered Flask/Jinja application with plain static
  JavaScript and CSS; there is no frontend build service.
- Passenger mounts the internal root application at external `/upload`; Flask
  `BASE_PATH` remains blank.
- MariaDB/MySQL is the production target. SQLite is retained for local
  development/tests and emergency single-process fallback.
- Game bytes and thumbnails are local files under a private `STORAGE_ROOT`.
  MariaDB stores their relative keys. R2 is a future adapter, not a v3.2 backend.
- Cloudflare can proxy the portal and optionally provide the isolated player
  hostname, DNS, TLS, and WAF. It is not the database or sandbox.

## Component map

| Component | Responsibility |
|---|---|
| `app/factory.py` | app construction, route registration, session loading, common headers, errors, seed/one-time cleanup |
| `app/config.py` | validated environment configuration and launch-safe defaults |
| `app/db.py` | SQLite connection or pooled SQLAlchemy/PyMySQL MariaDB adapter |
| `app/schema.sql` | fresh SQLite schema |
| `app/schema_mysql.sql` | fresh InnoDB/utf8mb4 MariaDB schema |
| `app/migrations.py` | ordered cross-dialect schema migrations and ledger |
| `app/storage_paths.py` | relative key creation, traversal protection, legacy absolute-path resolution |
| `app/routes/public.py` | discovery, public game/teacher pages, policy pages, reports, health/readiness |
| `app/routes/auth.py` | registration, verification, login, reset, safe redirects |
| `app/routes/dashboard.py` | HTML publishing, metadata, versions, rollback, remix, profile/security |
| `app/routes/api_play.py` | player documents/assets, draft capabilities, thumbnails, source/download responses |
| `app/routes/terminal.py` | non-cacheable staging identity marker and owner-bound Terminal launch handoff |
| `app/routes/admin.py` | users, games, categories, reports, audit administration |
| `app/services/terminal_capability.py` | strict HMAC-SHA256 launch capability issue/verification contract |
| `app/services/upload_limits.py` | immutable 50 MiB package and archive-safety limits shared by server and UI |
| `app/services/` | auth, CSRF, mail, validation, proxy-aware rate limits, security helpers |

## Data model and versioning

The principal tables are `users`, `auth_tokens`, `sessions`, `games`,
`game_versions`, `game_categories`, `categories`, `licences`, `reports`,
`audit_events`, `site_settings`, legacy `rate_limits`, atomic
`rate_limit_buckets`, and `schema_migrations`.

Migration 9 adds `sandbox_runs` and `sandbox_snapshots`. A run is bound to one
Portal owner and game, stores only a hash of the launch `jti`, and permits one
active run per owner. Snapshot metadata is bound to its run, owner, game, and
version. The actual Terminal service remains responsible for isolated runtime
execution and ownership-bound object access.

This Portal change writes only the initial `created` run intent. It does not
implement replay consumption, run-state transitions, reconciliation, snapshot
object writes, or cleanup. Launch must remain disabled until an authenticated
Terminal-to-Portal reconciliation design is implemented and tested; otherwise
the active-owner guard cannot be released safely.

- `games` is the stable public identity and metadata record.
- `game_versions` is an immutable sequence of code snapshots.
- `games.current_version` selects the playable release; rollback moves this
  pointer rather than deleting an old version.
- `parent_game_id` and `root_game_id` preserve remix lineage.
- `ownership_attested` remains the compatibility flag; v3.2 additionally stores
  `rights_attested_at` and `rights_attested_by`.
- New registration consent stores `terms_accepted_at` and `terms_version`.

New database paths look like `games/<public_id>/v<N>/index.html`, not absolute
cPanel home paths. Every file read resolves through the storage boundary so
legacy rows remain usable without allowing traversal or arbitrary new absolute
paths.

## Database design

The route layer retains the historical `db.execute(sql, args)` contract. The
MariaDB adapter translates the project's bounded SQL subset and qmark
parameters at the connection boundary. It is not a general SQL transpiler.

Rules for future queries:

- use parameterized qmark placeholders;
- keep SQL portable between SQLite and MariaDB;
- add schema changes as the next numbered migration and update both fresh
  schemas;
- never renumber/delete old migrations or modify production manually;
- test the exact MariaDB service before release, not only translation units.

The pool uses pre-ping, recycle, LIFO, rollback-on-return, and conservative
shared-host limits. Connection capacity must account for every Passenger worker.

## Trust boundaries

### Portal

- HttpOnly, SameSite=Lax, Secure production session cookie;
- staging uses the distinct host-only `__Host-cbg_portal_staging` cookie with
  no `Domain` attribute and `Path=/`;
- CSRF validation on state-changing requests;
- authentication generation invalidates other sessions after credential change;
- generic registration/reset/resend responses resist enumeration;
- rate limits use direct peer identity unless an allowlisted proxy chain is
  explicitly enabled;
- main CSP permits static same-origin scripts, not inline script.

### Portal-to-Terminal handoff

- `TERMINAL_LAUNCH_ENABLED` defaults off; this candidate rejects a value of `1`
  even in staging until an authenticated Terminal lifecycle reconciliation
  boundary is implemented in a later reviewed release;
- staging Portal and Terminal origins must exactly match reviewed HTTPS
  allowlists; paths, credentials, query strings, fragments, HTTP, and arbitrary
  hosts fail application startup;
- the launch keyring is independent from Flask `SECRET_KEY`, bounded to four
  keys, and never rendered or logged;
- only an active, email-verified teacher can launch their own game;
- the handoff is a same-page form POST containing a short-lived HMAC-SHA256
  capability; the token and raw `jti` are not stored;
- launch responses use `no-store`, `no-referrer`, and a restrictive CSP;
- production does not expose the staging identity marker.

### Uploaded HTML player

- response CSP includes `sandbox allow-scripts allow-pointer-lock allow-forms` and
  omits `allow-same-origin`. Since D101 (27 Nov 2026) a game's own Submit buttons
  reach its code; `form-action 'none'` below stops every form on the game's own
  pages from sending anything, and the two always go together. The frame's box
  also covers any page the game sends its frame to, so every page of the site
  refuses every frame (`frame-ancestors 'none'`, `X-Frame-Options: DENY`) unless
  it names its framers itself with `frame-ancestors 'self'` (the lesson wrapper
  and the listing preview, which the lesson preview and the listing review frame;
  the starter quiz; the terminal launch; none of these carries a site form), and
  the site refuses a form sent from inside a frame unless the frame's page is
  same-origin, which a site page inside a game's sandboxed frame is not (Fetch
  Metadata, `app/services/csrf.py`). A page from another site (an external embed)
  keeps `allow-scripts allow-pointer-lock` in its frame. The lesson preview and the
  listing review frame a game with the ClassBoardGames.com board's box,
  `allow-scripts allow-forms` (D102, 28 Nov 2026; lessons contract v1.5, integration
  contract v1.6): there too a game's own Submit buttons work, the game's page keeps
  `form-action 'none'`, and pointer lock stays off;
- `default-src 'none'`, `connect-src 'none'`, `form-action 'none'`, and limited
  asset sources constrain classroom code; explicit HTTPS scripts, styles,
  images, fonts, and media are allowed without exposing portal credentials;
- direct HTML and SVG asset navigation remains sandboxed/restricted;
- same-host player/game-content responses never set or refresh the Portal
  session cookie, active endpoints ignore the Portal session, and sandboxed
  game code cannot read the cookie or Portal storage;
- draft previews use an owner-authenticated, short-lived, version-bound
  bootstrap that is exchanged before uploaded code loads for a signed bearer
  asset handle plus a separate host-only HttpOnly preview cookie; the frame
  requires both, while allowlisted package assets accept the bound handle alone
  so opaque-origin modules and fonts can load without credentials;
- optional `PLAYER_BASE_URL` moves published playback to a cookie-less hostname
  after DNS/TLS/routing tests; its Worker strips incoming credentials and
  rejects preview-shaped routes.

An iframe attribute alone is not considered the security boundary; direct
document response headers are required.

### Publish validation

- complete non-empty standalone HTML and compressed browser-ready ZIPs are
  bounded by the exact 50 MiB (`50 * 1024 * 1024`) game-package limit;
- compressed packages use the same input limit and, before extraction, enforce
  path, symlink, type, member-count, individual-file, expanded-size, and
  compression-ratio boundaries;
- no external-game URL workflow;
- dangerous frames/objects/base/meta-refresh and JavaScript URLs rejected;
- detected HTTP/protocol-relative dependencies, known remote API-call forms,
  and recognizable secrets are rejected; runtime `connect-src 'none'` blocks
  connection APIs, while explicit HTTPS scripts/styles/visual assets are
  accepted with a reliability/privacy warning for published playback;
- draft previews block third-party HTTPS resources; uploaded code can see the
  signed asset handle in its base URL, so it is treated as a short-lived bearer
  capability bound to the exact game, version, owner, and draft status. It
  grants no frame, account, Portal-session, database, or cross-game access, and
  the owner bootstrap token never reaches uploaded code;
- no subprocess, package manager, compiler, or interpreter invoked;
- thumbnails checked by magic bytes and size;
- licence/categories checked against active database records;
- rights attestation required before public release.

## Storage and backup boundary

`STORAGE_ROOT` must be outside the public document root. If the host makes that
impossible, deployment is blocked until an explicit server-deny rule and direct
HTTP probe prove that databases, source HTML, logs, backups, and `.env` cannot
be retrieved.

Database metadata and game files form one recoverable unit. Backups must capture
both at a consistent release point, be encrypted/off-server, and be restored in
staging. Local file storage is a scaling boundary; future R2 work must preserve
immutable versions, privacy, and recovery semantics before enabling it.

## Availability boundary

- `/health` is process liveness/version information.
- `/health/ready` verifies database access and readable/writable storage.
- Neither endpoint proves SMTP or the full publish/player workflow.
- the staging identity marker proves only the configured Portal code identity;
  it does not prove Terminal health, key agreement, replay protection, or a
  successful end-to-end launch;
- Shared-host scale is limited by Passenger processes, database connections,
  storage quota, and CPU/memory limits. Observe before tuning.

## Staging isolation boundary

The intended staging Portal is a separate Passenger application at
`portal-staging.classboardgames.com`, with its own application directory,
MariaDB database and database user, storage root, Flask secret, launch HMAC
keyring, cookie namespace, mail/test settings, and logs. It must have no
application-level credentials for the production database or production
storage. A shared Spaceship cPanel Unix identity may still be able to write both
directory trees; that is weaker filesystem isolation and must be recorded as a
residual hosting risk or removed by using a separate hosting account/host.

## Visual system

V3.2 preserves the v3.1 bright navy-to-royal-blue portal, blueprint grid,
glass panels, ClassBoard Games logo, system fonts, and responsive layout. Visual
polish is deliberately preserved while launch controls narrow the publishing
surface.
