"""Version-pinned review, reports and withdrawal of lesson listings."""
import hmac
import json
import re
import secrets
from datetime import timedelta
from hashlib import sha256

from flask import current_app, has_app_context

from ...db import execute, fetchall, fetchone, is_duplicate_key_error
from ..cartridge_store import CartridgeError, lock_owner
from ..lesson_records import check, format, store, views
from ..security import iso, utcnow
from .. import lesson_sharing as shares

PUBLIC_ID = re.compile(r"lesson-[0-9a-f]{32}")
LINE = re.compile(r"[a-z_]{3,20}/[0-9]{1,3}(?:/[0-9]{1,3}){0,2}")
REASONS = frozenset({"wrong_answer", "two_right", "spelling", "unsuitable", "copied", "personal", "spam", "other"})
AUTHOR_REASONS = frozenset({"wrong_answer", "two_right", "spelling"})
SAFETY_REASONS = frozenset({"unsuitable", "copied", "personal"})
CAPS = {"new": 2, "contributor": 5, "trusted": 20, "editor": 20}
ITEM_SECTIONS = ("cards", "sentences", "questions", "true_false", "pairs", "sorts", "orders",
                 "values", "opinions", "stories", "magnets", "prompts")


def _missing():
    raise CartridgeError("This lesson is unavailable.", 404)


def _write(db):
    if getattr(db, "dialect_name", "sqlite") != "mysql" and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


def _changed(db, public_id):
    listener = current_app.extensions.get("lesson_library_changed") if has_app_context() else None
    if listener:
        listener(db, public_id)


def _row(db, public_id, *, lock=False):
    if not isinstance(public_id, str) or not PUBLIC_ID.fullmatch(public_id):
        _missing()
    if lock:
        _write(db)
    suffix = " FOR UPDATE" if lock and getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    row = fetchone(db, "SELECT * FROM lesson_library WHERE public_id=?" + suffix, (public_id,))
    if row is None:
        _missing()
    return row


def _record(db, lesson_id, *, lock=False):
    suffix = " FOR UPDATE" if lock and getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    row = fetchone(db, """SELECT c.* FROM game_cartridges c JOIN users u ON u.id=c.owner_id
        WHERE c.id=? AND u.status='active' AND c.status IN ('active','archived')""" + suffix, (lesson_id,))
    if row is None:
        _missing()
    return row


def _contributor(db, user):
    return fetchone(db, "SELECT * FROM lesson_contributors WHERE user_id=?", (user["id"],)) if user else None


def role(db, user):
    if not user:
        return "anonymous"
    if user["role"] == "admin":
        return "editor"
    row = _contributor(db, user)
    if row is None:
        return "new"
    if row["trust"] in {"editor", "trusted", "suspended"}:
        return row["trust"]
    created_at = user.get("created_at")
    old_enough = bool(created_at and created_at <= iso(utcnow() - timedelta(days=30)))
    return "history" if row["has_history"] and row["cleared_90d"] < 2 and old_enough else "new"


def _editor(db, user):
    if role(db, user) != "editor":
        raise CartridgeError("Editor access is required.", 403)


def _log(db, listing, action, actor, reason=""):
    execute(db, """INSERT INTO lesson_moderation_log(lesson_id,version_number,action,actor_id,reason,created_at)
        VALUES(?,?,?,?,?,?)""", (listing["lesson_id"], listing["version_number"], action,
                                  actor and actor["id"], reason, iso()))


def _has_book_source(lesson):
    return bool(lesson["meta"].get("from")) or lesson["meta"]["source"]["made_from"] in shares.PRIVATE_SOURCES


def _candidate(db, record, version=None):
    lesson = shares.checked_version(db, record, version, public=True)
    if _has_book_source(lesson):
        raise CartridgeError("This lesson is for your own classes.", 403)
    count = views.summary(lesson)
    if sum(count[field] for field in ITEM_SECTIONS) < 6:
        raise CartridgeError("Add at least six items before submitting this lesson.", 400)
    from ..lesson_records.review import title_advice
    if title_advice(lesson["title"]):
        raise CartridgeError("Give the lesson a title that says what it teaches.", 400)
    return lesson


