"""What a connected tool can do here: post a game, bring one up to date, and look up the teacher's own games.

routes/connector.py has found out whose tool is asking (g.user) before anything here runs. A game goes through the
checks and the storage of the publish form (_read_new_game, _store_new_game and _add_version in routes/dashboard.py),
so what the form refuses, holds for staff or counts as too many is the same whichever way a game comes.

The one who reads these answers is a program that writes text. To send a game again it types the whole page again,
which can take minutes. So everything that is wrong is said at once, and a small slip in an optional field is left out
with a note. What decides over rights, or over who sees a game, is never guessed: that is refused.

No tool deletes, hides or renames a game, and none touches the account. Keep it so: whatever a tool gets wrong, the
teacher can put right on the website, where every older version of a game is kept.
"""
import hashlib
import json
import re
import unicodedata

from flask import g
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import RequestEntityTooLarge, TooManyRequests

from .. import config
from ..db import fetchall, fetchone, get_db
from ..services import connections, link_services, well_rooms
from ..services.auth_service import owner_access_frozen
from ..services.creation_metadata import CLASSROOM_MODES
from ..services.creations import CREATION_TYPES, EXTERNAL_RUNTIMES, public_creation_url
from ..services.lesson_moments import MOMENTS
from ..services.rate_limit import check_rate_limit
from . import dashboard as dash

NAMES = ("post_game", "update_game", "my_games")
MOST_LISTED = 50
OUR_FAULT = ("Something went wrong on the website. Look with my_games whether the game is there before you try again. "
             "If it happens again, the teacher can use the publish form on the website.")

# In these fields a slip is never repaired by leaving it out: they say what is posted, under which licence, and who
# sees it. A slip in any other field becomes a note.
EXACT = frozenset({"title", "html", "link", "draft", "licence", "id", "play_inside"})

STATUS = {"published": "public", "pending_review": "waiting for the website's staff", "draft": "draft",
          "unpublished": "taken offline by the teacher", "archived": "archived", "quarantined": "on hold"}


class Problem(Exception):
    """Something the tool can put right, or has to tell the teacher. The text is the whole answer."""


# --- what the tools look like from outside --------------------------------------------------------------------------

def _html_field():
    return {"type": "string", "minLength": 15, "description": (
        "The whole game as one HTML document that starts with <!DOCTYPE html>. Put its scripts, styles, pictures and "
        "sounds into it. It plays in a closed frame: no iframe, object, embed or base tags, no requests to other "
        "servers, no http:// addresses and none that start with /, no keys or passwords. localStorage and cookies throw "
        "an error there, and alert() shows nothing. Large text and large buttons help, because it is played on a "
        "classroom board. At most 8 MB.")}


def _link_field():
    return {"type": "string", "minLength": 12, "maxLength": 2048, "description": (
        "The public https address of a game that is already published, for example on Lovable, Base44, Replit, Bolt, "
        "Netlify or GitHub Pages. It has to open without signing in. Not the address of the place where it is made.")}


def _inside_field():
    return {"type": "boolean", "description": (
        "Only with link. true shows the game inside Teachers.games, false opens it in a new tab. Leave it out and the "
        "website chooses what is known to work for that service.")}


def _one_of(values, text):
    return {"type": "string", "enum": list(values), "description": text}


