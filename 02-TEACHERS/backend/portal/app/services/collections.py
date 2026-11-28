"""Teacher-owned curriculum trees, independent of immutable game packages.

All mutations run under an owner lock. Revisions reject stale edits/reorders.
Public reads recheck the root, every ancestor, and linked content's live status.
Archive/remove retains records and resource bytes; it never deletes a game.
"""
import os
import re
import uuid
from pathlib import Path

from ..db import fetchall, fetchone
from ..storage_paths import kind_dir, resolve_storage_path
from .creations import public_creation_url
from .security import iso

KINDS = ("folder", "curriculum", "course", "unit", "collection")
MAX_FOLDERS, MAX_ITEMS, MAX_DEPTH = 300, 500, 5
MAX_FILE = 25 * 1024 * 1024
FILE_TYPES = {".pdf", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".docx", ".pptx", ".xlsx"}


class CollectionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def unavailable():
    raise CollectionError("This folder is unavailable.", 404)


def lock_owner(db, user):
    if not user:
        raise CollectionError("Sign in to organise your folders.", 401)
    mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
    if not mysql and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = fetchone(db, "SELECT id FROM users WHERE id=? AND status='active'" +
                   (" FOR UPDATE" if mysql else ""), (user["id"],))
    if not row:
        unavailable()


def tree(db, owner_id):
    return {r["id"]: dict(r) for r in fetchall(db,
        "SELECT * FROM curriculum_collections WHERE owner_id=? ORDER BY position,id", (owner_id,))}


def ancestors(row, rows):
    chain, seen = [], set()
    while row:
        if row["id"] in seen or len(chain) >= MAX_DEPTH:
            unavailable()
        seen.add(row["id"])
        chain.append(row)
        if row["parent_id"] is None:
            return list(reversed(chain))
        row = rows.get(row["parent_id"])
    unavailable()


def resolve(db, public_id, user=None, *, public_only=False):
    if not re.fullmatch(r"[0-9a-f]{32}", str(public_id)):
        unavailable()
    row = fetchone(db, """SELECT c.* FROM curriculum_collections c
        JOIN users u ON u.id=c.owner_id AND u.status='active' WHERE c.public_id=?""", (public_id,))
    if not row:
        unavailable()
    row = dict(row)
    rows = tree(db, row["owner_id"])
    chain = ancestors(row, rows)
    owned = bool(user and user["id"] == row["owner_id"] and not public_only)
    public = chain[0]["visibility"] == "public" and not any(r["archived"] for r in chain)
    if not owned and not public:
        unavailable()
    return row, rows, chain, owned, public


def owned(db, public_id, user, form, *, archived=False):
    row, rows, chain, is_owner, _ = resolve(db, public_id, user)
    if not is_owner:
        unavailable()
    try:
        revision = int(form.get("revision", ""))
    except (ValueError, TypeError):
        revision = 0
    if row["revision"] != revision:
        raise CollectionError("Refresh this folder before saving again.", 409)
    if not archived and any(r["archived"] for r in chain):
        raise CollectionError("Restore this folder and its parents before editing.", 409)
    return row, rows, chain


def bump(db, row):
    db.execute("UPDATE curriculum_collections SET revision=revision+1,updated_at=? WHERE id=?",
               (iso(), row["id"]))


def field(form, key, limit, *, required=False):
    value = str(form.get(key, ""))
    if len(value) > limit or (required and not value.strip()) or "\x00" in value:
        raise CollectionError("Check the title, description and resource details.")
    return value.strip() if key != "body" else value


def folder_fields(form):
    title = field(form, "title", 120, required=True)
    kind = form.get("kind", "folder")
    visibility = form.get("visibility", "private")
    if kind not in KINDS or visibility not in ("private", "public"):
        raise CollectionError("Check the title, description and resource details.")
    return (title, field(form, "description", 5000), kind, field(form, "subject", 120),
            field(form, "level", 120), visibility)