def _ages(value):
    if not isinstance(value, dict) or value.keys() != {"min", "max"}:
        raise CartridgeError("Choose the public ages for this lesson.", 400)
    lower, upper = value["min"], value["max"]
    if type(lower) is not int or type(upper) is not int or not 2 <= lower <= upper <= 18:
        raise CartridgeError("Choose the public ages for this lesson.", 400)
    return lower, upper


def _categories(db, value):
    if not isinstance(value, list) or not 1 <= len(value) <= 9 or any(
        not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9:_.-]{1,80}", code) for code in value
    ):
        raise CartridgeError("Choose at least one category.", 400)
    codes = sorted(set(value))
    placeholders = ",".join("?" for _ in codes)
    rows = fetchall(db, f"""SELECT code,facet FROM taxonomy_values WHERE code IN ({placeholders})
        AND status='live' AND facet IN ('topic','grammar','phonics')""", codes)
    if (
        {row["code"] for row in rows} != set(codes)
        or any(sum(row["facet"] == facet for row in rows) > 3 for facet in ("topic", "grammar", "phonics"))
    ):
        raise CartridgeError("Choose up to three current topics, three grammar categories and three phonics categories.", 400)
    return codes


def _replace_categories(db, row_id, categories, user_id, when):
    placeholders = ",".join("?" for _ in categories)
    rows = fetchall(
        db, f"SELECT id,code FROM taxonomy_values WHERE code IN ({placeholders}) AND status='live'", categories,
    )
    if set(categories) != {row["code"] for row in rows}:
        raise CartridgeError("Choose current library categories.", 400)
    execute(db, "DELETE FROM lesson_facets WHERE lesson_id=? AND source='declared'", (row_id,))
    for value in rows:
        execute(db, """INSERT INTO lesson_facets(value_id,lesson_id,source,strength,confirmed_by,confirmed_at)
            SELECT ?,?,'declared',1,?,? WHERE NOT EXISTS
            (SELECT 1 FROM lesson_facets WHERE value_id=? AND lesson_id=?)""",
            (value["id"], row_id, user_id, when, value["id"], row_id))


def _listing_quota(db, user):
    contributor = _contributor(db, user)
    day = utcnow().date().isoformat()
    if not contributor:
        execute(db, "INSERT INTO lesson_contributors(user_id,listed_day,listed_today) VALUES(?,?,1)",
                (user["id"], day))
        return
    count = contributor["listed_today"] if contributor["listed_day"] == day else 0
    limit = CAPS.get(contributor["trust"], 0)
    if count >= limit:
        raise CartridgeError("You have reached today's lesson submission limit.", 429)
    execute(db, "UPDATE lesson_contributors SET listed_day=?,listed_today=? WHERE user_id=?",
            (day, count + 1, user["id"]))


def _content_digest(db, record, version):
    entry = store._version_row(db, record, version)
    digest = sha256(entry["content_json"].encode("utf-8")).hexdigest()
    if not hmac.compare_digest(digest, entry["content_sha256"]):
        raise CartridgeError("This lesson version cannot be verified.", 409)
    return digest


def _proposal(lesson, user, ages, categories, credit):
    return {
        "title": lesson["title"], "lesson_key": format.lesson_key(lesson), "taught_in": lesson["taught_in"],
        "meanings_in": lesson["meanings_in"], "subject": lesson["meta"].get("subject", "general"),
        "ages": {"min": ages[0], "max": ages[1]}, "level_text": lesson["meta"].get("level", ""),
        "credit_handle": user["username"] if credit else None,
        "categories": categories, "made_from": lesson["meta"]["source"]["made_from"],
    }


def _projection_fields(proposal):
    return (
        proposal["lesson_key"], proposal["title"], proposal["taught_in"], proposal["meanings_in"], proposal["subject"],
        proposal["ages"]["min"], proposal["ages"]["max"], proposal["level_text"], proposal["credit_handle"],
        json.dumps(proposal["categories"]), proposal["made_from"],
    )


