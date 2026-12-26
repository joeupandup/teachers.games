"""The room where a game lives in the Game Well.

Every public game has one home room in the 3D world. The teacher picks it on the publish form, or the site
matches the game's own words to the rooms: its title, aim and summary first, and the questions inside it when
those name no topic. The home is saved with the game, so its window does not wander when other games come and go,
and the teacher can move it at any time.

The rooms, their names and the matching words come from services/data/well_rooms.json, which
GameWell/tooling/rooms.mjs writes from the source of the 3D world. checks/well_topics.py has made-up games in
ten languages that show where the words lead. The saved homes are in game_rooms (migration 29), one row per
game. Deleting a game removes its row; scripts/rollback_rooms_table.py reverses the migration.
"""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from ..db import execute, fetchall, fetchone

DATA = Path(__file__).with_name("data") / "well_rooms.json"
# A word in the title says most about a game, then what it teaches, then its short description.
WEIGHTS = (("title", 4), ("learning_objective", 2), ("language_focus", 2), ("summary", 1))
SKILL = 1.5  # "Penguin Subtraction" is about subtraction: a skill wins over the theme it is dressed in
STAY = 2  # an edit moves a game only when another room fits clearly better
VISIT = 2  # so much must speak for a room before a game shows up in its spare windows
VISITS = 4
INSIDE = 4  # different words of one topic among a game's own questions, before they decide
# Words that every program is full of. They say nothing about what is learned.
CODE = frozenset("""add body book box capital circle code coin coins color colors colour colours count counting cube equal equals
    heart light machine map math minus money more multiple music night number numbers party plane plus price program shadow
    shop sky space sphere square star stars story sum total triangle vehicle water word words letter letters language""".split())
# Languages that share the Latin letters share false friends too ("pan" is bread in Spanish). Such a text is
# read as English or as one of the others, whichever finds more. The other scripts can stand beside them.
READINGS = (("en",), ("es", "ms-MY", "vi"), ("ja", "ko", "ru", "th", "zh-Hans", "zh-TW"))


@lru_cache(maxsize=1)
def _data():
    return json.loads(DATA.read_text(encoding="utf-8"))


def rooms():
    """Room ids in the order of the corridors."""
    return tuple(room["id"] for room in _data()["rooms"])


def choices(locale="en"):
    """(id, name) of every room, for a plain select field."""
    return [(room["id"], room["name"].get(locale) or room["name"]["en"]) for room in _data()["rooms"]]


def _plain(value, most=2000):
    """One line of words. Punctuation between them never hides a match ("am/is/are")."""
    value = unicodedata.normalize("NFKC", str(value or ""))[:most].replace("\u2019", "'")
    # Letters, numbers and the marks that belong to them (Thai vowels, accents).
    return " ".join("".join(c if c == "'" or unicodedata.category(c)[0] in "LNM" else " " for c in value).split())


def _word(word, language="en"):
    word = _plain(word.rstrip("*")) + ("*" if word.endswith("*") else "")
    if re.search(r"[\u0e00-\u0e7f\u3040-\u312f\u3400-\u9fff\uac00-\ud7af]", word):
        return re.escape(word)  # Thai, Japanese, Chinese and Korean words are found inside longer text.
    if word.endswith("*"):
        return r"\b" + re.escape(word[:-1]) + r"\w*"
    plural = ""
    if language == "en":
        if re.search(r"[^aeiou]y$", word):
            return r"\b" + re.escape(word[:-1]) + r"(?:y|ies)\b"
        plural = r"(?:e?s)?" if word[-1:] not in "s0123456789" else ""
    elif language == "es" and word[-1:] != "s":
        plural = r"(?:s)?" if word[-1:] in "aeiouáéíóú" else r"(?:es)?"
    return r"\b" + re.escape(word) + plural + r"\b"


@lru_cache(maxsize=1)
def _patterns():
    """For each reading: (room, worth of a hit, pattern). A room of None only hides shorter words inside its own."""
    data, readings = _data(), []

    def add(found, room, worth, words):
        parts = {_word(word, language) for language, word in words}
        if parts:
            found.append((room, worth, re.compile("|".join(sorted(parts, key=len, reverse=True)), re.IGNORECASE)))

    for languages in READINGS:
        found = []
        for room in data["rooms"]:
            skill = SKILL if room["id"] in data["skills"] else 1
            for kind, worth in (("main", skill), ("also", .5)):
                add(found, room["id"], worth, [(l, w) for l in languages for w in room[kind].get(l, ())])
        add(found, None, 0, [(l, w) for l in languages for w in data["hide"].get(l, ())])
        readings.append(tuple(found))
    return tuple(readings)


