# Automatic game screenshots

Implementation: 21 September 2026. **28 September: the portal-owned Cloudflare
CDP adapter passed the isolated hosting/account preflight; production activation
must still pass the checks below.** No preview-site service or DNS change is part
of this feature. `portal.classboardgames.com` owns scheduling, credentials,
version-file access, thumbnail storage and status. The main ClassBoard website
only displays the portal's existing thumbnail URLs. Wellesley and all school
sites remain separate and unchanged.

Historical local-browser activation attempt: on 22 September the worker dependencies and official
Chromium were installed in a separate private runtime on the production hosting
account. Actual server preflight failed: `libatk-bridge-2.0.so.0` and
`libatspi.so.0` are unavailable. An independent user-namespace probe also failed
with errno 28 (`ENOSPC`); this is a namespace resource result, not evidence that
the disk is full. No browser sandbox protection was disabled. No scheduler was
installed and automatic capture remained disabled. The Cloudflare backend avoids
the shared host's local Chromium requirement. Do not claim that new live uploads
generate images until the selected backend's actual server check passes.

## Creator experience

With `AUTO_SCREENSHOTS_ENABLED=1` and a healthy scheduled worker, teachers save a
game normally. With the local backend the website starts the game as a player would
and saves a 1280 × 720 WebP thumbnail taken during play (D99; see Runtime boundary);
the Cloudflare backend saves the game's first screen. No agent, screen-sharing prompt, open creator tab or extra capture
action is needed. The editor shows queued, processing, ready or failure status.
Most small uploads should finish on the next scheduler tick; timing depends on
the queue and the game. Do not promise an exact completion time.

Pasted HTML, uploaded HTML, normal folders and multi-file ZIPs use the retained version files.
External public HTTPS creation links are also attempted, anonymously. Sites with
sign-in, bot challenges, POST-only bootstrapping, unusually large dependencies or
unsupported scripts may need a creator-supplied image. The browser does not click
arbitrary buttons or bypass access controls. A title/start screen is a legitimate
automatic screenshot; choosing a particular gameplay moment remains optional.

The current game/version is the durable work queue. This avoids a database
migration and prevents losing a job when a request or worker is interrupted.
Failed captures retry with backoff, at most three attempts per version, followed
by an owner-only retry action. An interrupted job is retried after its short
lease. Archived/quarantined games and inactive/unverified owners are skipped.
Stale or unhealthy worker status is reported honestly as unavailable.

The browser/tab capture interface has been removed. An optional image-upload
control remains for teachers who want a particular picture. Existing manually
captured images and creator-uploaded screenshots always win. Only images named by this
worker are automatically refreshed when the current version changes. Compare-
and-set on owner, current version and thumbnail protects concurrent edits. Old
images and all original files remain retained. Only a new thumbnail pointer and
an audit event are committed after successful rendering. Plays, account fields,
game source/version records and game timestamps are not changed.

## Runtime boundary

The web application never starts browsers or runs game scripts inside Flask.
`scripts/run_screenshots.py` is a separate bounded portal scheduler tick. It does not
call `create_app`, apply migrations, seed users or clean storage. Overlapping
ticks share a file lock, including any browser preflight. Progress is stored privately
under `STORAGE_ROOT/logs/automatic-screenshots`.

The scheduler checks for due eligible jobs before a local preflight. An empty,
backed-off or exhausted queue never creates a browser session. Cloudflare jobs
use the actual capture as their readiness check, without an extra paid preflight
per tick. Scheduler heartbeat and the last actual browser check are independent;
idle ticks do not claim a successful browser check or clear a failed one.

## Worker limits, health and diagnosis

Each scheduler tick has a hard wall-clock limit (`--max-seconds`, default 240,
clamped to 60-900). When it fires, the tick unwinds normally: the capture process
group is killed, the Cloudflare session is deleted and the lock is released. The
limit interrupts a render at once, but waits while a session is being created or
deleted, so it cannot strand a billable session. If unwinding hangs for 60 more
seconds, the process exits with code 124 and the kernel releases the lock; that
hard exit never waits, so a reply that arrives a byte at a time cannot hold the
worker. If the process never returns to Python at all, a watchdog thread ends it
15 seconds later (exit status 1).

