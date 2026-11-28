# Folders and curriculum collections — local working copy, 8 October 2026

Owner clarification, **9 October 2026**: curricula are ordered collections of
playable ClassBoard games for the classroom board. The teaching sequence and
the primary add flow contain games. Standalone notes, downloadable worksheets,
resource links and recipes are outside that sequence. Optional teaching notes
can accompany a game. The approved folder design is retained.

Teachers can create saved folders, curricula, courses, units and collections.
These are real owner-controlled records, with nested folders and a numbered
game sequence. This extends the existing publishing,
player and creator systems. Original game files are never edited by a folder
operation. No upload to hosting, remote staging, push or deployment is authorized
or performed for this work.

The current local showcase is at `http://127.0.0.1:5069/preview`.
`/preview/open/folders` opens the normal teacher folder interface already signed
in to the separate synthetic creator account. `/preview/open/curriculum` opens
the populated Phonics Curriculum. These helpers and all sample data live outside
the source checkout; they are excluded from deployment. They grant no real
account recognition or production access.

## Teacher workflow

- **My folders** is linked from the dashboard, account menu and footer.
  Create a folder with its type, subject, age/level and description. Nest units
  inside a curriculum or course; use breadcrumbs to return to its parent.
- **Add game** opens a picker for existing uploaded games and other teachers'
  published games, retaining creator attribution. Games already in the folder
  are omitted from the picker.
  The game's own page also has **Add to folder**.
- Numbered games form the **Teaching sequence**. Use **Move up** and **Move down**
  under **Arrange games** to set its order; **Done arranging** returns to the
  compact sequence. **Play game** opens the existing classroom player page.
  Public games remain playable without signing in. Game titles and optional
  teaching notes retain the teacher's exact wording. Removing a saved reference
  is recoverable; archiving retains the entire tree.
- Material saved by the earlier iteration is retained under an owner-only,
  collapsed **Previously saved material** disclosure. Its database records,
  original bytes and existing direct-link permissions are unchanged. It is
  excluded from public teaching sequences and the server-rendered fallback.
  Public collection JSON also excludes this saved material and each game's
  internal `owner_id` and `status`; owners retain their complete saved view.
  Game reordering sends every current item ID, preserving legacy item positions.
  Folder cards count games rather than resources.
- New root collections are **private**. Folder settings can explicitly share
  a collection and its notes, files, links and subfolders. Child folders inherit
  the root's visibility. Moving content into a shared tree requires explicit
  sharing consent. Making the root private immediately blocks visitor access to
  every child and resource download.
- Public **Collections** browsing and the creator corner's **Collections** tab
  show only currently shared roots. Public views and JSON contain eligible
  games only and omit private/unavailable games, including their teacher-added
  title/notes. A folder does not
  publish a draft game or a private prompt.
- The existing publish form retains its supported creation types, including
  **Activity**. Adding an activity to a folder references its existing game
  record; it does not create another version or alter its source.

The five local examples are Grade 1 Maths, Junior Kindergarten Basic Vocabulary,
Phonics Curriculum, ESL Grammar and Exam Revision. Phonics has three ordered
units. Each now contains an ordered selection of existing synthetic games.
Phonics also demonstrates a three-game sequence at the curriculum level.
Previously saved notes and files remain in the owner disclosure. These
are clearly marked synthetic review content, not a claim of tested curricula.
Browser-created review folders are synthetic as well.

## Boundaries and limits

All mutations require the current owner, a valid CSRF token and the expected
folder revision. SQLite writes serialize through `BEGIN IMMEDIATE`; MariaDB
uses the owner's row lock. A stale edit receives 409 rather than silently
overwriting another edit. Move/reorder operations check ownership, cycles,
depth and the complete set of active IDs. Moderator status alone grants no
access to another teacher's private folder.

Initial limits are 300 folders per account, five levels of nesting and 500
resources per folder. Archived folders and removed resources count toward
these limits because their metadata and files are retained. Titles are 120
characters, descriptions 5,000 and lesson notes 20,000. Resource uploads accept
PDF, TXT, PNG, JPEG, WebP, DOCX, PPTX and XLSX up to 25 MiB. They are stored as
opaque bytes under random, jailed storage paths and downloaded as attachments;
the server does not extract, execute or render them. Downloads recheck current
folder access and are private/no-store with nosniff and a sandbox policy.

File uploads use the existing real XHR progress transport and cancellation.
There is no artificial percentage animation. Sharing a collection is a
permission change for its resource files too. This first version supports one
owner per tree; collaborative editing, collection import/export, completion
tracking and automated curriculum awards are not implemented.

