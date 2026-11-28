"""Validate producer output against pinned accepted contract documents."""
from functools import lru_cache
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ..publication_inventory import EMAIL, digest
from .files import PublicationError

class RecordValidationError(PublicationError):
    pass


PINS = {
    "published-game-v5.schema.json": "6fccf01c85deff3165d6a21df8e7ced5e6a53f201bd99bd449ca38d5db46a8f9",
    "lesson-link-v4.schema.json": "ae354b0ca99207f1b19be0447cfe73638a9164d5fac453b7f36682e8edd2e76d",
    "lesson-v1.4.schema.json": "594d10d7bfa60a3a27783ff2db875d7cdd7b6acee1d5506e58d90f0be08ae11e",
}
PRIVATE = {"email", "e_mail", "email_address", "user_id", "owner_id", "account_id", "actor_id",
           "public_id", "reporter_id", "decided_by", "storage_path", "storage_key", "status_serial",
           "html_path", "source_zip_path", "validation_json", "manifest_bytes", "inventory_bytes",
           "moderation_reason", "rights_attested_at", "access", "meta", "pair_secret", "ip_address"}


@lru_cache(maxsize=2)
def documents(root):
    sources = []
    for name, expected in PINS.items():
        payload = (root / name).read_bytes()
        if digest(payload) != expected:
            raise PublicationError("A publication contract schema differs from its accepted pin.")
        sources.append(json.loads(payload))
    registry = Registry().with_resources((schema["$id"], Resource.from_contents(schema)) for schema in sources)
    return sources, registry


@lru_cache(maxsize=40)
def validator(root, definition):
    sources, registry = documents(root)
    if definition == "publishedGame":
        schema = sources[0]
        ref = schema["$id"]
    else:
        schema = next(schema for schema in sources if definition in schema["$defs"])
        ref = schema["$id"] + "#/$defs/" + definition
    return Draft202012Validator({"$ref": ref}, registry=registry)


def privacy(value):
    if isinstance(value, dict):
        if PRIVATE.intersection(value):
            raise RecordValidationError("A private field reached a public projection.")
        for item in value.values():
            privacy(item)
    elif isinstance(value, list):
        for item in value:
            privacy(item)
    elif isinstance(value, str) and EMAIL.search(value):
        raise RecordValidationError("An email address reached a public projection.")


def validate(definition, value, *, public=True):
    root = os.environ.get("CBG_PUBLICATION_SCHEMA_DIR")
    if root is None:
        root = Path(__file__).resolve().parents[6] / "03-SHARED/contracts"
    error = next(validator(Path(root), definition).iter_errors(value), None)
    if error:
        raise RecordValidationError(f"Output failed {definition} validation at {error.json_path}.")
    if public:
        privacy(value)