def create(db, user, form):
    rows = tree(db, user["id"])
    if len(rows) >= MAX_FOLDERS:
        raise CollectionError("You have reached the folder limit.")
    parent_id = None
    parent_key = form.get("parent", "")
    if parent_key:
        parent, _, chain = owned(db, parent_key, user, form)
        if len(chain) >= MAX_DEPTH:
            raise CollectionError("Folders can be nested up to five levels.")
        parent_id = parent["id"]
        bump(db, parent)
    values = folder_fields(form)
    if not parent_id and values[-1] == "public" and form.get("share_confirm") != "1":
        raise CollectionError("Confirm sharing before making this collection public.")
    # Subfolders always inherit the root; never remember latent public consent.
    if parent_id:
        values = (*values[:-1], "private")
    position = max((r["position"] for r in rows.values() if r["parent_id"] == parent_id), default=-1) + 1
    public_id, now = uuid.uuid4().hex, iso()
    db.execute("""INSERT INTO curriculum_collections
        (public_id,owner_id,parent_id,title,description,kind,subject,level,visibility,position,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (public_id, user["id"], parent_id, *values, position, now, now))
    return public_id


def update(db, user, public_id, form):
    row, rows, chain = owned(db, public_id, user, form)
    values = folder_fields(form)
    # Moving a tree requires checking both the destination and subtree height.
    parent_key = form.get("parent", chain[-2]["public_id"] if len(chain) > 1 else "")
    parent_id = None
    if parent_key:
        parent, _, parent_chain, is_owner, _ = resolve(db, parent_key, user)
        if not is_owner or any(r["archived"] for r in parent_chain):
            unavailable()
        if row["id"] in {r["id"] for r in parent_chain}:
            raise CollectionError("A folder cannot be moved inside itself.")
        descendants = [r for r in rows.values() if row["id"] in {c["id"] for c in ancestors(r, rows)}]
        height = max(len(ancestors(r, rows)) - len(chain) + 1 for r in descendants)
        if len(parent_chain) + height > MAX_DEPTH:
            raise CollectionError("Folders can be nested up to five levels.")
        parent_id = parent["id"]
        values = (*values[:-1], "private")
    if parent_id != row["parent_id"]:
        # Moving into an already public tree is an explicit sharing operation.
        if parent_id and ancestors(rows[parent_id], rows)[0]["visibility"] == "public" and form.get("share_confirm") != "1":
            raise CollectionError("Confirm sharing before moving into a public collection.")
        if row["parent_id"]:
            bump(db, rows[row["parent_id"]])
        if parent_id:
            bump(db, rows[parent_id])
    if not parent_id and values[-1] == "public" and row["visibility"] != "public" and form.get("share_confirm") != "1":
        raise CollectionError("Confirm sharing before making this collection public.")
    position = row["position"] if parent_id == row["parent_id"] else max(
        (r["position"] for r in rows.values() if r["parent_id"] == parent_id), default=-1) + 1
    db.execute("""UPDATE curriculum_collections SET title=?,description=?,kind=?,subject=?,level=?,visibility=?,
        parent_id=?,position=?,revision=revision+1,updated_at=? WHERE id=?""", (*values, parent_id, position, iso(), row["id"]))


def archive(db, user, public_id, form, restore=False):
    row, _, _ = owned(db, public_id, user, form, archived=True)
    if not restore and form.get("confirm_title") != row["title"]:
        raise CollectionError("Type the folder title to confirm archiving.")
    db.execute("UPDATE curriculum_collections SET archived=?,revision=revision+1,updated_at=? WHERE id=?",
               (0 if restore else 1, iso(), row["id"]))


def eligible_game(db, game_id, owner_id, owner_view):
    row = fetchone(db, """SELECT gm.id,gm.slug,gm.title,gm.summary,gm.creation_type,gm.status,gm.owner_id,
        u.username,u.display_name FROM games gm JOIN users u ON u.id=gm.owner_id
        WHERE gm.id=? AND u.status='active'""", (game_id,))
    return dict(row) if row and (row["status"] == "published" or
        (owner_view and row["owner_id"] == owner_id and row["status"] in ("draft", "unpublished", "pending_review"))) else None


def eligible_recipe(db, recipe_id, owner_id, owner_view):
    from ..routes import community
    row = fetchone(db, community.SELECT + " WHERE r.id=?", (recipe_id,))
    return community.serialize(row) if row and (community.is_public(row) or
        (owner_view and row["owner_id"] == owner_id)) else None


def items(db, row, owner_view, *, removed=False, approved_games=None):
    result = []
    for item in fetchall(db, "SELECT * FROM curriculum_items WHERE collection_id=? AND removed=? ORDER BY position,id",
                         (row["id"], int(removed))):
        # Public curricula expose playable steps only. Keep legacy material in
        # the owner's view and storage, without including it in public JSON.
        if not owner_view and item["kind"] != "game":
            continue
        data = {key: item[key] for key in ("id", "kind", "title", "body", "position", "file_name", "file_size")}
        public_item = True
        if item["kind"] == "game":
            if approved_games is None:
                data["game"] = eligible_game(db, item["game_id"], row["owner_id"], owner_view)
            else:
                approved = approved_games.get(item["game_id"])
                data["game"] = dict(approved) if approved else None
                data["title"] = approved["title"] if approved else ""
            if data["game"]:
                data["title"] = data["title"] or data["game"]["title"]
                public_item = data["game"]["status"] == "published"
            else:
                public_item = False
        elif item["kind"] == "recipe":
            data["recipe"] = eligible_recipe(db, item["recipe_id"], row["owner_id"], owner_view)
            if data["recipe"]:
                data["title"] = data["title"] or data["recipe"]["title"]
                public_item = data["recipe"]["is_public"]
            else:
                public_item = False
        elif item["kind"] == "link":
            try:
                data["url"] = public_creation_url(item["url"])
            except ValueError:
                public_item = False
        elif item["kind"] == "file":
            data["download"] = f"/collection-files/{item['id']}"
        if not owner_view and not public_item:
            continue
        data["public_item"] = public_item
        data["available"] = public_item or bool(data.get("game") or data.get("recipe"))
        if not owner_view and data.get("game"):
            data["game"].pop("owner_id", None)
            data["game"].pop("status", None)
        result.append(data)
    return result


def card(db, row, rows, owner_view, approved_games=None):
    chain = ancestors(row, rows)
    data = {key: row[key] for key in ("public_id", "title", "description", "kind", "subject", "level", "revision", "archived", "updated_at")}
    data["visibility"] = chain[0]["visibility"]
    if owner_view:
        data["id"] = row["id"]
    data["game_count"] = game_count(db, row, owner_view, approved_games)
    data["item_count"] = item_count(db, row, owner_view) if owner_view else data["game_count"]
    data["folder_count"] = sum(r["parent_id"] == row["id"] and (owner_view or not r["archived"]) for r in rows.values())
    return data


def game_count(db, row, owner_view, approved_games=None):
    if approved_games is not None:
        rows = fetchall(db, """SELECT game_id FROM curriculum_items
            WHERE collection_id=? AND removed=0 AND kind='game'""", (row["id"],))
        return sum(item["game_id"] in approved_games for item in rows)
    if owner_view:
        return fetchone(db, """SELECT COUNT(*) AS n FROM curriculum_items
            WHERE collection_id=? AND removed=0 AND kind='game'""", (row["id"],))["n"]
    return fetchone(db, """SELECT COUNT(*) AS n FROM curriculum_items i
        JOIN games gm ON gm.id=i.game_id JOIN users u ON u.id=gm.owner_id
        WHERE i.collection_id=? AND i.removed=0 AND i.kind='game'
        AND gm.status='published' AND u.status='active'""", (row["id"],))["n"]


def item_count(db, row, owner_view):
    # Overview cards never load lesson bodies, file bytes or every linked game.
    if owner_view:
        return fetchone(db, "SELECT COUNT(*) AS n FROM curriculum_items WHERE collection_id=? AND removed=0", (row["id"],))["n"]
    return game_count(db, row, False)


def detail(db, public_id, user=None, *, public_only=False, approved_games=None):
    row, rows, chain, owner_view, public = resolve(db, public_id, user, public_only=public_only)
    data = card(db, row, rows, owner_view, approved_games)
    data.update(owned=owner_view, is_public=public,
        effective_archived=any(r["archived"] for r in chain),
        breadcrumbs=[{"public_id": r["public_id"], "title": r["title"]} for r in chain],
        folders=[card(db, r, rows, owner_view, approved_games) for r in rows.values()
                 if r["parent_id"] == row["id"] and (owner_view or not r["archived"])],
        items=items(db, row, owner_view, approved_games=approved_games))
    # Owners retain every saved item. Public responses contain game steps only;
    # this serialization change does not rewrite/delete records or legacy files.
    data["sequence"] = [item for item in data["items"] if item["kind"] == "game"]
    creator = fetchone(db, "SELECT username,display_name FROM users WHERE id=?", (row["owner_id"],))
    data["creator"] = dict(creator)
    if owner_view:
        data["removed_items"] = items(db, row, True, removed=True)
        data["destinations"] = [{"public_id": r["public_id"], "title": r["title"], "revision": r["revision"],
            "depth": len(ancestors(r, rows)), "visibility": ancestors(r, rows)[0]["visibility"]}
            for r in rows.values() if not any(c["archived"] for c in ancestors(r, rows))]
    return data


def weeks(db, public_id, user=None, *, public_only=False):
    """A folder's weeks in teaching order, for "Next class" (the owner's proposal, 7 Nov 2026).

    Every folder in the tree that holds published games, the folder itself first, then its subfolders in
    their own order (Semester > Unit > Week), with the titles of the folders between it and the root.
    Read-only, with the folder's own visibility rules.
    """
    row, rows, chain, owner_view, public = resolve(db, public_id, user, public_only=public_only)
    children = {}
    for folder in rows.values():
        children.setdefault(folder["parent_id"], []).append(folder)
    walked = []

    def walk(folder, path):
        if folder["archived"] or len(path) >= MAX_DEPTH or len(walked) >= MAX_FOLDERS:
            return
        walked.append((folder, path))
        for child in children.get(folder["id"], []):
            walk(child, path + [folder["title"]] if folder is not row else path)

    walk(row, [])
    # One query for every folder's published games (an open lookup must not cost a query per game).
    games, ids = {}, [folder["id"] for folder, _ in walked]
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for item in fetchall(db, """SELECT i.collection_id, gm.slug, gm.title FROM curriculum_items i
                JOIN games gm ON gm.id=i.game_id JOIN users u ON u.id=gm.owner_id AND u.status='active'
                WHERE i.collection_id IN (""" + ",".join("?" for _ in chunk) + """) AND i.removed=0 AND i.kind='game'
                AND gm.status='published' ORDER BY i.collection_id, i.position, i.id""", chunk):
            bucket = games.setdefault(item["collection_id"], [])
            if len(bucket) < 20:
                bucket.append({"slug": item["slug"], "title": item["title"]})
    found = [{"public_id": folder["public_id"], "title": folder["title"], "path": path, "games": games[folder["id"]]}
             for folder, path in walked if games.get(folder["id"])]
    return {"public_id": row["public_id"], "title": row["title"], "weeks": found}


def list_owned(db, user):
    rows = tree(db, user["id"])
    return [card(db, r, rows, True) for r in rows.values() if r["parent_id"] is None]


def browse(db, *, username="", query="", page=1, approved_games=None):
    # Bound SQL work and treat LIKE metacharacters literally.
    try:
        page = max(1, min(int(page), 10000))
    except (ValueError, TypeError):
        page = 1
    where = "c.parent_id IS NULL AND c.visibility='public' AND c.archived=0 AND u.status='active'"
    args = []
    if username:
        where += " AND u.username=?"
        args.append(username)
    if query:
        needle = "%" + str(query)[:200].replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        where += " AND (c.title LIKE ? ESCAPE '!' OR c.subject LIKE ? ESCAPE '!' OR c.level LIKE ? ESCAPE '!')"
        args.extend([needle] * 3)
    source = " FROM curriculum_collections c JOIN users u ON u.id=c.owner_id WHERE " + where
    count = fetchone(db, "SELECT COUNT(*) AS n" + source, tuple(args))["n"]
    pages = max(1, (count + 23) // 24)
    page = min(page, pages)
    rows = fetchall(db, "SELECT c.*,u.username,u.display_name" + source + " ORDER BY c.updated_at DESC,c.id DESC LIMIT 24 OFFSET ?",
                    (*args, (page - 1) * 24))
    cards = []
    trees = {}
    for r in rows:
        owner_rows = trees.setdefault(r["owner_id"], None)
        if owner_rows is None:
            owner_rows = trees[r["owner_id"]] = tree(db, r["owner_id"])
        data = card(db, r, owner_rows, False, approved_games)
        data["creator"] = {"username": r["username"], "display_name": r["display_name"]}
        cards.append(data)
    return {"collections": cards, "total": count, "page": page, "pages": pages}


def save_item(db, user, public_id, form, *, item_id=None, upload=None):
    row, _, _ = owned(db, public_id, user, form)
    old = fetchone(db, "SELECT * FROM curriculum_items WHERE id=? AND collection_id=? AND removed=0", (item_id, row["id"])) if item_id else None
    if item_id and not old:
        unavailable()
    if not item_id and fetchone(db, "SELECT COUNT(*) AS n FROM curriculum_items WHERE collection_id=?", (row["id"],))["n"] >= MAX_ITEMS:
        raise CollectionError("You have reached the resource limit for this folder.")
    kind = old["kind"] if old else form.get("kind")
    if kind not in ("game", "recipe", "link", "note", "file"):
        raise CollectionError("Choose a game, prompt, link, note or file.")
    title = field(form, "title", 120, required=kind in ("link", "note", "file"))
    body = field(form, "body", 20000)
    url, game_id, recipe_id = "", None, None
    if kind in ("game", "recipe"):
        try:
            target_id = int(old[kind + "_id"] if old else form.get("target_id", ""))
        except (ValueError, TypeError):
            unavailable()
        selected = eligible_game(db, target_id, user["id"], True) if kind == "game" else eligible_recipe(db, target_id, user["id"], True)
        if not selected:
            unavailable()
        game_id, recipe_id = (target_id, None) if kind == "game" else (None, target_id)
        if not old and fetchone(db, "SELECT id FROM curriculum_items WHERE collection_id=? AND kind=? AND " + kind + "_id=? AND removed=0", (row["id"], kind, target_id)):
            raise CollectionError("This content is already in this folder.", 409)
    if kind == "link":
        try:
            url = public_creation_url(form.get("url"))
        except ValueError:
            raise CollectionError("Use a public HTTPS resource link.") from None
    file_key, file_name, file_size = (old[k] for k in ("file_key", "file_name", "file_size")) if old else ("", "", 0)
    position = old["position"] if old else fetchone(db,
        "SELECT COALESCE(MAX(position),-1)+1 AS n FROM curriculum_items WHERE collection_id=?", (row["id"],))["n"]
    now = iso()
    new_path = None
    if kind == "file" and not old:
        file_key, file_name, file_size, new_path = store_resource(upload)
    try:
        if old:
            db.execute("UPDATE curriculum_items SET title=?,body=?,url=?,updated_at=? WHERE id=?", (title, body, url, now, old["id"]))
        else:
            item_id = db.execute("""INSERT INTO curriculum_items
                (collection_id,kind,game_id,recipe_id,title,body,url,file_key,file_name,file_size,position,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (row["id"], kind, game_id, recipe_id, title, body, url, file_key, file_name, file_size, position, now, now)).lastrowid
        bump(db, row)
    except Exception:
        if new_path:
            new_path.unlink(missing_ok=True)
        raise
    return item_id, new_path


