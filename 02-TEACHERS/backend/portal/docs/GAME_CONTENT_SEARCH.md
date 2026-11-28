# Search inside uploaded games

Owner direction, 7 October 2026: search the words inside games, with title
matches first, game-content matches next, and topics and other metadata after
those. This is implemented locally; no release has been uploaded.

## Ranking

Every non-stopword query term must match somewhere in the game document. Terms
can span its title, playable content and metadata. Results are grouped in this
order:

1. All required terms match the title.
2. Some required terms match the title; the others match elsewhere.
3. No title terms match, but at least one term matches inside the game.
4. Only topics, categories, descriptions, objectives or creator information match.

Relevance orders results within each group by default. Explicit Newest, Title,
Most opened and Most recommended sorts order each group, retaining the priority
above. Empty-query browsing and daily discovery order are unchanged.

Case, Latin accents and supported Traditional/Simplified Chinese character
variants are folded consistently. Game content supports words, prefixes, light
word forms and the existing small synonym list. Expensive fuzzy matching remains
on short metadata fields. This is static text matching, with no trained semantic
model or guarantee of understanding a teacher's intent.

## Content covered

The extractor runs when an immutable version is stored, including drafts, or
when a legacy version is explicitly published/backfilled. It reads the entry file
and local text assets inside its playable directory:

- HTML text, accessible labels, image alternatives and input placeholders.
- Literal question/UI strings in inline and local JavaScript files.
- JSON values, including embedded JSON question data.
- Local TXT and CSV text.

HTML comments, stylesheets, JavaScript comments and unquoted code identifiers
are excluded. A static string extractor cannot reconstruct all template
expressions, computed/encoded strings, remotely loaded question banks, image-only
words or speech. External game links keep metadata search; no remote site is
fetched. JS parsing is deliberately static and does not execute uploaded code.

## Preservation and bounds

There is no new schema migration, game rewrite, network fetch or archive
extraction. Derived text is stored per immutable version under
`validation_json.classboard_search`, with a format number and bounded text.
Existing validation fields, original uploaded bytes and every prior version
remain intact. Only currently published games enter a search, for anonymous,
owner and staff viewers alike. Publication status is checked on every request.
The query selects only the current version's stored text, using the same pointer
and legacy missing-pointer fallback as the player. Replacement and rollback
therefore select the corresponding saved snapshot.

Paths use the existing per-game/version storage jail. The reader skips symbolic
links, hard links, non-regular files and hidden paths, and opens each asset path
component without following links. Index creation refuses a missing/unsafe
hosted entry; unsupported or malformed auxiliary content has partial coverage.
Extracted text and storage paths are not added to public catalogue cards.

Search and browsing never inspect game files or build file inventories. The
64-package extraction cache is only a convenience during ingestion/backfill;
catalogue size and worker restarts cannot evict saved search coverage. The saved
text assumes immutable uploaded versions: it does not detect out-of-band file
changes or storage corruption on each query. Storage integrity needs its own
preservation checks.

Work is bounded to 256 text files and 4,096 directory entries per package, 4 MiB
per file, 16 MiB read per package and 100,000 extracted characters. The entry
file is considered first. Larger packages may therefore have partial coverage.
There is no large-catalogue performance certification; the catalogue still
scores candidates in Python.

## Existing-version backfill

Legacy versions without the current index format retain title/metadata search
until an explicit backfill or publication indexes them. There is no automatic
startup migration or request-triggered write. Do not release this change while
known existing games still lack their reviewed backfill.

`scripts/index_game_search.py` defaults to a read-only plan, reports database
identity and counts without exposing extracted text, and optionally accepts
`--game-id`. It never starts Flask, runs startup migrations, seeds accounts or
creates a missing SQLite database. After reviewing the plan, `--apply` also
requires `--expect-database` with that exact identity. It updates only missing
derived metadata, preserves other validation fields and is idempotent. A corrupt
metadata row, unavailable hosted entry or changed metadata aborts the transaction.
The explicit identity check does not prove that serving workers use that source.

For production, follow `DATA_PRESERVATION.md`: establish the authoritative source,
preserve a complete paired baseline and independent copy, rehearse restoration
and the backfill in staging, compare all non-index rows/fields and original file
bytes, then obtain the required owner approval. No production backfill has run.

## Local verification

The focused content/search/catalogue suite passes 38 tests, including:
content-only matches, title/content/topic priority under explicit sorts,
multiword queries across fields, Unicode and question-data extraction, version
replacement/rollback, private-state exclusion after cache warming, source byte
preservation, path poisoning, links, missing assets, cache reuse and read bounds.

The full portal scope ran 930 tests: 923 passed, six historical browser
placeholders skipped, and one unrelated interactive bootstrap subprocess test
failed. An isolated PTY probe confirms the normal sandbox refuses `/dev/tty`
with `PermissionError: [Errno 1] Operation not permitted`. That test has not been
claimed as passed. External/workspace audits were not rerun for this follow-up;
the earlier dependency release blockers remain recorded in the integration report.

The results above are historical. The 8 October persistence follow-up adds
regressions for more than 64 published games with extraction/inventory forbidden
during search, explicit/idempotent backfill, preserved metadata/bytes, legacy
publication, and CLI read-only/missing-database/transaction rollback behavior.
The current run is recorded in `CLAUDE_FOLLOWUPS_2026-10-08.md`.

Evidence is retained permanently outside the checkout, the public site, and any release folder.
The earlier release ZIP predates this feature and must be rebuilt before release.
The existing data-preservation, migration-15 staging and fresh deployment-approval
requirements continue to apply.
