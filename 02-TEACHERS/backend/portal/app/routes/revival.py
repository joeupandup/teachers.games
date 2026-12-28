"""Teachers.games presentation adapters, using the existing accounts and game service.

The library endpoint is credential-free and public-only. Studio adapters use
the normal portal session. Game writes continue through dashboard handlers.
"""
import json
import re
import unicodedata
from urllib.parse import quote, urlencode

from flask import Blueprint, abort, current_app, g, jsonify, make_response, redirect, render_template, request, url_for
from markupsafe import Markup

from .. import config
from ..db import fetchall, fetchone, get_db
from ..i18n import HTML_LANG, current_locale, normalize_locale, with_locale
from ..services import catalogue, copyright_check, paper
from ..services.auth_service import can_preview_game, owner_access_frozen
from ..services.avatars import AVATAR_CHOICES, avatar_url, cover_details, selected_avatar
from ..services.creations import CREATION_SECTIONS, CREATION_TYPES, external_card_ids
from ..services.csrf import ensure_csrf_token
from ..services.profile_theme import read_theme, theme_style
from ..services.public_profile_urls import (public_profile_url,
    public_surface_html, short_profile_handle, short_profile_url)
from ..services.recognition import LAUREL_LEVELS, creator_recognition, public_laurel_pairs
from . import community
from ..services import game_activity, related_games
from ..services import comments, stars, members_only, lesson_moments, well_rooms
from ..services import starter_quizzes
from .public import _current_version, _preview_runtime

bp = Blueprint("revival", __name__)
GAME_SELECT = """SELECT gm.*, u.username,u.display_name,u.avatar_key,u.avatar_path,
    l.name AS licence_name,l.allows_copy,l.allows_remix,l.requires_attribution
    FROM games gm JOIN users u ON u.id=gm.owner_id JOIN licences l ON l.id=gm.licence_id"""


def public_game(row):
    keys = ("id", "slug", "title", "summary", "description", "status", "age_band",
            "classroom_mode", "language_focus", "learning_objective", "made_with",
            "creation_type", "current_version", "play_count", "username", "display_name",
            "licence_id", "licence_name", "published_at", "allows_copy", "allows_remix",
            "requires_attribution")
    data = {key: row[key] for key in keys if key in row.keys()}
    data["thumbnail"] = config.PUBLIC_BASE_URL.rstrip("/") + "/game-thumb/" + quote(row["slug"]) if row["thumbnail_path"] else ""
    data["url"] = config.PUBLIC_BASE_URL.rstrip("/") + "/games/" + quote(row["slug"])
    data["avatar_url"] = absolute_asset(avatar_url(row))
    data["creator_profile_url"] = public_profile_url(row["username"])
    if row["status"] == "published" and not config.CLEAN_INSTANCE:
        data["short_url"] = config.PUBLIC_BASE_URL.rstrip("/") + "/g/" + game_activity.short_code(row["id"])
        # The same four characters as the short link, in capitals: the board code (7 Nov 2026).
        data["board_code"] = game_activity.short_code(row["id"]).upper()
    return data


def with_card_stars(db, rows, *, laurels=False):
    # Cards carry aggregate merits and runtime hints. The detail endpoint owns provider URLs.
    from ..services.publication.control import control_root, kill_state

    kills = kill_state(control_root())
    if kills.targets:
        rows = [row for row in rows if not kills.denies(row["id"], row["username"])]
    ids = [row["id"] for row in rows]
    facts = paper.card_facts(db, rows) if config.CLEAN_INSTANCE else {}
    star_cards = stars.card_info(db, ids)
    locked = members_only.members_only_ids(db, ids)
    external = external_card_ids(db, ids)
    in_well = ()
    if config.CLEAN_INSTANCE:
        from .game_well import windows
        in_well = windows()
    pairs = public_laurel_pairs(db, {row["owner_id"] for row in rows if row["status"] == "published"}) if laurels else {}
    games = []
    for row in rows:
        data = public_game(row)
        if row["id"] in facts:
            data.update(facts[row["id"]])
        if row["id"] in external and row["id"] not in locked:
            data["external"] = True
            if external[row["id"]]:
                data["inside"] = True
        if row["slug"] in in_well:
            data["in_well"] = True
        if row["status"] == "published" and row["owner_id"] in pairs:
            data["laurel_pairs"] = pairs[row["owner_id"]]
        if row["id"] in star_cards:
            data["stars"] = star_cards[row["id"]]
        if row["id"] in locked:
            data["members_only"] = True
            # Cards never offer copying a carousel game; the game's own data decides for its owner.
            data["allows_copy"] = data["allows_remix"] = False
        games.append(data)
    return games


def absolute_asset(value):
    if not value:
        return ""
    return config.PUBLIC_BASE_URL.rstrip("/") + value[len(config.BASE_PATH):] if value.startswith("/") else value


