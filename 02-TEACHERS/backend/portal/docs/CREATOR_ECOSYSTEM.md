# ClassBoard Games: cumulative evolution

Owner direction, 21 September 2026: **Extend what exists. Do not replace useful
workflows or reorganise the platform around a new provider.** Teachers should be
able to create anywhere, publish through ClassBoard, personalise their space,
discover other educators and build an identity around their educational work.

This contract supplements, and never relaxes, [DATA_PRESERVATION.md](DATA_PRESERVATION.md).
The game reconciliation is complete; saved-password acceptance remains owner-deferred. See the current preservation policy before deployment.

## First release slice

The existing Flask portal, games identity, uploaded files, player/emulator,
licences, rights attestation, moderation, version history, thumbnails, avatars,
source downloads and native remixes remain in place.

- **Add creation:** paste a complete HTML document with CSS/JavaScript, choose a
  normal finished project folder, upload a browser-ready ZIP, or import a public
  external creation URL. The server packages folder files without changing their
  bytes or relative paths, then uses the existing ZIP validation/storage/player.
  No creator-side archive step is required. Arbitrary source builds and additional
  HTML entry pages have not been introduced. See [PROJECT_UPLOADS.md](PROJECT_UPLOADS.md)
  for the local candidate and its activation status.
- **Three runtimes:** hosted, external launch (default for URLs), and optional
  external embed. All share the existing ClassBoard detail, catalogue,
  ownership, publish/review and reporting paths. Every external play page has
  a visible direct-launch link, including when embedding fails.
- **Creation metadata:** games, storybooks, question sets, flashcards, classroom
  tools, activities, presentations, simulations, quizzes, reading activities and
  teacher utilities. A learning objective extends existing age/level, subject
  focus, classroom mode, description/instructions, categories and thumbnails.
  Discovery can filter by creation type. Provider attribution stays secondary.
- **Creator spaces:** `/@username` on the current Portal host joins the retained
  `/teachers/username` route. Main-site domain routing is unchanged. Published creations are grouped by type; drafts stay private. Existing
  avatar/photo, bio, name and statistics carry forward. A full-width classroom
  cover sits above a compact identity row, with About on the right on larger
  screens and below on phones. The profile uses the page background, without an
  enclosing rounded panel. Cover photos or plain-text green boards are supported.
- **Page colours:** unrestricted graphical colour pickers and six-digit HEX
  input for background, accent/buttons, cards and text, with RGB readouts, five
  optional convenience swatches, live preview and saved profile settings.
  Low text contrast produces a warning and a readable text suggestion. Button
  text is selected automatically. The theme is scoped to the creator space.

## Additive data and runtime design

Migrations 11 and 12 add columns only, on SQLite and MariaDB/MySQL:

| Table | New fields | Existing-row defaults |
| --- | --- | --- |
| users | profile_theme | `{}` (application theme defaults) |
| users | cover_mode, cover_path, cover_text | `board`, empty, empty |
| games | creation_type, learning_objective | `game`, empty |
| game_versions | runtime_type, external_url | `hosted`, empty |

There is no table rebuild, ID remap, role/password change, file rewrite, source
replacement or user-data cleanup. Baseline schemas and numbered migration agree.
The migration can be rerun safely. The application's existing startup mechanism
applies pending migrations: **starting this candidate against a live database is
a data change and requires all preservation gates first.**

`games.ingest_path` remains the legacy hosted-byte-format discriminator, retaining
its existing CHECK/ENUM and integrations. For URL-only versions its compatibility
value is `paste`; it does not mean HTML exists. Runtime dispatch reads the current
`game_versions.runtime_type`. External versions have null HTML/source paths and
zero files/bytes. No artificial HTML wrapper is created. URL/mode changes create
new version rows; pointer rollback selects the original runtime and URL or files.
Switching between URL and hosted versions preserves every earlier version.

Only uploaded code is an immutable byte snapshot. An external version records an
address and launch mode; its remote contents may change or disappear. ClassBoard
does not claim source ownership, availability or historical remote snapshots.
URL-only versions expose no native source download or native remix action.
An earlier hosted version's downloads remain available by selecting that version.
Review-mode runtime changes require review again, and quarantine remains staff-owned.

Themes accept only four known keys with six-digit HEX values. No user CSS, HTML,
fonts, scripts or external URLs are evaluated. CSS variables include
`--profile-background`, `--profile-background-secondary`, `--profile-accent`,
`--profile-card`, `--profile-text`, `--profile-button` and generated button text.
Avatar/bio/theme/cover saves share the same database transaction. Older clients that
omit theme fields preserve existing values.

## Classroom covers and game screenshots

