# Teachers.games 3.3

The place for classroom games made by teachers: a Flask site in Python 3.12, with MariaDB in production.

- **The site** is in `02-TEACHERS/backend/portal`. Its tests run with
  `python -B scripts/run_security_tests.py --scope portal` from that folder.
- **The contract schemas** it reads are in `03-SHARED/contracts`.
- **Installing it:** see `02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md`. To install it on a VPS of its own, see
  `02-TEACHERS/backend/portal/deploy/vps/INSTALL-ON-A-VPS.md`.

## What's in 3.3

- Game Well includes a classroom gallery, 16 built-in games, a meadow, a working hive and a farm. The gallery uses published teacher games with verified gameplay images.
- Paper & Whiteboard Activities have a separate creation form and library filter. Administrators can review links and quarantine submissions.
- The public LudusBench guide and submission interface are included. The site accepts checks only when an isolated worker is configured.
- Browser icons and preview images cover the main site, Game Well, classroom activities and LudusBench.

## Running the release

The portal serves Game Well directly from `02-TEACHERS/backend/portal/game-well`. The release includes compiled code and artwork. No Node build is needed for the website. The source integrations in `GameWell/` and `Brand/` use separate authoring inputs when rebuilding the artwork and games.

With the portal's Python dependencies and Node available, run the 3.3 regression checks from the repository root.

```sh
python -B -m unittest discover -s checks -p '*_test.py' -v
```

These tests use temporary accounts and synthetic uploads. Keep site settings, data storage, teacher submissions and backups outside this repository. Teacher submissions are loaded from each installation's own database and storage.

Noto Sans and Nunito use the SIL Open Font License. The licence files are alongside the fonts.