def public_profile(user):
    cover = cover_details(user)
    cover.update(default_text=not bool(user["cover_text"]),
                 default_name=user["display_name"] or user["username"])
    if cover.get("url"):
        cover["url"] = absolute_asset(cover["url"])
    return {
        "username": user["username"], "display_name": user["display_name"],
        "public_profile_url": public_profile_url(user["username"]),
        "bio": user["bio"], "joined": user["created_at"][:10],
        "avatar_url": absolute_asset(avatar_url(user)), "cover": cover,
        "theme": read_theme(user["profile_theme"]),
        "owned": bool(g.user and g.user["id"] == user["id"]),
    }


def game_data(slug, *, public_only=False):
    from ..services.publication.control import require_game

    with get_db() as db:
        require_game(db, slug=slug)
        row = fetchone(db, GAME_SELECT + " WHERE gm.slug=?", (slug,))
        if not row or (public_only and row["status"] != "published") or not can_preview_game(g.user, row):
            abort(404)
        data = public_game(row)
        version = _current_version(db, row)
        if config.CLEAN_INSTANCE and row["creation_type"] == "paper":
            data["paper"] = paper.unpack(version)
            if not data["paper"]:
                abort(404)
        data["external"], pending = _preview_runtime(db, row, version)
        if pending:
            data["link_pending"] = True
        from ..services import game_lesson_ready
        if current_app.config["LESSONS_ENABLED"]:
            data["release"] = {"lesson": game_lesson_ready.block(db, version) if row["status"] == "published" else None}
        data["package"] = bool(version and version["source_zip_path"])
        data["categories"] = [r["category_id"] for r in fetchall(db, "SELECT category_id FROM game_categories WHERE game_id=?", (row["id"],))]
        data["owned"] = bool(g.user and row["owner_id"] == g.user["id"])
        if (pending and data["owned"] and not public_only and request.endpoint == "revival.studio"
                and request.args.get("edit") == "1"):
            # Editable text only. The player always rechecks the destination independently.
            data["edit_external_url"] = version["external_url"]
        if data["owned"]:
            # D94: only the game's teacher is told about a copyright flag or ban.
            data["copyright"] = copyright_check.notice(db, row["id"])
        data["members_only"] = members_only.is_members_only(db, row["id"])
        data["moments"] = lesson_moments.for_game(db, row["id"])
        if row["creation_type"] in ("game", "quiz"):
            home = well_rooms.home(db, row["id"]) or {
                "room": well_rooms.attach(db, [dict(row)])[0]["place"], "chosen": False}
            data["well"] = home if data["owned"] else {"room": home["room"]}
        if data["owned"] or (g.user and g.user["role"] == "admin"):
            # Game cartridges (7 Nov 2026): what this version's classboard-cartridge line says, for its owner only.
            from ..services import cartridge_ready, cartridge_store
            data["cartridge_check"] = cartridge_ready.owner_check(version, members_only.in_carousel(db, row["id"]),
                                                                  cartridge_store.admin_upload(db, version))
        if members_only.in_carousel(db, row["id"]) and not members_only.may_copy(g.user, row):
            # Never offered to be copied: no download, code view or remix for anyone but its owner and admins.
            data["allows_copy"] = False
            data["allows_remix"] = False
        if data["members_only"] and not g.user and data["external"]:
            # The admin switch and the edit page keep games that open elsewhere out of the carousel;
            # should one still be external, visitors get neither its address nor its host.
            data["external"] = {"type": data["external"]["type"]}
        recipe = community.game_recipe(db, row["id"])
        data["shared_recipe"] = community.serialize(recipe) if community.is_public(recipe) else None
        if data["owned"]:
            data["own_recipe"] = community.serialize(recipe, detail=True) if recipe else None
        same, related = related_games.suggestions(db, row, GAME_SELECT)
        data["more_from_creator"] = with_card_stars(db, same, laurels=True)
        data["related_games"] = with_card_stars(db, related, laurels=True)
    if "well" in data and row["status"] == "published":
        # Only a game with a window of its own gets a link to it.
        from .game_well import eligible
        data["well"]["here"] = bool(next(iter(eligible(row["slug"])), None))
        if data["well"]["here"]:
            data["well"]["picture_url"] = f"/game-well/picture/{row['slug']}/{row['current_version']}"
    return data


def _board_code_match(db, query):
    """The game a board code names, by the catalogue's own rules (published, not hidden), or None.

    Spaces and dashes inside the code are ignored, and so are full-width characters from an input method
    (２２ＢＱ is 22BQ)."""
    if config.CLEAN_INSTANCE:
        return None
    code = re.sub(r"[\s\-\u2010-\u2015\u2212]+", "", unicodedata.normalize("NFKC", query or "")).lower()
    game_id = game_activity.decode_short_code(code) if 4 <= len(code) <= 6 else None
    if not game_id:
        return None
    base, args = catalogue.conditions({})
    row = fetchone(db, "SELECT " + catalogue.CARD_FIELDS + " " + base + " AND g.id = ?", (*args, game_id))
    return {**with_card_stars(db, [row])[0], "board_code": code.upper()} if row else None


