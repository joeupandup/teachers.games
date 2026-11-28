# Browser-ready package upload candidate

**Base source:** `026576250d549ea3b062883ff90c260acbedf35b`
**Reviewed:** 30 August 2026
**Status:** feature-branch candidate only; not deployed

## Product behavior

Creators can publish either:

1. one complete HTML document, pasted or loaded from an `.html` file; or
2. one browser-ready ZIP containing exactly one HTML document, named
   `index.html`, at the archive root or inside one top-level wrapper folder,
   plus relative non-HTML assets.

ZIPs are for deployable browser output. A Vite, React, or similar project must
be built first and its `dist`-style output zipped. The Portal never installs
dependencies, runs `package.json`, invokes a compiler, or executes uploaded
code on the server.

Explicit HTTPS scripts, stylesheets, images, fonts, and media are permitted in
the isolated player. HTTP and protocol-relative dependencies are rejected.
Remote API/live-data calls remain blocked by validation and `connect-src
'none'`. External services can still fail, change, or apply their own privacy
policy, so validation emits a creator-visible warning when an HTTPS dependency
is detected. Tracking and personal-data collection remain prohibited, but
static validation does not claim it can prove arbitrary third-party code is
tracking-free. Draft previews block third-party resources. Their trusted owner
bootstrap is exchanged before uploaded code loads for a short-lived signed
bearer asset handle and a separate host-only HttpOnly preview cookie. The frame
requires both. Allowlisted package assets accept the bound handle alone so
opaque-origin module and font requests can load without credentials.

## Archive boundary

Before extraction, every ZIP is checked for:

- the immutable 50 MiB compressed upload limit;
- the 250 MiB expanded limit, 5,000-file limit, 25 MiB per-file limit, and
  100:1 compression-ratio limit;
- ZIP integrity, encryption, duplicate paths, traversal, absolute/drive paths,
  and symbolic links;
- forbidden secrets/configuration paths, dependency trees, nested archives,
  executables, and unsupported file types;
- a unique playable layout with exactly one HTML document named root
  `index.html` or one wrapper-folder `index.html`;
- forbidden active HTML and recognizable credentials in text assets.

Validated files are extracted into a randomly named staging directory under
the game's private root. The complete directory is renamed into the immutable
`vN` path only after extraction succeeds; the playable entry and retained
source ZIP are then verified. The original ZIP is retained for the permitted
source download, and relative asset paths are preserved. For replacements, an
app-owned digest marker makes an interrupted database commit exact-retry safe
without overwriting an unmarked directory. Initial creation and remix retries
must not be blindly repeated after an ambiguous server error; reconcile their
existing database row and marked storage first.

## Player boundary

The response CSP still:

- uses `sandbox allow-scripts allow-pointer-lock allow-forms` (D101, 27 Nov 2026:
  a game's own Submit buttons reach its code, while `form-action 'none'` stops
  every form on the game's own pages from sending anything; every page of the site
  refuses every frame unless it names its framers itself, and those few carry no
  site form, so a game cannot show a signed-in site page with a working form);
- never grants `allow-same-origin`, top navigation, or same-origin access to
  Portal cookies, storage, or parent DOM;
- prevents game-content responses from setting or refreshing portal cookies;
  active routes ignore Portal session state and sandboxed game code cannot read
  it; the published-player Worker strips incoming credentials and rejects
  preview-shaped routes;
- blocks objects, frames, and remote API connections;
- restricts embedding to the reviewed Portal origins.

For published games, the Flask player and pinned optional Cloudflare Worker
allow the same HTTPS subresource classes. Drafts block third-party subresources.

## Existing-data contract

This candidate adds no database migration. It uses the existing `ingest_path`,
`source_zip_path`, `playable_entry`, `file_count`, and `byte_size` columns.
Application restart tests prove existing user IDs, usernames, game ownership,
and immutable versions remain present.

A deployment must replace application files only. It must not replace or clear
MariaDB, private `STORAGE_ROOT`, cPanel environment variables, users, or prior
game versions. Take a matching database/storage backup and record user, game,
version, and audit-event counts before and after deployment.

## Local verification

- CPython 3.12.13 pinned dependency installation: passed.
- Complete Python suite: **149/149 passed**.
- Node cross-language contract: **3/3 passed**.
- Focused package/player/security suite: **38/38 passed**.
- Python compilation: passed.
- Portal JavaScript syntax: passed.
- `git diff --check` in an isolated review repository: passed.
- Clean-candidate source safety scan: passed.
- Candidate symlinks and runtime artefacts: zero.

The tests cover HTML and ZIP publication, wrapper-folder paths, ZIP replacement
as a new immutable version, play/assets/source download, HTTPS dependency CSP,
HTTP/API rejection, corrupt/encrypted/traversal/symlink/zip-bomb/nested-package
rejection, and account preservation across application restart.

Local tests prove preview capability binding/expiry, route denial, and response
headers. They do not prove real-browser CSP/sandbox behavior or opaque-origin
package loading. Staging evidence must still load a ZIP using classic and module
scripts, CSS, a font, image, and media; verify Portal cookies are not readable;
verify no parent DOM, forms, framing, or navigation escape; and confirm
fetch/XHR/WebSocket/EventSource/beacon, HTTP/protocol-relative loads, and an
expired capability all fail closed.

## Still required on staging

After a reviewed commit and archive are approved, use a controlled deployment:

1. back up MariaDB and private storage and record row counts;
2. deploy code without replacing `.env`, MariaDB, or `STORAGE_ROOT`;
3. restart Passenger and run full preflight;
4. publish one single-HTML game and two ZIP layouts;
5. verify relative assets, HTTPS script/style loading, playback, and downloads;
6. verify existing administrator and test-user logins and compare row counts;
7. retain the previous archive and matching backup for rollback.

No cPanel, Passenger, deployed source, staging database, or staging storage was
accessed or changed while preparing this candidate.