All new interface messages are in the ten locale sources. The generated
`app/static/revival/i18n-complete.js` is rebuilt by
`scripts/build_revival_locales.py`. Phone and desktop layouts are responsive;
teacher-authored titles and resource text retain their original language.

## Migration and preservation

Migration **16**, `curriculum_collections`, adds two initially empty tables and
their indexes. It does not populate sample records, rewrite accounts, change
game ownership, alter versions or modify any original uploaded files. References
deliberately do not cascade-delete the lesson organisation when a creation
becomes unavailable. The application checks current permissions on every read.

The ledger-dependent tests (including the general portal suite) and the retired
migrator/staging-bootstrap expectations were reviewed for versions 1–16. The migrator's frozen v3.2
schema and write prohibition remain. No administrator bootstrap was executed.

Before applying schema 16 to the synthetic preview, its complete database and
storage were paired, copied independently and restored. On the restored copy,
startup was run twice and all pre-existing rows and file hashes were compared.
The original synthetic creator's login, game play and source download were
checked. The preview startup then received the same comparisons. Account
credentials/roles, all seven original games/versions, five ratings and all 11
original storage files stayed unchanged. A separate eighth synthetic activity
and the example collections were subsequently created through the ordinary
publish/folder APIs. No original game was changed.

**This is local SQLite rehearsal evidence only.** It is not an off-host backup,
a real MariaDB staging run or production acceptance. Migration 15 and 16 both
execute DDL at startup. Before an approved production startup, follow
`DATA_PRESERVATION.md`: identify/reconcile the authoritative running source,
obtain a consistent complete database/storage backup plus an independent copy,
restore it and verify existing credentials/play/downloads, then test the exact
candidate on MariaDB staging with preserved data and a rollback/write-capture
plan. The owner's unresolved Joe/login/data hold remains authoritative; this
local work establishes no production repair. No remote staging upload is
authorized by the current request.

Wellesley and every other school site remain a separate scope. Follow the
enclosing website's `docs/SITE_ISOLATION_PLAYBOOK.md`; school paths, shared
behavior, accounts and deployed output must stay unchanged.

## Verification

Nineteen focused tests cover ownership/CSRF, defaults and explicit consent,
inherited visibility, original-content references, private-content filtering,
stale/concurrent writes, exact ordering, tree limits/cycles, resource limits,
jailed file access, archive/remove/restore, server-rendered text escaping and
additive/idempotent SQLite/MariaDB DDL generation. Generating MariaDB SQL in a
test is not a real MariaDB rehearsal.

The existing isolated Chrome player gate now also exercises folder creation,
notes, real XHR resource upload, byte-exact download, reorder/remove/restore,
reload persistence, nested units, Add to folder from a game page, explicit
sharing and revocation for subfolders/files, and a 390px Russian layout.
The feature was also reviewed through the visible local browser teacher UI.
The existing route inventory and executed five-principal permission matrix now
include all five new endpoint names and all mutation URL patterns. Its strict
inventory equality remains enforced. The four matrix/inventory tests pass
alongside the 19 feature tests, including inherited resource-file revocation.

Fresh full multi-repository results and source-preservation comparisons are
recorded in the private evidence folder named below. The final gate completed
all 15 steps: 13 passed and two failed, with all 295 gate input hashes unchanged.
The Python workspace suite ran 1,187 tests, with zero errors, seven historical
skips and two npm-audit subtest failures (14 high findings in each website/Engine
lock). The other failing step is the Engine Werkzeug 3.1.8 Python audit. These
existing dependency audits remain release blockers. Portal Python and browser
package audits passed, as did builds, lint/types, contracts, packaging, source
scans and the complete real Chrome player/curriculum gate.

The ClassBoard-only static builder now copies and loads `collections.js` before
`app.js` during prerendering and in generated pages. From the website checkout,
`node --test tests/classboard-revival-release.test.mjs` checks its actual 30-page
artifact, module order, portal collection links and exclusion of school/preview
content. It also runs as its own step in the recorded full gate. The initial
workspace run's missing route-inventory entries and old schema-version assertion
were corrected, with their failing evidence retained before the final run.

All 2,228 protected school/shared source hashes still match, with no additions
under the protected school directories. The original portal snapshot hashes and
all 11 original synthetic storage file hashes match. The preview's original
account credentials/roles, game ownership, versions and ratings are unchanged;
normal local sign-in updated only the creator's last-login timestamp.

Previous candidate ZIPs predate this feature and are stale; rebuild and inspect
the code-only manifest before any release approval. No production preservation
or MariaDB acceptance is claimed by these local checks.

Private evidence stays outside the checkout, the public site, and any release folder.
It contains the before snapshots, paired schema-16 restore rehearsal,
synthetic showcase manifest, focused/browser logs, screenshots, complete gate
logs and final source identities. Keep these evidence files local.