def definitions():
    """The tools in the form of the standard. The same for every teacher, and always in the same order."""
    with get_db() as db:
        subjects = fetchall(db, "SELECT slug, name FROM categories WHERE is_active = 1 ORDER BY sort_order, id")
        licences = fetchall(db, "SELECT slug, name, is_default FROM licences WHERE is_active = 1 ORDER BY id")
    usual = next((row for row in licences if row["is_default"]), None)
    rooms = ", ".join(f"{room} ({name})" for room, name in well_rooms.choices("en"))
    kinds = [kind for kind in CREATION_TYPES if kind != "paper"]
    post = {
        "title": {"type": "string", "minLength": 3, "maxLength": 120,
                  "description": "The name of the game, as teachers and children will read it."},
        "html": _html_field(), "link": _link_field(), "play_inside": _inside_field(),
        "summary": {"type": "string", "maxLength": 220, "description": "One sentence that says what children do in it."},
        "description": {"type": "string", "maxLength": 5000, "description":
                        "How it is played and how a teacher can use it in class. Plain text, no Markdown."},
        "subjects": {"type": "array", "maxItems": 5, "items": {"type": "string", "enum": [row["slug"] for row in subjects]},
                     "description": "Up to five that really fit."},
        "age_min": {"type": "integer", "minimum": 0, "maximum": 150, "description": "The youngest age it suits. Send both ages or none."},
        "age_max": {"type": "integer", "minimum": 0, "maximum": 150, "description": "The oldest age it suits."},
        "learning_objective": {"type": "string", "maxLength": 600, "description": "What children learn or practise."},
        "language_focus": {"type": "string", "maxLength": 180, "description":
                           "For a language game: the words or grammar it practises, for example \"past simple\"."},
        "kind": _one_of(kinds, "What it is. game is used when you leave it out."),
        "moments": {"type": "array", "maxItems": len(MOMENTS), "items": {"type": "string", "enum": list(MOMENTS)}, "description":
                    "When in a lesson it fits: warmup, review, team (a team game), moving (children move around)."},
        "classroom_mode": _one_of(CLASSROOM_MODES, "How a class plays it."),
        "room": _one_of(well_rooms.rooms(), "The room of the Game Well, the website's 3D world, where the game gets its "
                        "window. Only when the teacher named one, otherwise the website picks a room that fits: " + rooms + "."),
        "licence": _one_of([row["slug"] for row in licences], "Only when the teacher named one."
                           + (f" Otherwise it is {usual['name']}: others may copy and change the game when they name the teacher."
                              if usual and usual["slug"] == "cc-by-4" else "")),
        "draft": {"type": "boolean", "description":
                  "true keeps it private until the teacher publishes it on the website. false when you leave it out."},
    }
    update = {
        "id": {"type": "integer", "minimum": 1, "description": "The number of the game, from post_game or my_games."},
        "html": _html_field(), "link": _link_field(), "play_inside": _inside_field(),
        "what_changed": {"type": "string", "maxLength": 200, "description": "One short sentence for the teacher's list of versions."},
    }
    writes = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}
    tools = [
        {"name": "post_game", "title": "Post a game on Teachers.games",
         "description": (
             "Use this when the teacher wants a finished game or classroom activity on Teachers.games. It is posted in "
             "the teacher's name. Send html (one complete page that works by itself) or link (a game that is published "
             "already), never both. The website checks it like any upload. It is then public at once, or a draft when "
             "the teacher allowed this tool drafts only. Post a game once and use update_game to change it later."),
         "inputSchema": _object(post, ["title"]), "annotations": {"title": "Post a game", "idempotentHint": True, **writes}},
        {"name": "update_game", "title": "Bring a game up to date",
         "description": (
             "Use this when the teacher wants a new version of a game that is on Teachers.games already. It replaces "
             "the game itself, with html or with link. Its older versions are kept, and the teacher can go back to "
             "them on the website. Its name, words and picture are changed on the website only."),
         "inputSchema": _object(update, ["id"]), "annotations": {"title": "Update a game", "idempotentHint": True, **writes}},
        {"name": "my_games", "title": "List the teacher's games",
         "description": (
             "Use this when you need the number, the address or the state of a game that the teacher has on "
             "Teachers.games, also of drafts. The newest come first."),
         "inputSchema": _object({"find": {"type": "string", "maxLength": 120, "description":
                                          "Words from the name of the game. Leave it out for all."}}, []),
         "annotations": {"title": "List my games", "readOnlyHint": True, "openWorldHint": False}},
    ]
    # ChatGPT wants each tool to say for itself that a teacher has to sign in. The others pass over it.
    return [{**tool, "_meta": {"securitySchemes": [{"type": "oauth2", "scopes": [connections.SCOPE]}]}} for tool in tools]


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


