# Teachers.games 3.5.4

The place for classroom games made by teachers: a Flask site in Python 3.12, with MariaDB in production.

- **The site** is in `02-TEACHERS/backend/portal`. Its tests run with
  `python -B scripts/run_security_tests.py --scope portal` from that folder.
- **The contract schemas** it reads are in `03-SHARED/contracts`.
- **Installing it:** see `02-TEACHERS/documentation/INSTALL-TEACHERS-GAMES.md`. To install it on a VPS of its own, see
  `02-TEACHERS/backend/portal/deploy/vps/INSTALL-ON-A-VPS.md`. The Game Well can have an address of its own, see
  `GAME-WELL-ADDRESS.md` in the same folder.
- **The connector** is described in `02-TEACHERS/backend/portal/docs/CONNECTOR.md`. It is switched off until the settings
  file says `TEACHERS_CONNECTOR_OPEN="1"`.

## The recorded voices are not in this repository

The Game Well has 4,440 short recordings in ten languages. They have not changed since 3.5.2, so they are in the release
[voices-3.5.2](https://github.com/joeupandup/teachers.games/releases/tag/voices-3.5.2), one zip file for each language.
Put them back from the top folder of a clone:

```sh
gh release download voices-3.5.2 --repo joeupandup/teachers.games --dir voices-3.5.2
(cd voices-3.5.2 && shasum -a 256 -c SHA256SUMS.txt)
web=02-TEACHERS/backend/portal/game-well/web/assets
for zip in voices-3.5.2/*.zip; do unzip -q -n "$zip" -d "$web"; done
(cd "$web" && shasum -a 256 -c --quiet) < voices-3.5.2/voices-3.5.2-files.sha256
```

Git ignores that folder. Never add the recordings here. Without them the Game Well still works: texts that speak
by themselves stay silent, and a Listen button uses the voice of the device.

## What's new in 3.5.4

- A tool that has made a game can post it here by itself, in the name of the teacher who uses it. The site speaks the Model
  Context Protocol (MCP) at `/mcp`. The teacher signs in here once and presses Allow. The tool never sees a password.
- A game that comes this way goes through the same checks as one from the publish form, and a held game stays invisible.
- Teachers see their connected tools in their account menu and can disconnect each one.

## What's new in 3.5.3

- A right click or a long touch on a digital board opens no menu any more. Fields where somebody types keep theirs.
- A game that waits for a decision of staff is nowhere on the website: in quarantine, in a copyright check or in Link review.
- Game cards open the game at once. They show a big picture, a small creator and the points.
- Teachers can publish links from 16 services that build or host games. The form shows how the game looks here before it goes
  out. Services that forbid it open in a new tab.
- Every window of the Game Well leads to a game that can be played. 48 small games are new, three for each room.
- The camera of the Game Well follows the player by itself and cuts open what stands in front of them.

## What's in the Game Well

- It is drawn like a cartoon and has five corridors with 16 rooms, among them Healthy Food, a balance scale and a market stall
  for calculating, a writing desk, films about how the pyramids were built, a moon rover to drive, a night market with three
  selections of foods, and a chemistry lab.
- A teacher's game gets a window in the room that fits its topic. The website opens the Game Well through a well you can see.
- Fixed texts have recorded voices in ten languages. A computer made the voices. No real person was copied.
- Children can play alone or as a class with turns and one clock.

## Running the release

The portal serves the Game Well directly from `02-TEACHERS/backend/portal/game-well`. The compiled code and the artwork are
included. No Node build is needed for the website.

From the top folder, with the portal's Python dependencies and Node:

```sh
for test in checks/*_test.py; do
    [ "$test" = checks/game_well_test.py ] || python -B "$test"
done
```

`checks/game_well_test.py` builds the Game Well again from its original artwork. Some of that artwork is not in this
repository, so this test runs only on the full copy.

These tests use temporary accounts and made-up uploads. Keep site settings, data storage, teacher submissions and backups
outside this repository. Teacher submissions are loaded from each installation's own database and storage.

Noto Sans and Nunito use the SIL Open Font License. The strokes at the writing desk come from Make Me a Hanzi (Arphic Public
License) and KanjiVG (CC BY-SA 3.0). The licence files are next to the fonts and the strokes.