The heartbeat is written as a tick starts, so it stays fresh even when every tick
hangs. A tick that times out or crashes therefore writes `unfinished-tick.json`
beside `worker.json`: the time, `timeout` or `error`, an exception class name and
the number since the last finished tick. It counts until a tick finishes. The
editor reports the worker as unavailable after an unfinished tick until a tick
finishes, and after 10 minutes of ticks that start without finishing. If an older
worker refreshes the heartbeat (a partial rollback), these markers are ignored and
only the heartbeat counts.

`scripts/run_screenshots.py --status` prints one read-only JSON object:
- ages of the heartbeat and of the last finished tick;
- unfinished ticks and the provider pause;
- the lock state;
- queue counts and failing `public_id-vN` labels.

Exit codes:
- 0: the worker is enabled and ready.
- 2: everything was read, but the worker is disabled or not ready.
- 1: part of the status could not be read in time; see `"database"`
  (`"unavailable"` or `"timeout"`) and `"unreadable"`.

It tests the lock itself (`held`) and reports a holder record left by a killed
process as `stale_record`. Each part is read on its own, so a damaged worker file
is listed under `unreadable` without hiding the lock, the trace or the queue. It
creates nothing: no folder, lock or database file, and on SQLite no `-wal` or
`-shm` file beside a database that no process has open. It stops after 30
seconds. It prints no titles, URLs, paths, SQL or error text, and opens no
browser session. A tick that starts at the instant `--status` tests the lock skips
one run.

After deploying this revision, stop any `run_screenshots.py` still running from an
earlier release before relying on `--status`. An older worker records no holder,
so `--status` can only show `"held": true` with no PID.

A draft's image is rendered without third-party resources. Once the game is
published it is captured again with them; the draft image stays until the new
one saves. A failed attempt is retried with the usual back-off, at most three
times. After a rollback, a version's retained automatic image is reused without a
browser only when this worker recorded how it was rendered; a draft-era image is
then refreshed the same way. Images saved before this revision are rendered
again instead of being reused.

Each render runs in a separate process group with a fresh browser profile and a
minimal environment; no application/database secrets, cookies or user browser
profile are supplied. For the local backend, Chromium's OS sandbox is mandatory.
A host where that sandbox cannot start is unsupported; never add `--no-sandbox`
to make it pass. The Cloudflare backend creates a new managed session and a fresh
browser context; it never falls back to an unsandboxed local browser.
The parent terminates the complete capture process group after its time bound.
Before capture, the browser waits within bounded deadlines for page load, fonts,
image decoding and an initial canvas paint. In the local backend, with
`AUTO_SCREENSHOT_PLAY=1` (the default since D99, 27 Nov 2026), it then starts a
hosted game as a player would
(`scripts/screenshot_play.py`): it presses the game's own Start, Play, Go or OK,
types a name where one is asked, waits out a countdown, and keeps the latest
usable picture of play. It never presses help, sound, settings or leave controls
and never changes game code. A game it cannot start gets no automatic picture
(`AUTO_SCREENSHOT_MENU_PICTURES=0`) or its title screen (`1`). The Cloudflare
backend presses nothing: it saves the first screen, whatever that setting says.