# --- reading what a tool sent ---------------------------------------------------------------------------------------

def _clean(text, lines=False):
    """Words without control characters and without halves of characters. lines keeps the line breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(c if unicodedata.category(c) not in ("Cc", "Cs", "Cn", "Co") or (lines and c in "\n\t") else " " for c in text)
    return text.strip() if lines else " ".join(text.split())


def _shorter(text, most):
    """The text up to a whole word."""
    cut = text[:most]
    return cut if len(text) <= most or text[most].isspace() else (cut.rsplit(None, 1)[0] if len(cut.split()) > 1 else cut)


def _value(name, rule, value, notes):
    """One field in the form its rule asks for. Raises ValueError with the sentence that says what is wrong."""
    kind = rule["type"]
    if kind == "boolean":
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        if not isinstance(value, bool):
            raise ValueError(f"{name} is true or false.")
        return value
    if kind == "integer":
        if isinstance(value, str) and re.fullmatch(r"\s*[0-9]{1,15}\s*", value) or isinstance(value, float) and value.is_integer():
            value = int(value)
        most = rule.get("maximum", 10 ** 15)
        if not isinstance(value, int) or isinstance(value, bool) or not rule["minimum"] <= value <= most:
            raise ValueError(f"{name} is a whole number" + (f" from {rule['minimum']} to {most}." if "maximum" in rule else "."))
        return value
    if kind == "array":
        value = [value] if isinstance(value, str) else value
        allowed = rule["items"]["enum"]
        if not isinstance(value, list):
            raise ValueError(f"{name} is a list. Possible are: {', '.join(allowed)}.")
        right = list(dict.fromkeys(item for item in value if isinstance(item, str) and item in allowed))
        wrong = [str(item)[:40] for item in value if not (isinstance(item, str) and item in allowed)]
        if wrong:
            notes.append(f"{name}: left out {', '.join(wrong[:5])}. Possible are: {', '.join(allowed)}.")
        return right[:rule["maxItems"]]
    if not isinstance(value, str):
        raise ValueError(f"{name} is a text.")
    if "enum" in rule:
        if value.strip() not in rule["enum"]:
            raise ValueError(f"{name} is one of: {', '.join(rule['enum'])}.")
        return value.strip()
    if name == "html":
        # Some tools put a page between the marks that show code in a chat.
        fence = re.fullmatch(r"\s*```[a-zA-Z]*[ \t]*\r?\n(.*?)\r?\n?```\s*", value, re.S)
        return fence[1] if fence else value
    value = value.strip() if name == "link" else _clean(value, lines=name == "description")
    most = rule.get("maxLength")
    if most and len(value) > most:
        if name in EXACT:
            raise ValueError(f"{name} has at most {most} characters.")
        value = _shorter(value, most)
        notes.append(f"{name} was cut after {len(value)} characters.")
    if value and len(value) < rule.get("minLength", 0):
        raise ValueError(f"{name} is too short.")
    return value


def _read(tool, sent):
    """The fields of a tool as its schema asks for them: (fields, notes). Raises Problem with everything at once."""
    schema = next(item for item in definitions() if item["name"] == tool)["inputSchema"]
    rules, fields, notes, wrong = schema["properties"], {}, [], []
    unknown = [str(name)[:40] for name in sent if name not in rules]
    if unknown:
        wrong.append(f"There is no field {', '.join(unknown[:5])}. The fields are: {', '.join(rules)}.")
    for name, rule in rules.items():
        value = sent.get(name)
        if value is None or value == "" or value == []:
            if name in schema["required"]:
                wrong.append(f"{name} is missing.")
            continue
        try:
            fields[name] = _value(name, rule, value, notes)
        except ValueError as problem:
            if name in EXACT:
                wrong.append(str(problem))
            else:
                notes.append(f"{name} was left out: {problem}")
    if tool != "my_games":
        if bool(fields.get("html")) == bool(fields.get("link")) and not (wrong and ("html" in sent or "link" in sent)):
            wrong.append("Send html or link, exactly one of them.")
        if "play_inside" in fields and fields.get("html"):
            del fields["play_inside"]
    ages = [fields.get(name) for name in ("age_min", "age_max")]
    if ages != [None, None] and (None in ages or ages[0] > ages[1]):
        fields.pop("age_min", None), fields.pop("age_max", None)
        notes.append("The ages were left out: send age_min and age_max, the smaller one first.")
    if wrong:
        raise Problem("Nothing was changed on the website. Please put this right:\n- " + "\n- ".join(wrong))
    return fields, notes


def _content(fields):
    """html or link as the publish form sends it."""
    if fields.get("html"):
        return {"ingest_path": "paste", "html": fields["html"]}
    inside = fields.get("play_inside")
    if inside is None:
        # What we tried ourselves plays inside. For any other address nobody has looked yet.
        try:
            address = link_services.playable(public_creation_url(fields["link"]))
            inside = link_services.published(address) is not None and link_services.may_play_inside(address)
        except ValueError:
            inside = False  # the check of the form says what is wrong with it
    return {"ingest_path": "external", "external_url": fields["link"],
            "runtime_type": "external_embed" if inside else "external_launch"}


def _count(fields):
    """The same patience for every teacher: 20 games an hour here, and links count like those of the form."""
    accepted, retry = check_rate_limit("connector_post", key=str(g.user["id"]), key_limit=20, limit=400, window_seconds=3600)
    if not accepted:
        raise TooManyRequests(retry_after=retry)
    if fields.get("link"):
        dash._count_external_change()


def in_words(problem):
    """An abort() of the shared code as a sentence for the tool."""
    if isinstance(problem, TooManyRequests):
        wait = problem.retry_after if isinstance(problem.retry_after, int) else 600
        minutes = max(1, -(-wait // 60))
        return f"Too many games came in a short time. Try again in {minutes} minute{'' if minutes == 1 else 's'}. Nothing was changed."
    if isinstance(problem, RequestEntityTooLarge):
        return "This game is too big for the website. Nothing was changed."
    return f"The website did not accept this (code {problem.code}). Nothing was changed."


def _refused(errors):
    return Problem("The website did not take this game, and nothing was changed. Please put this right and send it again:\n- "
                   + "\n- ".join(dict.fromkeys(str(error) for error in errors)))


# --- saying what is there now ---------------------------------------------------------------------------------------

def _about(row):
    """One game as a tool gets to see it. The page's address only while everybody can open it."""
    site = connections.issuer()
    return {"id": row["id"], "title": row["title"], "status": STATUS.get(row["status"], row["status"]),
            "public": row["status"] == "published",
            "page": f"{site}/games/{row['slug']}" if row["status"] == "published" else None,
            "edit": None if owner_access_frozen(row) else f"{site}/dashboard/games/{row['id']}/edit"}


