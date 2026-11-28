# Teachers.games

The place for classroom games made by teachers: a Flask site in Python 3.12, with MariaDB in production.

- **The site** is in `02-TEACHERS/backend/portal`. Its tests run with
  `python -B scripts/run_security_tests.py --scope portal` from that folder.
- **The contract schemas** it reads are in `03-SHARED/contracts`.
- **Installing it:** see `02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md`. To install it on a VPS of its own, see
  `02-TEACHERS/backend/portal/deploy/vps/INSTALL-ON-A-VPS.md`.

This repository holds code and fixed assets only: no settings, keys, accounts or content. The fonts are Noto Sans and
Nunito, under the SIL Open Font License; their licence files sit beside them.

Made from the ClassBoard and Teachers workspace at commit 736ad3195e25889297b8d827f306b75774b893cb.
