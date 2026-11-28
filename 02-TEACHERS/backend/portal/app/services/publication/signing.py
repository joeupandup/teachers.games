"""Release B HS256 signature domains and dedicated keyring."""
import base64
import hmac
import re

from .files import PublicationError
from ..publication_inventory import canonical

KID = re.compile(r"[A-Za-z0-9_-]{1,32}\Z")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class Keyring:
    def __init__(self, keys, active, forbidden=()):
        if (not 1 <= len(keys) <= 4 or active not in keys or
                any(not KID.fullmatch(kid) or not isinstance(key, bytes) or len(key) < 32 or key in forbidden
                    for kid, key in keys.items()) or len(set(keys.values())) != len(keys)):
            raise PublicationError("Invalid dedicated catalogue keyring.")
        self.keys, self.active = dict(keys), active

    def mac(self, domain, data, kid):
        return b64(hmac.digest(self.keys[kid], domain.encode() + b"\n" + data, "sha256"))

    def manifest(self, data):
        return {"alg": "HS256", "kid": self.active, "sig": self.mac("cbg-catalogue/4", data, self.active)}

    def verify_manifest(self, data, signature):
        kid = signature.get("kid")
        return (set(signature) == {"alg", "kid", "sig"} and signature["alg"] == "HS256"
                and kid in self.keys and isinstance(signature["sig"], str)
                and signature["sig"].isascii()
                and hmac.compare_digest(signature["sig"], self.mac("cbg-catalogue/4", data, kid)))

    def checkpoint(self, manifest, max_game_id):
        data = {key: manifest[key] for key in ("epoch", "generation", "issued_at")}
        data.update(format="cbg-heartbeat-record/2", kid=self.active, max_game_id=max_game_id)
        return canonical(dict(data, sig=self.mac(data["format"], canonical(data), self.active)))