def _said(row, first, notes):
    """The answer about one game, as words and as data. Both say the same."""
    about = {**_about(row), "version": row["current_version"], "notes": notes}
    lines = [first, f"Number: {about['id']}. State: {about['status']}. Version: {about['version']}."]
    if about["page"]:
        lines.append("Its page: " + about["page"])
    if about["edit"]:
        lines.append("Here the teacher changes its words, picture and settings: " + about["edit"])
    return "\n".join(lines + ["Note: " + note for note in notes]), about


def _state_now(row, tool):
    """What the state means for the teacher, in one sentence."""
    if row["status"] == "published":
        return "Everybody can play it now."
    if row["status"] == "pending_review":
        return "The website's staff look at it before it becomes public. The teacher does not have to do anything."
    if row["status"] == "draft":
        return "Only the teacher sees it. To make it public, the teacher opens it on the website and publishes it."
    return "It is not public."


def _frame_notes(html):
    """What a page asks for and the closed frame does not give. A tool can repair it now; a class would notice first."""
    notes = []
    if re.search(r"\b(?:localStorage|sessionStorage|indexedDB)\b|\bdocument\.cookie\b", html):
        notes.append("The page uses browser storage. In the closed frame where games play that throws an error, which can stop the "
                     "whole game. Make sure that it works without it. If it does not, send a repaired version with update_game.")
    if re.search(r"(?<![\w.])(?:window\.)?(?:alert|confirm|prompt)\s*\(", html):
        notes.append("alert, confirm and prompt show nothing in the closed frame. Show these words in the page itself instead.")
    return notes


