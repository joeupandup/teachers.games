"""Private versioned Lesson records in the established teacher-owned tables."""
import hashlib
import uuid

from ...db import execute, fetchall, fetchone
from .. import cartridge_ready, cartridge_store as legacy
from ..security import iso
from . import check, drafts, format, review, text, upgrade, views

LessonError = legacy.CartridgeError
owned = legacy.owned
unavailable = legacy.unavailable
lock_owner = legacy.lock_owner


def check_form(form, user, *, secret, public_id=None, revision=None, saving=False):
    source = form.get("text", "")
    raw = source.encode("utf-8")
    if len(raw) > drafts.MAX_RAW_BYTES:
        raise LessonError("This text is too long to read.", 413)
    fields = {key: form[key] for key in drafts.FORM_FIELDS if key in form}
    if any(len(value) > 512 for value in fields.values()):
        raise LessonError("The lesson details are too long.", 413)
    result = check.inspect(source, fields)
    if saving and not source.strip():
        raise LessonError("Add text before saving this lesson.")
    selector = form.get("candidate")
    count = result["count"]
    if selector is not None and (
        not selector.isascii() or not selector.isdecimal() or len(selector) > 4 or int(selector) >= count
    ):
        raise LessonError("Choose a lesson from this text.")
    if saving and count > 1 and selector is None:
        message = "This text holds more than one lesson. Choose one before saving."
        raise LessonError(message, problems=[text.problem("candidate-required", message)])

    decision = form.get("name_decision")
    source_digest = hashlib.sha256(raw).hexdigest()
    for candidate in result["candidates"]:
        token = None
        if candidate["name_dismissible"]:
            identity = [check._CHECKER, user["id"], public_id, revision, source_digest, fields, candidate["index"]]
            token = review.decision(secret, format.canonical_bytes(identity))
        confirmed = review.confirmed(token, decision)
        candidate["names_confirmed"] = confirmed
        candidate["name_decision"] = token
        if confirmed:
            candidate["name_hold"] = False
            candidate["export_text"] = check.export_text(candidate["lesson"], candidate)
    if count:
        selected = result["candidates"][int(selector or "0")]
        result = {**result, **selected, **{key: result["reader"][key]
                  for key in ("notes", "notesLeftOut", "notesShortened")}}
    else:
        result.update(name_decision=None, names_confirmed=False)

    if saving:
        result["source_form"] = fields
        # The saved editor shows only the chosen source, so its marks address that source.
        offset = result["start_line"] - 1 if count > 1 else 0
        result["problems"] = [{**mark, "line": mark["line"] - offset} if mark["line"] is not None else mark
                              for mark in result["problems"]]
    return result


def _assemble(result, public_id, number, created, updated):
    problems = result["problems"]
    safety = {"checker": check._CHECKER, "result": "checked", "checked_at": updated,
              "red": sum(problem["severity"] == "red" for problem in problems),
              "amber": sum(problem["severity"] == "amber" for problem in problems),
              "reviewed_by": "teacher" if result["names_confirmed"] else "nobody"}
    return {**result["lesson"], "meta": {
        **result["metadata"], "id": public_id, "version": number,
        "created_at": created, "updated_at": updated, "licence": "platform-terms",
        "visibility": "only-me", "safety": safety, "voice": {"state": "off"},
    }}


def _prepare(result, public_id, number, created, updated):
    lesson = None
    has_shape_red = any(mark["severity"] == "red" and mark["scope"] == "structure"
                        for mark in result["problems"])
    if result["lesson"] is not None and not has_shape_red:
        lesson = _assemble(result, public_id, number, created, updated)
        try:
            format.validate(lesson, "storedLesson")
        except format.LessonFormatError as error:
            if not any(mark["scope"] == "consumer" and tuple(mark["path"]) == error.path
                       for mark in result["problems"]):
                result["problems"].append(check._mark(
                    error.reason, "Check this field before playing.", error.path, scope="structure"))
            result["draft"] = True
            result["export_text"] = None
            lesson = None
    document = lesson if lesson else {"format": drafts.FORMAT}
    title = (result["lesson"] or {}).get("title") or "Untitled lesson"
    summary = result["summary"] or views.summary(text.blank())
    return lesson, title[:120], summary, format.canonical_bytes(document), drafts.encode(result)