def _blocked_replacement(db, listing):
    if listing["state"] in {"quarantined", "removed"}:
        raise CartridgeError("Contact the editors about this lesson.", 409)
    if fetchone(db, """SELECT 1 FROM lesson_line_holds WHERE lesson_id=? AND version_number=? LIMIT 1""",
                (listing["lesson_id"], listing["version_number"])):
        raise CartridgeError("An editor needs to clear this lesson's hold first.", 409)


def _duplicate(db, lesson_id, lesson_key):
    if fetchone(db, """SELECT 1 FROM lesson_library WHERE lesson_key=? AND lesson_id<>?
                           AND state='listed' LIMIT 1""", (lesson_key, lesson_id)):
        raise CartridgeError("This lesson is already in the library.", 409)


def listing_mode():
    mode = current_app.config.get("LESSON_LISTING", "review")
    if mode == "review" or (mode == "open" and current_app.config.get("LESSON_OPEN_LISTING_APPROVED") is True):
        return mode
    return "off"


def _language_approved(lesson):
    if lesson["taught_in"] not in current_app.config.get("LESSON_APPROVED_LISTING_LANGUAGES", ()):
        raise CartridgeError("This language still needs an approved word list.", 403)


def submit(db, user, data):
    mode = listing_mode()
    if mode == "off":
        raise CartridgeError("The lesson review queue is resting.", 403)
    if not data.keys() <= {"id", "rights", "no_names", "ages", "categories", "credit"}:
        raise CartridgeError("Check the submission and try again.", 400)
    if not (data.get("rights") is True and data.get("no_names") is True):
        raise CartridgeError("Confirm the source and pupils' privacy first.", 400)
    if type(data.get("credit", False)) is not bool:
        raise CartridgeError("Choose whether to show your handle.", 400)
    lock_owner(db, user)
    record = store.owned(db, data.get("id"), user, statuses=("active",))
    ages = _ages(data.get("ages"))
    categories = _categories(db, data.get("categories"))
    existing = fetchone(db, "SELECT * FROM lesson_library WHERE lesson_id=?", (record["id"],))
    if existing:
        existing = _row(db, existing["public_id"], lock=True)
        _blocked_replacement(db, existing)
    version = record["current_version"]
    lesson = _candidate(db, record, version)
    if mode == "open":
        _language_approved(lesson)
    proposal = _proposal(lesson, user, ages, categories, data.get("credit", False))
    encoded = format.canonical_bytes(proposal).decode("utf-8")
    content_hash = _content_digest(db, record, version)
    previous = fetchone(db, """SELECT id,content_sha256,proposal,state FROM lesson_submissions
        WHERE lesson_id=? AND version_number=?""", (record["id"], version))
    if previous:
        if (previous["state"] not in {"withdrawn", "superseded"} and previous["proposal"] == encoded
                and previous["content_sha256"] == content_hash):
            result = {"public_id": existing["public_id"], "state": previous["state"],
                      "submission_id": previous["id"], "version": version}
            if previous["state"] == "listed":
                result["review"] = existing["review"]
            return result
        raise CartridgeError("Save a new lesson version before changing this submission.", 409)
    _duplicate(db, record["id"], proposal["lesson_key"])
    _listing_quota(db, user)
    public_id = existing["public_id"] if existing else "lesson-" + secrets.token_hex(16)
    now = iso()
    if not existing:
        execute(db, """INSERT INTO lesson_library
            (version_number,content_sha256,lesson_key,title,taught_in,meanings_in,subject,age_min,age_max,
             level_text,credit_handle,categories,made_from,confirmed_at,updated_at,lesson_id,owner_id,public_id,state)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')""",
            (version, content_hash, *_projection_fields(proposal), now, now, record["id"], user["id"], public_id))
    execute(db, "UPDATE lesson_submissions SET state='superseded' WHERE lesson_id=? AND state='pending'",
            (record["id"],))
    created = execute(db, """INSERT INTO lesson_submissions
        (lesson_id,version_number,content_sha256,proposal,state,submitted_at)
        VALUES(?,?,?,?,'pending',?)""", (record["id"], version, content_hash, encoded, now))
    _log(db, {"lesson_id": record["id"], "version_number": version}, "submit", user)
    if mode == "open":
        listing = _row(db, public_id, lock=True)
        submission = {"id": created.lastrowid, "version_number": version, "content_sha256": content_hash}
        _publish_proposal(db, listing, submission, proposal, user, reviewed=False)
        response = {"public_id": public_id, "state": "listed", "submission_id": created.lastrowid, "version": version}
        return {**response, "review": "none"}
    return {"public_id": public_id, "state": "pending", "submission_id": created.lastrowid, "version": version}