def _link_notes(row):
    if row["runtime_type"] not in EXTERNAL_RUNTIMES:
        return []
    notes = []
    if row["runtime_type"] == "external_embed":
        notes.append("It plays inside Teachers.games. The teacher should look once whether it works there. "
                     "update_game with play_inside false opens it in a new tab instead.")
    else:
        notes.append("It opens in a new tab.")
    service = link_services.published(row["external_url"])
    if service and service.claim:
        notes.append(f"A page that was dropped on {service.name} without an account disappears again unless it is claimed there.")
    return notes


GAME = """SELECT gm.*, v.runtime_type, v.external_url, v.validation_json FROM games gm
    LEFT JOIN game_versions v ON v.game_id = gm.id AND v.version_number = gm.current_version"""


def _one(db, game_id):
    return dict(fetchone(db, GAME + " WHERE gm.id = ? AND gm.owner_id = ?", (game_id, g.user["id"])))


def _same_content(row, form):
    """Is this what the game already is? A tool that got no answer sends the same once more."""
    if form["ingest_path"] == "external":
        try:
            return (row["runtime_type"] in EXTERNAL_RUNTIMES
                    and row["external_url"] == link_services.playable(public_creation_url(form["external_url"])))
        except ValueError:
            return False
    try:
        kept = json.loads(row["validation_json"] or "{}").get("content_sha256")
    except (AttributeError, TypeError, ValueError):
        return False
    return row["runtime_type"] == "hosted" and kept == hashlib.sha256(form["html"].encode("utf-8", "surrogatepass")).hexdigest()


# --- the three tools ------------------------------------------------------------------------------------------------

def _post(sent, connection):
    fields, notes = _read("post_game", sent)
    content = _content(fields)
    with get_db() as db:
        rows = fetchall(db, GAME + " WHERE gm.owner_id = ? AND gm.title = ? AND gm.status <> 'archived' ORDER BY gm.id DESC LIMIT 50",
                        (g.user["id"], fields["title"]))
        there = next((dict(row) for row in rows if _same_content(row, content)), None)
        licences = fetchall(db, "SELECT * FROM licences WHERE is_active = 1")
        categories = fetchall(db, "SELECT * FROM categories WHERE is_active = 1 ORDER BY sort_order")
    if there:
        return _said(there, f"\"{there['title']}\" is on Teachers.games already with the same content, so nothing was posted twice. "
                     + _state_now(there, connection), notes)
    _count(fields)
    licence = next((row for row in licences if (row["slug"] == fields["licence"] if "licence" in fields else row["is_default"])), None)
    draft = fields.get("draft", False) or not connection["may_publish"]
    service = link_services.published(content["external_url"]) if content["ingest_path"] == "external" else None
    given = MultiDict({
        "title": fields["title"], "summary": fields.get("summary", ""), "description": fields.get("description", ""),
        "creation_type": fields.get("kind", "game"), "learning_objective": fields.get("learning_objective", ""),
        "language_focus": fields.get("language_focus", ""), "classroom_mode": fields.get("classroom_mode", ""),
        "age_min": str(fields.get("age_min", "")), "age_max": str(fields.get("age_max", "")),
        "made_with": service.name if service else connection["tool"], "well_place": fields.get("room", ""),
        "licence_id": str(licence["id"]) if licence else "", "action": "draft" if draft else "publish", **content})
    given.setlist("categories", [str(row["id"]) for row in categories if row["slug"] in fields.get("subjects", ())])
    given.setlist("moments", fields.get("moments", []))
    if connection["may_publish"]:
        # The teacher's own tick on the Allow page: the games posted this way are theirs, or they may share them.
        given["ownership_attested"] = "1"
    form, errors = {}, []
    checked = dash._read_new_game(form, given, MultiDict(), licences, categories, errors)
    if errors:
        raise _refused(errors)
    game_id, _status = dash._store_new_game(form, checked, categories, origin=_origin(connection))
    with get_db() as db:
        row = _one(db, game_id)
    if draft and not fields.get("draft"):
        notes.append("The teacher allowed this tool to send drafts only. This can be changed by connecting it again.")
    notes += list(checked["validation"].get("warnings") or []) + _frame_notes(fields.get("html", "")) + _link_notes(row)
    return _said(row, f"\"{row['title']}\" is on Teachers.games, in the name of {g.user['display_name'] or g.user['username']}. "
                 + _state_now(row, connection), notes)