def read_model(resource, *, public_only=False):
    if resource.startswith("game/") and resource.count("/") > 1:
        from ..services.publication.control import require_game

        with get_db() as db:
            require_game(db, slug=resource.split("/", 2)[1])
    if resource == "school-it":
        from ..services.classroom_setup import school_it
        return jsonify(school_it())
    if resource == "link":
        # The publish form asks while a teacher pastes a link. The address is compared with the services we know; it
        # is never opened.
        if public_only or not config.CLEAN_INSTANCE:
            abort(404)
        if not g.user:
            abort(401)
        from ..services import link_services
        from ..services.creations import public_creation_url
        try:
            return jsonify(link_services.describe(public_creation_url(request.args.get("url"))))
        except ValueError as problem:
            return jsonify(known=False, problem=str(problem))
    # D87: on Teachers.games the Lessons (Knowledge Chips) and the Game Party belong to ClassboardGames.com.
    # Their data is closed with their pages unless the install opens them.
    if not config.CLEAN_LESSONS_OPEN and (resource in {"cartridge-games", "my-lessons", "my-cartridges"}
                                          or resource.startswith("cartridges/")):
        abort(404)
    if not config.CLEAN_GAME_PARTY_OPEN and resource == "carousel":
        abort(404)
    if resource in {"collections", "my-folders", "my-folder-tree", "collection-choices"} or resource.startswith(("collections/", "collection-weeks/")):
        from . import collections
        return collections.read(resource, public_only=public_only)
    if resource == "cartridge-games":
        # The games a cartridge can be inserted into (cartridge_store.ready_games, the same rule as the play check):
        # in version 1 only the owner's Game carousel games whose current version an admin uploaded, with the line
        # and the helper. Debranded like the carousel resource; signed-in teachers only.
        if public_only:
            abort(404)
        if not g.user:
            abort(401)
        from ..services import cartridge_store
        with get_db() as db:
            ready = cartridge_store.ready_games(db)
        return jsonify(games=[{"slug": game["slug"], "title": game["title"], "thumbnail": game["thumbnail"],
                               "cartridge": spec} for game, spec in ready])
    if resource == "my-lessons":
        if public_only:
            abort(404)
        if not g.user:
            abort(401)
        from . import lesson_records
        return lesson_records.read()
    if resource == "my-cartridges" or resource.startswith("cartridges/"):
        # Game cartridges are private in version 1: never on the public library, only for their own teacher.
        if public_only:
            abort(404)
        if not g.user:
            abort(401)
        from . import cartridges as cartridge_routes
        return cartridge_routes.read(resource)
    if resource == "state":
        with get_db() as db:
            cats = [dict(r) for r in fetchall(db, "SELECT id,slug,name FROM categories WHERE is_active=1 ORDER BY sort_order")]
            licences = [dict(r) for r in fetchall(db, "SELECT id,name,slug,is_default FROM licences WHERE is_active=1")]
            ages = catalogue.age_levels(db)
        user = {k: g.user[k] for k in ("id", "username", "display_name", "role")} if g.user and not public_only else None
        if user:
            user["avatar_url"] = absolute_asset(avatar_url(g.user))
            user["public_profile_url"] = public_profile_url(user["username"])
        return jsonify(user=user, csrf=None if public_only else ensure_csrf_token(),
                       categories=cats, licences=licences, ages=ages, laurel_levels=LAUREL_LEVELS,
                       creation_types=CREATION_TYPES)
    if resource == "catalogue":
        filters = catalogue.filters_from(request.args, default_sort="discover")
        if filters["sort"] == "discover":
            seed = request.args.get("seed", "")
            filters["seed"] = seed if catalogue.valid_seed(seed) else catalogue.daily_seed()
        with get_db() as db:
            result = catalogue.browse(db, filters, request.args.get("page"))
            result["games"] = with_card_stars(db, result["games"], laurels=True)
            # A board code searched for with Enter: its game is named above the results, on the first page.
            code = _board_code_match(db, filters["q"]) if filters["q"] and result.get("page") == 1 else None
        return jsonify(**result, filters=filters, code=code)
    if resource == "suggest":
        # The top-bar search's instant results (6 Nov 2026): the same ranked search as the catalogue,
        # cut to five small rows. Nothing is searched for an empty box.
        query = (request.args.get("q") or "").strip()  # filters_from cuts it to the catalogue's 200
        if not query:
            return jsonify(games=[], total=0)
        filters = catalogue.filters_from({"q": query}, default_sort="discover")
        filters["seed"] = catalogue.daily_seed()
        with get_db() as db:
            result = catalogue.browse(db, filters, 1, page_size=5)
            games = with_card_stars(db, result["games"])
        keep = ("creation_type", "classroom_mode", "duration_minutes", "students", "slug", "title", "username", "display_name", "language_focus", "thumbnail", "stars", "external",
                "inside", "members_only")
        # Board codes (7 Nov 2026): a game's four characters typed into the board's search come first, as their
        # own suggestion. Never a jump: an ordinary four-letter word passes the check letter about once in 31.
        with get_db() as db:
            found = _board_code_match(db, query)
        match = {**{key: found.get(key) for key in keep if key in found}, "board_code": found["board_code"]} if found else None
        # Like every portal reply this one is "private, no-store" (factory.py); the page keeps its own
        # per-query copy while it stays open.
        return jsonify(games=[{key: game.get(key) for key in keep if key in game} for game in games
                              if not match or game.get("slug") != match["slug"]],
                       total=result["total"], code=match)
    if resource == "popular":
        with get_db() as db:
            rows = game_activity.popular(db, GAME_SELECT.replace("SELECT gm.*", "SELECT chart.recent_starts,gm.*"))
            games = with_card_stars(db, rows, laurels=True)
            for card, row in zip(games, rows):
                card["recent_starts"] = row["recent_starts"]
        return jsonify(games=games, days=7, limit=10, measure="play_start")
    if resource.startswith("game/") and resource.endswith("/ratings") and resource.count("/") == 2:
        slug = resource[5:-len("/ratings")]
        with get_db() as db:
            row = fetchone(db, "SELECT * FROM games WHERE slug=?", (slug,))
            if not row or (public_only and row["status"] != "published") or not can_preview_game(g.user, row):
                abort(404)
            # Only the star is sent. Teacher recommendations are no longer shown or sent (6 Nov 2026);
            # the stored rows stay for moderators.
            return jsonify(stars=stars.summary(db, row, viewer=None if public_only else g.user,
                                               include_viewer=not public_only))
    if resource.startswith("game/") and resource.endswith("/comments") and resource.count("/") == 2:
        slug = resource[5:-len("/comments")]
        with get_db() as db:
            row = fetchone(db, "SELECT * FROM games WHERE slug=?", (slug,))
            if not row or (public_only and row["status"] != "published") or not can_preview_game(g.user, row):
                abort(404)
            return jsonify(comments.listing(db, row, viewer=None if public_only else g.user,
                                            page=request.args.get("page", 1), public_only=public_only))
    if resource.startswith("game/") and "/" not in resource[5:]:
        return jsonify(game_data(resource[5:], public_only=public_only))
    if resource == "moments":
        # Quick starts (7 Nov 2026): how many published games suit each lesson moment.
        with get_db() as db:
            return jsonify(moments=lesson_moments.counts(db))
    if resource == "lesson-search":
        from ..services import lessons
        with get_db() as db:
            return jsonify(lessons.search(db, request.args))
    if resource == "carousel":
        # The owner's selection for the Game carousel and the Class Cup (6 Nov 2026). The games are
        # shown debranded: no creator name or account leaves this resource. The Class Cup is for
        # signed-in teachers only (the owner's choice), so visitors and the public API get nothing.
        if public_only or not g.user:
            abort(401)
        from ..services import lessons
        with get_db() as db:
            if config.CLEAN_INSTANCE:
                selected = fetchall(db, """SELECT g.slug FROM games g
                    JOIN users u ON u.id=g.owner_id AND u.status='active'
                    JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                    WHERE g.status='published' AND g.creation_type='game'
                      AND v.runtime_type NOT IN ('external_launch','external_embed')
                    ORDER BY g.title,g.id LIMIT 60""")
            else:
                selected = fetchall(db, """SELECT g.slug FROM game_carousel c
                    JOIN games g ON g.id=c.game_id WHERE g.creation_type='game' ORDER BY g.title, g.id LIMIT 60""")
            games = lessons.resolve(db, [row["slug"] for row in selected])
        keep = ("slug", "title", "summary", "thumbnail", "external")
        return jsonify(games=[{key: game[key] for key in keep} for game in games])
    if resource == "lesson":
        from ..services import lessons
        slugs = lessons.slugs_from(request.args.get("games", ""))
        with get_db() as db:
            games = lessons.resolve(db, slugs)
        return jsonify(games=games, requested=len(slugs), dropped=len(slugs) - len(games))
    if resource == "recipes":
        return community.recipe_list()
    if resource.startswith("recipes/") and resource[8:].isdigit():
        return community.recipe_detail(int(resource[8:]))
    if resource.startswith("creators/") and "/" not in resource[9:]:
        username = resource[9:]
        with get_db() as db:
            user = fetchone(db, "SELECT * FROM users WHERE username=? COLLATE NOCASE AND status='active'", (username,))
            if not user:
                abort(404)
            filters = catalogue.filters_from({key: request.args.get(key, "") for key in ("q", "type", "sort")}, default_sort="newest")
            if filters["sort"] == "discover":
                filters["sort"] = "newest"
            games = catalogue.browse(db, filters, request.args.get("page"), owner_id=user["id"])
            totals = catalogue.creator_totals(db, user["id"])
            published_games = sum(row["count"] for row in totals if row["creation_type"] == "game")
            recipes = fetchall(db, community.SELECT + " WHERE " + community.PUBLIC + " AND r.owner_id=? ORDER BY r.updated_at DESC,r.id DESC LIMIT 100", (user["id"],))
            recipe_count = fetchone(db, "SELECT COUNT(*) AS n FROM (" + community.SELECT + " WHERE " + community.PUBLIC + " AND r.owner_id=?) AS shared", (user["id"],))["n"]
            from ..services import collections
            shared_collections = collections.browse(db, username=user["username"])
            listed_lessons = []
            if current_app.config["LESSONS_ENABLED"] and config.CLEAN_LESSON_LIBRARY_OPEN:
                from ..services.lesson_library.search import attributed_lessons
                listed_lessons = [
                    {"title": lesson["title"],
                     "url": config.PUBLIC_BASE_URL.rstrip("/") + "/library/lesson/" + quote(lesson["public_id"])}
                    for lesson in attributed_lessons(db, user["id"])
                ]
            return jsonify(profile=public_profile(user), games=with_card_stars(db, games["games"], laurels=True),
                lessons=listed_lessons,
                game_total=sum(row["count"] for row in totals), game_matches=games["total"],
                page=games["page"], pages=games["pages"], opens=sum(row["plays"] for row in totals),
                sections=[{"type": row["creation_type"], "label": CREATION_SECTIONS.get(row["creation_type"], "Creations"), "count": row["count"]} for row in totals],
                recipes=[community.serialize(row) for row in recipes], recipe_total=recipe_count,
                collections=shared_collections["collections"], collection_total=shared_collections["total"],
                recognition=creator_recognition(db, user["id"], published_games))
    if public_only:
        abort(404)
    if not g.user:
        abort(401)
    if resource == "dashboard":
        from ..services import link_review
        from .dashboard import quarantine_row
        from ..services import case_review
        with get_db() as db:
            rows = fetchall(db, GAME_SELECT + " WHERE gm.owner_id=? ORDER BY gm.updated_at DESC,gm.id DESC", (g.user["id"],))
            games = []
            checkable = set()
            if config.CLEAN_INSTANCE:
                from ..services import bench_jobs
                checkable = {r["id"] for r in bench_jobs.sources(g.user["id"], db=db)}
            star_counts = stars.card_info(db, [row["id"] for row in rows if not owner_access_frozen(row)])
            for row in rows:
                if owner_access_frozen(row):
                    games.append(quarantine_row(db, row))
                    continue
                game = public_game(row)
                if row["id"] in checkable:
                    game["bench_available"] = True
                if case_review.current(db, row):
                    game["case_review_url"] = url_for("dashboard.case_study", game_id=row["id"])
                if row["status"] == "pending_review" and link_review.needs_review(db, row["id"], row["current_version"]):
                    game["link_pending"] = True
                game["stars"] = star_counts.get(game["id"], {"count": 0})
                # D94: the teacher's own copyright notice for each game (held, quiet or banned), if any.
                game["copyright"] = copyright_check.notice(db, game["id"])
                games.append(game)
            return jsonify(games=games, activity=game_activity.totals(db, g.user["id"]))
    if resource == "my-recipes":
        return community.my_recipes()
    if resource == "profile-settings":
        data = public_profile(g.user)
        with get_db() as db:
            # Laurels follow published games, the same count the public profile uses.
            published = fetchone(db, "SELECT COUNT(*) AS n FROM games WHERE owner_id=? AND status='published' AND creation_type='game'", (g.user["id"],))["n"]
            data["recognition"] = creator_recognition(db, g.user["id"], published)
        data.update(cover_text=g.user["cover_text"], avatar_choice=selected_avatar(g.user),
            avatar_choices=[{"key": key, "name": name, "label": "Avatar: " + name,
                             "url": url_for("static", filename="img/avatars/" + key + ".webp")} for key, name in AVATAR_CHOICES])
        return jsonify(data)
    abort(404)


