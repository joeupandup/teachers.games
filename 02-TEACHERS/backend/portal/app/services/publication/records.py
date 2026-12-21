"""Schema-checked projections from frozen approvals and current aggregate facts."""
from base64 import b64encode
from collections import Counter
from io import BytesIO
import json
from pathlib import PurePosixPath

from PIL import Image

from ...db import fetchall, fetchone
from ..game_activity import short_code
from ..game_lesson_ready import block as lesson_block
from ..lesson_library.publication import lesson_shelves
from ..lesson_sharing import revocations
from ..publication_inventory import contact_review_files, _terms, canonical, digest, empty_terms
from ..search_text import STOP_WORDS
from ..security import iso
from .files import PublicationError
from .headers import FALLBACK_ORIGIN, FALLBACK_PREFIX
from .schemas import RecordValidationError, validate
from .voice_packs import ShelfPacks
from .settings import origin

BOARD = "https://classboardgames.com"
DEFINITIONS = {"games": "gamesFile", "withdrawn": "withdrawalList", "categories": "categoriesFile",
               "creators": "creatorsFile", "signals": "signalsFile", "lesson-shelves": "lessonShelves",
               "lessons-revoked": "lessonsRevoked", "search": "searchShard"}


def _tokens(values, cap):
    words = (word for value in values for word in _terms(value))
    return list(dict.fromkeys(word for word in words if word not in STOP_WORDS))[:cap]


def _search(entries):
    # Reserve enough bytes for the shard envelope and the maximum shard numbers.
    groups, current, size = [], [], 0
    for entry in entries:
        cost = len(canonical(entry)) + 1
        if current and (size + cost > 512 * 1024 - 160 or len(current) == 5000):
            groups.append(current)
            current, size = [], 0
        current.append(entry)
        size += cost
    groups.append(current)
    for index, group in enumerate(groups):
        yield {"format": "cbg-search/3", "normalisation": "cbg-search-norm/1",
               "shard": index, "of": len(groups), "entries": group}


def _frozen(row, field, sha):
    data = bytes(row[field])
    parsed = json.loads(data)
    if data != canonical(parsed) or digest(data) != row[sha]:
        raise RecordValidationError("A frozen approval binding changed.")
    return parsed


class InvalidListing(RecordValidationError):
    def __init__(self, game_id, error):
        super().__init__(str(error))
        self.game_id = game_id


def categories_for_export(db, *, active_only=False):
    result = {}
    for row in fetchall(db, "SELECT slug,name FROM categories" + (" WHERE is_active=1" if active_only else "")):
        entry = {**dict(row), "listed_games": 0}
        try:
            validate("categoriesFile", {"format": "cbg-categories/2", "entries": [entry]})
        except RecordValidationError:
            continue
        result[row["slug"]] = row["name"]
    return result