def _remove_delivery(db, listing, *, revoke_key):
    shares.stop_code(db, shares.active_code(db, listing["lesson_id"]))
    if listing["public_share_id"]:
        shares.revoke(db, "share", listing["public_share_id"])
    execute(db, "DELETE FROM lesson_shelf_seals WHERE lesson_id=?", (listing["lesson_id"],))
    if revoke_key:
        shares.revoke(db, "key", listing["lesson_key"])
        for row in fetchall(db, "SELECT DISTINCT share_id FROM lesson_seal_log WHERE lesson_key=?",
                            (listing["lesson_key"],)):
            shares.revoke(db, "share", row["share_id"])
    if has_app_context():
        cleanup = current_app.extensions.get("lesson_library_remove_pack")
        if cleanup:
            cleanup(db, listing)
    else:
        from ..lesson_voice.worker import revoke_record

        revoke_record(db, listing["lesson_id"])


def _confirm_submission(db, listing, submission_id, version, *, approved):
    if type(submission_id) is not int or type(version) is not int or min(submission_id, version) < 1:
        raise CartridgeError("Choose the submitted version.", 400)
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    submission = fetchone(db, """SELECT * FROM lesson_submissions WHERE id=? AND lesson_id=?
        AND version_number=? AND state='pending'""" + suffix, (submission_id, listing["lesson_id"], version))
    if not submission:
        raise CartridgeError("This submitted version has changed. Open the review queue again.", 409)
    record = _record(db, listing["lesson_id"], lock=True)
    if (approved and (record["status"] != "active" or record["current_version"] != version)
            or _content_digest(db, record, version) != submission["content_sha256"]):
        raise CartridgeError("This submitted version has changed. Open the review queue again.", 409)
    return record, submission, json.loads(submission["proposal"])


def _finish_submission(db, submission, state, editor, reason, now):
    execute(db, """UPDATE lesson_submissions SET state=?,reviewed_by=?,reviewed_at=?,reason=?
        WHERE id=? AND state='pending'""", (state, editor, now, reason or None, submission["id"]))


def _publish_proposal(db, listing, submission, proposal, user, *, reviewed, reason=""):
    now = iso()
    version = submission["version_number"]
    if listing["public_share_id"]:
        shares.revoke(db, "share", listing["public_share_id"])
    _replace_categories(db, listing["lesson_id"], proposal["categories"], user["id"], now)
    execute(db, """UPDATE lesson_library SET version_number=?,content_sha256=?,lesson_key=?,title=?,
         taught_in=?,meanings_in=?,subject=?,age_min=?,age_max=?,level_text=?,credit_handle=?,categories=?,made_from=?,
         public_share_id=?,state='listed',review=?,board_ok=?,review_note=?,confirmed_at=?,listed_at=?,updated_at=?
         WHERE lesson_id=?""",
        (version, submission["content_sha256"], *_projection_fields(proposal),
         shares.new_public_share(db, listing["owner_id"]),
         "editor" if reviewed else "none", int(reviewed), reason or None, now, now, now, listing["lesson_id"]))
    _finish_submission(db, submission, "listed", user["id"] if reviewed else None, reason, now if reviewed else None)
    _log(db, {"lesson_id": listing["lesson_id"], "version_number": version}, "list", user, reason)
    _changed(db, listing["public_id"])