def change_item(db, user, public_id, item_id, form, action):
    row, _, _ = owned(db, public_id, user, form)
    item = fetchone(db, "SELECT * FROM curriculum_items WHERE id=? AND collection_id=?", (item_id, row["id"]))
    if not item:
        unavailable()
    if action in ("remove", "restore"):
        if action == "restore" and item["kind"] in ("game", "recipe") and fetchone(db,
                "SELECT id FROM curriculum_items WHERE collection_id=? AND kind=? AND " + item["kind"] + "_id=? AND removed=0 AND id<>?",
                (row["id"], item["kind"], item[item["kind"] + "_id"], item_id)):
            raise CollectionError("This content is already in this folder.", 409)
        db.execute("UPDATE curriculum_items SET removed=?,updated_at=? WHERE id=?", (int(action == "remove"), iso(), item_id))
    elif action == "move" and not item["removed"]:
        destination, _, chain, is_owner, _ = resolve(db, form.get("destination", ""), user)
        if not is_owner or any(r["archived"] for r in chain):
            unavailable()
        if destination["id"] == row["id"]:
            return
        if chain[0]["visibility"] == "public" and form.get("share_confirm") != "1":
            raise CollectionError("Confirm sharing before moving into a public collection.")
        count = fetchone(db, "SELECT COUNT(*) AS n FROM curriculum_items WHERE collection_id=?", (destination["id"],))["n"]
        if count >= MAX_ITEMS:
            raise CollectionError("You have reached the resource limit for this folder.")
        if item["kind"] in ("game", "recipe") and fetchone(db,
                "SELECT id FROM curriculum_items WHERE collection_id=? AND kind=? AND " + item["kind"] + "_id=? AND removed=0",
                (destination["id"], item["kind"], item[item["kind"] + "_id"])):
            raise CollectionError("This content is already in this folder.", 409)
        position = fetchone(db, "SELECT COALESCE(MAX(position),-1)+1 AS n FROM curriculum_items WHERE collection_id=?", (destination["id"],))["n"]
        db.execute("UPDATE curriculum_items SET collection_id=?,position=?,updated_at=? WHERE id=?", (destination["id"], position, iso(), item_id))
        bump(db, destination)
    else:
        raise CollectionError("Check the title, description and resource details.")
    bump(db, row)