def _insert(db, row_id, number, data, source, owner_id, now, *, source_only, name_confirmed):
    version = execute(db, """INSERT INTO game_cartridge_versions
        (cartridge_id, version_number, format, content_json, content_sha256, byte_size, created_by, created_at)
        VALUES (?,?,?,?,?,?,?,?)""",
        (row_id, number, drafts.FORMAT if source_only else format.FORMAT, data.decode("utf-8"),
         hashlib.sha256(data).hexdigest(), len(data) + len(source), owner_id, now))
    db.execute("INSERT INTO lesson_private_sources (version_id,source_json,name_confirmed) VALUES (?,?,?)",
               (version.lastrowid, source.decode("utf-8"), int(name_confirmed)))


def _summary_json(summary, *, draft=False):
    if draft:
        summary = {**summary, "draft": True}
    data = format.canonical_bytes(summary).decode("utf-8")
    return data if len(data) <= 600 else format.canonical_bytes({**summary, "cover": []}).decode("utf-8")


def _save_answer(public_id, number, revision, title, summary, result):
    return {**{key: result[key] for key in ("problems", "source", "draft", "name_hold",
                                             "name_dismissible", "names_confirmed", "title_advice")},
            "public_id": public_id, "version": number, "revision": revision,
            "title": title, "summary": summary, "changed": True}


def create(db, user, result, *, on_saved=None):
    now, public_id = iso(), uuid.uuid4().hex
    lesson, title, summary, data, source = _prepare(result, public_id, 1, now, now)
    lock_owner(db, user)
    legacy._check_room(db, user, len(data) + len(source), "new")
    db.execute("""INSERT INTO game_cartridges
        (public_id, owner_id, title, summary_json, visibility, status, current_version, revision, created_at, updated_at)
        VALUES (?,?,?,?,'private','active',1,1,?,?)""",
        (public_id, user["id"], title, _summary_json(summary, draft=result["draft"]), now, now))
    row = owned(db, public_id, user)
    _insert(db, row["id"], 1, data, source, user["id"], now, source_only=lesson is None,
            name_confirmed=result["names_confirmed"])
    if on_saved and lesson and not result["draft"]:
        on_saved(db, row, lesson)
    return _save_answer(public_id, 1, 1, title, summary, result)


def save(db, user, public_id, result, form, *, on_saved=None):
    lock_owner(db, user)
    row = owned(db, public_id, user)
    legacy._fresh(row, form)
    if row["status"] != "active":
        raise LessonError("Restore this lesson before editing it.", 409, details=legacy._standing(row))
    now = iso()
    number = row["current_version"] + 1
    current = _version_row(db, row)
    _carry_lineage(db, row, current, result)
    lesson, title, summary, data, source = _prepare(result, public_id, number, row["created_at"], now)
    legacy._check_room(db, user, len(data) + len(source), False, current["byte_size"])
    _insert(db, row["id"], number, data, source, user["id"], now, source_only=lesson is None,
            name_confirmed=result["names_confirmed"])
    db.execute("""UPDATE game_cartridges SET title=?, summary_json=?, current_version=?, revision=revision+1, updated_at=?
                  WHERE id=?""", (title, _summary_json(summary, draft=result["draft"]), number, now, row["id"]))
    if on_saved and lesson and not result["draft"]:
        on_saved(db, row, lesson)
    return _save_answer(public_id, number, row["revision"] + 1, title, summary, result)


def _version_row(db, row, version=None):
    number = row["current_version"] if version is None else version
    version_row = fetchone(db, """SELECT * FROM game_cartridge_versions
                      WHERE cartridge_id=? AND version_number=?""", (row["id"], number))
    if not version_row:
        unavailable()
    return version_row