def _hits(patterns, value):
    """(word, room, worth) in the order of the text. The longer name wins: a spelling bee is no insect, and the
    lunar new year is not on the Moon."""
    hits = [(hit.start(), hit.end(), hit[0], room, worth) for room, worth, pattern in patterns
            for hit in pattern.finditer(value)]
    longest = (-1, -1)
    for start, end, word, room, worth in sorted(hits, key=lambda hit: (hit[0], -hit[1])):
        hidden = longest[1] >= end and longest != (start, end)
        if end > longest[1]:
            longest = (start, end)
        if room is not None and not hidden:
            yield word, room, worth


def _read(patterns, fields):
    foreign, seen, result = _data()["languages"], set(), {room: [0, []] for room in rooms()}
    for name, weight, value in fields:
        for word, room, worth in _hits(patterns, value):
            # The language a game is in is not its topic, unless it is a foreign language to learn.
            if (room, word.casefold()) in seen or (name == "language_focus" and room != foreign):
                continue
            seen.add((room, word.casefold()))
            result[room][0] += weight * worth
            result[room][1].append(word)
    return sum(points for points, _ in result.values()), result


@lru_cache(maxsize=4096)
def _match(fields):
    """How well a game's words fit each room: {room: [points, words as the teacher wrote them]}."""
    english, latin, others = (_read(patterns, fields) for patterns in _patterns())
    letters = latin if latin[0] > english[0] else english
    return {room: [points + others[1][room][0], words + others[1][room][1]]
            for room, (points, words) in letters[1].items()}


def _fields(game):
    return tuple((name, weight, _plain(game.get(name))) for name, weight in WEIGHTS)


def _subjects(categories):
    """Points for the rooms of a game's website categories."""
    table, points = _data()["categories"], {}
    for slug in categories or ():
        for room, worth in table.get(slug, {}).items():
            points[room] = max(worth, points.get(room, 0))
    return points


def living(db, without=0):
    """How many public games live in each room, not counting one of them."""
    games = attach(db, [dict(row) for row in fetchall(db, """SELECT id, slug, title, summary, learning_objective,
        language_focus FROM games WHERE status='published' AND creation_type IN ('game','quiz') AND id<>?""",
        (int(without),))])
    return Counter(game["place"] for game in games)


def suggest(game, categories=(), living=None, home=""):
    """The best room for these words: {"room", "words", "why"}. It always names one.

    why is "words" (they are listed), "subject" (only a website category matched) or "space" (nothing
    matched, so one of the rooms that hold a bit of everything is offered). living: games per room; home: where
    the game lives now. A full room keeps its own topic: the games that do not fit into its windows hang in
    the extra room at the end of its corridor.
    """
    living, order, data = living or {}, rooms(), _data()
    matches, subjects = _match(_fields(game)), _subjects(categories)
    score = {room: matches[room][0] + subjects.get(room, 0) for room in order}

    def rank(room):
        return (score[room] + STAY * (room == home), room == home or living.get(room, 0) < data["windows"],
                -living.get(room, 0), -order.index(room))

    fitting = [room for room in order if score[room]]
    room = max(fitting or data["open"], key=rank)
    words = matches[room][1]
    if words:
        apart = [w for w in words if not any(w != o and w.casefold() in o.casefold() for o in words)]
        longest = sorted(apart, key=len, reverse=True)[:3]
        return {"room": room, "words": [w for w in apart if w in longest], "why": "words"}
    if home in order:
        return {"room": home, "words": [], "why": "home"}
    return {"room": room, "words": [], "why": "subject" if fitting else "space"}


def visits(game, categories=(), home=""):
    """Other rooms whose topic this game shares, the best first. Their spare windows may show it too."""
    matches, score = _match(_fields(game)), {}
    for slug in categories or ():
        # Maths has one room above all. Science does not: it would send every planet to the penguins.
        points = _data()["categories"].get(slug, {})
        best = [room for room in points if points[room] == max(points.values())]
        if len(best) == 1:
            score[best[0]] = max(score.get(best[0], 0), points[best[0]])
    score = {room: matches[room][0] + score.get(room, 0) for room in rooms()}
    return sorted((room for room in score if room != home and score[room] >= VISIT), key=lambda r: -score[r])[:VISITS]


def inside(text, among=()):
    """The room that a game's own questions and answers speak of, or "" when they are about many things.

    text is what the site keeps for its search (services/game_search_content.py): everything a game can write on
    the screen, and some names from its program. among: only these rooms come into question.
    """
    text, best = _plain(text, 60_000), (0, "")
    for patterns in _patterns():
        found = {}
        for word, room, _worth in _hits(patterns, text):
            if word.casefold() not in CODE:
                found.setdefault(room, set()).add(word.casefold())
        counts = sorted(((len(words), room) for room, words in found.items() if not among or room in among), reverse=True)
        if counts and counts[0][0] >= INSIDE and (len(counts) < 2 or counts[0][0] >= 1.5 * counts[1][0]):
            best = max(best, counts[0])
    return best[1]


