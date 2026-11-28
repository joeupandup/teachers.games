"""Copyright on Teachers.games (D94, 26 Nov 2026): bans, fingerprints of banned material, and the copyright check.

A ban takes one game down for good, records why, and keeps fingerprints of its pictures, sounds, videos and
fonts: the exact bytes (SHA-256) and, for pictures, a 64-bit difference hash that survives resizing and
re-saving. Those fingerprints outlive the game, so the same material is caught when it comes back in another
game. Library code (scripts, styles, HTML) is never fingerprinted: two honest games often share a library.

Everything here reads only files already stored on this server. It never fetches a remote address.
"""
import hashlib
import json
import os
from pathlib import Path

from ..db import execute, fetchall, fetchone
from ..storage_paths import game_dir
from .security import iso

IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
AUDIO = {".mp3", ".ogg", ".oga", ".wav", ".m4a", ".aac", ".flac", ".opus"}
VIDEO = {".mp4", ".webm", ".ogv", ".mov", ".m4v"}
FONT = {".ttf", ".otf", ".woff", ".woff2"}
MEDIA = IMAGE | AUDIO | VIDEO | FONT
MIN_FINGERPRINT_BYTES = 2048      # tiny icons and blank pixels are shared by honest games
MAX_FILES = 3000                  # a validated game has far fewer; anything past this is not read
MAX_IMAGE_PIXELS = 8_000_000      # never decode a picture bigger than this (about 32 MB in memory)
MIN_IMAGE_SIDE = 48               # small sprites are too generic for a near-match
DHASH_DISTANCE = 4                # bits that may differ for "the same picture, resized or re-saved"
BAN_REASONS = ("copied_game", "pictures", "music", "fonts", "characters", "other")


def version_root(public_id, version_number):
    """The stored files of one version (storage/games/<public_id>/v<N>/), or None for a link-only version."""
    root = game_dir(public_id) / f"v{int(version_number)}"
    return root if root.is_dir() and not root.is_symlink() else None


