# Teachers.games Lessons operations

Teacher Lessons use the existing versioned tables from migration 21. Migrations 23–27 add delivery and trust, private source snapshots, search state, moderation, teacher activity and organization, and voice jobs and grants. Migration 22 is reserved. Archiving and deletion use the owner and revision checks. Keep the original data export when reversing a migration.

## Release controls

| Setting | Initial value | Scope |
|---|---|---|
| `CBG_LESSONS_ENABLED` | `1` | The maker record API, library, phone and trusted preview routes. The existing game and Playlist pages have their own routes. |
| `LESSON_BOARD_LIVE` | `0` | Board requests governed by release L and shared-host capacity. |
| `LESSON_BOARD_SEARCH_LIVE` | `0` | Live search and public share lookups. A resting search returns `503` with `Retry-After: 30`. |
| `LESSON_CODE_SHARE` | `0` | Code creation, move and manual lookup. Existing code records and tombstones are retained. Enable after owner review, native safety approval and the independent gate. |
| `LESSON_PAIRED_PLAYLIST_SAVE` | `1` | Board proposal and signed-in phone confirmation of a saved Playlist. |
| `LESSON_LISTING` | `review` | Queue every revision for an editor. `off` closes submissions. `open` needs `LESSON_OPEN_LISTING_APPROVED=1` and the explicit approved language list. |
| `LESSON_VOICE` | `off` | Teacher reads. Saves enqueue no voice job. The test-only `stand-in` requires explicit fixture configuration and synthetic data. |

Production board origins are `https://classboardgames.com` and its `www` host. Explicit loopback origins can be added in local development with `LESSON_BOARD_DEV_ORIGINS`. Keep the real board origin and its `connect-src` in sync with integration release L. Capacity at the application edge still needs host measurements.

Keep the Ed25519 seeds outside the application and served files. `LESSON_SIGNING_KEY_FILE` and `LESSON_SIGNING_KID` are for public/shareable use. `LESSON_PAIR_SIGNING_KEY_FILE` and `LESSON_PAIR_SIGNING_KID` are separate. Use a `pair-` key id for the second signer and pin it solely for the live pairing audience. Never publish that pin in a public lesson-file verifier. The local fixture uses synthetic seeds.

## Search

`scripts/build_lesson_search.py` first reports the database identity without writing. The reviewed minute job uses `--build --expect-database` with that exact identity. The job leases one builder, checks file lengths and digests, then activates a complete generation in the database. The reader rechecks current eligibility and can fall back to a prior verified generation. Search results are derived from public revisions. The signed-in owner search reads its own scoped rows separately.

## Moderation and withdrawal

Use **Lesson library review** to open the immutable submitted version, read its lines and marks, and approve it or request a fix with a reason. An edit or new projection needs another review. Configure `LESSON_APPROVED_LISTING_LANGUAGES` only for approved languages. Keep the native and unseen safety checks in the release record.

For a confirmed takedown, use the lesson or rights-request action in the review queue. In the same transaction the portal hides the listing, contracts search eligibility, revokes its public references and removes its cached shelf seal. The teacher's original remains editable. The publisher and carousel carry the removal to the play origin under the integration refresh policy. Public shelves use version-pinned keys and verified digests and can be built while manual codes are off.

`scripts/refresh_lesson_activity.py` has a read-only identity plan. The scheduled refresh uses `--apply --expect-database` with that identity and recalculates teacher history, board eligibility and ranking signals. Anonymous boards have a separate receipt and never count as eligible teachers.

## Voice

`scripts/run_lesson_voice_worker.py` exits in off mode before opening the database. A local synthetic run requires `LESSON_VOICE=stand-in`, `CBG_DEV=1`, `--synthetic` and an existing fixture database and storage paths under the temporary directory. It uses only generated tone clips. Keep phase 6's real service and device-speech approval pending the owner and OP-25.

The worker pins exact revisions, checks eligibility before processing and keeps clips by spoken form and recipe. A private pack is bound to the signed lesson key, digest and byte count and is available only to the live pairing that received it. Switching off returns the original silent envelope. Revocation removes affected grants and prunes clips once their last grant is gone. The carousel owns the later on-cue application and public pack path.

Run the portal runner, approved Chrome gate and upload-progress Node tests from the portal directory. Use the build status for locally verified results, optional source availability and deployment gaps.
