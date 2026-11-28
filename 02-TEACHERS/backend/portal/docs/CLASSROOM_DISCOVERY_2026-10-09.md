# Classroom discovery, anonymous play and activity

This is a local candidate. No upload, remote staging, production migration or
deployment is authorized by this document. Follow `DATA_PRESERVATION.md` and the
enclosing `docs/SITE_ISOLATION_PLAYBOOK.md`. School sites and original games
remain outside the change scope.

## Teacher-visible changes

- Home and Games include a Top 10 “Popular now” rail on desktop. On phones the
  chart sits above the games, with a scrollable list. It uses seven UTC calendar
  days including today, ordered by recorded starts, publication date and ID.
  Only currently published games belonging to active accounts qualify. There
  are no fabricated entries, fallback page-open counts or paid placements.
- Game pages offer up to four more games by their creator and up to four games
  by other creators sharing a subject, category or topic words in stored
  metadata. No unrelated filler or uploaded-package reads are used. Permission
  and publication checks run again on each request.
- The concern dialog works without an account, including an explicit incorrect
  educational content reason. The classic form also works without sign-in.
  Reports enter the existing moderation queue; reporting does not remove or
  rewrite the game. CSRF, rate limiting, duplicate suppression and escaped
  display remain in place. Anonymous identity cannot be supplied by the client.
- Public `/g/<code>` links include a typo check and resolve to current published
  game pages. Invalid, private, suspended-owner and removed games return 404.
  Temporary redirects respect slug and publication changes. Share, copy and QR
  use the short URL. The portal hostname remains part of the short link.
- `/school-it` is public, translated and available without JavaScript. It lists
  the actual configured portal/player origins and explains external provider
  dependencies. It includes five checks on the real classroom board.

Published games and their public player remain available without signing in.
The classic play page now has an explicit Play button, matching the modern
player. Private preview authorization and the sandbox are unchanged. There is
no tracking code added to uploaded game files.

## What the measurements mean

Migration 17 creates three empty additive tables. It does not infer past
activity, update existing game counters or create any awards or accounts.

- A **play start** is a trusted-page Play activation or external launch click.
  It is intent to start, not proof of game loading, completion, a person, a
  classroom session or educational usefulness. Direct page opens do not count.
- A **share click** is a share destination, copy-link or share-image action.
  It does not prove that anything was delivered or shared successfully.
- Starts and shares count at most once per game, event and UTC day for a
  browser session or signed-in account. Signed-in creators' own activity is
  excluded. Cookie resets and determined manipulation cannot be fully prevented;
  this is a useful activity chart, not an audited unique-user ranking.
- Per-day counts persist without IP addresses, browser user agents or pupil
  information. Temporary daily HMAC receipts include no raw visitor identifier
  and are pruned after eight days when activity is next recorded. They use the
  existing trusted portal session; player and public-library endpoints stay
  credential-free. Existing separately hashed security rate buckets still apply.
- **Games successfully published** counts each game once on an observed
  transition into published status after tracking begins. It is committed in the
  publishing transaction. Drafts, review submissions, failed transactions,
  metadata edits, version replacements and repeat publishes of the same game
  do not inflate it. An old game re-published after tracking begins can count
  once; historical published games are not backfilled.
- **Creators publishing again** counts creators with at least two recorded
  game publications, or with another public game when a new one is published.
  Historical unpublished games with no recorded publication cannot establish a
  prior success reliably and are not guessed from timestamps.

The admin page shows all four totals. My creations shows the creator's recorded
play/share activity for games they currently own and their publishing total.
The legacy `play_count` remains labelled **play-page opens** and is separate.
Client instrumentation can be blocked or fail; playback and sharing continue.

## Verification and release requirements

New synthetic HTTP tests cover anonymous play, CSRF, identity forgery,
concurrent deduplication, chart windows/limits/visibility, short-link changes,
related-game permissions, report escaping, publishing rollback/review mode and
additive migration DDL. Browser checks cover signed-out touch play, fullscreen,
short-link share, public reporting and Russian phone layouts. These are browser
checks, **not a physical interactive-board acceptance result**.

Before a release, finish the full current-tree multi-repository gate and resolve
its blockers. For migration 17, as for 15 and 16, identify and reconcile the
authoritative production database/storage, obtain a consistent complete paired
backup and independent copy, rehearse restore and run MariaDB staging checks.
Verify existing user login, game/version ownership, play and downloads. Preserve
writes during cutover and rollback. Do not invoke the retired migrator or
bootstrap/reset an account to bypass missing evidence. Obtain the owner's
explicit go-ahead before any upload, including remote staging.

The local demo database, game packages, accounts, counters, runner and review
controls are outside the runtime release. Never package them or any production
database, storage or secrets with the code.