def _public_cors(response, *, shared=True):
    from ..services.publication.library import is_board_origin

    origin = request.headers.get("Origin")
    response = make_response(response)
    response.vary.add("Origin")
    if shared and is_board_origin(origin):
        response.headers["Access-Control-Allow-Origin"] = origin
    return response


@bp.get("/api/library/<path:resource>")
def library(resource):
    from ..services.publication import library as approved

    g.user = None
    response = approved.respond(resource) if approved.approved_only() else read_model(resource, public_only=True)
    return _public_cors(response)


@bp.get("/api/profile/<username>")
def profile_data(username):
    from ..services.publication import library as approved

    g.user = None
    resource = "creators/" + username
    if approved.approved_only() and approved.is_board_origin(request.headers.get("Origin")):
        return _public_cors(approved.respond(resource.lower()))
    return _public_cors(read_model(resource, public_only=True))


@bp.get("/api/teacher-shares/<path:resource>")
def teacher_shares(resource):
    from . import collections
    from ..services.publication import library as approved

    if resource != "collections" and not resource.startswith(("collections/", "collection-weeks/")):
        abort(404)
    g.user = None
    if approved.approved_only() and approved.is_board_origin(request.headers.get("Origin")):
        if resource.startswith("collection-weeks/"):
            return _public_cors(read_model(resource, public_only=True), shared=False)
        _, records = approved.read()
        return _public_cors(collections.read(resource, public_only=True, approved_games={
            game_id: approved.card(record) for game_id, record in records.items()
        }))
    return _public_cors(read_model(resource, public_only=True))