Teachers are encouraged to photograph an introduction on a physical or electronic
classroom board. A plain-text alternative creates a green cover with white Arial
lettering, up to 240 characters and five lines. An uploaded photo is decoded,
metadata-stripped, centre-cropped to 1600 × 520 and saved as WebP. Uploads are
bounded at 5 MiB/12 megapixels; SVG and animation are rejected. The introduction
also supplies the photo text alternative. Changing to a green board retains the
saved photo. Superseded cover bytes remain in private storage; only the current
photo is served through the stateless, active-verified-account cover route.
Older clients omitting cover fields preserve them.

Automatic screenshot generation is implemented as an optional website background
worker; production activation requires the actual host preflight and scheduler.
See [AUTOMATIC_SCREENSHOTS.md](AUTOMATIC_SCREENSHOTS.md) for its deployment status
and operating contract. Once enabled, saving a hosted game or public creation
link queues a 1280 × 720 screenshot without screen sharing, an agent, or keeping
the creator's browser open. The worker uses the current game/version as its
queue, so interrupted web requests cannot lose the job. Creator-uploaded images
are retained; automatic images refresh when the current version changes.

The **Upload screenshot** workflow remains an optional override. The upload
form no longer asks teachers to choose a browser or tab for screen sharing.
Failed automatic captures retry with bounded backoff, then offer a retry or
uploaded image. External sites requiring login or blocking automated
access may need a creator-supplied screenshot. No login bypass or universal
provider compatibility is claimed.

Responsive checks cover 320–3840 CSS pixels. Large classroom screens receive
larger text and touch targets; narrow screens stack About below identity. These
are browser viewport checks, not a claim of physical-device certification.

## External adapter boundary

The submission examples lead with **ChatGPT Sites**, followed by Claude Artifacts,
Gemini Canvas, Canva Code, Lovable, Base44, Replit and v0. These are places where
teachers create, publish and host their work. ClassBoard brings their public,
playable links into its educational library; the original platform keeps hosting
the creation. Use the platform's Publish or Share link and check access while
signed out. This order reflects the owner's expected starting workflow, without
making any provider mandatory or changing the native code/upload workflows.

`app/services/creations.py` is provider-independent. Known hostname labels are
presentation hints; unknown public HTTPS DNS hosts work too. These labels are
not compatibility or affiliation claims. No provider API, OAuth or account link
is required. There is no server fetch, scraper, proxy or DNS lookup during submission. The separately enabled screenshot worker later renders the public URL through a bounded, anonymous, public-HTTPS-only network broker; it never fetches local/private addresses or sends portal credentials.
Validation rejects active schemes, credentials, explicit IP/local names, custom
ports, ambiguous host syntax and ClassBoard's own origins. Syntax validation
cannot prove DNS resolution, public availability, ownership or safe content.

External embeddings use the existing restrictive sandbox permissions and a
page-specific exact `frame-src` origin. They gain no same-origin, pop-up, form or
top-navigation permission. External launches use `noopener noreferrer` and
identify their destination. The provider's own rules still apply. Some sites
will not run under these restrictions; use the launch path. No workaround
strips provider security headers or promises automatic detection of embed success.

Browser iframe load/error events cannot reliably establish successful embedding;
see [MDN's iframe reference](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/iframe).
The contrast helper follows relative luminance and the 4.5:1 normal-text target
described by [W3C WCAG contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html).
Warnings preserve creative freedom and do not constitute a full accessibility audit.

## Progressive roadmap

Follow-on work should add capabilities in bounded releases, keeping existing
URLs, ownership and all source versions compatible:

1. Collections, saves/favourites and featured creations, then follows and creator
   discovery. Define ownership and visibility before adding relationship tables.
2. Gradients, background images/patterns/textures through safe theme fields and
   existing asset validation, without accepting arbitrary page CSS or scripts.
3. Card styles, radius, shadows, button styles, typography and spacing settings.
4. Reorderable, show/hide profile sections and featured modules; later a block
   layout editor with preserved accessible reading order.
5. Moderated comments, ratings, activity feeds, richer creator statistics and
   trending signals. Existing play counts measure play-page openings; they do
   not prove remote gameplay completion.
6. Parent participation, home-learning collections and favourite educators.
   Keep account permissions separate from audience/profile preferences; this
   release does not change teacher roles or introduce child accounts/tracking.
7. Optional provider/repository adapters, richer tagging/skills/school-level
   fields and explicit external remix provenance when the provider permits it.

No future integration should remove pasted code, file/project uploads, the native
runtime/emulator, or the educational library. New services feed the ClassBoard
ecosystem; ClassBoard's identity and durable educational organisation remain primary.