def decide(db, user, public_id, action, reason="", *, submission_id=None, version=None, read=False):
    _editor(db, user)
    if action not in ("list", "fix", "feature", "unfeature", "quarantine", "takedown"):
        raise CartridgeError("Choose a review action.", 400)
    if not isinstance(reason, str) or len(reason) > 300:
        raise CartridgeError("Use at most 300 characters for the reason.", 400)
    if action in {"list", "fix"}:
        owner = _row(db, public_id)["owner_id"]
        if owner == user["id"]:
            raise CartridgeError("Another editor must review your lesson.", 403)
        lock_owner(db, {"id": owner})
    listing = _row(db, public_id, lock=True)
    if action in {"feature", "unfeature"}:
        if listing["state"] != "listed" or listing["review"] != "editor" or not listing["board_ok"]:
            raise CartridgeError("This lesson is not ready for a featured shelf.", 409)
        execute(db, "UPDATE lesson_library SET featured_rank=?,updated_at=? WHERE lesson_id=?",
                (100 if action == "feature" else None, iso(), listing["lesson_id"]))
        _log(db, listing, action, user, reason)
        _changed(db, public_id)
        return {"public_id": public_id, "state": listing["state"]}
    if action == "list":
        if listing_mode() == "off":
            raise CartridgeError("The lesson review queue is resting.", 403)
        if read is not True:
            raise CartridgeError("Confirm that you read this submitted version.", 400)
        _blocked_replacement(db, listing)
        record, submission, proposal = _confirm_submission(db, listing, submission_id, version, approved=True)
        lesson = _candidate(db, record, version)
        _language_approved(lesson)
        lesson_key = format.lesson_key(lesson)
        if lesson_key != proposal["lesson_key"] or shares.revoked(db, ("key", lesson_key)):
            raise CartridgeError("Submit a corrected version before listing this lesson again.", 409)
        _duplicate(db, record["id"], lesson_key)
        _publish_proposal(db, listing, submission, proposal, user, reviewed=True, reason=reason)
        return {"public_id": public_id, "state": "listed"}
    elif action == "fix":
        if not reason.strip():
            raise CartridgeError("Give the teacher a reason for the requested changes.", 400)
        _, submission, _ = _confirm_submission(db, listing, submission_id, version, approved=False)
        now = iso()
        _finish_submission(db, submission, "fix", user["id"], reason, now)
        _log(db, submission, action, user, reason)
        if listing["state"] != "listed":
            execute(db, """UPDATE lesson_library SET state='fix',review_note=?,updated_at=?
                WHERE lesson_id=?""", (reason, now, listing["lesson_id"]))
        return {"public_id": public_id, "state": "fix"}
    else:
        state, reviewed, board_fit = ("quarantined" if action == "quarantine" else "removed"), "none", 0
        _remove_delivery(db, listing, revoke_key=(action == "takedown"))
        execute(db, "UPDATE lesson_submissions SET state='withdrawn' WHERE lesson_id=? AND state='pending'",
                (listing["lesson_id"],))
    now = iso()
    execute(db, """UPDATE lesson_library SET state=?,review=?,board_ok=?,review_note=?,
        listed_at=CASE WHEN ?='listed' THEN ? ELSE listed_at END,updated_at=? WHERE lesson_id=?""",
        (state, reviewed, board_fit, reason or None, state, now, now, listing["lesson_id"]))
    _log(db, listing, action, user, reason)
    _changed(db, public_id)
    if action == "takedown":
        execute(db, """UPDATE lesson_rights_requests SET state='resolved',decided_at=?
            WHERE public_id=? AND state='open'""", (now, public_id))
    return {"public_id": public_id, "state": state}