class Catalogue:
    def __init__(self, play_origin, teacher_origin, *, fallback=False):
        self.fallback = fallback
        self.play = origin(play_origin)
        self.teachers = origin(teacher_origin)
        if self.teachers not in {"https://teachers.games", "https://portal.classboardgames.com"}:
            raise PublicationError("Unexpected Teachers.games origin.")

    def _picture(self, row):
        blob = row["picture_bytes"]
        sha = row["card_image_sha256"]
        if blob is None:
            if sha is not None:
                raise RecordValidationError("An approved picture is missing.")
            return None
        if digest(blob) != sha:
            raise RecordValidationError("An approved picture changed.")
        with Image.open(BytesIO(blob)) as picture:
            width, height = picture.size
        return {"url": f"{self.play}/c/{row['game_id']}/{sha}.webp", "width": width, "height": height,
                "sha256": sha, "bytes": len(blob), "mime": "image/webp", "source": "creator"}

    def _record(self, db, game_id, row, meta, card, categories, parent_for, now, *, reviewing=False):
        terms = _frozen(row, "terms_bytes", "search_terms_sha256")
        evidence = json.loads(row["inventory_bytes"])
        if not reviewing and row["render_proof"].get("contact_files", []) != contact_review_files(evidence):
            raise RecordValidationError("The flagged files do not have a matching approval.")
        validate("listingMetadata", meta, public=False)
        validate("searchTermsDocument", terms)
        if canonical(terms) != empty_terms(game_id):
            raise RecordValidationError("Invalid approved search terms.")
        manifest = _frozen(row, "manifest_bytes", "release_digest")
        validate("releaseManifest", manifest, public=False)
        slug, release_hash = meta["slug"], row["release_digest"]
        handle = row["username"]
        validate("creatorCard", card)
        avatar = card["avatar_sha256"]
        creator = {"handle": handle, "display_name": card["display_name"],
                   "profile_url": f"{self.teachers}/{handle}",
                   "avatar_url": f"{self.play}/a/{handle}/{avatar}.webp" if avatar else None,
                   "card_sha256": digest(canonical(card))}
        licence = fetchone(db, "SELECT * FROM licences WHERE slug=?", (meta["licence_slug"],))
        if not licence:
            raise RecordValidationError("The approved licence is missing.")
        rights = {"slug": licence["slug"], "name": licence["name"], **{
            key: bool(licence[key]) for key in ("allows_copy", "allows_remix", "requires_attribution")}}
        lesson = lesson_block(db, {"id": row["version_id"], "validation_json": row["validation_json"]})
        members = manifest["files"]
        release = {"version_number": row["version_number"], "release_digest": release_hash,
                   "runtime": "hosted", "entry": manifest["entry"], "file_count": len(members),
                   "byte_size": sum(item["bytes"] for item in members),
                   "largest_file_bytes": max(item["bytes"] for item in members),
                   "csp_profile": "listed-self-v3", "cartridge": None, "lesson": lesson}
        inner = [item["path"] for item in members if item["path"].startswith("inner/")
                 and PurePosixPath(item["path"]).suffix.lower() in {".html", ".htm"}]
        if inner:
            # The real render supplies the checked plain-only inventory. Keep additions closed
            # for inner documents until that receipt is available.
            if inner != row["render_proof"].get("inner_frames"):
                raise RecordValidationError("Inner-page review evidence is unavailable.")
            release["inner_frames"] = inner
        parent = parent_for(meta["remix_of_game_id"])
        if meta["remix_of_game_id"] and not parent:
            raise RecordValidationError("Unlisted parent prevents a byte-exact metadata projection.")
        lineage = {"remix_of": {key: parent[key] for key in ("game_id", "slug", "title")} if parent else None}
        labels = [{"slug": key, "name": categories[key]} for key in meta["category_slugs"] if key in categories]
        if len(labels) != len(meta["category_slugs"]):
            raise RecordValidationError("A category in this revision is retired or unavailable.")
        classification = {key: meta[key] for key in ("creation_type", "lesson_moments", "language_focus",
                                                       "age", "classroom_mode", "made_with")}
        classification.update(categories=labels, subjects=[])
        code = short_code(game_id).upper()
        page = f"{self.teachers}/games/{slug}"
        approved = {key: row[key] for key in ("approved_at", "version_number", "release_digest",
                                              "metadata_sha256", "card_image_sha256", "search_terms_sha256")}
        approved["mode"] = "moderator"
        record = {
            "format": "cbg-published-game/4", "format_revision": 0, "game_id": game_id,
            "board_code": code, "slug": slug, "first_published_at": row["published_at"] or row["approved_at"],
            "listing": {"state": "listed", "featured": bool(row["featured"]),
                        "listed_at": row.get("listing_time", iso(now))},
            "approval": approved,
            **{key: meta[key] for key in ("title", "summary", "description", "learning_objective", "content_languages")},
            "classification": classification, "creator": creator, "licence": rights, "lineage": lineage,
            "release": release,
            "play": {"mode": "public_release",
                     "url": f"{self.play}/r/{release_hash}/" + manifest["entry"].replace(" ", "%20"),
                     "frame_sandbox": "allow-scripts allow-forms",
                     "frame_allow": "autoplay" if lesson and lesson.get("turn") else "fullscreen; autoplay",
                     "fallback_url": (f"{FALLBACK_ORIGIN}{FALLBACK_PREFIX}{release_hash}/" + manifest["entry"].replace(" ", "%20") if self.fallback else None),
                     "referrer_policy": "no-referrer"},
            "media": {"card_image": self._picture(row)},
            "network": {"remote_origins": [], "evidence": "static_and_observed",
                        "observed_at": row["render_proof"]["observed_at"]},
            "links": {"page": f"{BOARD}/games/{slug}", "short": f"{BOARD}/g/{code.lower()}",
                      "teachers_page": page, "add_to_playlist": f"{self.teachers}/lessons?add={slug}",
                      "report": f"{page}/report?release={release_hash}&from=cbg",
                      "download": f"{self.teachers}/download/{slug}.zip" if rights["allows_copy"] else None,
                      "remix": f"{page}/remix" if rights["allows_remix"] else None},
            "board": row["render_proof"]["board"],
        }
        validate("publishedGame", record)
        search = {"game_id": game_id, "t": _tokens([meta["title"]], 64),
                  "m": _tokens([meta["summary"], meta["learning_objective"], meta["language_focus"],
                                *(label["name"] for label in labels), handle, card["display_name"]], 128),
                  "c": terms["terms"]}
        validate("searchShard", {"format": "cbg-search/3", "normalisation": "cbg-search-norm/1",
                                 "shard": 0, "of": 1, "entries": [search]})
        return record, search

    def review(self, db, game, revision, version, now):
        meta = _frozen(revision, "metadata_bytes", "metadata_sha256")
        card = _frozen(revision, "creator_card_bytes", "creator_card_sha256")
        manifest = _frozen(revision, "manifest_bytes", "release_digest")
        inner = [item["path"] for item in manifest["files"] if item["path"].startswith("inner/")
                 and PurePosixPath(item["path"]).suffix.lower() in {".html", ".htm"}]
        row = {**dict(game), **revision, "version_id": version["id"],
               "validation_json": version["validation_json"], "approved_at": iso(now),
               "render_proof": {"board": {"needs_3d": False, "reads": False, "own_pages": bool(inner)},
                                "observed_at": iso(now), "inner_frames": inner}}
        # Actual lineage is verified against the selected generation after render.
        # Review has no public projection of a parent that is still unlisted.
        def shape_parent(identifier):
            if identifier:
                return {"game_id": identifier, "slug": "parent", "title": "Parent"}

        self._record(db, game["id"], row, meta, card, categories_for_export(db, active_only=True), shape_parent, now,
                     reviewing=True)

    def __call__(self, db, selected, removals, previous, now, *, allow_rotation=True):
        records, search, signals = [], [], []
        categories = categories_for_export(db)
        active_categories = categories_for_export(db, active_only=True)
        previous_games = {record["game_id"]: record for shard in previous.get("games", ())
                          for record in shard["records"]}
        frozen = {}
        category_counts = Counter()
        creator_counts = Counter()
        cards = {}
        self.card_receipts = {}
        for game_id, row in selected.items():
            try:
                frozen[game_id] = _frozen(row, "metadata_bytes", "metadata_sha256")
                card = _frozen(row, "creator_card_bytes", "creator_card_sha256")
                validate("creatorCard", card)
                if card["handle"] != row["username"]:
                    raise RecordValidationError("A frozen creator handle changed.")
                avatar = bytes(row["avatar_bytes"]) if row["avatar_bytes"] is not None else None
                if (digest(avatar) if avatar else None) != card["avatar_sha256"]:
                    raise RecordValidationError("An approved avatar changed.")
            except (RecordValidationError, ValueError, KeyError) as error:
                raise InvalidListing(game_id, error) from error
            owner = row["owner_id"]
            if owner not in self.card_receipts:
                saved = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                                 (f"public-card:{owner}",))
                if saved:
                    self.card_receipts[owner] = json.loads(saved["value_bytes"])
            current = self.card_receipts.get(owner)
            order = [row["approved_at"], game_id]
            if current is None or order >= current["order"]:
                self.card_receipts[owner] = {"order": order, "card": card,
                                             "avatar": b64encode(avatar).decode("ascii") if avatar else None}
        for owner, receipt in self.card_receipts.items():
            card = receipt["card"]
            revoked = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                               (f"minimal-creator-card:{owner}",))
            if revoked and json.loads(revoked["value_bytes"]) >= receipt["order"][0]:
                card = {"format": "cbg-creator-card/1", "handle": card["handle"],
                        "display_name": card["handle"], "avatar_sha256": None}
                receipt.update(card=card, avatar=None)
            cards[card["handle"]] = card
        for game_id, row in sorted(selected.items()):
            meta = frozen[game_id]
            handle = row["username"]
            old = previous_games.get(game_id)
            if old and old["release"]["release_digest"] == row["release_digest"]:
                row = {**row, "listing_time": old["listing"]["listed_at"]}
            elif not old and row["was_listed"]:
                prior_time = fetchone(db, "SELECT value_bytes FROM publication_state WHERE state_key=?",
                                      (f"listed-at:{game_id}",))
                if prior_time:
                    row = {**row, "listing_time": json.loads(prior_time["value_bytes"])}
            try:
                record, search_entry = self._record(db, game_id, row, meta, cards[handle], categories, frozen.get, now)
            except (RecordValidationError, ValueError, KeyError, OSError) as error:
                raise InvalidListing(game_id, error) from error
            creator_counts[handle] += 1
            category_counts.update(meta["category_slugs"])
            records.append(record)
            search.append(search_entry)
            stars = fetchone(db, "SELECT star_count FROM game_star_totals WHERE game_id=?", (game_id,))
            signals.append({"game_id": game_id, "merits": stars["star_count"] if stars else 0,
                            "remixes": row["remix_count"]})
        self.revocation_conditions = set()
        revoked = revocations(db, now, self.revocation_conditions, allow_rotation=allow_rotation)
        self.voice_packs = ShelfPacks(now)
        shelves, shelf_files = lesson_shelves(db, voice_pack=self.voice_packs.binding,
                                             reissue="lesson-seal-key-rotated" in self.revocation_conditions,
                                             validate_file=lambda value: validate("sharedLesson", value))
        # The portal shelf service returns absolute play-origin paths. The signed
        # catalogue references those same bytes relative to its own directory.
        for shelf in shelves["shelves"]:
            for entry in shelf["entries"]:
                if ref := entry.get("lesson"):
                    expected = "lessons/" + ref["sha256"] + ".json"
                    if ref["path"] != "/catalogue/v4/" + expected or ref["path"] not in shelf_files:
                        raise PublicationError("A shelf entry has no matching content-addressed file.")
                    ref["path"] = expected
        old_shelves = previous.get("lesson-shelves", [None])[0]
        if old_shelves and {k: v for k, v in old_shelves.items() if k != "built_at"} == {
            k: v for k, v in shelves.items() if k != "built_at"
        }:
            shelves["built_at"] = old_shelves["built_at"]
        old_signals = previous.get("signals", [{}])[0]
        signal_time = old_signals.get("as_of") if old_signals.get("entries") == signals else iso(now)
        creator_records = {record["creator"]["handle"]: record["creator"] for record in records}
        result = {
            "games": [{"format": "cbg-games/4", "records": records}],
            "withdrawn": [{"format": "cbg-withdrawals/2", "entries": [
                {"game_id": key, "withdrawn_on": day} for key, day in sorted(removals.items())]}],
            "categories": [{"format": "cbg-categories/2", "entries": [
                {"slug": key, "name": name, "listed_games": category_counts[key]}
                for key, name in sorted(categories.items()) if key in active_categories or category_counts[key]]}],
            "creators": [{"format": "cbg-creators/2", "entries": [
                dict(creator_records[handle], listed_games=creator_counts[handle]) for handle in sorted(cards)]}],
            "signals": [{"format": "cbg-signals/1", "as_of": signal_time, "entries": signals}],
            "lesson-shelves": [shelves], "lessons-revoked": [revoked], "search": list(_search(search)),
        }
        for role, documents in result.items():
            for document in documents:
                validate(DEFINITIONS[role], document)
        return result, shelf_files
