# Classboard catalogue: publication reliability and growth

Status: local implementation, 21 September 2026. This document is not evidence
of deployment or recovery of Sabrina's reported upload. Follow
[DATA_PRESERVATION.md](DATA_PRESERVATION.md) before touching a live data source.

## One authoritative educational library

The creator portal's `/games` (also `/explore`) is **All Games**. It reads
published creations from the running application's database on each request.
Category and creator pages read the same catalogue service and visibility rule.
The main Classboard landing page links directly to this library.

Wellesley's `/Wellesley/all-games/` is a separate, curated, static portfolio.
It is not an ingestion destination for other teachers' uploads. Its original
games, catalogued files and design remain separate and unchanged.

`games.id` and `public_id` identify an enduring creation. `game_versions` holds
immutable source versions; `current_version` selects the active version. The
catalogue never rebuilds, edits or invents features in an uploaded game.

## Publication contract

1. Validate the submitted code, ZIP, folder or external URL and metadata.
2. Store original source/assets and the version, creation and category rows.
3. Commit before returning success. Errors must not advertise publication.
4. Immediate mode uses `published`. Review mode uses `pending_review` and tells
   the creator it is saved and awaiting approval. Drafts stay private.
5. A committed `published` creation appears in All Games and its creator page,
   plus each assigned active category. It needs no static rebuild, moderator
   action in immediate mode, thumbnail, local agent or browser refresh job.
6. Thumbnail generation is a separate server job. Failure/delay never hides a
   published creation. Creator-supplied thumbnails remain available.

Publication does not mean every upload becomes public: rejected validation,
drafts, review submissions, unpublished, archived and quarantined items must be
described accurately. Owner/staff access to private previews must not leak those
items into public catalogue results or search counts. Existing published-game
visibility remains unchanged; account verification gates uploads, not a new
silent catalogue restriction introduced by this release.

The editor now has a durable publication notice and a link to find the game in
All Games. It also preserves categories when a partial metadata request omits
that field. The full editor explicitly marks the category field, so clearing
all choices remains possible.

## Implemented first layer

- One query builder for All Games, category and creator views; published-only
  predicates and parameterized, bounded filter values.
- Search across title, summary, instructions, learning objective, subject focus,
  creation tool, creator username/display name and active category names.
  `%` and `_` in a teacher's search are literal characters.
- Filters for creation type, category, saved age level, classroom mode, subject
  focus and creator username; every filter survives page navigation.
- Newest, recently updated, popular, most remixed and alphabetical sorting,
  with stable ID tie-breakers.
- At most 24 card rows per request, including creator/category pages. Cards
  select display fields, rather than retrieving every game's long description.
- Category matching uses `EXISTS`, avoiding joined duplicates and expensive
  `DISTINCT g.*`. Creator totals are aggregated separately from the current page.
- Pagination emits a small bounded window even when there are millions of pages.
- Public HTML retains `private, no-store` and `Vary: Cookie`. No new cache is
  introduced into the publication path.

This is a bounded, extensible foundation, **not a claim of million-game scale**.
Current substring search and exact counts can scan many rows. Offset pagination
gets more expensive on very deep pages. Saved age labels remain legacy-compatible
strings; current age filtering matches a label rather than overlapping a numeric
range. `language_focus` is the existing subject field, not a new taxonomy.

## Next database changes, staged behind preservation gates

No schema or live data migration is part of the current catalogue change.
Before adding indexes, establish the effective live source, reconcile known
uploads, back up database plus all storage independently and rehearse restoration.

1. Measure production-like query plans in an isolated copy. Existing indexes
   already cover status/publication, plays, remixes and owner/publication.
   Candidate additions are `(status, updated_at, id)`,
   `(owner_id, status, published_at, id)` and a reverse
   `(category_id, game_id)` category index. Choose actual definitions from
   MariaDB/SQLite plans and index storage/write cost, not guesswork.
2. Add nullable `age_min`/`age_max` (0–150, min <= max) while retaining `age_band`.
   Dual-write new submissions. Backfill only unambiguous old ranges in a
   separately reviewed, resumable job. Unknown labels must not be discarded.
   Add overlap search (`min <= requested_max AND max >= requested_min`).
3. Add subjects and tags as relations with unique slugs and explicit assignment
   tables. Keep original free-text subject/objective fields. Subjects can be
   curated, tags creator supplied and moderated. Do not infer an educational
   claim by rewriting a teacher's objective.
4. Add cursor pagination for deep feeds using the selected sort tuple and ID.
   Bind opaque cursors to normalized filters/sort and reject mismatches. Keep
   numbered pages for ordinary browsing. Cursor paging improves consistency
   when newer games arrive between requests, without promising a frozen snapshot.