def iter_files(root):
    """Every regular file of a stored version, as (relative path, absolute path, size). Never follows links."""
    if root is None:
        return
    seen = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(folder, d)))
        for name in sorted(files):
            if name.startswith(".") or (folder == str(root) and name == "source.zip"):
                continue
            path = Path(folder) / name
            if path.is_symlink() or not path.is_file():
                continue
            seen += 1
            if seen > MAX_FILES:
                return
            yield path.relative_to(root).as_posix(), path, path.stat().st_size


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def dhash(path):
    """A 64-bit difference hash of a picture, or None when it is too small, too big or unreadable."""
    try:
        from PIL import Image
        with Image.open(path) as picture:
            width, height = picture.size
            if (width * height > MAX_IMAGE_PIXELS or width < MIN_IMAGE_SIDE or height < MIN_IMAGE_SIDE):
                return None
            picture.draft("L", (64, 64))
            small = picture.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = small.tobytes()
    except Exception:
        return None
    bits = 0
    for row in range(8):
        for column in range(8):
            left, right = pixels[row * 9 + column], pixels[row * 9 + column + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    if bits in (0, (1 << 64) - 1):
        return None  # a flat picture says nothing about who made it
    return f"{bits:016x}"


def single_page(files):
    """The one HTML file of a single-file game (the default "Paste HTML" kind), or None."""
    if len(files) == 1 and files[0][1].suffix.lower() in (".html", ".htm") and files[0][2] >= 1024:
        return files[0]
    return None


def media_fingerprints(root):
    """Fingerprints of a version's pictures, sounds, videos and fonts: [{kind, value, path}].

    A single-file game has no separate media: its one page is fingerprinted instead, so the exact same page
    is caught when it comes back. Pages of multi-file games are not: honest games share template pages."""
    files = list(iter_files(root))
    page = single_page(files)
    if page:
        return [{"kind": "sha256", "value": sha256_file(page[1]), "path": page[0]}]
    result = []
    for relative, path, size in files:
        extension = path.suffix.lower()
        if extension not in MEDIA or size < MIN_FINGERPRINT_BYTES:
            continue
        result.append({"kind": "sha256", "value": sha256_file(path), "path": relative})
        if extension in IMAGE:
            value = dhash(path)
            if value:
                result.append({"kind": "dhash", "value": value, "path": relative})
    return result


def active_ban(db, game_id):
    return fetchone(db, """SELECT * FROM game_bans WHERE game_id=? AND lifted_at IS NULL
                           ORDER BY id DESC LIMIT 1""", (game_id,))


def strikes(db, owner_id):
    """Games of this teacher removed by a ban that still stands."""
    return fetchone(db, "SELECT COUNT(*) AS c FROM game_bans WHERE owner_id=? AND lifted_at IS NULL",
                    (owner_id,))["c"]


def set_status(db, game_id, owner_id, status, now):
    """Staff decisions move a game here. A game of a suspended teacher never goes public: it waits in an
    owner hold and comes back with the account (owner_holds.restore_games)."""
    from . import publication_queue
    if status == "published":
        owner = fetchone(db, "SELECT status FROM users WHERE id=?", (owner_id,))
        if not owner or owner["status"] != "active":
            execute(db, "UPDATE games SET status='unpublished', updated_at=? WHERE id=?", (now, game_id))
            execute(db, "DELETE FROM game_owner_holds WHERE game_id=?", (game_id,))
            execute(db, "INSERT INTO game_owner_holds (game_id, user_id, held_at) VALUES (?,?,?)",
                    (game_id, owner_id, now))
            publication_queue.withdraw(db, game_id, "copyright_decision")
            return "unpublished"
        execute(db, """UPDATE games SET status='published', published_at=COALESCE(published_at, ?), updated_at=?
                       WHERE id=?""", (now, now, game_id))
        from .game_activity import record_publication
        record_publication(db, game_id)
    else:
        execute(db, "UPDATE games SET status=?, updated_at=? WHERE id=?", (status, now, game_id))
    publication_queue.withdraw(db, game_id, "copyright_decision")
    return status


def ban(db, game, actor_id, reason, note):
    """Remove one game for good, keep its fingerprints and close any open copyright check."""
    from . import publication_queue
    if reason not in BAN_REASONS:
        raise ValueError("Unknown ban reason.")
    if active_ban(db, game["id"]):
        return False
    now = iso()
    execute(db, """INSERT INTO game_bans (game_id, owner_id, reason, note, status_before, banned_by, banned_at)
                   VALUES (?,?,?,?,?,?,?)""", (game["id"], game["owner_id"], reason, (note or "")[:1000],
                                               game["status"], actor_id, now))
    execute(db, "UPDATE games SET status='quarantined', featured=0, updated_at=? WHERE id=?", (now, game["id"]))
    publication_queue.withdraw(db, game["id"], "moderator_ban")
    execute(db, "DELETE FROM game_carousel WHERE game_id=?", (game["id"],))
    execute(db, """UPDATE copyright_checks SET state='banned', decided_by=?, decided_at=?
                   WHERE game_id=? AND state='open'""", (actor_id, now, game["id"]))
    for version in fetchall(db, "SELECT version_number FROM game_versions WHERE game_id=?", (game["id"],)):
        for mark in media_fingerprints(version_root(game["public_id"], version["version_number"])):
            execute(db, """INSERT OR IGNORE INTO banned_fingerprints (kind, value, game_id, path, created_at)
                           VALUES (?,?,?,?,?)""", (mark["kind"], mark["value"], game["id"], mark["path"][:255], now))
    return True


def lift_ban(db, game, actor_id):
    """Undo a ban staff made by mistake: the game goes back to the state it had before the ban (never public
    for a suspended teacher), its fingerprints are forgotten, and a check the ban closed is open again."""
    standing = active_ban(db, game["id"])
    if not standing:
        return False
    now = iso()
    execute(db, "UPDATE game_bans SET lifted_by=?, lifted_at=? WHERE id=?", (actor_id, now, standing["id"]))
    execute(db, "DELETE FROM banned_fingerprints WHERE game_id=?", (game["id"],))
    closed = fetchone(db, """SELECT id FROM copyright_checks WHERE game_id=? AND state='banned'
                             ORDER BY id DESC LIMIT 1""", (game["id"],))
    if closed:
        execute(db, "UPDATE copyright_checks SET state='open', decided_by=NULL, decided_at=NULL WHERE id=?",
                (closed["id"],))
    before = standing["status_before"] or "unpublished"
    if before == "quarantined":
        before = "unpublished"
    if game["status"] == "quarantined":
        set_status(db, game["id"], game["owner_id"], before, now)
    return True


def ban_summary(db, game_id):
    """What the owner of a banned game is told: the reason, the note and the date."""
    standing = active_ban(db, game_id)
    if not standing:
        return None
    return {"reason": standing["reason"], "note": standing["note"], "date": standing["banned_at"][:10]}


def findings_json(findings):
    return json.dumps(findings, ensure_ascii=False, separators=(",", ":"))[:32000]


# ---------------------------------------------------------------------------------------------------------------
# The copyright check (D94). It reads one stored version and the game's own words, and sorts what it finds:
#   sure signs  -> the game is held until staff look ("held");
#   maybe signs -> the game is live by its link and on its teacher's page, but out of search and the home page
#                  until staff look ("quiet");
#   nothing     -> "clear".
# It flags for a person to check; it does not decide what is copied. Link-only games (the address of a game on
# another site) cannot be read, so only their title and description are checked.
# ---------------------------------------------------------------------------------------------------------------
import re
import struct
import time
import zlib

TEXT = {".html", ".htm", ".js", ".mjs", ".cjs", ".css", ".json", ".txt", ".svg", ".xml", ".csv", ".md"}
TEXT_LIMIT = 2_000_000       # bytes read from one text file
TEXT_BUDGET = 25_000_000     # bytes of text read in all
HEAD = 262_144               # bytes read from the start (and the end, for MP4) of a picture or a sound
TIME_BUDGET = 8.0            # seconds; what is not read in time becomes a "could not check" note
MAX_COPYRIGHT_LINES = 3
NAME_SCAN_LIMIT = 1_000_000  # names and notices are looked for only in the game's own, smaller files
# Well-known libraries carry their makers' names and notices; their words say nothing about the game.
LIBRARY = re.compile(r"(?:^|/)(?:phaser|three|pixi|howler|jquery|babylon|kaboom|p5|matter|gsap|createjs|easeljs|"
                     r"tweenjs|soundjs|preloadjs|c2runtime|c3runtime|unityloader|lodash|underscore|react|vue|angular|"
                     r"d3|chart|fabric|konva|paper|tone|bootstrap|tailwind|font-?awesome)"
                     r"(?:[.-](?:v?\d|min|module|esm|umd|bundle|core|all|full|light|slim|browser|global)[^/]*)?"
                     r"\.(?:m?js|css)$"
                     r"|\.min\.(?:m?js|css)$|\.(?:loader|framework)\.js$", re.I)

# Every marker has a dot, dash, underscore or slash, or is long enough that base64 data inside a page (pictures,
# sounds) cannot spell it by chance. A five-letter marker ("gdsdk") once matched inside the owner's Gold Gang.
PORTALS = (
    ("Poki", ("pokisdk.", "poki-sdk", "sdk.poki.com", "poki.com/sdk")),
    ("CrazyGames", ("crazygames.sdk", "crazygames-sdk", "sdk.crazygames.com", "window.crazygames")),
    ("GameDistribution", ("gamedistribution.com", "gd_options", "gdsdk.", "window.gdsdk")),
    ("Famobi", ("famobi.com", "famobi_gameid", "window.famobi", "famobi.log")),
    ("Y8", ("id.y8.com", "y8.com/api")),
    ("Kongregate", ("kongregate_api", "kongregate.com")),  # every marker has punctuation or 10+ letters
    ("Armor Games", ("armorgames.com",)),
    ("Miniclip", ("miniclip.com",)),
    ("Coolmath Games", ("coolmathgames.com",)),
    ("Newgrounds", ("newgrounds.io",)),
    ("GamePix", ("gamepix.com",)),
    ("Lagged", ("lagged.com",)),
    ("MarketJS", ("marketjs.com",)),
    # From the D94 research (26 Nov 2026), checked against the base64 rule above. Facebook and YouTube keep only
    # their script addresses: game engines ship optional plugins that make the same calls. GamePush loses the
    # research's "game-score.js", a name any teacher could give a file.
    ("Yandex Games", ("yandex.ru/games/sdk", "yandex.com/games/sdk", "yagames.init", "ysdk.adv.showfullscreenadv")),
    ("Playgama", ("bridge.playgama.com", "playgama-bridge.js", "playgama-bridge-config.json")),
    ("Gamezop", ("static.gamezop.com/sdk", "gamezop.initialize", "gamezop.setstate")),
    ("GameMonetize", ("api.gamemonetize.com/sdk.js", "gamemonetize-sdk", "gamemonetize.com")),
    ("Facebook Instant Games", ("connect.facebook.net/en_us/fbinstant", "fbapp-config.json")),
    ("YouTube Playables", ("youtube.com/game_api/v1",)),
    ("GameSnacks", ("gamesnacks.game.firstframeready", "gamesnacks.game.ready", "gamesnacks.js")),
    ("GamePush", ("gamepush.com/sdk",)),
    ("VK Games", ("@vkontakte/vk-bridge", "vkwebappinit", "vkbridge.send")),
    ("Microsoft Start Games", ("msstart-games-sdk", "window.$msstart")),
    ("4399", ("h.api.4399.com", "h5api-interface.php", "cdn.h5wan.4399sj.com")),
    ("HTML5 Game Portal (Wortal)", ("html5gameportal.com", "wortal-sdk")),
)
# Each name is shown to the teacher ("tagged by the stock photo agency {name}"), so it is a proper name. A Latin
# marker under nine letters must stand as a word ("ap photo" is not in "map photo"); a longer one may touch letters
# ("shutterstock_1234.jpg", "GettyImagesGIFT").
AGENCIES = (
    ("Getty Images", ("gettyimages", "getty images")),  # also its XMP namespace, GIFT tags and licence address
    ("iStock", ("istockphoto",)),
    ("Shutterstock", ("shutterstock",)),
    ("Adobe Stock", ("adobe stock", "stock.adobe.com")),
    ("Alamy", ("alamy",)),
    ("Dreamstime", ("dreamstime",)),
    ("Depositphotos", ("depositphotos",)),
    ("123RF", ("123rf",)),
    ("Bigstock", ("bigstockphoto",)),
    ("Pond5", ("pond5",)),
    ("Masterfile", ("masterfile",)),
    ("VectorStock", ("vectorstock",)),
    # From the D94 research (26 Nov 2026). Free libraries (Unsplash, Pixabay, Pexels, Wikimedia Commons, Openverse,
    # Freepik, Irasutoya, photoAC, rawpixel) are never named here. Three of its Chinese markers are everyday words
    # ("图虫" in 插图虫子, "全景网" in 全景网格, "中央社" in 中央社區), so their longer brand names stand in.
    ("TPG (達志影像)", ("tpgimages", "達志影像")),
    ("Visual China Group (視覺中國)", ("vcg.com", "visual china group", "视觉中国", "視覺中國")),
    ("Tuchong (圖蟲)", ("tuchong", "图虫创意", "圖蟲創意", "图虫网", "圖蟲網")),
    ("HelloRF (站酷海洛)", ("hellorf", "站酷海洛")),
    ("Quanjing (全景)", ("quanjing.com", "全景视觉", "全景視覺")),
    ("Imaginechina (東方IC)", ("imaginechina", "dfic.cn")),
    ("699pic (攝圖網)", ("699pic", "摄图网", "攝圖網")),
    ("Baotu (包圖網)", ("ibaotu", "包图网", "包圖網")),
    ("Qiantu (千圖網)", ("58pic", "千图网", "千圖網")),
    ("Huitu (匯圖網)", ("huitu.com", "汇图网", "匯圖網")),
    ("PIXTA", ("pixta", "ピクスタ")),
    ("amanaimages", ("amanaimages", "アマナイメージズ")),
    ("Aflo", ("aflo.com", "株式会社アフロ")),
    ("imagenavi", ("imagenavi", "イメージナビ")),
    ("Getty Images Bank", ("게티이미지뱅크", "게티이미지코리아")),  # its Latin name contains "gettyimages"
    ("imagetoday", ("imagetoday", "이미지투데이")),
    ("Clipart Korea", ("clipartkorea", "클립아트코리아")),
    ("UTOIMAGE", ("utoimage", "유토이미지")),
    ("Lori", ("lori.ru", "photobank lori", "фотобанк лори")),
    ("Corbis", ("corbis",)), ("Stocksy", ("stocksy",)), ("Westend61", ("westend61",)),
    ("age fotostock", ("agefotostock", "age fotostock")), ("Science Photo Library", ("science photo library",)),
    ("SuperStock", ("superstock",)), ("Envato Elements", ("envato elements",)), ("Storyblocks", ("storyblocks",)),
    ("Fotolia", ("fotolia",)), ("Thinkstock", ("thinkstock",)), ("Jupiterimages", ("jupiterimages",)),
    ("Photodisc", ("photodisc",)), ("Can Stock Photo", ("canstockphoto", "can stock photo")),
    ("Fotosearch", ("fotosearch",)), ("PantherMedia", ("panthermedia",)), ("mauritius images", ("mauritius images",)),
    ("imageBROKER", ("imagebroker",)), ("Bridgeman Images", ("bridgeman images",)), ("EyeEm", ("eyeem",)),
    ("Colourbox", ("colourbox",)), ("Wavebreak Media", ("wavebreakmedia",)), ("Zoonar", ("zoonar",)),
    ("picture alliance", ("picture-alliance", "picture alliance")),
    # News agencies sell their photographs too.
    ("Associated Press", ("associated press", "ap photo")), ("Reuters", ("reuters",)),
    ("AFP", ("afp photo", "agence france-presse")), ("EPA-EFE", ("epa-efe",)),
    ("Xinhua (新華社)", ("xinhua", "新华社", "新華社")), ("Kyodo News (共同通信)", ("kyodo", "共同通信")),
    ("Yonhap (연합뉴스)", ("yonhap", "연합뉴스")),
    ("Central News Agency (中央社)", ("central news agency", "中央通訊社", "中央社記者")),
)
# (where the picture comes from, as the teacher reads it; a piece of text every such address has; the address).
# The short piece is looked for first, so the address patterns run only on the rare files that may hold one.
SEARCH_PICTURES = (
    ("Google Images", "gstatic.com", re.compile(r"encrypted-tbn\d\.gstatic\.com")),
    ("Pinterest", "pinimg.com", re.compile(r"i\.pinimg\.com")),
    # From the D94 research (26 Nov 2026): search-result thumbnails and watermarked stock previews. Free libraries'
    # hosts (upload.wikimedia.org, images.unsplash.com, cdn.pixabay.com, images.pexels.com, api.openverse.org,
    # img.freepik.com) are never here.
    ("Bing Images", "bing.", re.compile(r"tse\d*\.mm\.bing\.net|\bth\.bing\.com/th")),
    ("Baidu Images", "baidu.com", re.compile(r"img\d*\.baidu\.com/it/|gimg2\.baidu\.com/image_search")),
    ("Yandex Images", "yandex.net", re.compile(r"avatars\.mds\.yandex\.net/i\?id=|im\d*-tub-[\w-]+\.yandex\.net")),
    ("Naver", "pstatic.net", re.compile(r"search\.pstatic\.net/common")),
    ("Daum", "kakaocdn.net", re.compile(r"search\d*\.kakaocdn\.net/argon")),
    ("YouTube", "/vi/", re.compile(r"(?:i\.ytimg\.com|img\.youtube\.com)/vi/")),
    ("Getty Images", "gettyimages.com", re.compile(r"media\.gettyimages\.com")),
    ("iStock", "istockphoto.com", re.compile(r"media\.istockphoto\.com")),
    ("Shutterstock", "shutterstock.com", re.compile(r"image\.shutterstock\.com|www\.shutterstock\.com/image-")),
    ("Adobe Stock", "ftcdn.net", re.compile(r"\b(?:t|as)\d*\.ftcdn\.net")),
    ("Dreamstime", "dreamstime.com", re.compile(r"thumbs\.dreamstime\.com")),
    ("Alamy", "alamy.com", re.compile(r"\bc\d*\.alamy\.com")),
    ("Depositphotos", "depositphotos.com", re.compile(r"\bst\d*\.depositphotos\.com")),
    ("123RF", "123rf.com", re.compile(r"previews\.123rf\.com")),
    ("PIXTA", "pimg.jp", re.compile(r"\bt\.pimg\.jp")),
)
# Each name is shown to the teacher ("made by {name}"), so it is a proper name.
FONT_VENDORS = (
    ("Monotype", ("monotype",)), ("Linotype", ("linotype",)), ("Adobe", ("adobe",)),
    ("Microsoft", ("microsoft",)), ("Apple", ("apple inc", "apple computer")),
    ("DynaComware (華康)", ("dynacomware", "dynalab", "華康", "华康", "威鋒")),
    ("Founder (方正)", ("founder", "方正")),  # also Beijing Founder Electronics, 北大方正
    ("Hanyi (漢儀)", ("hanyi", "汉仪", "漢儀")),  # also Hanyi Keyin
    ("Morisawa", ("morisawa",)), ("Fontworks", ("fontworks",)),
    ("Sandoll (산돌)", ("sandoll", "산돌")), ("Yoon Design (윤디자인)", ("yoon design", "yoondesign", "윤디자인")),
    ("Dalton Maag", ("dalton maag",)), ("Hoefler&Co", ("hoefler",)), ("FontFont", ("fontfont",)),
    ("Berthold", ("berthold",)), ("Arphic (文鼎)", ("arphic technology", "文鼎科技")), ("justfont", ("justfont",)),
    # From the D94 research (26 Nov 2026).
    ("MakeFont (造字工房)", ("makefont", "造字工房")), ("SinoType (華文)", ("sinotype", "常州华文", "常州華文")),
    ("Monotype Hong Kong (蒙納)", ("蒙納", "蒙纳")), ("Motoya", ("motoya", "モトヤ")),
    ("Iwata", ("iwata corporation", "イワタ")),
    ("SCREEN (Hiragino)", ("screen holdings", "dainippon screen", "jiyukobo", "字游工房")),
    ("Typebank", ("typebank", "タイプバンク")), ("Ryobi", ("ryobi imagix",)),
    ("Visual Design Laboratory", ("visual design laboratory", "ヴィジュアルデザイン研究所")),
    ("Type Project", ("type project co", "タイププロジェクト")),
    ("Fontrix (폰트릭스)", ("fontrix", "폰트릭스")), ("Hanyang (한양정보통신)", ("hanyang information", "한양정보통신")),
    ("Typo Design Lab (타이포디자인연구소)", ("typodesign", "타이포디자인연구소")),
    ("ParaType", ("paratype",)), ("TypeType", ("typetype",)), ("CSTM Fonts", ("cstm fonts",)),
    ("Brownfox", ("brownfox",)), ("ITC", ("international typeface corporation",)), ("Fontsmith", ("fontsmith",)),
    ("Commercial Type", ("commercial type",)), ("Klim Type Foundry", ("klim type foundry",)),
    ("Emigre", ("emigre",)), ("House Industries", ("house industries",)), ("Typotheque", ("typotheque",)),
    ("Production Type", ("production type",)), ("Grilli Type", ("grilli type",)), ("URW", ("urw type foundry",)),
)
OPEN_FONT = ("open font license", "sil open font", "ofl", "apache license", "ubuntu font licence",
             "gnu general public", "public domain", "cc0", "arphic public license", "ipa font license",
             "bitstream vera", "free for commercial use", "m+ fonts",
             # From the D94 research (26 Nov 2026).
             "openfontlicense.org", "scripts.sil.org/ofl", "gnu gpl", "open government data license",
             "政府資料開放授權", "paratype free font license")
# Open fonts whose naming strings name a commercial maker (Adobe, Monotype, Fontworks, Morisawa, Microsoft,
# justfont, Arphic, URW) and whose licence line web subsetters often strip: their family names clear them.
OPEN_FAMILIES = ("noto sans", "noto serif", "noto color emoji", "source han", "思源", "source sans", "source serif",
                 "source code pro", "lxgw", "霞鶩", "霞鹜", "huninn", "粉圓", "klee one", "biz ud", "cascadia",
                 "roboto", "m plus", "genseki", "源石", "gen jyuu", "源柔", "ipaex", "ipagothic", "ipamincho",
                 "tw-kai", "tw-sung", "cwtex", "dejavu", "liberation", "droid sans", "droid serif", "pt sans",
                 "pt serif", "pt mono", "ar pl ", "nimbus sans", "nimbus roman", "nimbus mono")
OPEN_CODE = ("mit license", "licensed under", "apache license", "bsd license", "bsd-2", "bsd-3", "isc license",
             "gnu general public", "gnu lesser", "mozilla public", "creative commons", "cc by", "cc0",
             "public domain", "permission is hereby granted", "permission to use, copy", "sil open font",
             "open font license", "sil ofl", "ofl-1.1", "ofl 1.1", "unlicense", "@license", "license: mit", "(mit)",
             "released under",
             "openstreetmap", "spdx-license-identifier")
NOTICE = re.compile(r"(?:©|&copy;|\(c\)\s*(?=\d{4})|\bcopyright\b\s*(?:©|\(c\))?\s*(?=[\d©(]))"
                    r"\s*(?:\d{4}(?:\s*[-–]\s*\d{2,4})?)?[\s,]*([^\n\r<>\"'*/{}\\]{2,60})", re.I)
RESERVED = re.compile(r"all rights reserved|版權所有|版权所有|著作權所有|無断転載|무단 전재|все права защищены", re.I)
# A recording code (ISRC) alone is only a maybe sign: free music libraries give their tracks one too (D94 research).
# In a WAV file the INFO "ISRC" field means "source", so only ID3 frames (TSRC, TRC) count there.
ISRC = re.compile(rb"(?:TSRC|TRC|ISRC|\xa9isr|isrc:)[\s\S]{0,24}?([A-Z]{2}[A-Z0-9]{3}\d{7})")
ISRC_WAV = re.compile(rb"(?:TSRC|TRC)[\s\S]{0,24}?([A-Z]{2}[A-Z0-9]{3}\d{7})")
APPLE_ID = re.compile(rb"apID[\s\S]{4}data[\s\S]{8}([^\x00]{1,80}@[^\x00]{2,80})")
STORE_TAGS = (b"amazon.com song id",)  # an Amazon MP3 says so in its comment tag
META_LIMIT = 1 << 20                     # bytes of words read from one picture's metadata


def _word_finder(marker):
    """A test for one marker in lower-case text (see AGENCIES for when it must stand as a word)."""
    if not marker.isascii() or len(marker) >= 9:
        return lambda text: marker in text
    pattern = re.compile(r"(?<![^\W_])" + re.escape(marker) + r"(?![^\W_])")
    return lambda text: marker in text and pattern.search(text) is not None


AGENCY_FINDERS = tuple((agency, tuple(_word_finder(marker) for marker in markers)) for agency, markers in AGENCIES)


def _trie(words):
    """One pattern for many words, shaped as a prefix tree: at each letter the search tries only the words that can
    still match, which keeps hundreds of names fast. It finds what the words joined longest-first would find."""
    tree = {}
    for word in words:
        node = tree
        for char in word:
            node = node.setdefault(char, {})
        node[""] = {}

    def build(node):
        branches = [re.escape(char) + build(child) for char, child in sorted(node.items()) if char]
        if not branches:
            return ""
        body = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")"
        return "(?:" + body + ")?" if "" in node else body
    return build(tree)


def _names():
    data = json.loads((Path(__file__).with_name("data") / "copyright_names.json").read_text(encoding="utf-8"))
    latin, other = [], []
    for name, patterns in data["names"].items():
        for pattern in patterns:
            (latin if re.fullmatch(r"[a-z0-9 .'&-]+", pattern) else other).append(pattern)
    exact = [pattern for patterns in data["exact_case"].values() for pattern in patterns]
    lookup = {pattern: name for name, patterns in data["names"].items() for pattern in patterns}
    lookup.update({pattern: name for name, patterns in data["exact_case"].items() for pattern in patterns})
    # Latin names stand as words. Other names are split by their first letter: when every word of a pattern begins
    # outside ASCII, the search skips English text at once.
    lowered = [re.compile(r"(?<![a-z0-9])(" + _trie(latin) + r")(?![a-z0-9])")] if latin else []
    for group in ([word for word in other if word[0].isascii()], [word for word in other if not word[0].isascii()]):
        if group:
            lowered.append(re.compile("(" + _trie(group) + ")"))
    return (tuple(lowered),
            re.compile(r"(?<![A-Za-z0-9])(" + _trie(exact) + r")(?![A-Za-z0-9])") if exact else None,
            lookup)


_NAME_PATTERNS = None


def famous_names(text):
    """Famous names found in a text: {owner's name of the character or brand: the word found}."""
    global _NAME_PATTERNS
    if _NAME_PATTERNS is None:
        _NAME_PATTERNS = _names()
    patterns, exact, lookup = _NAME_PATTERNS
    found = {}
    lowered = text.lower()
    same_length = len(lowered) == len(text)
    for pattern in patterns:
        for match in pattern.finditer(lowered):
            # Show the word as the teacher wrote it ("Pikachu", not "pikachu").
            word = text[match.start(1):match.end(1)] if same_length else match.group(1)
            found.setdefault(lookup[match.group(1)], word)
    if exact:
        for match in exact.finditer(text):
            found.setdefault(lookup[match.group(1)], match.group(1))
    return found


def _finding(sign, strength, file="", detail=""):
    return {"sign": sign, "strength": strength, "file": file[:200], "detail": str(detail)[:120]}


def _font_names(path):
    """The naming strings of a TrueType, OpenType or WOFF font (copyright, maker, licence), lower-cased."""
    with open(path, "rb") as handle:
        head = handle.read(12)
        def table(tag_wanted):
            if head[:4] == b"wOFF":
                handle.seek(12)
                count = struct.unpack(">H", handle.read(2))[0]
                handle.seek(44)
                for _ in range(min(count, 64)):
                    tag, offset, length, original, _sum = struct.unpack(">4sIIII", handle.read(20))
                    if tag == tag_wanted:
                        handle.seek(offset)
                        raw = handle.read(min(length, 1 << 20))
                        return zlib.decompress(raw) if length < original else raw
                return None
            base = 0
            if head[:4] == b"ttcf":
                # A font collection: the first font's table directory starts where its offset (byte 12) says.
                handle.seek(12)
                base = struct.unpack(">I", handle.read(4))[0]
            handle.seek(base + 4)
            count = struct.unpack(">H", handle.read(2))[0]
            handle.seek(base + 12)
            for _ in range(min(count, 64)):
                tag, _sum, offset, length = struct.unpack(">4sIII", handle.read(16))
                if tag == tag_wanted:
                    handle.seek(offset)
                    return handle.read(min(length, 1 << 20))
            return None
        if head[:4] not in (b"wOFF", b"ttcf", b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
            return ""
        data = table(b"name")
    if not data or len(data) < 6:
        return ""
    _format, count, strings = struct.unpack(">HHH", data[:6])
    texts = []
    for index in range(min(count, 512)):
        record = data[6 + index * 12: 18 + index * 12]
        if len(record) < 12:
            break
        platform, _encoding, _language, name_id, length, offset = struct.unpack(">HHHHHH", record)
        if name_id not in (0, 1, 4, 7, 8, 9, 13, 14):
            continue
        raw = data[strings + offset: strings + offset + length]
        texts.append(raw.decode("utf-16-be", "replace") if platform in (0, 3) else raw.decode("latin-1"))
    return " ".join(texts).lower()


def _head_and_tail(path, size):
    with open(path, "rb") as handle:
        head = handle.read(HEAD)
        if size > 2 * HEAD:
            handle.seek(size - HEAD)
            return head + handle.read(HEAD)
        return head + handle.read()


def _png_text(kind, data, limit):
    """A PNG text chunk as plain bytes: zTXt, and iTXt with its compression flag set, hold zlib data."""
    try:
        keyword, _, rest = data.partition(b"\x00")
        if kind == b"zTXt":
            return keyword + b"\n" + zlib.decompressobj().decompress(rest[1:], limit)
        if kind == b"iTXt" and rest[:1] == b"\x01":
            _language, _, rest = rest[2:].partition(b"\x00")
            translated, _, words = rest.partition(b"\x00")
            return keyword + b"\n" + translated + b"\n" + zlib.decompressobj().decompress(words, limit)
    except zlib.error:
        pass
    return data


def _picture_text(path, size):
    """The words a picture carries (EXIF, XMP, IPTC, comments) without its pixels: pixels are random bytes that can
    spell a short name by chance, and they are slow to read. JPEG, PNG and WebP are walked; other pictures give
    their first and last bytes."""
    parts, budget = [], META_LIMIT
    with open(path, "rb") as handle:
        head = handle.read(12)
        if head[:3] == b"\xff\xd8\xff":                       # JPEG: the segments before the picture data
            kind, position = "jpeg", 2
        elif head[:8] == b"\x89PNG\r\n\x1a\n":                  # PNG: its text chunks, wherever they are
            kind, position = "png", 8
        elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":      # WebP: its EXIF and XMP chunks
            kind, position = "webp", 12
        else:
            kind = None
        for _ in range(65536 if kind else 0):
            handle.seek(position)
            block = handle.read(8 if kind != "jpeg" else 4)
            data = None
            if kind == "jpeg":
                if len(block) < 4 or block[0] != 0xFF or block[1] in (0xD9, 0xDA):
                    break
                if block[1] == 0xFF:                             # a fill byte before the marker
                    position += 1
                    continue
                length = int.from_bytes(block[2:], "big")
                if length < 2:
                    break
                if block[1] == 0xFE or 0xE1 <= block[1] <= 0xEF:
                    data = handle.read(min(length - 2, budget))
                position += 2 + length
            elif kind == "png":
                if len(block) < 8 or block[4:] == b"IEND":
                    break
                length = int.from_bytes(block[:4], "big")
                if block[4:] in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
                    data = _png_text(block[4:], handle.read(min(length, budget)), budget)
                position += 12 + length
            else:
                if len(block) < 8:
                    break
                length = int.from_bytes(block[4:], "little")
                if block[:4] in (b"EXIF", b"XMP "):
                    data = handle.read(min(length, budget))
                position += 8 + length + (length & 1)
            if data:
                parts.append(data)
                budget -= len(data)
                if budget <= 0:
                    break
    return b"\n".join(parts) if kind else _head_and_tail(path, size)


def scan(db, game, version_number, *, owner_names=()):
    """Read one stored version and the game's words; return {"level": clear|quiet|held, "findings": [...]}."""
    game = dict(game)
    started = time.monotonic()
    findings = []
    own = {name.lower() for name in owner_names if name and len(name) >= 3}
    words = "\n".join(str(game.get(key) or "") for key in
                      ("title", "summary", "description", "learning_objective", "language_focus"))
    names = {name: ("", word) for name, word in famous_names(words).items()}
    root = version_root(game["public_id"], version_number)
    banned_sha = {row["value"]: row["game_id"] for row in fetchall(
        db, "SELECT value, game_id FROM banned_fingerprints WHERE kind='sha256' AND game_id<>?", (game["id"],))}
    banned_dhash = [(int(row["value"], 16), row["game_id"]) for row in fetchall(
        db, "SELECT value, game_id FROM banned_fingerprints WHERE kind='dhash' AND game_id<>?", (game["id"],))]
    text_read = 0
    portals, agencies, searches, notices, fonts = {}, {}, {}, [], {}
    unreadable = None
    files = list(iter_files(root))
    page = single_page(files)
    if page and sha256_file(page[1]) in banned_sha:
        findings.append(_finding("banned_file", "sure", page[0]))
    for relative, path, size in files:
        if time.monotonic() - started > TIME_BUDGET:
            unreadable = unreadable or relative
            break
        extension = path.suffix.lower()
        try:
            for name, word in famous_names(relative.replace("_", " ").replace("-", " ")).items():
                names.setdefault(name, (relative, word))
            if extension in MEDIA and size >= MIN_FINGERPRINT_BYTES:
                digest = sha256_file(path)
                if digest in banned_sha:
                    findings.append(_finding("banned_file", "sure", relative))
                    continue
                if extension in IMAGE and banned_dhash:
                    value = dhash(path)
                    if value and any(bin(int(value, 16) ^ mark).count("1") <= DHASH_DISTANCE
                                     for mark, _game in banned_dhash):
                        findings.append(_finding("banned_picture", "sure", relative))
                        continue
            if extension in IMAGE or extension == ".svg":
                sample = _picture_text(path, size).decode("utf-8", "replace").lower()
                for agency, finders in AGENCY_FINDERS:
                    if any(found(sample) for found in finders):
                        agencies.setdefault(agency, relative)
            if extension in AUDIO or extension in VIDEO:
                sample = _head_and_tail(path, size)
                flat = sample.replace(b"\x00", b"")
                code = (ISRC_WAV if extension == ".wav" else ISRC).search(flat)
                if code:
                    findings.append(_finding("music_code", "maybe", relative, "ISRC " + code.group(1).decode()))
                lowered_sound = flat.lower()
                if APPLE_ID.search(sample) or any(tag in lowered_sound for tag in STORE_TAGS):
                    findings.append(_finding("store_purchase", "sure", relative))
            if extension in FONT and extension != ".woff2":
                described = _font_names(path)
                if described and not any(marker in described for marker in OPEN_FONT + OPEN_FAMILIES):
                    for vendor, markers in FONT_VENDORS:
                        if any(marker in described for marker in markers):
                            fonts.setdefault(relative, vendor)
                            break
            if extension in TEXT and text_read < TEXT_BUDGET:
                with open(path, "rb") as handle:
                    raw = handle.read(min(TEXT_LIMIT, TEXT_BUDGET - text_read))
                text_read += len(raw)
                text = raw.decode("utf-8", "replace")
                lowered = text.lower()
                for portal, markers in PORTALS:
                    if any(marker in lowered for marker in markers):
                        portals.setdefault(portal, relative)
                for site, piece, pattern in SEARCH_PICTURES:
                    if piece in lowered and pattern.search(lowered):
                        searches.setdefault(site, relative)
                if LIBRARY.search(relative) or size > NAME_SCAN_LIMIT:
                    continue
                for name, word in famous_names(text).items():
                    names.setdefault(name, (relative, word))
                for match in list(NOTICE.finditer(text)) + list(RESERVED.finditer(text)):
                    if len(notices) >= MAX_COPYRIGHT_LINES:
                        break
                    window = lowered[max(0, match.start() - 400): match.end() + 400]
                    line = " ".join(match.group(0).split())
                    if any(marker in window for marker in OPEN_CODE) or any(name in line.lower() for name in own):
                        continue
                    if match.re is NOTICE and not re.search(r"[^\W\d_]", match.group(1)):
                        continue
                    notices.append((relative, line))
        except Exception:
            unreadable = unreadable or relative
    for portal, relative in portals.items():
        findings.append(_finding("portal_code", "sure", relative, portal))
    for agency, relative in agencies.items():
        findings.append(_finding("stock_photo", "sure", relative, agency))
    for relative, vendor in fonts.items():
        findings.append(_finding("font_vendor", "sure", relative, vendor))
    for name, (relative, word) in names.items():
        findings.append(_finding("famous_name", "maybe", relative, word))
    for site, relative in searches.items():
        findings.append(_finding("search_picture", "maybe", relative, site))
    for relative, line in notices:
        findings.append(_finding("copyright_line", "maybe", relative, line))
    if unreadable:
        findings.append(_finding("unreadable", "maybe", unreadable))
    level = ("held" if any(item["strength"] == "sure" for item in findings)
             else "quiet" if findings else "clear")
    return {"level": level, "findings": findings}


def latest_check(db, game_id, version_number=None):
    if version_number is None:
        return fetchone(db, "SELECT * FROM copyright_checks WHERE game_id=? ORDER BY id DESC LIMIT 1", (game_id,))
    return fetchone(db, """SELECT * FROM copyright_checks WHERE game_id=? AND version_number=?
                           ORDER BY id DESC LIMIT 1""", (game_id, version_number))


def open_check(db, game_id):
    return fetchone(db, "SELECT * FROM copyright_checks WHERE game_id=? AND state='open' ORDER BY id DESC LIMIT 1",
                    (game_id,))


def _same_findings(left, right):
    key = lambda item: (item.get("sign"), item.get("file"), item.get("detail"))
    return sorted(map(key, left)) == sorted(map(key, right))


def check_version(db, game, version_number, *, wanted_status=""):
    """Run the check on one version and record it. Returns "clear", "quiet" or "held".

    When nothing changed since the last check of the same version, that check stays as it is (with the teacher's
    answer and any staff decision). A version staff already let through with exactly the same findings stays let
    through. Any failure of the check itself never stops the upload: the game is kept quiet with a "could not
    check" note instead.
    """
    game = dict(game)
    owner = fetchone(db, "SELECT username, display_name FROM users WHERE id=?", (game["owner_id"],))
    try:
        result = scan(db, game, version_number,
                      owner_names=(owner["username"], owner["display_name"]) if owner else ())
    except Exception:
        result = {"level": "quiet", "findings": [_finding("unreadable", "maybe")]}
    now = iso()
    latest = latest_check(db, game["id"])
    if (latest and latest["version_number"] == version_number and latest["state"] in ("open", "cleared")
            and _same_findings(json.loads(latest["findings"]), result["findings"])):
        # Nothing changed since the last check (a page save, a retry): keep that check as it is, with the
        # teacher's answer and any staff decision on it.
        if wanted_status and latest["wanted_status"] != wanted_status:
            execute(db, "UPDATE copyright_checks SET wanted_status=? WHERE id=?", (wanted_status, latest["id"]))
        return "clear" if latest["state"] == "cleared" else latest["level"]
    level = result["level"]
    state = "open"
    if level == "clear":
        state = "cleared"
    else:
        cleared = fetchone(db, """SELECT findings FROM copyright_checks WHERE game_id=? AND version_number=?
                                  AND state='cleared' AND decided_by IS NOT NULL ORDER BY id DESC LIMIT 1""",
                           (game["id"], version_number))
        if cleared and _same_findings(json.loads(cleared["findings"]), result["findings"]):
            state, level = "cleared", "clear"
    execute(db, "UPDATE copyright_checks SET state='replaced' WHERE game_id=? AND state='open'", (game["id"],))
    execute(db, """INSERT INTO copyright_checks (game_id, version_number, level, findings, state, wanted_status,
                   created_at) VALUES (?,?,?,?,?,?,?)""",
            (game["id"], version_number, result["level"], findings_json(result["findings"]), state,
             wanted_status, now))
    return level


def status_for(level, wanted):
    """What a teacher's wanted status becomes: a held game waits for staff instead of going live."""
    return "pending_review" if level == "held" and wanted == "published" else wanted


def hold(db, game_id):
    """A held game leaves the site until staff decide."""
    from . import publication_queue
    changed = execute(db, "UPDATE games SET status='pending_review', updated_at=? WHERE id=? AND status='published'",
                      (iso(), game_id)).rowcount
    if changed:
        publication_queue.withdraw(db, game_id, "copyright_hold")
    return bool(changed)


def let_through(db, game, actor_id):
    """Staff found nothing wrong: the check is cleared and a held game goes live if its teacher asked for that
    (unless the teacher is suspended: then it waits for the account, like the teacher's other games)."""
    check = open_check(db, game["id"])
    if not check:
        return False
    now = iso()
    execute(db, "UPDATE copyright_checks SET state='cleared', decided_by=?, decided_at=? WHERE id=?",
            (actor_id, now, check["id"]))
    if check["level"] == "held" and check["wanted_status"] == "published" and game["status"] == "pending_review":
        set_status(db, game["id"], game["owner_id"], "published", now)
    return True


def held_for_publishing(db, game_id):
    """True while the game waits only because the check held what its teacher asked to publish."""
    check = open_check(db, game_id)
    return bool(check and check["level"] == "held" and check["wanted_status"] == "published")


def release(db, game_id, owner_id):
    """The teacher fixed a held game (a clean new version): it goes live as they asked."""
    return set_status(db, game_id, owner_id, "published", iso())


def teacher_note(db, game_id, note):
    """The teacher's answer to a flag, for staff (for example: "I drew these pictures myself")."""
    check = open_check(db, game_id)
    if not check:
        return False
    execute(db, "UPDATE copyright_checks SET teacher_note=?, teacher_note_at=? WHERE id=?",
            ((note or "").strip()[:1000], iso(), check["id"]))
    return True


def not_quiet_sql(alias):
    """SQL: the game has no open copyright check, so it may be promoted (search, home page, sitemap)."""
    return (f"NOT EXISTS (SELECT 1 FROM copyright_checks cq WHERE cq.game_id={alias}.id "
            "AND cq.state='open')")


def notice(db, game_id):
    """What the game's teacher is told about copyright, or None. Never shown to anyone else."""
    banned = ban_summary(db, game_id)
    if banned:
        return {"state": "banned", **banned}
    check = open_check(db, game_id)
    if not check:
        return None
    return {"state": "held" if check["level"] == "held" else "quiet", "level": check["level"],
            "findings": json.loads(check["findings"]), "date": check["created_at"][:10],
            "note": check["teacher_note"], "note_date": (check["teacher_note_at"] or "")[:10]}
