# Make your own game — local working copy, 8 October 2026

The teacher resource page is implemented at `/make-a-game`, with links in the
ClassBoard header, mobile navigation and footer. The design follows the owner's
reference: three short steps, a responsive grid of ten services, Create buttons,
import-method badges and expandable instructions. It links to Game recipes and
the existing publish form. It adds no database migration or write endpoint.

The local working version is `http://127.0.0.1:5067/make-a-game?lang=en`.
`/preview/open/make-game` opens it using the separate synthetic creator session.
The preview helpers, accounts, games, resource files and review tools stay outside
the source checkout and every deployment payload. Nothing was pushed, uploaded,
remotely staged or deployed for this task.

## Content and teacher workflow

Following the owner's 8 October correction, the ten cards are ChatGPT, Claude,
Gemini Canvas, Rosebud AI, Canva Code, Replit Agent, Bolt.new, Lovable, Base44 and v0.
Each card now displays a locally stored official service logo.
This is an editorial starting order for small classroom games, not an empirical
benchmark or a guarantee of a provider's quality. No provider game builds were
benchmarked during this work. Each card cites its official guide, checked on
8 October 2026. Its Create button opens the actual service in a separate tab.

Filters show all ten tools, five easy starting options, three HTML-paste options
or nine public-link options. A copyable starter prompt asks for a self-contained
HTML game with large classroom text, keyboard/touch controls and no server or
API keys. The imported result must still be played and checked by its teacher.

The guide distinguishes complete HTML/static ZIP uploads from externally hosted
server projects. It tells teachers to test public links while signed out.
Claude currently requires an account to use newly shared artifacts, so its card
recommends standalone HTML instead. The ChatGPT card describes Sites' paid-plan,
age and workspace limits. Base44 recommends a published public link without
required login; downloaded projects may still depend on its hosted services.
Cursor and Devin Desktop (the current Windsurf destination) are supplementary
links for teachers who want to work with larger code projects.

The page has all ten platform languages, light/dark appearances, keyboard-operable
filters and 44px Create targets. Cards use four columns at a wide desktop, two at
medium widths and one on phones. Descriptions, guides and normal links are also
server-rendered and readable without JavaScript; filters and Copy enhance that
HTML when JavaScript is available.

## Maintenance

`app/services/data/make_game_tools.json` is the single reviewed registry shared
by the portal and the ClassBoard-only static builder. Update its reviewed date,
provider features and official sources together. The Python guide reader caches
only this bundled editorial registry and makes no remote requests.

Interface copy lives in `app/static/revival/locales/*.json`. Regenerate
`app/static/revival/i18n-complete.js` with `scripts/build_revival_locales.py`;
never replace it with an external agent's generated bundle. Teacher-authored
game, recipe, profile and curriculum text is unaffected.

The website's isolated revival builder now generates 40 pages, including the
resource page in each language. Its route/file allowlist still excludes school
sites, local fixtures, databases, storage and secrets. Existing candidate release
archives predate this feature and need a fresh code-only build/manifest review
before release approval.

## Verification and remaining release blockers

Four feature tests cover all ten server-rendered languages, usable actions,
registry/translation/source integrity, sitemap/navigation and unchanged accounts,
original game versions and storage. The strict five-principal authorization
matrix includes the new public GET route and retains exact route-inventory
checks. After correcting the guide's JSON attribute transport to use ordinary
Jinja autoescaping, the six focused feature/security checks passed.

The initial page implementation's full multi-repository gate completed all 15 steps: **13 passed,
two failed**. All 299 recorded runtime/test/build input hashes stayed
unchanged during the run. The Python workspace suite ran 1,191 tests with
seven historical skips, no errors and only the two existing npm-audit subtest
failures: 14 high findings in each website/Engine lock. The other failed step is
the Engine Python audit: Werkzeug 3.1.8, GHSA-g6x2-hccm-hh4m, fixed in 3.1.9.
These dependency audits remain release blockers. The portal Python/browser
audits, website/Engine tests, lint/types, source scans, contracts, release
packaging, 40-page static bundle and real Chrome player/curriculum gate passed.
The initial gate's two JSON-template guard failures and subsequent fixed gate
are both retained; the guards were not relaxed.

Visible local browser review checked filters/counts and keyboard operation,
expanded import guides, a real clipboard paste of the 290-character starter
prompt, the normal publish form, both appearances and all ten locales at 1280px
and 390px. A 320px English check also had no horizontal overflow. The final
security fix was loaded into the working preview and its filters checked again.
No game was submitted as part of this guide review.

The protected school/shared tree's 2,228 hashes and the immutable original
portal snapshot's 808 hashes still match. The isolated preview retains all
six accounts, eight games/versions, five ratings, twelve folders, eighteen
curriculum items and fifteen storage files unchanged. Only the normal creator
last-login timestamp is excluded from account comparison.

This feature performs no production preservation or MariaDB acceptance. The
existing migrations 15 and 16 create tables at startup, so the full
[DATA_PRESERVATION.md](DATA_PRESERVATION.md) gates still apply before an approved
production startup: authoritative source reconciliation, consistent complete
backup plus independent copy, verified restore, exact-candidate MariaDB staging
and a rollback/concurrent-write plan. The owner's Joe/login/data hold remains
authoritative. Deployment and remote staging still require explicit owner
approval. Follow the website's site-isolation playbook and leave Wellesley and
every school site unchanged.

Private evidence stays outside the checkout, the public site, and any release folder.
It includes before snapshots, full gate logs and source identities, browser
review evidence, desktop/phone screenshots, data/file comparisons and a task-only
patch. These local checks establish no production data or login repair.

## Owner follow-up: order, logos and runnable folder

See [MAKE_GAME_LOGOS_AND_LOCAL_DEMO_2026-10-08.md](MAKE_GAME_LOGOS_AND_LOCAL_DEMO_2026-10-08.md)
for the newer source identities, full gate plus unchanged-tree player recheck,
logo origins and the separately runnable demonstration folder. Earlier gate
results above remain historical evidence for the initial page implementation.