@bp.get("/api/studio/<path:resource>")
def studio(resource):
    return read_model(resource)


@bp.get("/api/profile/page/<username>")
@bp.get("/api/library/profile-page/<username>")
def profile_page(username):
    """Credential-free origin HTML for the exact main-site profile facade.

    This lives under the existing stateless library prefix deliberately: neither
    incoming Portal cookies nor outgoing Set-Cookie belong on the main site.
    No secret proxy header, hostname trust or private profile mode is involved.
    """
    from ..services.publication.library import approved_only

    if request.path.startswith(config.BASE_PATH.rstrip("/") + "/api/library/") and approved_only():
        abort(404)
    handle = short_profile_handle(username)
    if not handle:
        abort(404)
    g.user = None
    # The library prefix intentionally skips cookie-based language resolution.
    # Render the requested supported language without creating a language cookie.
    g.cbg_locale = normalize_locale(request.args.get("lang")) or "en"
    from .public import teacher_profile
    rendered = teacher_profile(username)
    main = re.search(r'<main\b[^>]*id="main"[^>]*>([\s\S]*?)</main>', rendered)
    response = make_response(public_surface_html(page_response(
        legacy_content=Markup(main.group(1)) if main else None,
        profile_username=username, short_profile_surface=True)))
    # The facade accepts a 200 only with this exact validated identity. Unknown
    # accounts and upstream failures cannot turn into cached fake profile pages.
    response.headers["X-ClassBoard-Profile-Handle"] = handle
    response.headers["Content-Language"] = HTML_LANG[current_locale()]
    portal_origin = config.PUBLIC_BASE_URL.rstrip("/")
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; "
        f"img-src 'self' {portal_origin} data: blob:; "
        f"style-src 'self' {portal_origin} 'unsafe-inline'; "
        f"font-src 'self' {portal_origin} data:; script-src 'self' {portal_origin}; "
        f"frame-src 'self' {portal_origin}; connect-src 'self' {portal_origin}; "
        f"form-action 'self' {portal_origin}"
    )
    return response