def withdraw(db, user, public_id):
    listing = _row(db, public_id, lock=True)
    if listing["owner_id"] != user["id"]:
        _missing()
    if listing["state"] in {"removed", "quarantined"}:
        raise CartridgeError("Contact the editors about this lesson.", 409)
    if listing["public_share_id"]:
        shares.revoke(db, "share", listing["public_share_id"])
    execute(db, """UPDATE lesson_library SET state='withdrawn',board_ok=0,updated_at=?
        WHERE lesson_id=?""", (iso(), listing["lesson_id"]))
    execute(db, "UPDATE lesson_submissions SET state='withdrawn' WHERE lesson_id=? AND state='pending'",
            (listing["lesson_id"],))
    _log(db, listing, "withdraw", user)
    _changed(db, public_id)
    return {"public_id": public_id, "state": "withdrawn"}


def withdraw_archived(db, record):
    """Contract library visibility inside the same transaction as a private archive or delete."""
    listing = fetchone(db, "SELECT * FROM lesson_library WHERE lesson_id=?", (record["id"],))
    if not listing:
        return
    if listing["public_share_id"]:
        shares.revoke(db, "share", listing["public_share_id"])
    execute(db, """UPDATE lesson_library SET state='withdrawn',board_ok=0,updated_at=?
        WHERE lesson_id=? AND state IN ('listed','pending','fix')""", (iso(), record["id"]))
    execute(db, "UPDATE lesson_submissions SET state='withdrawn' WHERE lesson_id=? AND state='pending'",
            (record["id"],))
    _changed(db, listing["public_id"])


def account_visibility(db, user_id, active):
    for listing in fetchall(db, "SELECT * FROM lesson_library WHERE owner_id=? AND state='listed'", (user_id,)):
        if active:
            execute(db, "UPDATE lesson_library SET public_share_id=? WHERE lesson_id=?",
                    (shares.renew_public_share(db, user_id), listing["lesson_id"]))
        else:
            _remove_delivery(db, listing, revoke_key=False)
        _changed(db, listing["public_id"])
    if not active:
        for sealed in fetchall(db, "SELECT DISTINCT share_id FROM lesson_seal_log WHERE owner_id=?", (user_id,)):
            shares.revoke(db, "share", sealed["share_id"])


def _hmac(value):
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode("utf-8")
    return hmac.digest(key, ("lesson-review:" + value).encode("utf-8"), "sha256").hex()


def _checked_line(lesson, line):
    if not line:
        return False
    section, indices_text = line.split("/", 1)
    indices = [int(index) for index in indices_text.split("/")]
    try:
        value = lesson[section][indices[0]]
        if section == "sorts":
            if len(indices) != 3:
                raise IndexError
            value = value["bins"][indices[1]]["items"][indices[2]]
        elif section in {"true_false", "pairs", "orders", "values", "opinions", "stories", "prompts"}:
            if len(indices) != 2:
                raise IndexError
            value = value["pages" if section == "stories" else "items"][indices[1]]
        elif section not in {"cards", "sentences", "questions", "magnets"} or len(indices) != 1:
            raise IndexError
    except (KeyError, IndexError, TypeError):
        raise CartridgeError("That line is unavailable.", 400) from None
    if check.names({"title": "", "taught_in": lesson["taught_in"], section: [value]}):
        return True
    from ..lesson_records import consumer_safety, teacher_safety
    taught = lesson["taught_in"]
    for path, field in check._strings(value):
        language = (lesson.get("meanings_in") or taught) if section == "cards" and path == ("meaning",) else taught
        if consumer_safety.text_errors(field, language) or teacher_safety.number_or_contact(field):
            return True
    return False


