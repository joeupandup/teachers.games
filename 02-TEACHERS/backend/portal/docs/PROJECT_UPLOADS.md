# Direct folders and automatic previews — 21 September 2026

Local candidate, not deployed. Read [DATA_PRESERVATION.md](DATA_PRESERVATION.md)
before any live action and [AUTOMATIC_SCREENSHOTS.md](AUTOMATIC_SCREENSHOTS.md)
for the required server worker setup. This change needs no schema migration.

## Upload form

The primary fields are Title of the Game, Made With (beside the title on wider
screens), Short Summary, Age Level and Classroom Mode. How to Play is optional
and appears second-last; Learning Objective is the final field before saving.
Minimum and maximum ages are separate 0–150 selectors with ordered-range
validation on client and server. Classroom choices are Whole Class (One Player),
Teams and Hybrid Movement. Existing free-text age/classroom values remain saved
until their owner chooses a replacement.

The upload methods are normal folder, browser-ready ZIP, pasted/loaded HTML and
external creation URL. A folder chooser uses the browser's directory input.
The website receives its files and relative paths, creates a deterministic ZIP
without modifying file contents, then uses the established validation, immutable
version storage, source downloads and player. Existing uploaded ZIP/code/URL
workflows and database format identifiers remain compatible.

Finished browser games use index.html at the project root (or inside one wrapper
folder), plus relative supporting assets. Additional HTML exports and Python
helper scripts are retained unchanged and do not block that start page. They
remain source-only: the existing asset route does not execute Python or serve
secondary HTML documents. This is not a build service for source repositories.
The existing limits remain: 50 MiB package, 25 MiB per file, 5,000 files. Folder
size includes archive/path overhead. Unsafe paths, collisions, credentials,
unsupported files and missing start pages fail through the existing validator.
Multipart part count is raised only on game-upload endpoints to accept the file
count; byte limits remain enforced. Browsers without directory selection retain
ZIP and HTML alternatives. Desktop and mobile layouts use the same form.

The current interface groups folder selection first and zipped-folder selection
second in one bordered panel. Both descriptions sit beneath their controls; ZIP
is explained as a folder compressed into one `.zip` file. Choosing either clears
the other selection. Validation messages retain their actual detail, including
filenames, and separate errors stay on separate lines.

## Automatic preview

A separate server worker opens the retained game in a fresh sandboxed Chromium
process after saving. It waits for bounded loading/font/image/canvas preparation,
captures the opening screen and saves a 1280 × 720 thumbnail. Teachers do not
choose a browser/tab or keep the upload page open. The original game is never
rebuilt or modified. Manual image upload remains optional and takes priority.

The worker must be installed, sandbox-checked and scheduled on the actual host.
Current production activation is blocked by Spaceship access; Linux library and
sandbox support are not yet verified. A local test worker proves behavior, not
production readiness. Do not enable the feature based solely on local success.

## Verification

- Folder integration tests exercise relative assets, more than 64 files, exact
  original bytes/source downloads, deterministic retries, validation, limits,
  age ranges, old-client metadata and form ordering.
- Real isolated browser rendering passed for synthetic HTML, ZIP and folder
  uploads, with generated images served by the catalogue and source hashes intact.
- Normal Chrome UI saved a synthetic draft without a thumbnail, then loaded its
  automatic image after leaving the upload page. Age/classroom values persisted.
- Agent Chrome directory selection was blocked; do not claim that picker test
  passed. Browser layout, form controls and the backend folder path were checked
  separately. No browser screen-sharing/capture permission is used by the product.

Code releases exclude accounts, databases, storage, source uploads, secrets and
test fixtures. Retain the current live data pointers and all original games.
