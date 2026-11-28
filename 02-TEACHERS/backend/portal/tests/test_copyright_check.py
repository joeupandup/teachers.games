"""D94: the copyright check sorts what it finds into sure signs (held), maybe signs (quiet) and nothing (clear).

All games, pictures, sounds and fonts here are made up by the test. Nothing is fetched from anywhere.
"""
import io
import json
import os
import random
import re
import struct
import tempfile
import unittest
import zipfile
from unittest import mock

from tests import test_security_remediation as security

PAGE = ("<!doctype html><html><head><meta charset=\"utf-8\"><title>{title}</title></head>"
        "<body><h1>{title}</h1>{body}</body></html>")


def picture(seed, size=96, fmt="PNG"):
    """A made-up picture with shapes (so a resized copy keeps its look) and a little noise (so it is over 2 KB)."""
    from PIL import Image, ImageDraw
    rng = random.Random(seed)
    image = Image.new("RGB", (size, size), (rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    draw = ImageDraw.Draw(image)
    for _ in range(6):
        x, y = rng.randrange(size), rng.randrange(size)
        r = rng.randrange(size // 8, size // 3)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    pixels = image.load()
    for x in range(size):
        for y in range(size):
            red, green, blue = pixels[x, y]
            n = rng.randrange(-6, 7)
            pixels[x, y] = (max(0, min(255, red + n)), max(0, min(255, green + n)), max(0, min(255, blue + n)))
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def tagged_png(text):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("Copyright", text)
    image = Image.open(io.BytesIO(picture(7)))
    out = io.BytesIO()
    image.save(out, "PNG", pnginfo=info)
    return out.getvalue()


def id3_mp3(kind, text):
    """An ID3v2.3 tag with one text frame, then filler that stands in for audio."""
    frame = kind + struct.pack(">I", len(text)) + b"\x00\x00" + text
    size = len(frame)
    syncsafe = bytes(((size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F))
    return b"ID3\x03\x00\x00" + syncsafe + frame + (b"\xff\xfb\x90\x64" + bytes(413)) * 8


def mp3_with_isrc(code):
    """An MP3 with a TSRC (recording code) frame."""
    return id3_mp3(b"TSRC", b"\x00" + code.encode())


def wav_with_source(source):
    """A WAV whose RIFF INFO list has an ISRC field. In WAV that field means "source", not a recording code."""
    text = source.encode() + b"\x00"
    info = b"INFO" + b"ISRC" + struct.pack("<I", len(text)) + text
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 8000, 1, 8)
    body = b"WAVE" + fmt + b"LIST" + struct.pack("<I", len(info)) + info + b"data" + struct.pack("<I", 4000) + bytes(4000)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def font_with_names(*names):
    """A minimal TrueType file whose only table is 'name' (enough for the check to read who made it)."""
    strings = b"".join(name.encode("utf-16-be") for _id, name in names)
    records, offset = b"", 0
    for name_id, name in names:
        raw = name.encode("utf-16-be")
        records += struct.pack(">HHHHHH", 3, 1, 0x409, name_id, len(raw), offset)
        offset += len(raw)
    table = struct.pack(">HHH", 0, len(names), 6 + 12 * len(names)) + records + strings
    header = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0)
    record = struct.pack(">4sIII", b"name", 0, 12 + 16, len(table))
    return header + record + table + bytes(2048)


def package(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


class CopyrightCheckTests(unittest.TestCase):
    """Uses the security fixture by composition, so its own tests are not collected a second time."""

    def setUp(self):
        self.f = security.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def __getattr__(self, name):
        if name == "f":
            raise AttributeError(name)
        return getattr(self.f, name)

    # --- helpers ---------------------------------------------------------------------------------------------
    def post_html(self, title, body="<p>Count with us.</p>", client=None, action="publish"):
        with self.post(client or self.owner, "/dashboard/games/new", {
            "title": title, "ingest_path": "paste", "html": PAGE.format(title=title, body=body),
            "licence_id": str(self.licence), "action": action, "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:300])
        return self.row(title)

    def post_zip(self, title, files, client=None):
        files = {"index.html": PAGE.format(title=title, body="<p>Play.</p>"), **files}
        with self.post(client or self.owner, "/dashboard/games/new", {
            "title": title, "ingest_path": "static_zip", "html": "",
            "package": (io.BytesIO(package(files)), "game.zip"),
            "licence_id": str(self.licence), "action": "publish", "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:300])
        return self.row(title)

    def row(self, title):
        with self.db() as db:
            return dict(self.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))

    def check(self, game):
        with self.db() as db:
            row = self.fetchone(db, "SELECT * FROM copyright_checks WHERE game_id=? ORDER BY id DESC LIMIT 1",
                                (game["id"],))
            return dict(row, findings=json.loads(row["findings"])) if row else None

    def signs(self, game):
        return sorted({item["sign"] for item in self.check(game)["findings"]})

    def listed(self, title):
        body = self.anon.get("/api/library/catalogue?sort=new").get_data(as_text=True)
        return title in body

    # --- clear, quiet, held ----------------------------------------------------------------------------------
    def test_a_clean_game_is_clear_and_listed(self):
        game = self.post_html("Fraction Pizza Shop")
        self.assertEqual(game["status"], "published")
        self.assertEqual((self.check(game)["level"], self.check(game)["state"]), ("clear", "cleared"))
        self.assertTrue(self.listed("Fraction Pizza Shop"))
        self.assertIsNone(self.owner.get(f"/api/studio/game/{game['slug']}").get_json().get("copyright"))

    def test_a_famous_name_keeps_the_game_live_but_out_of_search(self):
        game = self.post_html("Pikachu Times Tables")
        self.assertEqual(game["status"], "published")
        check = self.check(game)
        self.assertEqual((check["level"], check["state"]), ("quiet", "open"))
        self.assertEqual(check["findings"][0]["detail"], "Pikachu")
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 200)
        self.assertFalse(self.listed("Pikachu Times Tables"))
        self.assertNotIn("Pikachu", self.anon.get("/api/library/suggest?q=Pikachu").get_data(as_text=True))
        self.assertNotIn(game["slug"], self.anon.get("/sitemaps/games/1.xml").get_data(as_text=True))
        # Only its teacher is told, and its teacher still finds it on their own page.
        owner_view = self.owner.get(f"/api/studio/game/{game['slug']}").get_json()
        self.assertEqual(owner_view["copyright"]["state"], "quiet")
        self.assertNotIn("copyright", self.anon.get(f"/api/library/game/{game['slug']}").get_json())
        from app.services import catalogue
        with self.db() as db:
            own = catalogue.browse(db, catalogue.filters_from({}), 1, owner_id=self.ids["creator"])
        self.assertIn("Pikachu Times Tables", [card["title"] for card in own["games"]])

    def test_code_from_a_games_website_holds_the_game_until_staff_let_it_through(self):
        game = self.post_html("Space Racer Spelling", body="<script>window.PokiSDK && PokiSDK.init();</script>")
        self.assertEqual(game["status"], "pending_review")
        self.assertEqual(self.signs(game), ["portal_code"])
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 404)
        self.assertEqual(self.owner.get(f"/api/studio/game/{game['slug']}").get_json()["copyright"]["state"], "held")
        # The teacher cannot publish past the hold.
        with self.edit(game, "publish") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row("Space Racer Spelling")["status"], "pending_review")
        # The teacher answers; staff read it and let the game through.
        with self.post(self.owner, f"/dashboard/games/{game['id']}/copyright-note",
                       {"note": "I wrote this; the Poki line was a leftover test."}) as response:
            self.assertEqual(response.status_code, 302)
        admin = self.login("operator")
        page = admin.get("/admin/copyright").get_data(as_text=True)
        self.assertIn("Space Racer Spelling", page)
        self.assertIn("the Poki line was a leftover test", page)
        with self.post(admin, f"/admin/copyright/{game['id']}/through") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row("Space Racer Spelling")["status"], "published")
        self.assertEqual(self.check(game)["state"], "cleared")
        self.assertTrue(self.listed("Space Racer Spelling"))
        with self.db() as db:
            self.assertTrue(self.fetchone(db, "SELECT game_id FROM game_publish_successes WHERE game_id=?",
                                          (game["id"],)))
        # Saving the page again with the same findings does not flag it a second time.
        with self.edit(self.row("Space Racer Spelling"), "save") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.check(game)["state"], "cleared")
        self.assertEqual(self.row("Space Racer Spelling")["status"], "published")

    def test_a_new_version_is_checked_again(self):
        game = self.post_html("Ocean Words")
        self.assertTrue(self.listed("Ocean Words"))
        with self.edit(game, "replace_code", ingest_path="paste",
                       html=PAGE.format(title="Ocean Words", body="<footer>© 2021 Nintendo Co., Ltd.</footer>"),
                       changelog="v2") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.check(game)["level"], "quiet")
        self.assertEqual(self.signs(game), ["copyright_line", "famous_name"])
        self.assertFalse(self.listed("Ocean Words"))
        with self.edit(game, "replace_code", ingest_path="paste",
                       html=PAGE.format(title="Ocean Words", body="<p>All mine.</p>"), changelog="v3") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.check(game)["level"], "clear")
        self.assertTrue(self.listed("Ocean Words"))

    # --- each sure sign --------------------------------------------------------------------------------------
    def test_a_banned_picture_is_held_when_it_comes_back_even_resized(self):
        art = picture(11)
        first = self.post_zip("Hero Poster Game", {"art/hero.png": art})
        with self.post(self.login("operator"), f"/admin/games/{first['id']}/ban", {"reason": "pictures"}):
            pass
        again = self.post_zip("Hero Poster Again", {"img/hero-copy.png": art})
        self.assertEqual((again["status"], self.signs(again)), ("pending_review", ["banned_file"]))
        from PIL import Image
        resized = io.BytesIO()
        Image.open(io.BytesIO(art)).resize((150, 150)).save(resized, "JPEG", quality=90)
        third = self.post_zip("Hero Poster Resized", {"img/hero.jpg": resized.getvalue() + bytes(2048)})
        self.assertEqual((third["status"], self.signs(third)), ("pending_review", ["banned_picture"]))
        # A different picture is not caught.
        other = self.post_zip("Different Picture Game", {"img/other.png": picture(99)})
        self.assertEqual(other["status"], "published")

    def test_a_recording_code_alone_keeps_the_game_live_but_out_of_search(self):
        # Free music libraries give their tracks recording codes too (D94 research), so a code alone is a maybe sign.
        game = self.post_zip("Song Quiz", {"sounds/song.mp3": mp3_with_isrc("USUM71900764")})
        self.assertEqual((game["status"], self.check(game)["level"]), ("published", "quiet"))
        finding = self.check(game)["findings"][0]
        self.assertEqual((finding["sign"], finding["detail"], finding["file"]),
                         ("music_code", "ISRC USUM71900764", "sounds/song.mp3"))
        # In a WAV file the "ISRC" field means "source", so it is not read as a recording code.
        wave = self.post_zip("Clap Sounds Game", {"sounds/clap.wav": wav_with_source("USUM71900764")})
        self.assertEqual((wave["status"], self.check(wave)["level"]), ("published", "clear"))

    def test_a_song_bought_from_amazon_is_held(self):
        game = self.post_zip("Bought Song Quiz", {"sounds/song.mp3": id3_mp3(
            b"COMM", b"\x00eng\x00Amazon.com Song ID: 223456789")})
        self.assertEqual((game["status"], self.signs(game)), ("pending_review", ["store_purchase"]))

    def test_a_stock_agency_tag_is_held(self):
        game = self.post_zip("Animal Photo Match", {"img/lion.png": tagged_png("Getty Images / iStockphoto")})
        self.assertEqual(game["status"], "pending_review")
        self.assertIn("stock_photo", self.signs(game))

    def test_a_stock_agency_named_in_another_script_or_in_packed_text_is_held(self):
        game = self.post_zip("Night Market Photos", {"img/market.png": tagged_png("Photo: 達志影像")})
        self.assertEqual(game["status"], "pending_review")
        self.assertEqual([f["detail"] for f in self.check(game)["findings"] if f["sign"] == "stock_photo"],
                         ["TPG (達志影像)"])
        from PIL import Image
        from PIL.PngImagePlugin import PngInfo
        info = PngInfo()
        info.add_text("Credit", "Alamy Stock Photo", zip=True)
        packed = io.BytesIO()
        Image.open(io.BytesIO(picture(8))).save(packed, "PNG", pnginfo=info)
        again = self.post_zip("Packed Credit Photos", {"img/lake.png": packed.getvalue()})
        self.assertEqual((again["status"], self.signs(again)), ("pending_review", ["stock_photo"]))

    def test_agency_names_are_read_from_a_pictures_words_not_its_pixels(self):
        from app.services import copyright_check
        def agencies(data, suffix):
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "picture" + suffix)
                with open(path, "wb") as handle:
                    handle.write(data)
                text = copyright_check._picture_text(path, len(data)).decode("utf-8", "replace").lower()
            return [name for name, finders in copyright_check.AGENCY_FINDERS if any(found(text) for found in finders)]
        photo = picture(5, fmt="JPEG")
        start = photo.index(b"\xff\xda") + 20  # inside the picture data
        self.assertEqual(agencies(photo[:start] + b"Alamy Stock Photo" + photo[start:], ".jpg"), [])
        words = b"Alamy Stock Photo"
        comment = b"\xff\xfe" + struct.pack(">H", len(words) + 2) + words
        self.assertEqual(agencies(photo[:2] + comment + photo[2:], ".jpg"), ["Alamy"])
        # A short name must stand as a word.
        self.assertEqual(agencies(tagged_png("A map photo of our school"), ".png"), [])
        self.assertEqual(agencies(tagged_png("AP Photo/Jane Doe"), ".png"), ["Associated Press"])

    def test_a_commercial_font_is_held_and_an_open_font_is_not(self):
        held = self.post_zip("Font Game One", {"fonts/title.ttf": font_with_names(
            (0, "Copyright 2009 DynaComware Corp."), (1, "DFKai Made Up"), (8, "DynaComware"))})
        self.assertEqual((held["status"], self.signs(held)), ("pending_review", ["font_vendor"]))
        fine = self.post_zip("Font Game Two", {"fonts/body.ttf": font_with_names(
            (0, "Copyright 2016 Adobe (http://www.adobe.com/)"),
            (13, "This Font Software is licensed under the SIL Open Font License, Version 1.1."))})
        self.assertEqual(fine["status"], "published")
        # An open family clears a font whose licence line a web subsetter stripped; the same maker's paid font does not.
        open_family = self.post_zip("Font Game Three", {"fonts/tc.otf": font_with_names(
            (0, "© 2014-2021 Adobe (http://www.adobe.com/)"), (1, "Source Han Sans TC"))})
        self.assertEqual(open_family["status"], "published")
        paid = self.post_zip("Font Game Four", {"fonts/kozuka.otf": font_with_names(
            (0, "© 2001 Adobe Systems Incorporated"), (1, "Kozuka Gothic Pr6N"))})
        self.assertEqual((paid["status"], self.signs(paid)), ("pending_review", ["font_vendor"]))

    def test_a_newer_games_website_is_held_and_an_ordinary_file_name_is_not(self):
        game = self.post_html("Ice Runner Copy",
                              body="<script>YaGames.init().then(function (sdk) { sdk.adv.showFullscreenAdv(); });</script>")
        self.assertEqual((game["status"], self.signs(game)), ("pending_review", ["portal_code"]))
        self.assertEqual(self.check(game)["findings"][0]["detail"], "Yandex Games")
        mine = self.post_html("My Score Board", body='<script>var file = "js/game-score.js";</script>')
        self.assertEqual((mine["status"], self.check(mine)["level"]), ("published", "clear"))

    def test_a_picture_from_image_search_is_quiet_and_free_libraries_are_not(self):
        game = self.post_html("Search Picture Game", body='<img alt="" src="https://tse2.mm.bing.net/th?id=OIP.a1b2c3">')
        self.assertEqual((game["status"], self.check(game)["level"]), ("published", "quiet"))
        self.assertEqual(self.check(game)["findings"][0]["detail"], "Bing Images")
        free = self.post_html("Free Picture Game", body='<img alt="" src="https://upload.wikimedia.org/a/ab/Lion.jpg">'
                                                        '<img alt="" src="https://images.unsplash.com/photo-1">')
        self.assertEqual((free["status"], self.check(free)["level"]), ("published", "clear"))

    # --- what must not flag ----------------------------------------------------------------------------------
    def test_library_notices_and_the_teachers_own_name_do_not_flag(self):
        game = self.post_zip("Library Game", {
            "js/phaser.min.js": "/* (c) 2024 Made Up Studio | MIT License */ var Phaser={};",
            "js/game.js": "// © 2026 creator. Made for my class.\nconsole.log('hi');",
            "js/helper.js": "/*! Copyright (c) 2020 Someone Else\n * Permission is hereby granted, free of charge */",
        })
        self.assertEqual((game["status"], self.check(game)["level"]), ("published", "clear"))

    def test_a_failing_check_keeps_the_game_quiet_and_never_breaks_the_upload(self):
        with mock.patch("app.services.copyright_check.scan", side_effect=RuntimeError("broken reader")):
            game = self.post_html("Robust Upload Game")
        self.assertEqual(game["status"], "published")
        self.assertEqual((self.check(game)["level"], self.signs(game)), ("quiet", ["unreadable"]))

    def test_only_the_games_teacher_may_answer_a_flag(self):
        game = self.post_html("Pac-Man Maze Maths")
        stranger = self.login("moderator")
        with self.post(stranger, f"/dashboard/games/{game['id']}/copyright-note", {"note": "Not mine."}) as response:
            self.assertEqual(response.status_code, 404)
        clean = self.post_html("Plain Maze Maths")
        with self.post(self.owner, f"/dashboard/games/{clean['id']}/copyright-note", {"note": "Nothing open."}) as r:
            self.assertEqual(r.status_code, 409)
        with self.post(self.owner, f"/dashboard/games/{game['id']}/copyright-note", {"note": "x"}) as response:
            self.assertEqual(response.status_code, 400)

    # --- staff decisions and fixes (advisor's review, 26 Nov) --------------------------------------------------
    def suspend(self, status="suspended"):
        with self.post(self.login("operator"), f"/admin/users/{self.ids['creator']}/status", {"status": status}) as r:
            self.assertEqual(r.status_code, 302)

    def test_staff_decisions_never_publish_a_suspended_teachers_game(self):
        game = self.post_html("Held While Suspended", body="<script>PokiSDK.init()</script>")
        self.assertEqual(game["status"], "pending_review")
        self.suspend()
        with self.post(self.login("operator"), f"/admin/copyright/{game['id']}/through") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row("Held While Suspended")["status"], "unpublished")
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 404)
        self.suspend("active")
        self.assertEqual(self.row("Held While Suspended")["status"], "published")

    def test_lifting_a_ban_restores_the_state_before_it(self):
        game = self.post_html("Held Then Banned", body="<script>PokiSDK.init()</script>")
        admin = self.login("operator")
        with self.post(admin, f"/admin/games/{game['id']}/ban", {"reason": "copied_game"}):
            pass
        self.assertEqual(self.row("Held Then Banned")["status"], "quarantined")
        with self.post(admin, f"/admin/games/{game['id']}/unban"):
            pass
        self.assertEqual(self.row("Held Then Banned")["status"], "pending_review")
        self.assertEqual(self.check(game)["state"], "open")
        self.assertIn("Held Then Banned", admin.get("/admin/copyright").get_data(as_text=True))
        draft = self.post_html("Draft Then Banned", action="draft")
        with self.post(admin, f"/admin/games/{draft['id']}/ban", {"reason": "pictures"}):
            pass
        with self.post(admin, f"/admin/games/{draft['id']}/unban"):
            pass
        self.assertEqual(self.row("Draft Then Banned")["status"], "draft")
        published = self.post_html("Live Then Banned")
        with self.post(admin, f"/admin/games/{published['id']}/ban", {"reason": "pictures"}):
            pass
        self.suspend()
        with self.post(admin, f"/admin/games/{published['id']}/unban"):
            pass
        self.assertEqual(self.row("Live Then Banned")["status"], "unpublished")
        self.suspend("active")
        self.assertEqual(self.row("Live Then Banned")["status"], "published")

    def test_a_held_game_fixed_with_a_clean_version_goes_live(self):
        game = self.post_html("Fixed Racer", body="<script>PokiSDK.init()</script>")
        self.assertEqual(game["status"], "pending_review")
        with self.edit(game, "replace_code", ingest_path="paste",
                       html=PAGE.format(title="Fixed Racer", body="<p>My own racer.</p>"), changelog="fixed") as r:
            self.assertEqual(r.status_code, 302)
        self.assertEqual(self.row("Fixed Racer")["status"], "published")
        self.assertEqual(self.check(game)["level"], "clear")
        self.assertTrue(self.listed("Fixed Racer"))
        with self.db() as db:
            self.assertIsNone(self.fetchone(db, "SELECT id FROM copyright_checks WHERE game_id=? AND state='open'",
                                            (game["id"],)))

    def test_drafts_are_checked_when_they_are_published(self):
        draft = self.post_html("Pikachu Draft", action="draft")
        self.assertIsNone(self.check(draft))
        with self.edit(draft, "publish") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual((self.row("Pikachu Draft")["status"], self.check(draft)["level"]), ("published", "quiet"))

    def test_a_banned_single_page_game_is_held_when_posted_again(self):
        body = "<p>" + "A long made-up page. " * 80 + "</p>"
        first = self.post_html("Single Page Original", body=body)
        with self.post(self.login("operator"), f"/admin/games/{first['id']}/ban", {"reason": "copied_game"}):
            pass
        with self.db() as db:
            self.assertEqual(self.fetchone(db, "SELECT COUNT(*) AS c FROM banned_fingerprints WHERE game_id=?",
                                           (first["id"],))["c"], 1)
        again = self.post_html("Single Page Original", body=body, client=self.login("moderator"))
        # Same title and page from another account: the exact page is held.
        with self.db() as db:
            again = dict(self.fetchone(db, "SELECT * FROM games WHERE title=? AND id<>?",
                                       ("Single Page Original", first["id"])))
        self.assertEqual((again["status"], self.signs(again)), ("pending_review", ["banned_file"]))

    def test_letters_inside_embedded_data_do_not_look_like_a_games_website(self):
        # Base64 data (pictures, sounds inside a page) can spell short words by chance; seen in Gold Gang.
        blob = "AAAA" + "gdsdk" + "BBBB" + "famobiCCCC" + "pokisdkDDDD" * 3
        game = self.post_html("Embedded Picture Game", body=f'<img alt="" src="data:image/png;base64,{blob}">')
        self.assertEqual((game["status"], self.check(game)["level"]), ("published", "clear"))

    def test_the_teachers_answer_survives_a_save_with_nothing_changed(self):
        game = self.post_html("Pikachu Note Game")
        with self.post(self.owner, f"/dashboard/games/{game['id']}/copyright-note",
                       {"note": "My own drawing of a yellow mouse."}) as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            before = self.fetchone(db, "SELECT COUNT(*) AS c FROM copyright_checks WHERE game_id=?", (game["id"],))["c"]
        with self.edit(self.row("Pikachu Note Game"), "save") as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            after = self.fetchone(db, "SELECT COUNT(*) AS c FROM copyright_checks WHERE game_id=?", (game["id"],))["c"]
        self.assertEqual(after, before)
        self.assertEqual(self.check(game)["teacher_note"], "My own drawing of a yellow mouse.")
        notice = self.owner.get(f"/api/studio/game/{game['slug']}").get_json()["copyright"]
        self.assertEqual(notice["note"], "My own drawing of a yellow mouse.")
        self.assertIn("My own drawing of a yellow mouse.", self.login("operator").get("/admin/copyright").get_data(as_text=True))

    def test_the_admin_status_list_cannot_undo_a_ban_or_publish_for_a_suspended_teacher(self):
        banned = self.post_html("Banned Then Dropdown")
        admin, moderator = self.login("operator"), self.login("moderator")
        with self.post(admin, f"/admin/games/{banned['id']}/ban", {"reason": "pictures"}):
            pass
        with self.post(moderator, f"/admin/games/{banned['id']}/status", {"status": "published", "featured": "0"}) as r:
            self.assertEqual(r.status_code, 302)
        self.assertEqual(self.row("Banned Then Dropdown")["status"], "quarantined")
        held = self.post_html("Held Then Dropdown", body="<script>PokiSDK.init()</script>")
        self.suspend()
        with self.post(admin, f"/admin/games/{held['id']}/status", {"status": "published", "featured": "0"}) as r:
            self.assertEqual(r.status_code, 302)
        self.assertEqual(self.row("Held Then Dropdown")["status"], "unpublished")
        self.assertEqual(self.anon.get(f"/games/{held['slug']}").status_code, 404)
        self.suspend("active")
        self.assertEqual(self.row("Held Then Dropdown")["status"], "published")

    def test_deleting_a_flagged_game_leaves_nothing_waiting_for_staff(self):
        game = self.post_html("Pikachu Deleted Game")
        admin = self.login("operator")
        self.assertIn("Pikachu Deleted Game", admin.get("/admin/copyright").get_data(as_text=True))
        with self.post(self.owner, f"/dashboard/games/{game['id']}/delete", {"confirm_title": game["title"]}) as r:
            self.assertIn(r.status_code, (200, 302))
        with self.db() as db:
            self.assertIsNone(self.fetchone(db, "SELECT id FROM copyright_checks WHERE game_id=? AND state='open'",
                                            (game["id"],)))
        self.assertNotIn("Pikachu Deleted Game", admin.get("/admin/copyright").get_data(as_text=True))

    def test_famous_names_in_other_languages(self):
        from app.services.copyright_check import famous_names
        self.assertEqual(famous_names("寶可夢 九九乘法"), {"Pokémon": "寶可夢"})
        self.assertEqual(famous_names("Свинка Пеппа: счёт до десяти"), {"Peppa Pig": "Свинка Пеппа"})
        self.assertEqual(famous_names("Mario counts apples; Elsa reads; frozen peas"), {})
        self.assertEqual(famous_names("Among us there are five apples"), {})
        self.assertEqual(famous_names("An Among Us quiz"), {"Among Us": "Among Us"})

    def test_names_from_the_research_and_the_words_left_out(self):
        from app.services import copyright_check
        from app.services.copyright_check import famous_names
        self.assertEqual(famous_names("Labubu counting cards"), {"Labubu (POP MART The Monsters)": "Labubu"})
        self.assertEqual(famous_names("超夢幻的分數遊戲"), {})  # 超夢 (a Pokémon) is left out: 超夢幻 is "super dreamy"
        self.assertEqual(famous_names("RoV heroes"), {"Arena of Valor": "RoV"})
        self.assertEqual(famous_names("Row, row, rov the boat"), {})
        self.assertEqual(famous_names("哆啦Ａ夢 數學"), {"Doraemon": "哆啦Ａ夢"})
        data = json.loads((copyright_check.Path(copyright_check.__file__).with_name("data")
                           / "copyright_names.json").read_text(encoding="utf-8"))
        words = [word for group in data["names"].values() for word in group]
        self.assertEqual([word for word in words if word != word.lower()], [])
        self.assertEqual(len(words), len(set(words)))
        # The prefix tree finds the longest name first, as the joined list did.
        pattern = re.compile("(" + copyright_check._trie(["pika", "pikachu", "pi"]) + ")")
        self.assertEqual(pattern.findall("pikachu pika pi pix"), ["pikachu", "pika", "pi", "pi"])


if __name__ == "__main__":
    unittest.main()