def hold_line(db, user, public_id, line, reason):
    _editor(db, user)
    if not (isinstance(line, str) and LINE.fullmatch(line) and
            isinstance(reason, str) and 1 <= len(reason.strip()) <= 300):
        raise CartridgeError("Choose the line and give a reason.", 400)
    listing = _row(db, public_id, lock=True)
    record = _record(db, listing["lesson_id"])
    lesson = store.read_version(db, record, listing["version_number"])
    _checked_line(lesson, line)
    existing = fetchone(db, """SELECT 1 FROM lesson_line_holds
        WHERE lesson_id=? AND version_number=? AND line_ref=?""",
        (listing["lesson_id"], listing["version_number"], line))
    if not existing:
        now = iso()
        execute(db, """INSERT INTO lesson_line_holds(lesson_id,version_number,line_ref,reason,actor_id,created_at)
            VALUES(?,?,?,?,?,?)""", (listing["lesson_id"], listing["version_number"], line, reason, user["id"], now))
        _remove_delivery(db, listing, revoke_key=False)
        execute(db, """UPDATE lesson_library SET state='fix',board_ok=0,review_note=?,updated_at=?
            WHERE lesson_id=?""", (reason, now, listing["lesson_id"]))
        _log(db, listing, "hold-line", user, reason)
        _changed(db, public_id)
    return {"public_id": public_id, "state": "fix"}


def _eligible_to_hide(db, listing, reporter, kind, reason, agrees):
    if kind not in {"trusted", "editor", "history"} or reason not in SAFETY_REASONS:
        return False
    now = utcnow()
    if listing["report_shield_until"] and listing["report_shield_until"] > iso(now):
        return False
    for boundary, maximum in ((now - timedelta(days=1), 3), (now - timedelta(days=30), 10)):
        count = fetchone(db, """SELECT COUNT(*) FROM lesson_reports WHERE reporter_hash=?
            AND caused_hold=1 AND created_at>?""", (reporter, iso(boundary)))[0]
        if count >= maximum:
            return False
    if kind in {"trusted", "editor"} or (kind == "history" and reason == "personal" and agrees):
        return True
    count = fetchone(db, """SELECT COUNT(DISTINCT network_hash) AS networks,COUNT(DISTINCT reporter_id) AS reporters
        FROM lesson_reports
        WHERE lesson_id=? AND version_number=? AND state IN ('open','editor') AND reason=?
        AND reporter_kind IN ('history','trusted','editor')""",
        (listing["lesson_id"], listing["version_number"], reason))
    return count["networks"] >= 2 and count["reporters"] >= 2 and reason in {"personal", "unsuitable"}


