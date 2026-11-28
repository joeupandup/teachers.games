"""Signed-in maker endpoints. Private record selectors stay in form bodies."""
from flask import Blueprint, current_app, g, jsonify, request

from .. import config
from ..db import get_db
from ..services.auth_service import audit
from ..services.lesson_records import drafts, store
from .cartridges import RATE_LIMITS, _error, _limited, _retried, _too_many

bp = Blueprint("lesson_records", __name__)
_ROOT = "/api/community/lesson-records"


_EDIT = drafts.FORM_FIELDS | {"text", "name_decision", "names_confirmed", "candidate"}
_SELECTOR = {"id"}
_REVISION = {"revision"}


def _private(action, fields, work):
    if not g.user:
        return jsonify(error="Sign in to make lessons."), 401
    if _limited(RATE_LIMITS[action]):
        return _too_many()
    form = request.form
    if (request.query_string or request.files or not set(form).issubset(fields | {"csrf_token"})
            or any(len(values) != 1 for _key, values in form.lists())):
        return jsonify(error="This request could not be read."), 400
    try:
        return work()
    except store.LessonError as error:
        return _error(error)


def _check_form(*, editing=False, saving=False):
    form = request.form
    public_id = form.get("id")
    revision = None
    if editing or public_id is not None:
        with get_db() as db:
            row = store.owned(db, public_id, g.user)
            store.legacy._fresh(row, form)
            revision = row["revision"]
    elif "revision" in form:
        raise store.LessonError("This request could not be read.")
    return store.check_form(form, g.user, secret=current_app.secret_key, public_id=public_id,
                            revision=revision, saving=saving)


@bp.post(_ROOT + "/check")
def check():
    return _private("check", _EDIT | _SELECTOR | _REVISION, lambda: jsonify(_check_form()))


@bp.post(_ROOT)
def create():
    def create_record():
        parsed = _check_form(saving=True)

        def work(db):
            saved = store.create(db, g.user, parsed, on_saved=current_app.extensions.get("lesson_saved"))
            audit(db, g.user["id"], "lesson.create", "lesson", saved["public_id"], {"version": saved["version"]})
            return saved

        return jsonify({**_retried(work), "text": parsed["text"], "export_text": parsed["export_text"]}), 201

    return _private("create", _EDIT, create_record)


@bp.post(_ROOT + "/open")
def open_record():
    def work():
        with get_db() as db:
            return jsonify(store.detail(db, g.user, request.form.get("id")))
    return _private("check", _SELECTOR | _REVISION, work)


@bp.post(_ROOT + "/save")
def save():
    def save_record():
        public_id = request.form.get("id")
        parsed = _check_form(editing=True, saving=True)

        def work(db):
            saved = store.save(db, g.user, public_id, parsed, request.form,
                               on_saved=current_app.extensions.get("lesson_saved"))
            audit(db, g.user["id"], "lesson.save", "lesson", public_id, {"version": saved["version"]})
            return saved

        return jsonify({**_retried(work), "text": parsed["text"], "export_text": parsed["export_text"]})

    return _private("save", _EDIT | _SELECTOR | _REVISION, save_record)


def _status(action):
    def change_record():
        public_id = request.form.get("id")

        def work(db):
            if action == "delete":
                saved = store.delete(db, g.user, public_id, request.form,
                                     on_delete=current_app.extensions.get("lesson_delete_cleanup"))
            else:
                saved = store.set_status(db, g.user, public_id, request.form, archived=action == "archive",
                                         on_archive=current_app.extensions.get("lesson_archive_cleanup"))
            audit(db, g.user["id"], "lesson." + action, "lesson", public_id, None)
            return saved

        return jsonify(_retried(work))

    return _private("status", _SELECTOR | _REVISION, change_record)


@bp.post(_ROOT + "/archive")
def archive():
    return _status("archive")


@bp.post(_ROOT + "/restore")
def restore():
    return _status("restore")


@bp.post(_ROOT + "/delete")
def delete():
    return _status("delete")


@bp.post(_ROOT + "/play")
def play():
    def work():
        with get_db() as db:
            return jsonify(store.play(db, g.user, request.form.get("id"), request.form.get("into")))
    return _private("check", _SELECTOR | _REVISION | {"into"}, work)


def read():
    with get_db() as db:
        records = store.list_owned(db, g.user, archived=request.args.get("archived") == "1")
        decorate = current_app.extensions.get("lesson_owner_list_status")
        return jsonify(decorate(db, g.user, records) if decorate else records)


def register(app):
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