def _carry_lineage(db, row, version, result):
    try:
        if version["format"] == drafts.FORMAT:
            source = _source(db, version)
            metadata = source["metadata"] if source else {}
        else:
            metadata = _read(row, version)[0]["meta"]
    except (format.LessonFormatError, KeyError, TypeError):
        return
    if lineage := metadata.get("lineage"):
        result["metadata"]["lineage"] = lineage
        source = result["metadata"].setdefault("source", {"made_with": "typed"})
        old_source = metadata.get("source", {}).get("made_from")
        new_source = source.get("made_from")
        inherited = old_source if old_source in check.BOOK_SOURCES else "another-lesson"
        source["made_from"] = new_source if new_source in check.BOOK_SOURCES else inherited
        result["source"] = source["made_from"]


def _legacy_meta(document, row, version_row):
    meta = document.get("meta", {})
    advice = check.checks(format.game_view(document))
    seen = version_row["created_at"]
    document["meta"] = {
        **{key: meta[key] for key in ("ages", "level", "subject", "from", "lineage") if key in meta},
        "id": row["public_id"], "version": version_row["version_number"],
        "created_at": row["created_at"], "updated_at": seen,
        "licence": meta.get("licence", "platform-terms"), "visibility": "only-me",
        "source": meta.get("source", {"made_from": "unknown", "made_with": "unknown"}),
        "voice": {"state": "off"},
        "safety": {"checker": check._CHECKER, "result": "not-checked", "reviewed_by": "nobody"},
    }
    if not any(problem["severity"] == "red" for problem in advice):
        document["meta"]["safety"].update(result="checked", red=0, checked_at=seen,
                                          amber=sum(problem["severity"] == "amber" for problem in advice))
    return document


def _read(row, version_row):
    content = format.strict_parse(version_row["content_json"])
    format_id = content.get("format")
    if isinstance(format_id, str) and format_id in upgrade.LEGACY_FORMATS:
        content, problems = upgrade.upgrade(content)
        return _legacy_meta(content, row, version_row), problems
    if content.get("format") != format.FORMAT:
        raise format.LessonFormatError("format")
    return format.known_view(content, "storedLesson"), []


def read_version(db, row, version=None):
    """Read a deliverable stored version and report one applicable local refusal."""
    stored = _version_row(db, row, version)
    if stored["format"] == drafts.FORMAT:
        snapshot = _source(db, stored)
        details = check.refusal(snapshot["problems"]) if snapshot else None
        raise LessonError("Fix the marked lines before playing or sharing this lesson.", 403,
                          details=details or {"reason": "unreadable"})
    try:
        lesson, _ = _read(row, stored)
    except format.LessonFormatError as error:
        raise LessonError("This lesson is unavailable.", 404, details={"reason": error.reason}) from None
    except (AttributeError, KeyError, TypeError):
        raise LessonError("This lesson is unavailable.", 404, details={"reason": "unreadable"}) from None
    refusal = check.refusal(check.checks(lesson, view="storedLesson", advice=False))
    if refusal:
        status = 403 if refusal["reason"] in {"checks", "cannot-start"} else 404
        raise LessonError("This lesson is unavailable." if status == 404
                          else "Fix the marked lines before playing or sharing this lesson.", status, details=refusal)
    meta = lesson["meta"]
    if meta["id"] != row["public_id"] or meta["version"] != stored["version_number"]:
        unavailable()
    if meta["source"]["made_from"] not in check.BOOK_SOURCES and (
        meta.get("from") or has_older_book_source(db, row, lesson, stored=stored)
    ):
        meta["source"]["made_from"] = "book-rewritten"
    return lesson


def _source(db, version):
    snapshot = fetchone(db, "SELECT source_json FROM lesson_private_sources WHERE version_id=?", (version["id"],))
    try:
        return drafts.read(snapshot["source_json"]) if snapshot else None
    except format.LessonFormatError:
        unavailable()