@bp.get("/starter-quizzes/cbg-quiz/")
def starter_quiz():
    return starter_quizzes.play()


@bp.get("/starter-quizzes/cbg-quiz/assets/<filename>")
def starter_quiz_asset(filename):
    return starter_quizzes.asset(filename)


@bp.get("/starter-quizzes/cbg-quiz/source.zip")
def starter_quiz_source():
    return starter_quizzes.download()


@bp.get("/recipes", endpoint="recipes")
@bp.get("/recipes/<int:recipe_id>", endpoint="recipe")
@bp.get("/recipes/new", endpoint="recipe_new")
@bp.get("/recipes/<int:recipe_id>/edit", endpoint="recipe_edit")
@bp.get("/for-creators", endpoint="creators")
@bp.get("/make-a-game", endpoint="make_game")
@bp.get("/make-a-lesson", endpoint="make_lesson")
@bp.get("/school-it", endpoint="school_it")
@bp.get("/class-cup", endpoint="class_cup")
@bp.get("/published/<slug>", endpoint="published")
@bp.get("/edit/<slug>", endpoint="edit")
@bp.get("/collections", endpoint="collections")
@bp.get("/collections/<collection_id>", endpoint="collection")
@bp.get("/dashboard/folders", endpoint="folders")
@bp.get("/lessons", endpoint="lessons")
@bp.get("/lessons/play", endpoint="lesson_play")
@bp.get("/dashboard/lessons", endpoint="my_lessons")
@bp.get("/dashboard/lessons/<cartridge_id>", endpoint="lesson_edit")
def new_page(recipe_id=None, slug=None, collection_id=None, cartridge_id=None):
    return page_response()


@bp.get("/make-a-cartridge", endpoint="make_cartridge")
@bp.get("/dashboard/cartridges", endpoint="cartridges")
@bp.get("/dashboard/cartridges/<cartridge_id>", endpoint="cartridge_edit")
def legacy_lesson_page(**path_values):
    target = {
        "revival.make_cartridge": "revival.make_lesson",
        "revival.cartridges": "revival.my_lessons",
        "revival.cartridge_edit": "revival.lesson_edit",
    }[request.endpoint]
    if target == "revival.lesson_edit" and current_app.config["LESSONS_ENABLED"]:
        target, path_values = "revival.my_lessons", {}
    address = url_for(target, **path_values)
    query = urlencode(list(request.args.items(multi=True)))
    return redirect(f"{address}?{query}" if query else address, code=301)


