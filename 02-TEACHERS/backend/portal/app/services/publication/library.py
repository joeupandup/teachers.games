"""Read the signed catalogue through the same live eligibility checks as fallback."""
from flask import abort, current_app, jsonify, request
from sqlite3 import Error as SQLiteError

from sqlalchemy.exc import SQLAlchemyError

from ... import config
from ...db import get_db
from ..lesson_board import BOARD_ORIGINS
from ..publication_inventory import _terms
from .control import control_root, kill_state
from .files import PublicationError, bounded, release_present
from .producer import _candidates, _current, _lineage
from .schemas import validate


def approved_only():
    return not config.CLEAN_INSTANCE and (control_root() / "api-library-approved-only").is_file()


def is_board_origin(origin):
    return not config.CLEAN_INSTANCE and (origin in BOARD_ORIGINS or (config.IS_DEV and origin == "http://127.0.0.1:48212"))


def eligible(paths, candidates, record, kills):
    game_id = record["game_id"]
    release = record["release"]["release_digest"]
    for row in candidates:
        if (row["game_id"] != game_id or not row["was_listed"] or not row["ready"] or
                row["release_digest"] != release or row["metadata_sha256"] != record["approval"]["metadata_sha256"]):
            continue
        handle = row["username"].lower()
        if kills.targets.intersection({("game", str(game_id)), ("creator", handle),
                                       ("restore-game", str(game_id)), ("restore-creator", handle)}):
            return None
        picture = record["media"]["card_image"]
        if picture and not bounded(paths.public, f"c/{game_id}/{picture['sha256']}.webp").is_file():
            return None
        if release_present(paths, row):
            return row


def read():
    paths = current_app.extensions.get("publication_paths")
    signer = current_app.extensions.get("publication_keyring")
    if not paths or not signer:
        abort(404)
    kills = kill_state(paths.control)
    if not kills.readable or kills.pause or any((paths.control / marker).exists() for marker in ("pause", "restore-pause")):
        abort(404)
    try:
        _, docs = _current(paths, signer)
        with get_db() as db:
            candidates = {key[0]: row for key, row in _candidates(db).items() if row["was_listed"]}
        records, selected = {}, {}
        for shard in docs.get("games", ()):
            for record in shard["records"]:
                validate("publishedGame", record)
                game_id = record["game_id"]
                row = eligible(paths, [candidates[game_id]], record, kills) if game_id in candidates else None
                if row:
                    records[game_id] = record
                    selected[game_id] = row
        for game_id in _lineage(selected):
            records.pop(game_id)
        if kills != kill_state(paths.control):
            abort(404)
        return docs, records
    except (OSError, ValueError, KeyError, TypeError, PublicationError, SQLiteError, SQLAlchemyError):
        abort(404)


def card(record):
    creator, classification = record["creator"], record["classification"]
    picture = record["media"]["card_image"]
    data = {key: record[key] for key in ("slug", "title", "summary", "description", "learning_objective", "board_code")}
    data.update(id=record["game_id"], status="published", current_version=record["release"]["version_number"],
                creation_type="game", language_focus=classification["language_focus"],
                username=creator["handle"], display_name=creator["display_name"],
                avatar_url=creator["avatar_url"], creator_profile_url=creator["profile_url"],
                thumbnail=picture["url"] if picture else "", url=record["links"]["page"],
                short_url=record["links"]["short"], play_frame_url=record["play"]["url"],
                release={"lesson": record["release"]["lesson"]},
                categories=[item["slug"] for item in classification["categories"]],
                moments=classification["lesson_moments"],
                allows_remix=record["licence"]["allows_remix"], allows_copy=record["licence"]["allows_copy"])
    return data


def respond(resource):
    if not (resource in {"catalogue", "suggest", "popular", "state", "moments", "creators"}
            or resource.startswith(("game/", "creators/"))):
        abort(404)
    docs, records = read()
    if resource.startswith("game/"):
        slug = resource.removeprefix("game/")
        record = next((item for item in records.values() if item["slug"] == slug), None)
        if not record:
            abort(404)
        return jsonify(card(record))
    if resource == "state":
        categories = {category["slug"]: category for record in records.values()
                      for category in record["classification"]["categories"]}
        return jsonify(user=None, csrf=None, categories=list(categories.values()), licences=[], ages=[])
    if resource == "moments":
        moments = {}
        for record in records.values():
            for moment in record["classification"]["lesson_moments"]:
                moments[moment] = moments.get(moment, 0) + 1
        return jsonify(moments=moments)
    if resource == "creators" or resource.startswith("creators/"):
        handle = resource.removeprefix("creators/")
        eligible_creators = {row["creator"]["handle"].lower(): row["creator"] for row in records.values()}
        if resource == "creators":
            return jsonify(creators=list(eligible_creators.values()))
        handle = handle.lower()
        if handle not in eligible_creators:
            abort(404)
        return jsonify(profile=eligible_creators[handle],
                       games=[card(row) for row in records.values() if row["creator"]["handle"].lower() == handle])
    query = request.args.get("q", "").strip()[:200]
    if resource == "suggest" and not query:
        return jsonify(games=[], total=0)
    terms = set(_terms(query))
    search = {entry["game_id"]: set(entry["t"] + entry["m"])
              for shard in docs.get("search", ()) for entry in shard["entries"]}
    category = request.args.get("category")
    matching = [record for key, record in records.items()
                if terms <= search.get(key, set()) and (not category or
                    any(item["slug"] == category for item in record["classification"]["categories"]))]
    code = next((card(record) for record in records.values() if record["board_code"].lower() == query.lower()), None)
    if resource == "popular":
        signals = {row["game_id"]: row["merits"] for shard in docs.get("signals", ()) for row in shard["entries"]}
        matching.sort(key=lambda row: (-signals.get(row["game_id"], 0), row["game_id"]))
    size = {"suggest": 5, "popular": 10, "catalogue": 24}[resource]
    page = max(1, request.args.get("page", 1, type=int))
    return jsonify(games=[card(row) for row in matching[(page-1)*size:page*size]], total=len(matching), code=code,
                   page=page, pages=max(1, (len(matching) + size - 1)//size))