def read(form):
    """The room a teacher picked in a submitted form, or "" to let the site choose."""
    room = (form.get("well_place") or "").strip()
    return room if room in rooms() else ""


def home(db, game_id):
    """The saved home of one game: {"room", "chosen"}, or None."""
    row = fetchone(db, "SELECT room, chosen FROM game_rooms WHERE game_id=?", (int(game_id),))
    return {"room": row["room"], "chosen": bool(row["chosen"])} if row and row["room"] in rooms() else None


def save(db, game_id, game, categories=(), picked=None):
    """Give a game its home. picked: a room, "" for automatic, or None to leave the teacher's choice alone."""
    before = home(db, game_id)
    if picked is None:
        picked = before["room"] if before and before["chosen"] else ""
    room = picked
    if not picked:
        offer = suggest(game, categories, living(db, game_id), before["room"] if before else "")
        silent = offer["why"] in ("subject", "space")
        room = silent and inside(_text(db, game_id), _subjects(categories)) or offer["room"]
    chosen = 1 if picked else 0
    if before and before["room"] == room and int(before["chosen"]) == chosen:
        return room
    execute(db, "DELETE FROM game_rooms WHERE game_id=?", (int(game_id),))
    execute(db, "INSERT INTO game_rooms (game_id, room, chosen) VALUES (?, ?, ?)", (int(game_id), room, chosen))
    return room


def _text(db, game_id):
    """What the newest version of a game can write on the screen, as the site's search keeps it."""
    from . import game_search_content
    row = fetchone(db, """SELECT validation_json FROM game_versions WHERE game_id=?
        ORDER BY version_number DESC LIMIT 1""", (int(game_id),))
    return game_search_content.stored_text(row["validation_json"]) or "" if row else ""


def look_inside(db, game_id):
    """After an upload. A title such as "Boss Battle" names no topic: then the questions inside the game decide
    on its room, unless the teacher picked one."""
    now = home(db, game_id)
    game = fetchone(db, "SELECT title, summary, learning_objective, language_focus FROM games WHERE id=?", (int(game_id),))
    if not game or not now or now["chosen"]:
        return
    categories = categories_of(db, [game_id]).get(int(game_id), [])
    if suggest(dict(game), categories)["why"] == "words":
        return
    room = inside(_text(db, game_id), _subjects(categories))
    if room and room != now["room"]:
        execute(db, "UPDATE game_rooms SET room=? WHERE game_id=? AND chosen=0", (room, int(game_id)))


def categories_of(db, ids):
    """Website category slugs by game id, in one query per 400 games."""
    ids, found = [int(i) for i in ids], {}
    for start in range(0, len(ids), 400):
        batch = ids[start:start + 400]
        marks = ",".join("?" for _ in batch)
        for row in fetchall(db, f"""SELECT gc.game_id, c.slug FROM game_categories gc JOIN categories c
                ON c.id=gc.category_id WHERE gc.game_id IN ({marks}) ORDER BY c.sort_order, c.slug""", batch):
            found.setdefault(row["game_id"], []).append(row["slug"])
    return found


def attach(db, games):
    """Add "categories", "place" and "visits" to a batch of public games.

    A game from before this feature has no saved home. It gets the room its words point to, or else a fixed
    room of its subject, so that it stays put until its teacher saves it again.
    """
    ids, homes = [int(game["id"]) for game in games], {}
    for start in range(0, len(ids), 400):
        batch = ids[start:start + 400]
        marks = ",".join("?" for _ in batch)
        homes.update({row["game_id"]: row["room"] for row in fetchall(
            db, f"SELECT game_id, room FROM game_rooms WHERE game_id IN ({marks})", batch)})
    subjects, known = categories_of(db, ids), rooms()
    for game in games:
        game["categories"] = subjects.get(game["id"], [])
        room = homes.get(game["id"])
        if room not in known:
            offer = suggest(game, game["categories"])
            room = offer["room"]
            if offer["why"] != "words":
                points = _subjects(game["categories"])
                pool = [r for r in known if points.get(r) == max(points.values())] if points else _data()["open"]
                room = pool[int.from_bytes(hashlib.sha256(game["slug"].encode()).digest()[:4], "big") % len(pool)]
        game["place"] = room
        game["visits"] = visits(game, game["categories"], room)
    return games


def delete_for_game(db, game_id):
    execute(db, "DELETE FROM game_rooms WHERE game_id=?", (int(game_id),))