def has_older_book_source(db, row, lesson, *, stored=None):
    """Recover evidence the older checker could miss when an explicit source was selected."""
    meta = lesson["meta"]
    if meta["safety"]["checker"] == check._CHECKER:
        return False
    snapshot = _source(db, stored if stored is not None else _version_row(db, row, meta["version"]))
    return bool(snapshot and check.book_evidence(snapshot["text"]))


def delivery_review(db, row, lesson):
    """Recompute current checks for the exact saved version without exposing its source."""
    if lesson["meta"]["id"] != row["public_id"]:
        unavailable()
    return check.safety(lesson, names_confirmed=names_confirmed(db, row, lesson["meta"]["version"]))


def names_confirmed(db, row, version=None):
    number = row["current_version"] if version is None else version
    source = fetchone(db, """SELECT s.name_confirmed FROM lesson_private_sources s
        JOIN game_cartridge_versions v ON v.id=s.version_id
        WHERE v.cartridge_id=? AND v.version_number=?""", (row["id"], number))
    return bool(source and source["name_confirmed"])


def _card(row, summary, *, draft=False):
    return {"public_id": row["public_id"], "title": row["title"], "summary": summary, "status": row["status"],
            "draft": draft, "version": row["current_version"], "revision": row["revision"],
            "updated_at": row["updated_at"]}


def list_owned(db, user, *, archived=False):
    status, other = ("archived", "active") if archived else ("active", "archived")
    rows = fetchall(db, """SELECT c.*, v.format, v.content_json, v.created_at AS version_created_at,
                                 v.version_number FROM game_cartridges c LEFT JOIN game_cartridge_versions v
                         ON v.cartridge_id=c.id AND v.version_number=c.current_version WHERE c.owner_id=? AND c.status=?
                         ORDER BY c.updated_at DESC, c.id DESC LIMIT ?""",
                    (user["id"], status, legacy.MAX_TOTAL if archived else legacy.MAX_ACTIVE))
    lessons = []
    for row in rows:
        if row["format"] in {format.FORMAT, drafts.FORMAT}:
            summary = format.strict_parse(row["summary_json"])
        else:
            try:
                lesson, _ = _read(row, {**dict(row), "created_at": row["version_created_at"]})
                summary = views.summary(lesson)
            except (format.LessonFormatError, KeyError, TypeError):
                summary = legacy._card(row)["summary"]
        blocked = summary.pop("draft", False)
        lessons.append(_card(row, summary, draft=blocked or row["format"] == drafts.FORMAT))
    count = fetchone(db, "SELECT COUNT(*) AS n FROM game_cartridges WHERE owner_id=? AND status=?", (user["id"], other))["n"]
    return {"lessons": lessons, other: count}


def detail(db, user, public_id):
    row = owned(db, public_id, user)
    version = _version_row(db, row)
    source_only = version["format"] == drafts.FORMAT
    try:
        snapshot = _source(db, version)
        if source_only and not snapshot:
            unavailable()
        if snapshot:
            lesson = None if source_only else _read(row, version)[0]
            meta = lesson["meta"] if lesson else snapshot["metadata"]
            current = check.safety(lesson, names_confirmed=snapshot["name_confirmed"]) if lesson else snapshot
            source = meta.get("source", {}).get("made_from", "unknown")
            if source not in check.BOOK_SOURCES and (
                meta.get("from") or (meta.get("safety", {}).get("checker") != check._CHECKER
                                     and check.book_evidence(snapshot["text"]))
            ):
                source = "book-rewritten"
            draft = source_only or snapshot.get("draft", False) or any(
                mark["severity"] == "red" and mark["scope"] != "teacher" for mark in current["problems"]
            )
            summary = format.strict_parse(row["summary_json"])
            summary.pop("draft", None)
            return {**_card(row, summary, draft=draft),
                    "text": snapshot["text"], "export_text": None if draft else check.export_text(lesson, current),
                    "source": source,
                    "ages": meta.get("ages"), "level": meta.get("level", ""), "subject": meta.get("subject", ""),
                    "names_confirmed": snapshot["name_confirmed"], "problems": snapshot["problems"],
                    **{key: current[key] for key in ("names", "name_hold", "name_dismissible", "title_advice")}}
        lesson, conversion = _read(row, version)
        summary = views.summary(lesson)
        findings = check.safety(lesson, problems=conversion)
        portable = check.export_text(lesson, findings)
        body = portable if portable is not None else text.to_text(lesson)
    except (format.LessonFormatError, KeyError, TypeError):
        unavailable()
    meta = lesson["meta"]
    draft = any(mark["severity"] == "red" and mark["scope"] != "teacher" for mark in findings["problems"])
    return {**_card(row, summary, draft=draft), **findings, "text": body,
            "export_text": None if draft else portable, "source": meta["source"]["made_from"],
            "names_confirmed": False, "ages": meta.get("ages"), "level": meta.get("level", ""),
            "subject": meta.get("subject", "")}