def page_response(legacy_content=None, *, profile_username=None, short_profile_surface=False):
    """Resolve real application URLs; never take identities/awards from query flags."""
    endpoint = request.endpoint
    args = request.view_args or {}
    path = request.path[len(config.BASE_PATH):]
    private_page = (request.endpoint in {"dashboard.home", "dashboard.games_list", "dashboard.games_new",
                    "dashboard.game_edit", "dashboard.settings_profile", "revival.class_cup",
                    "revival.my_lessons", "revival.lesson_edit", "revival.fixed_lesson_edit"}
                    or path in {"/recipes/new", "/dashboard/folders"}
                    or path.startswith(("/edit/", "/published/"))
                    or (path.startswith("/recipes/") and path.endswith("/edit")))
    if private_page and not g.user:
        return redirect(url_for("auth.login", next=(url_for("revival.my_lessons")
                        if endpoint == "revival.lesson_edit" else request.path)))
    initial = {}
    title, description = "Teachers.games", "Whole-class games for your board. Made by teachers."
    canonical = config.PUBLIC_BASE_URL.rstrip("/") + path
    game = recipe = profile = curriculum = lesson = None
    robots = "index,follow"
    if profile_username is not None:
        endpoint = "public.teacher_profile"
        args = {"username": profile_username}
    if endpoint == "public.home":
        view = "home"
    elif endpoint in ("public.explore", "public.category_page"):
        view = "games"
        if config.CLEAN_INSTANCE and request.args.get("type") == "paper":
            from ..services.paper_copy import at
            title = at("Paper & Whiteboard Activities")
            description = at("Find everything you need to run each activity right here.")
            canonical += "?type=paper"
        if endpoint == "public.category_page":
            with get_db() as db:
                category = fetchone(db, "SELECT slug FROM categories WHERE slug=? AND is_active=1", (args["slug"],))
            if not category:
                abort(404)
            initial["category"] = args["slug"]
    elif endpoint == "public.game_detail":
        view = "game"
        game = game_data(args["slug"])
        initial["id"] = game["slug"]
        title, description = game["title"], game["summary"] or game["title"]
        if game["status"] != "published":
            robots = "noindex,nofollow"
    elif endpoint == "public.teacher_profile":
        view = "profile"
        initial["creator"] = args["username"]
        with get_db() as db:
            row = fetchone(db, "SELECT * FROM users WHERE username=? COLLATE NOCASE AND status='active'", (args["username"],))
            if not row:
                abort(404)
            profile = public_profile(row)
            initial["creator"] = row["username"]
        title = profile["display_name"] or profile["username"]
        canonical = (short_profile_url(profile["username"]) if short_profile_surface
                     else public_profile_url(profile["username"]))
        if short_profile_surface:
            profile["public_profile_url"] = canonical
        description = profile["bio"] or description
    elif endpoint in ("dashboard.home", "dashboard.games_list"):
        view = "dashboard"
    elif endpoint in ("dashboard.games_new", "dashboard.game_edit"):
        view = "publish"
        if endpoint == "dashboard.game_edit":
            with get_db() as db:
                row = fetchone(db, "SELECT slug, status FROM games WHERE id=? AND owner_id=?", (args["game_id"], g.user["id"] if g.user else 0))
            if not row or owner_access_frozen(row):
                abort(404)
            initial["id"] = row["slug"]
    elif endpoint == "dashboard.settings_profile":
        view = "profile-edit"
    elif endpoint == "revival.make_game":
        view, title = "make-game", "Make a game"
        description = "Describe a classroom game to a chat assistant, try it, then post it for other teachers to play."
    elif endpoint == "revival.make_lesson":
        view, title = "make-lesson", "Make a lesson"
        description = "Turn your course-book pages into a lesson your games can play."
    elif endpoint == "revival.my_lessons":
        view, title = "my-lessons", "My lessons"
        robots = "noindex,nofollow"
    elif endpoint == "revival.fixed_lesson_edit":
        view, title = "make-lesson", "Make a lesson"
        robots = "noindex,nofollow"
    elif endpoint == "revival.lesson_edit":
        # Only the cartridge's own teacher, staff included: everyone else gets the same 404.
        from ..services import cartridge_store
        try:
            with get_db() as db:
                cartridge_store.owned(db, args["cartridge_id"], g.user)
        except cartridge_store.CartridgeError:
            abort(404)
        view, title = "make-lesson", "Make a lesson"
        initial["id"] = args["cartridge_id"]
        robots = "noindex,nofollow"
    elif endpoint == "revival.class_cup":
        view, title = "class-cup", "Game Party"
        description = "Your class plays a row of games on the board as one team match."
    elif endpoint == "revival.school_it":
        view, title = "school-it", "School IT and classroom setup"
        description = "Domains, short links and checks for your classroom screen."
    elif endpoint == "revival.collections":
        view, title = "collections", "Curriculum collections"
    elif endpoint == "revival.folders":
        view, title = "folders", "My folders"
        robots = "noindex,nofollow"
    elif endpoint == "revival.lessons":
        view, title = "lessons", "Build a playlist"
        description = "Find games for your class, put them in your bag and play them in order as a playlist."
    elif endpoint == "revival.lesson_play":
        from ..services import lessons
        with get_db() as db:
            lesson = lessons.resolve(db, lessons.slugs_from(request.args.get("games", "")))
        view, title = "lesson-play", "Play a playlist"
        description = "Public games from Teachers.games, played in order on your classroom board."
        # Any combination of games is a valid link; keep them out of search indexes.
        robots = "noindex,follow"
    elif endpoint == "revival.collection":
        from ..services import collections
        try:
            with get_db() as db:
                folder = collections.detail(db, args["collection_id"], g.user,
                    public_only=request.args.get("public") == "1")
        except collections.CollectionError:
            abort(404)
        view, title, description = "collection", folder["title"], folder["description"] or folder["title"]
        curriculum = folder
        initial["id"] = folder["public_id"]
        # Owner views can contain private drafts even within a shared tree.
        if folder["owned"] or not folder["is_public"]:
            robots = "noindex,nofollow"
    elif endpoint == "public.how_it_works":
        view = "how"
    elif path == "/for-creators":
        view = "creators"
    elif path == "/recipes":
        view = "recipes"
    elif path.startswith("/edit/"):
        view = "publish"
        game = game_data(args["slug"])
        if not game["owned"] or owner_access_frozen(game):
            abort(404)
        if game.get("paper"):
            return redirect(url_for("dashboard.paper_edit", game_id=game["id"]))
        initial["id"] = game["slug"]
    elif path == "/recipes/new" or path.endswith("/edit"):
        view = "share-recipe"
        if args.get("recipe_id"):
            initial["id"] = str(args["recipe_id"])
            with get_db() as db:
                recipe = community.owned_recipe(db, args["recipe_id"])
    elif args.get("recipe_id"):
        view = "recipe"
        recipe = community.recipe_detail(args["recipe_id"]).get_json()
        initial["id"] = str(args["recipe_id"])
        title, description = recipe["title"], recipe["summary"] or recipe["title"]
        if not recipe["is_public"]:
            robots = "noindex,nofollow"
    elif path.startswith("/published/"):
        view = "success"
        game = game_data(args["slug"])
        if game.get("paper") and game["owned"]:
            return redirect(url_for("public.game_detail", slug=game["slug"]))
        if not game["owned"] or owner_access_frozen(game):
            abort(404)
        initial["id"] = game["slug"]
    else:
        abort(404)
    if view in ("dashboard", "publish", "profile-edit", "share-recipe", "success"):
        if not g.user:
            return redirect(url_for("auth.login", next=request.path))
        robots = "noindex,nofollow"
    from ..services import link_services
    from ..services.make_game import guide
    from ..services.classroom_setup import school_it
    classroom_setup = school_it() if view == "school-it" else None
    make_game_guide = guide() if view == "make-game" else None
    if make_game_guide or classroom_setup or view in ("lessons", "lesson-play", "make-lesson", "my-lessons"):
        from ..services.revival_copy import rt
        title, description = rt(title), rt(description)
    initial.update(view=view, language=current_locale())
    return render_template("revival/page.html", initial=initial, page_title=title,
        page_description=description, canonical=canonical, robots=robots,
        game=game, recipe=recipe, profile=profile, curriculum=curriculum, lesson=lesson, legacy_content=legacy_content, make_game_guide=make_game_guide,
        classroom_setup=classroom_setup,
        link_services=link_services.names() if config.CLEAN_INSTANCE and view == "publish" else None,
        make_game_json=json.dumps(make_game_guide, ensure_ascii=False) if make_game_guide else None,
        cartridge_prompts_json=_cartridge_prompts_json() if view == "make-lesson" else None,
        short_profile_surface=short_profile_surface, public_profile_url=public_profile_url,
        profile_style=theme_style(profile["theme"]) if profile else None,
        classic_url=request.path + '?classic=1&lang=' + current_locale())