5. Split expensive exact counts from page retrieval where measurements warrant
   it; use a labelled approximate count or omit it instead of showing stale
   exact-looking numbers.

## Search and discovery at larger scale

Use MariaDB full-text search first if its language/tokenization support fits the
catalogue. Otherwise maintain a search index as a projection of the authoritative
database, never as the only record of games or accounts. An outbox written in the
publish/moderate/update transaction drives idempotent indexing by game/version.
Retry failures, expose backlog age and provide a resumable reindex operation.

All Games/newest should still work from the database when search is unavailable.
Search results must recheck current publication visibility before rendering,
especially immediately after a moderator hides a game. Index removals, snippets,
facets and cached counts must respect the same restriction. Never expose private
draft text through suggestions or empty-result counts.

Popular currently means total plays. A future trending feed needs time-windowed,
deduplicated play events and abuse controls; do not label total plays “trending”.
Recently updated uses the existing update timestamp and a deterministic tie-break.

## Personal libraries and collections

Add favourites progressively: a unique `(user_id, game_id)` association with
authenticated, CSRF-protected add/remove actions and private saved views. Recheck
current game visibility whenever a saved item is displayed.

Collections need an owner, name, description, explicit private/unlisted/public
visibility and ordered item rows with unique collection/game pairs. Public
collections cannot make a private or quarantined game public. Creator pages can
feature public collections later. These tables and interfaces are planned, not
implemented buttons in the current release.

## Server thumbnail generation

Keep the existing server worker described in
[AUTOMATIC_SCREENSHOTS.md](AUTOMATIC_SCREENSHOTS.md): isolated browser process,
bounded jobs, current-version fingerprint, retries/backoff, heartbeat, and an
optional creator image override. Do not make catalogue reads launch a browser.
The worker must run on a verified server with its supported sandbox and schedule;
local renderer tests do not prove the production host can run it. A future queue
may move rendering off the web host while preserving the same ownership and
version checks. External providers may require an uploaded image if capture is
not available. Capturing the loaded screen does not mean the game plays itself.

## Tracing a missing upload safely

First obtain the exact title/URL, creator identity, approximate upload time and
the catalogue URL being checked. Confirm the upload response, dashboard state,
version row, original entry/source file, assigned categories, publication mode,
moderation events and live database/storage selection. Compare known uploads
independently; an old backup or a plausible configured path is insufficient.

`scripts/diagnose_catalogue.py --creator NAME [--title TITLE]` performs bounded
read-only checks from the verified running app environment. It never starts the
Flask factory, runs migrations, repairs accounts or writes status changes. It
uses SQLite read-only mode or a MariaDB read-only transaction and omits password
hashes, emails, source contents and arbitrary audit JSON. Save its output privately:
draft titles and creator metadata are not public diagnostics. The report marks
source authority as **unverified** until independently reconciled. No matching
row is not permission to re-create an account or replace a database.

Operational metrics should distinguish accepted uploads, committed versions,
publish/review outcomes, visible publication checks, catalogue latency and render
queue completion/failure. Correlate with a server-generated upload ID and existing
game/version IDs, avoiding source code, secrets and student information in logs.

## Validation and rollout

Local query measurements on 21 September 2026 used disposable SQLite databases
with 10,000 and 100,000 synthetic metadata rows and five repetitions per query.
These are development-machine medians, not production MariaDB latency or a load
test. Each request returned at most 24 cards.

| Query (including count) | 10k median | 100k median |
| --- | ---: | ---: |
| Newest | 5.59 ms | 88.16 ms |
| Recently updated | 7.63 ms | 158.15 ms |
| Category | 4.18 ms | 53.80 ms |
| Creator | 0.16 ms | 2.12 ms |
| Literal substring search | 23.99 ms | 304.04 ms |
| Deep numbered page | 11.15 ms | 169.50 ms |

The measurements support prioritizing indexed search, updated-date query plans
and cursor pagination before substantially larger catalogues. The current
thumbnail worker also loads its candidate list before applying its job limit;
move that discovery to bounded cursor scans or a durable queue as volume grows.
Neither local timings nor bounded HTML size prove concurrent server capacity.

Synthetic HTTP regressions exercise all ingestion methods, rejected uploads,
review approval, private statuses, category preservation, literal/educational
search, stable 24-row pages, retained filters, creator totals and bounded
pagination markup. Existing security and storage suites remain required.

Before claiming large-scale readiness, benchmark 10k/100k synthetic creations on
the actual database engine with common/rare filters, deep pages, creator/category
skew and concurrent publishes. Record query plans, p50/p95 latency and memory;
rehearse any additive index/schema changes on restored data. After an authorized
code-only release, verify the exact new upload in All Games, its category and
creator page, and play/download known originals. No deployment may overwrite
database, storage, secrets, original source packages or user-uploaded images.