def set_status(db, user, public_id, form, *, archived, on_archive=None):
    lock_owner(db, user)
    row = owned(db, public_id, user)
    result = legacy.set_status(db, user, public_id, form, archived=archived, allow_lessons=True)
    if archived and row["status"] == "active" and on_archive:
        on_archive(db, row)
    return result


def delete(db, user, public_id, form, *, on_delete=None):
    lock_owner(db, user)
    row = owned(db, public_id, user)
    legacy._fresh(row, form)
    if row["status"] != "archived":
        raise LessonError("Archive this lesson before deleting it.", 409, details=legacy._standing(row))
    versions = fetchall(db, "SELECT * FROM game_cartridge_versions WHERE cartridge_id=?", (row["id"],))
    keys = set()
    for version in versions:
        try:
            lesson, _ = _read(row, version)
            keys.add(format.lesson_key(lesson))
        except (format.LessonFormatError, KeyError, TypeError, ValueError):
            continue
    now = iso()
    for key in keys:
        mysql = getattr(db, "dialect_name", "sqlite") == "mysql"
        upsert = ("ON DUPLICATE KEY UPDATE revoked_on=VALUES(revoked_on)" if mysql
                  else "ON CONFLICT(kind,target_id) DO UPDATE SET revoked_on=excluded.revoked_on")
        db.execute("INSERT INTO lesson_revocations (kind,target_id,revoked_on) VALUES ('key',?,?) " + upsert, (key, now))
    if on_delete:
        on_delete(db, row, keys)
    db.execute("DELETE FROM lesson_name_confirmations WHERE cartridge_id=?", (row["id"],))
    db.execute("DELETE FROM game_cartridge_versions WHERE cartridge_id=?", (row["id"],))
    db.execute("DELETE FROM game_cartridges WHERE id=?", (row["id"],))
    return {"public_id": public_id, "status": "deleted"}


def play(db, user, public_id, into=None):
    """Private compatibility response for the 7 November game helper."""
    row = owned(db, public_id, user, statuses=("active",))
    lesson = read_version(db, row)
    if any(problem["severity"] == "red" for problem in check.play_checks(lesson)):
        unavailable()
    cartridge = upgrade.downgrade(lesson)
    if not cartridge:
        raise LessonError("This game can’t take this lesson yet.", 409, details={"reason": "cannot-start"})
    if into:
        spec = next((requirements for game, requirements in legacy.ready_games(db, {into}) if game["slug"] == into),
                    None)
        if not spec:
            raise LessonError("This game can’t take lessons right now.", 409)
        from .. import cartridges
        reason, cartridge = cartridge_ready.for_game(spec, cartridge, cartridges.summary(cartridge))
        if reason:
            raise LessonError("This lesson doesn’t fit this game.", 409, details={"reason": reason})
    return {"version": row["current_version"], "title": row["title"], "summary": views.summary(lesson),
            "cartridge": cartridge}
