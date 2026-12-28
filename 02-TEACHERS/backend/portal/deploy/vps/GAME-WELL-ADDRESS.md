# The Game Well at gamewell.teachers.games

On 28 December 2026 the owner chose this address as the Game Well's default address, and confirmed that they own teachers.games. Release 3.5.3 and every later one can serve it. It stays switched off until the setting `GAME_WELL_ORIGIN` is there, so the release can go live first and the address later. The DNS change, the certificate and the setting are changes to the live site: they need the owner's clear yes.

The website stays at https://teachersgames.org. teachers.games and www keep forwarding there, as today.

## What visitors notice

- **The Well stands at the root**: https://gamewell.teachers.games/, `/?at=place:moon`, `/studio.html`. Everything else at that address (a sign-in, a game's page) is sent to the website. Nobody can sign in, publish or change anything there.
- **Old links work.** `/game-well/` on the website is a small page now. It shows the colour of the cloud for a moment and goes on to the new address with the same question part. The game links of teachers, printed QR codes and bookmarks need no change.
- **Teachers keep their own GameBot.** The website's sign-in stays with the website. The small page hands over a signed pass that is good for five minutes and shows a name and a profile picture, nothing else. The Well asks the server each time whether that sign-in still stands, so signing out on the website ends it there too.
- **Medals, passport and settings move along.** A browser keeps them for each address apart. The small page packs them, and the Well unpacks them. Whoever opens the new address first is sent over the website once, and at most twice a day after that. This takes about a second.
- **A school's filter may not know the new address.** The small page asks first whether it can be reached. If not, the Well opens at the older address, as it does today (`/game-well/?stay=1`). Schools that keep a list of allowed addresses should add gamewell.teachers.games.
- **Points.** A browser can count one play for each game and day on each of the two addresses.

## Before you begin

Release 3.5.3 or a later one is live, `https://teachersgames.org/health/ready` answers with its version, and `https://teachersgames.org/game-well/` opens the Well as before. Make the usual backup.

## 1. The name

At the registrar of teachers.games, add one record: type A, name `gamewell`, with the address that teachers.games has today (`dig +short teachers.games`). Add an AAAA record only if teachers.games has one. Then wait until this shows the same address:

```bash
dig +short gamewell.teachers.games
```

## 2. The certificate

As root, in the release's `02-TEACHERS/backend/portal` folder. The new address gets a certificate and an nginx file of its own. The site's own ones are not touched.

```bash
install -m 0644 deploy/vps/nginx-game-well-http.conf /etc/nginx/sites-available/game-well
ln -sfn /etc/nginx/sites-available/game-well /etc/nginx/sites-enabled/game-well
nginx -t && systemctl reload nginx
certbot certonly --webroot -w /var/www/acme --cert-name gamewell.teachers.games -d gamewell.teachers.games
install -m 0644 deploy/vps/nginx-game-well-https.conf /etc/nginx/sites-available/game-well
nginx -t && systemctl reload nginx
```

Let's Encrypt renews it with the others, and the hook that reloads nginx is already in place. Until step 3 the new address answers `400 This address does not serve Teachers.games.`, which is right.

## 3. The setting

Add this line to `/srv/teachers-games/data/teachers.games.env`:

```
GAME_WELL_ORIGIN="https://gamewell.teachers.games"
```

The site refuses to start with any other value. Ask before restarting:

```bash
runuser -u teachers -- env CBG_ENV_FILE=/srv/teachers-games/data/teachers.games.env PYTHONDONTWRITEBYTECODE=1 \
  /srv/teachers-games/release/.venv/bin/python -B -c "import app.config as c; print(c.GAME_WELL_ORIGIN)"
systemctl restart teachers-games
```

The background workers read the same file. They do not use the address and need no restart for it.

## 4. Look

```bash
curl -s https://gamewell.teachers.games/ | grep game-well-website
curl -sI https://gamewell.teachers.games/login | grep -i location
curl -s https://teachersgames.org/game-well/ | grep -c 'id="door"'
curl -sI https://teachersgames.org/game-well/here | grep -i access-control-allow-origin
curl -s "https://teachersgames.org/game-well/?stay=1" | grep -c 'id="game-entry"'
```

In this order: a line that names https://teachersgames.org, `https://teachersgames.org/login`, `1`, `https://gamewell.teachers.games`, `1`.

Then in Google Chrome:

1. On https://teachersgames.org, signed in, press "Game Well". The address bar shows gamewell.teachers.games, without anything behind a `#`, and the GameBot has the teacher's own picture.
2. Play one of the teachers' games in the Well and come back. Press the book at the top left, then the button to the website.
3. Sign out on the website and open the Well again: the usual GameBots.
4. In a private window, type gamewell.teachers.games. The Well opens after a moment in the cloud.
5. Open an old link, for example https://teachersgames.org/game-well/?at=place:moon.

## Going back

Take the line out of the settings file and restart the site. `/game-well/` on the website is the Well again at once. The line that is commented out in the nginx file sends visitors of the new address back there. Medals that were won at the new address stay in those browsers and are there again when the address is switched on.

## Where it is in the code

`app/clean_instance.py` (both addresses and what the second one serves), `app/services/well_address.py` (the small page, the pass), `app/static/js/well-door.js`, `app/templates/public/well-door.html`, and in the private source of the world `GameWell/world/js/core/arrive.js`. Checks: `checks/well_address_test.py` and `GameWell/tests/unit/arrive.test.mjs`.