def _update(sent, connection):
    fields, notes = _read("update_game", sent)
    content = _content(fields)
    _count(fields)
    errors, warnings, done = [], [], None
    with get_db() as db:
        game = dash._lock_game_for_version(db, fields["id"])
        if not game or game["owner_id"] != g.user["id"]:
            raise Problem(f"The teacher has no game with the number {fields['id']}. my_games shows the right number.")
        if owner_access_frozen(game):
            raise Problem("This game is on hold on the website and cannot be changed now. The teacher sees why on the website.")
        if game["creation_type"] == "paper":
            raise Problem("This is an activity for paper or the whiteboard. The teacher changes it on the website.")
        if game["status"] in ("published", "pending_review") and not connection["may_publish"]:
            raise Problem("The teacher allowed this tool to send drafts only, and this game is public. "
                          "The teacher can connect the tool again and allow more, or put in the new version on the website.")
        before = _one(db, game["id"])
        same = _same_content(before, content) and content.get("runtime_type", "hosted") == before["runtime_type"]
        if not same:
            given = MultiDict({**content, "changelog": fields.get("what_changed", "")})
            if connection["may_publish"]:
                given["ownership_attested"] = "1"
            _entered, done = dash._add_version(db, game, given, MultiDict(), errors, warnings, origin=_origin(connection))
    if errors:
        raise _refused(errors)
    if done:
        dash._clear_pending_marker(*done)
    with get_db() as db:
        row = _one(db, game["id"])
    first = (f"\"{row['title']}\" has a new version now. " if done else f"\"{row['title']}\" is the same already, so there is no new version. ")
    more = _frame_notes(fields.get("html", "")) + _link_notes(row) if done else []
    return _said(row, first + _state_now(row, connection), notes + warnings + more)


def _mine(sent, connection):
    fields, notes = _read("my_games", sent)
    words = fields.get("find", "").casefold().split()
    with get_db() as db:
        rows = fetchall(db, """SELECT id, slug, title, status, current_version FROM games
            WHERE owner_id = ? AND creation_type <> 'paper' ORDER BY updated_at DESC, id DESC LIMIT 2000""", (g.user["id"],))
    found = [row for row in rows if all(word in row["title"].casefold() for word in words)]
    games = [{**_about(row), "version": row["current_version"]} for row in found[:MOST_LISTED]]
    if not games:
        said = "The teacher has no game with these words in its name." if words else "The teacher has no games on Teachers.games yet."
    else:
        said = "\n".join([f"{len(found)} game{'' if len(found) == 1 else 's'}" + (f", the newest {len(games)}:" if len(found) > len(games) else ":")]
                         + [f"{game['id']}: \"{game['title']}\" ({game['status']}, version {game['version']}) {game['page'] or game['edit'] or ''}".rstrip()
                            for game in games])
    return said, {"games": games, "total": len(found), "notes": notes}


def _origin(connection):
    """For the site's own log: which tool, and through which connection."""
    return {"tool": connection["tool"], "connection": connection["id"]}


def run(name, sent, connection):
    """One tool: (the answer in words, the answer as data). Raises Problem, or what the shared code aborts with."""
    if not config.CLEAN_CONNECTOR_OPEN:
        raise Problem("The connector is closed.")
    return {"post_game": _post, "update_game": _update, "my_games": _mine}[name](sent, connection)