Hosted game files are served in-memory by interception, from a jailed immutable
version root; no public draft URL or new preview capability is created. The
page gets the sandbox of the site's player (opaque origin, blocked APIs and nested
frames). Since D101 a game's own Submit buttons work there, as in the player, in
the local backend; the Cloudflare backend adds a stricter box with no Submit buttons;
`form-action 'none'` and the worker's offline, GET-only routing keep any form from
sending anything. The worker is not a frame: a game whose form aims at another site
keeps playing here, as in Firefox and Safari, while Chrome's player empties its
frame. The worker's page may not fetch files or start web workers (`connect-src
'none'`, `worker-src 'none'`), where the player allows the game's own package: a
game that loads its own data that way can get a poorer picture (open).
Private hosted drafts cannot load third-party dependencies, matching their live
preview. Published hosted games may load bounded public HTTPS dependencies.

External rendering and public dependencies use a GET-only broker, never portal
cookies or authentication headers. Every destination is freshly resolved and
required to have only public addresses, then connected to the checked IP while
TLS verifies the original hostname. Redirects re-enter validation. Private,
loopback, link-local, mixed, mapped and translation addresses are rejected.
Chromium's independent networking has a nonfunctional proxy, QUIC disabled,
non-proxied WebRTC disabled, service workers blocked and no download permission.
Requests, resource bytes, output dimensions and elapsed time are bounded.

### Cloudflare transport and cleanup

Configure `AUTO_SCREENSHOT_BACKEND=cloudflare`,
`AUTO_SCREENSHOT_CF_ACCOUNT_ID` (32 lowercase hexadecimal characters), and
`AUTO_SCREENSHOT_CF_API_TOKEN` (an account-scoped Browser Rendering Edit token).
All are private portal configuration; never put the token in frontend code,
public URLs, release archives, output, or game request headers. The default
backend remains `local`; unknown values fail closed.

The parent opens one session through Cloudflare's fixed HTTPS API, with
`guardrails.allowedDomains=[]`, recording disabled and a 60-second inactivity
lease. Its child connects through authenticated WSS/CDP. Only the handshake gets
the API token. Game files stay in the existing jailed version root; their bytes
are fulfilled in memory over CDP, not published to a draft URL or copied to a
preview site. Private drafts continue to block all third-party resources.

Before every remote capture, a separate empty context with JavaScript disabled
tests the provider's deny-all policy. It must receive HTTP 403 and both
`cf-mitigated: guardrails` and `cf-brapi-guardrails-reason: not-in-allowlist`.
The probe has no game data, resource interception, portal cookies or page auth
headers; it is closed before the game context is created. A failed probe pauses
the worker globally without consuming a game's capture attempt.

The remote game context is offline, denies WebSockets,
disables WebRTC/WebTransport before page scripts run, and applies restrictive
document CSP that prevents forms, nested frames and workers. Existing public
HTTPS dependencies still use the portal's validated, IP-pinned GET broker.
Cloudflare's empty domain guardrail provides an independent HTTP/S egress block.
If this setup or private asset routing fails, capture fails; do not relax it to
make a screenshot succeed.

The 28 September account canary rejected the CDP context `proxyServer` option.
Remote contexts therefore omit that unsupported option while retaining offline
mode and every other isolation control. The local Chromium launch retains its
nonfunctional proxy. This is an observed account compatibility restriction;
Cloudflare's public Browser Run documentation does not promise custom proxies.

The parent retains the exact session identity and issues DELETE on success,
failure, child crash or timeout. Disconnecting Playwright alone is insufficient.
Cleanup failure prevents claiming a successful result. The existing 40-second
capture budget reserves time for session creation and cleanup. An ambiguous
creation response is not automatically retried; the short inactivity lease
bounds a session whose identity was never received.

Official integration references checked on 28 September 2026:
[Cloudflare CDP Playwright](https://developers.cloudflare.com/browser-run/cdp/playwright/),
[session lifecycle](https://developers.cloudflare.com/browser-run/cdp/session-management/),
[empty-domain guardrails](https://developers.cloudflare.com/browser-run/features/guardrails/).
The Python adapter uses standard `connect_over_cdp`; local CDP verification is
not evidence that the selected Cloudflare account accepts every required option.

The isolated compatibility canary passed on the actual hosting/Cloudflare account
on 28 September: one session created and deleted, provider guardrails verified,
offline denial verified, and synthetic private HTML/CSS/JavaScript rendered.
It completed in 4.72 seconds with a 33,905-byte screenshot. Its five backend files
matched the final candidate exactly. This proves that bounded synthetic path;
actual game captures, scheduler operation and deployment acceptance are separate
checks. Both earlier failed-canary receipts remain retained.

Dependencies and browser-install documentation:
[Playwright Python browsers](https://playwright.dev/python/docs/browsers),
[Playwright sandbox guidance](https://playwright.dev/python/docs/docker).

## Activation

Follow `DATA_PRESERVATION.md`; use the actual current database/storage and keep
the post-deployment manual screenshots. Old recovery inventories are historical.
This release adds no schema migration and must not restore or replace any data.

1. Prepare an immutable allowlisted code release; include the screenshot scripts
   and dependency files. Exclude `.env`, storage, databases, fixtures and backups.
2. Provision the optional Playwright dependency into a private
   runtime/browser-cache directory outside code releases. Retain existing portal
   dependency pins; use `requirements-screenshots-lock.txt` for the combined
   worker runtime. Install Chromium and supported system libraries only for the
   local backend. Cloudflare needs the Python Playwright driver, not a local
   Chromium binary or a public preview domain.
3. With the same verified private environment and data pointers, run
   `scripts/run_screenshots.py --check`. It renders a built-in synthetic page, checks
   actual image output plus intercepted HTML/CSS/JavaScript delivery and performs
   no database writes. For Cloudflare this deliberately creates and deletes one
   billable test session. It must succeed with the production worker environment;
   local success is not proof of account/hosting compatibility. Verify the owned
   remote session is closed and that no credentials appear in the captured page.
   Before installing resource interception, this preflight separately verifies
   provider guardrail enforcement in the empty online probe and offline denial
   in the game context. An offline error is never used as proof of guardrails.
   The optional private diagnostic canary emits only bounded stage/error labels;
   it uses the exact production backend files and cannot log raw provider errors,
   request URLs, session IDs, headers, credentials or original game content.
4. For local rendering, set `AUTO_SCREENSHOT_BROWSERS_PATH` to the private Playwright cache (or set
   `AUTO_SCREENSHOT_EXECUTABLE` to an approved installed Chromium). Enable
   `AUTO_SCREENSHOTS_ENABLED=1` only for the checked deployment and worker.
5. Install one website scheduler entry to run `scripts/run_screenshots.py` every
   minute, with the verified `CBG_ENV_FILE` and the worker Python environment.
   Preserve existing scheduler entries. This is a website job, not a Codex
   automation and not a process on the owner's laptop. Bound private log growth.
6. Verify a newly saved owner's draft gets an image without supplying one, that
   the image remains private, and that the public catalogue displays generated
   images when published. Confirm worker heartbeat/failure reporting. Preserve
   test data unless its disposable status and deletion are explicitly authorized.

Rollback stops that scheduler entry and restores compatible code/configuration
against the **current** database/storage. Retain generated images and subsequent
creator writes. Never roll back to an old database backup or rerun reconciliation.

## Local verification

`tests/test_automatic_screenshots.py` covers ownership/CSRF, manual-image races,
version/moderation races, retained originals/accounts, retries, dead workers,
scheduler overlap, private images, blank results, and public-IP/TLS pinning.

`scripts/verify_automatic_screenshots.py` exercised real browser captures followed
by worker persistence and catalogue delivery for a canvas game, a ZIP with CSS,
JavaScript and image assets, the preserved Taipei Dash HTML, and a public external
test page. It uses disposable local data and never edits the original game copy.
The normal browser UI also published a new local creation with no image; status
changed from queued to ready and the catalogue loaded the generated image.

The folder-upload revision additionally exercised a synthetic normal folder
through the real renderer, producing the same screenshot as its equivalent ZIP.
Original files remained byte-identical. A fresh normal Chrome UI test saved a
synthetic draft with no image, left the upload page, then loaded the generated
1280 × 720 preview and confirmed ready status. Native directory selection in the
agent's Chrome session was blocked by extension/file-dialog controls; the folder
multipart request, relative paths, validation and rendering were exercised by
the server integration tests. Do not describe that as a completed native-picker
browser test.

`tests/test_cloudflare_screenshots.py` additionally exercises fixed-host session
creation, deny-all egress guardrails, exact-session cleanup after timeout,
cleanup failure, no unsafe backend fallback, malformed identities, and separation
of credentials from the child environment/command/page context. Idle/delayed/
exhausted queues are covered by the automatic-worker tests.

An earlier `scripts/verify_screenshot_cdp.py --executable /path/to/chromium`
rehearsal used a disposable local CDP browser and synthetic multi-file game. It
verified offline HTML/CSS/JavaScript/PNG fulfillment, disabled peer networking
and unchanged source hashes on 28 September with Playwright Python 1.60.0 and
Chrome. That rehearsal predates the mandatory provider guardrail probe. Local
Chrome cannot supply Cloudflare's required guardrail response headers, so this
older helper is not a current acceptance test for the revised remote path. The
exact-backend Cloudflare canary must establish that account-level proof.

These checks do not certify every external provider, production dependencies,
the scheduler or unattended production operation. Record the actual Cloudflare
check, private/public capture, idle-session and rollback evidence at activation.