def _cartridge_prompts_json():
    from ..services.cartridge_prompts import lesson_prompts
    return json.dumps(lesson_prompts(), ensure_ascii=False)


def register(app):
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
    if app.config["LESSONS_ENABLED"]:
        app.add_url_rule(f"{config.BASE_PATH}/dashboard/lessons/edit", endpoint="revival.fixed_lesson_edit",
                         view_func=new_page)
    app.jinja_env.globals["public_profile_url"] = lambda username, **values: with_locale(public_profile_url(username, **values))

    @app.after_request
    def revival_pages(response):
        # Run the original view first: its permissions, redirects, validation,
        # flashes and error handling remain authoritative. Enhance only successful
        # HTML. Its already-escaped main content remains the no-JavaScript view.
        if request.method != "GET" or request.args.get("classic") == "1" or request.headers.get("X-Classboard-Form") == "1":
            return response
        if getattr(g, "paper_detail", False):
            return response
        if response.status_code != 200 or response.mimetype != 'text/html':
            return response
        if request.endpoint in {
            "public.home", "public.explore", "public.category_page", "public.game_detail",
            "public.teacher_profile", "public.how_it_works", "dashboard.home",
            "dashboard.games_list", "dashboard.games_new", "dashboard.game_edit", "dashboard.settings_profile",
        }:
            rendered = response.get_data(as_text=True)
            main = re.search(r'<main\b[^>]*id="main"[^>]*>([\s\S]*?)</main>', rendered)
            if main:
                # This fragment comes exclusively from our autoescaped Jinja
                # response, never from an API, upload or submitted HTML field.
                response.set_data(page_response(legacy_content=Markup(main.group(1))))
        return response