def reorder(db, user, public_id, form):
    row, _, _ = owned(db, public_id, user, form)
    scope = form.get("scope", "items")
    if scope == "folders":
        table, predicate = "curriculum_collections", "parent_id=? AND owner_id=? AND archived=0"
        args = (row["id"], user["id"])
    elif scope == "items":
        table, predicate, args = "curriculum_items", "collection_id=? AND removed=0", (row["id"],)
    else:
        raise CollectionError("Refresh this folder before saving again.", 409)
    try:
        order = [int(v) for v in form.getlist("order")]
    except (ValueError, TypeError):
        order = []
    actual = {r["id"] for r in fetchall(db, f"SELECT id FROM {table} WHERE {predicate}", args)}
    if len(order) != len(actual) or set(order) != actual:
        raise CollectionError("Refresh this folder before saving again.", 409)
    for position, ident in enumerate(order):
        db.execute(f"UPDATE {table} SET position=? WHERE id=?", (position, ident))
    bump(db, row)


def store_resource(upload):
    if not upload or not upload.filename:
        raise CollectionError("Choose a resource file up to 25 MB.")
    name = Path(upload.filename.replace("\\", "/")).name
    name = "".join(c for c in name if ord(c) >= 32 and ord(c) != 127)[:180]
    extension = Path(name).suffix.lower()
    if extension not in FILE_TYPES:
        raise CollectionError("Use PDF, TXT, images, DOCX, PPTX or XLSX files.")
    data = upload.stream.read(MAX_FILE + 1)
    if not data or len(data) > MAX_FILE:
        raise CollectionError("Choose a resource file up to 25 MB.")
    # Files are opaque downloads, never extracted, interpreted or served inline.
    ident = "collection-" + uuid.uuid4().hex
    directory = kind_dir("uploads", ident)
    key = f"uploads/{ident}/resource{extension}"
    path = resolve_storage_path(key)
    directory.mkdir(mode=0o750, parents=True, exist_ok=False)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except Exception:
        path.unlink(missing_ok=True)
        directory.rmdir()
        raise
    return key, name, len(data), path


def resource_path(item):
    if not re.fullmatch(r"uploads/collection-[0-9a-f]{32}/resource\.(pdf|txt|png|jpg|jpeg|webp|docx|pptx|xlsx)", item["file_key"]):
        unavailable()
    path = resolve_storage_path(item["file_key"])
    if not path.is_file() or path.stat().st_nlink != 1:
        unavailable()
    return path