def report(db, user, network, data):
    reason, line, note = data.get("reason"), data.get("line", ""), data.get("note", "")
    if not isinstance(reason, str) or reason not in REASONS or not isinstance(line, str) or (
        line and not LINE.fullmatch(line)
    ) or not isinstance(note, str) or len(note) > 500:
        raise CartridgeError("Check the report and try again.", 400)
    listing = _row(db, data.get("public_id"), lock=True)
    if listing["state"] != "listed":
        _missing()
    record = _record(db, listing["lesson_id"])
    lesson = store.read_version(db, record, listing["version_number"])
    agrees = _checked_line(lesson, line)
    kind = role(db, user)
    reporter = _hmac("user:" + str(user["id"]) if user else "network:" + network)
    network_hash = _hmac("network:" + network)
    first_party = bool(user and user["id"] == listing["owner_id"])
    if first_party:
        kind = "new"
    state = "author" if reason in AUTHOR_REASONS else "editor"
    try:
        inserted = execute(db, """INSERT INTO lesson_reports
            (lesson_id,version_number,line_ref,reason,note,reporter_id,reporter_hash,network_hash,
             reporter_kind,check_agrees,state,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (listing["lesson_id"], listing["version_number"], line, reason, note, user and user["id"],
             reporter, network_hash, kind, int(agrees), state, iso()))
    except Exception as exc:
        if is_duplicate_key_error(exc):
            return {"received": True}
        raise
    if first_party:
        _log(db, listing, "author-report", user, reason)
    if state == "author":
        teachers = fetchone(db, """SELECT COUNT(DISTINCT reporter_id) FROM lesson_reports
            WHERE lesson_id=? AND version_number=? AND line_ref=? AND reason=? AND state='author'
                AND reporter_id<>?""",
            (listing["lesson_id"], listing["version_number"], line, reason, listing["owner_id"]))[0]
        if teachers >= 3:
            execute(db, """UPDATE lesson_reports SET state='editor' WHERE lesson_id=? AND version_number=?
                AND line_ref=? AND reason=? AND state='author'""",
                (listing["lesson_id"], listing["version_number"], line, reason))
    if _eligible_to_hide(db, listing, reporter, kind, reason, agrees):
        _remove_delivery(db, listing, revoke_key=False)
        execute(db, "UPDATE lesson_reports SET caused_hold=1 WHERE id=?", (inserted.lastrowid,))
        execute(db, """UPDATE lesson_library SET state='quarantined',board_ok=0,updated_at=?
            WHERE lesson_id=?""", (iso(), listing["lesson_id"]))
        _log(db, listing, "report-hold", user, reason)
        _changed(db, listing["public_id"])
    return {"received": True}


def decide_report(db, user, identifier, action, reason):
    _editor(db, user)
    if (type(identifier) is not int or identifier < 1 or action not in ("clear", "uphold", "takedown")
            or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300):
        raise CartridgeError("Choose the report and give a reason.", 400)
    row = fetchone(db, """SELECT l.public_id FROM lesson_reports r JOIN lesson_library l ON l.lesson_id=r.lesson_id
        WHERE r.id=?""", (identifier,))
    if not row:
        _missing()
    listing = _row(db, row["public_id"], lock=True)
    suffix = " FOR UPDATE" if getattr(db, "dialect_name", "sqlite") == "mysql" else ""
    report_row = fetchone(db, "SELECT * FROM lesson_reports WHERE id=?" + suffix, (identifier,))
    if report_row["state"] not in {"author", "editor", "open"}:
        raise CartridgeError("This report has already been reviewed.", 409)
    same_version = report_row["version_number"] == listing["version_number"]
    if action == "takedown" and not same_version:
        raise CartridgeError("The reported version is no longer listed.", 409)
    now = iso()
    state = "cleared" if action == "clear" else "upheld"
    execute(db, """UPDATE lesson_reports SET state=?,outcome=?,decided_at=?,decided_by=? WHERE id=?""",
            (state, reason.strip(), now, user["id"], identifier))
    _log(db, report_row, "report-" + state, user, reason.strip())
    if action == "takedown":
        decide(db, user, listing["public_id"], "takedown", reason.strip())
    elif action == "clear" and report_row["caused_hold"]:
        if report_row["reporter_id"]:
            recent = fetchone(db, """SELECT COUNT(*) FROM lesson_reports WHERE reporter_hash=?
                AND state='cleared' AND caused_hold=1 AND decided_at>=?""",
                (report_row["reporter_hash"], iso(utcnow() - timedelta(days=90))))[0]
            execute(db, "UPDATE lesson_contributors SET cleared_90d=? WHERE user_id=?",
                    (recent, report_row["reporter_id"]))
        if same_version and listing["state"] == "quarantined":
            _restore_report_hold(db, listing, now)
    return {"state": state}


def _restore_report_hold(db, listing, now):
    key = (listing["lesson_id"], listing["version_number"])
    holds = fetchone(db, """SELECT 1 FROM lesson_reports WHERE lesson_id=? AND version_number=?
        AND caused_hold=1 AND state<>'cleared' LIMIT 1""", key)
    holds = holds or fetchone(db, """SELECT 1 FROM lesson_line_holds WHERE lesson_id=? AND version_number=? LIMIT 1""", key)
    if holds or shares.revoked(db, ("key", listing["lesson_key"])):
        return
    try:
        record = _record(db, listing["lesson_id"])
        if record["status"] != "active":
            return
        _candidate(db, record, listing["version_number"])
    except CartridgeError:
        return
    share_id = shares.renew_public_share(db, listing["owner_id"])
    shield = iso(utcnow() + timedelta(days=30))
    execute(db, """UPDATE lesson_library SET state='listed',board_ok=?,public_share_id=?,
        report_shield_until=?,updated_at=? WHERE lesson_id=?""",
        (int(share_id is not None and listing["review"] == "editor"), share_id, shield, now, listing["lesson_id"]))
    _changed(db, listing["public_id"])
