"""Read-only witness adapter for a local stand-in serving the public origin."""
import base64
from datetime import timedelta
import json

from ..publication_inventory import canonical, digest
from ..security import iso, parse_iso
from .files import PublicationError, atomic, bounded, immutable
from .operations import read_json
from .register import name_hash
from .schemas import validate


def authenticate(signer, bundle):
    validate("witnessBundle", bundle)
    source = bundle["latest"]
    manifest_bytes = base64.b64decode(source["manifest"], validate=True)
    manifest = json.loads(manifest_bytes)
    validate("catalogueManifest", manifest)
    signature = json.loads(base64.b64decode(source["signature"], validate=True))
    validate("catalogueSignature", signature)
    if (not signer.verify_manifest(manifest_bytes, signature)
            or bundle["high_water"] != {key: manifest[key] for key in ("epoch", "generation", "issued_at")}):
        raise PublicationError("Witness generation does not match a signed manifest.")
    for role, field, schema in (("withdrawn", "withdrawal_blob", "withdrawalList"),
                                ("lessons-revoked", "lessons_revoked_blob", "lessonsRevoked")):
        payload = base64.b64decode(source[field], validate=True)
        if not any(file["role"] == role and file["sha256"] == digest(payload) and file["bytes"] == len(payload)
                   for file in manifest["files"]):
            raise PublicationError("Witness blob does not match the signed manifest.")
        validate(schema, json.loads(payload))
    return bundle["high_water"]


def read_authenticated(signer, path):
    raw = path.read_bytes()
    bundle = json.loads(raw)
    if raw != canonical(bundle):
        raise PublicationError("Non-canonical witness bundle.")
    authenticate(signer, bundle)
    return bundle


def observe(paths, destination, now, *, announced_epoch=None):
    from .producer import BASE, _read_catalogue

    conditions = set()
    manifest, docs = _read_catalogue(paths, None)
    if not manifest:
        return {"pointer-missing"}, []
    directory = bounded(paths.public, BASE[:-1])
    epoch, generation = manifest["epoch"], manifest["generation"]
    name = f"e/{epoch}/g/{generation}/manifest"
    data = bounded(directory, name + ".json").read_bytes()
    manifest_hash = digest(data)
    path = bounded(destination, "bundle.json")
    old = read_json(path)
    high = {key: manifest[key] for key in ("epoch", "generation", "issued_at")}
    if parse_iso(high["issued_at"]) <= now - timedelta(minutes=30):
        conditions.add("pointer-stale")
    evidence = bounded(destination, f"generations/{epoch}/{generation}.json")
    observed = read_json(evidence)
    if observed and observed["sha256"] != manifest_hash:
        conditions.add("manifest-equivocation")
    if old:
        prior = old["high_water"]
        if epoch == prior["epoch"]:
            if generation < prior["generation"] or high["issued_at"] < prior["issued_at"]:
                conditions.add("pointer-regressed")
        elif epoch != announced_epoch or manifest["previous_epoch"] != prior["epoch"]:
            conditions.add("unannounced-epoch")
    if conditions.intersection({"manifest-equivocation", "pointer-regressed", "unannounced-epoch"}):
        return conditions, [
            f"restore game {row['game_id']}" for row in old["withdrawn"]
            if epoch != old["high_water"]["epoch"] or row["first_seen"] > high["issued_at"]
        ] if old else []
    now_iso = iso(now)
    withdrawn = {item["game_id"]: item["first_seen"] for item in old["withdrawn"]} if old else {}
    for entry in docs["withdrawn"][0]["entries"]:
        withdrawn.setdefault(entry["game_id"], now_iso)
    revocations = {(row["kind"], row["id"]): row["first_seen"] for row in old["revoked_lessons"]} if old else {}
    current = {(row["kind"], row["id"]) for row in docs["lessons-revoked"][0]["entries"]}
    if any(parse_iso(revocations[key]) > now - timedelta(days=90) for key in revocations.keys() - current):
        conditions.add("lesson-revocation-regressed")
    for key in current:
        revocations.setdefault(key, now_iso)
    games = docs["games"][0]["records"]
    slugs = {digest(record["slug"].encode()) for record in games}
    handles = {name_hash("user", record["creator"]["handle"]) for record in games}
    highest = max([old["max_listed_game_id"] if old else 0, *(game["game_id"] for game in games)])
    epoch_rows = {row["epoch"]: row for row in old["epochs"]} if old else {}
    epoch_rows[epoch] = {"epoch": epoch, "previous_epoch": manifest["previous_epoch"] if epoch not in epoch_rows
                         else epoch_rows[epoch]["previous_epoch"], "highest_generation": generation,
                         "highest_issued_at": high["issued_at"]}
    latest = {"manifest": data, "signature": bounded(directory, name + ".sig").read_bytes()}
    for role, key in (("withdrawn", "withdrawal_blob"), ("lessons-revoked", "lessons_revoked_blob")):
        ref = next(row["path"] for row in manifest["files"] if row["role"] == role)
        latest[key] = bounded(directory, ref).read_bytes()
    bundle = {"format": "cbg-witness-bundle/2", "made_at": now_iso, "high_water": high,
              "epochs": list(epoch_rows.values()), "max_listed_game_id": highest,
              "slug_sha256": sorted(slugs | set(old["slug_sha256"] if old else [])),
              "handle_sha256": sorted(handles | set(old["handle_sha256"] if old else [])),
              "withdrawn": [{"game_id": key, "first_seen": value} for key, value in sorted(withdrawn.items())],
              "revoked_lessons": [{"kind": key[0], "id": key[1], "first_seen": value}
                                  for key, value in sorted(revocations.items())],
              "latest": {key: base64.b64encode(value).decode("ascii") for key, value in latest.items()}}
    validate("witnessBundle", bundle)
    if observed is None:
        immutable(evidence, canonical({"sha256": manifest_hash, "issued_at": high["issued_at"]}), private=True)
        immutable(bounded(destination, f"archive/{epoch}/{generation}.json"), canonical(bundle["latest"]), private=True)
    atomic(path, canonical(bundle), private=True)
    return conditions, []
