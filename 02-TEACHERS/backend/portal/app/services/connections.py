"""The tools that may post games for a teacher: who asks, what the teacher allowed, and the tokens (migration 30).

The owner, 28 Dec 2026: a tool that has made a game should be able to post it on the site in the teacher's name. This
is the sign-in part of it, OAuth 2.1 as the Model Context Protocol asks for it: routes/connector.py answers the tools,
routes/connected_tools.py shows the teacher's pages, docs/CONNECTOR.md has the whole picture.

A tool that registers leaves nothing behind here. Its number is its own data with the site's signature on it, so a
stranger can never fill the database. The first row is written when a signed-in teacher presses Allow. Tokens are
stored as SHA-256 only. A code works once, for two minutes; an access token for an hour; a refresh token once, for 90
days, and each use gives a new one. A used one that comes back later means that somebody else has a copy: the
connection ends. A changed password, a closed account and the teacher's own "Disconnect" end it too.
"""
import base64
from datetime import timedelta
import hashlib
import re
import unicodedata
from urllib.parse import urlencode, urlsplit

from flask import current_app
from itsdangerous import BadSignature, URLSafeSerializer, URLSafeTimedSerializer

from .. import config
from ..db import execute, fetchall, fetchone
from .auth_service import audit
from .security import constant_time_eq, hash_token, iso, new_token, parse_iso, utcnow

SCOPE = "games"
SCOPES = (SCOPE, "offline_access")
QUESTION_SECONDS = 30 * 60  # to sign in, or to look for the password first
CODE = timedelta(minutes=2)
ACCESS = timedelta(hours=1)
REFRESH = timedelta(days=90)
TWICE = timedelta(seconds=60)  # a lost answer, or two questions of one tool at the same moment
KEEP_USED = timedelta(days=30)
MOST_TOOLS = 20  # connections of one teacher; the one that was quiet longest makes room
LONGEST = 2600  # characters of an address we send a browser to: nginx drops an answer with over 4096 bytes of header

# The tools' own addresses, letter for letter (28 Dec 2026). Never "and everything below it": anybody can publish a page
# at my-page.v0.app, and it would get our trusted name on the Allow page. A tool that sends the teacher back to an
# address that is missing here still works; the teacher only sees a warning and ticks one box more.
KNOWN = {"claude.ai": "Claude", "claude.com": "Claude", "chatgpt.com": "ChatGPT", "lovable.dev": "Lovable",
         "base44.com": "Base44", "app.base44.com": "Base44", "replit.com": "Replit", "bolt.new": "Bolt",
         "v0.app": "v0", "v0.dev": "v0", "vercel.com": "v0"}
# Claude and ChatGPT also show pages there that their users made, so for these two only the place where their sign-in ends
# counts, as their makers document it: /api/mcp/auth_callback, /connector_platform_oauth_redirect, /connector/oauth/<number>.
SIGN_IN_ENDS = {"Claude": re.compile(r"/api/[\w/-]+\Z", re.A), "ChatGPT": re.compile(r"/connector[\w/-]+\Z", re.A)}
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z")
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}\Z")
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}\Z")


class Refused(Exception):
    """An answer in the words of the standard: error, and one sentence for the person who builds the tool."""

    def __init__(self, error, description):
        super().__init__(error)
        self.error, self.description = error, description


def issuer():
    return config.PUBLIC_BASE_URL.rstrip("/")


def resource():
    """The one address a tool is connected to. A token counts for this address only."""
    return issuer() + "/mcp"


# --- a tool that registers ------------------------------------------------------------------------------------------

def _clients():
    return URLSafeSerializer(current_app.secret_key, salt="connector-client-1")


def _questions():
    return URLSafeTimedSerializer(current_app.secret_key, salt="connector-question-1")


def _line(value, most):
    """One plain line of what a tool says about itself. No control or invisible characters, no line breaks."""
    text = unicodedata.normalize("NFKC", value if isinstance(value, str) else "")
    text = "".join(c if unicodedata.category(c)[0] not in "CZ" else " " for c in text)
    return " ".join(text.split())[:most].strip()


def on_this_computer(address):
    return (urlsplit(address).hostname or "") in LOOPBACK


def usable_address(address):
    """May a teacher be sent back there? https, or a program on the teacher's own computer."""
    if not isinstance(address, str) or not 8 <= len(address) <= 1000 or not re.fullmatch(r"[\x21-\x7e]+", address):
        return False
    try:
        parts = urlsplit(address)
        host, _port = parts.hostname or "", parts.port
    except ValueError:
        return False
    if "\\" in address or "#" in address or parts.username is not None or parts.password is not None:
        return False
    if host not in LOOPBACK and not HOST.fullmatch(host):
        return False
    # Never back to this site itself: a code belongs to the tool.
    own = urlsplit(issuer())
    if parts.scheme == "http":
        return host in LOOPBACK and (host, parts.port) != (own.hostname, own.port)
    return parts.scheme == "https" and host != own.hostname


def register(sent):
    """Answer a tool that introduces itself. Nothing is stored: the number carries the name and the addresses."""
    if not isinstance(sent, dict):
        raise Refused("invalid_client_metadata", "Send one JSON object.")
    asked = sent.get("redirect_uris")
    if not isinstance(asked, list) or not 1 <= len(asked) <= 10:
        raise Refused("invalid_redirect_uri", "Name between one and ten redirect_uris.")
    addresses = [address for address in asked if usable_address(address)]
    if not addresses or len("".join(addresses)) > 2000:
        raise Refused("invalid_redirect_uri", "A redirect_uri must be an https address, or http on localhost.")
    # Without quotation marks: the Allow page puts the name between its own, and nothing may look like the site's words.
    name = _line(re.sub("[\"\u00ab\u00bb\u2018\u201c-\u201f\u2039\u203a\u300c-\u300f\uff02]", "",
                        sent.get("client_name") if isinstance(sent.get("client_name"), str) else ""), 60)
    name = name or urlsplit(addresses[0]).hostname
    return {"client_id": "tg." + _clients().dumps([name, addresses]), "client_name": name,
            "redirect_uris": addresses, "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none", "scope": " ".join(SCOPES)}


def client(client_id):
    """(name, addresses) of a registered tool, or None."""
    if not isinstance(client_id, str) or not client_id.startswith("tg.") or len(client_id) > 6000:
        return None
    try:
        name, addresses = _clients().loads(client_id[3:])
    except (BadSignature, TypeError, ValueError):
        return None
    return name, addresses


def _without_port(address):
    parts = urlsplit(address)
    return parts.scheme, parts.hostname, parts.path, parts.query


def registered_address(addresses, asked):
    """The address to answer to. It must be a registered one, letter for letter. A program on the teacher's computer
    may listen at another port each time (RFC 8252, 7.3)."""
    if asked is None:
        return addresses[0] if len(addresses) == 1 else None
    if not usable_address(asked):
        return None
    if asked in addresses:
        return asked
    if on_this_computer(asked) and any(on_this_computer(known) and _without_port(known) == _without_port(asked)
                                       for known in addresses):
        return asked
    return None


def maker(name, address):
    """How the site calls a tool: by our own name for an address we know, else by the name it gives itself."""
    parts, local = urlsplit(address), on_this_computer(address)
    host = (parts.hostname or "") + (f":{parts.port}" if parts.port not in (None, 443) and not local else "")
    known = KNOWN.get(host)
    if known in SIGN_IN_ENDS and not SIGN_IN_ENDS[known].match(parts.path):
        host, known = host + parts.path, None  # the teacher sees which page of that website it is
    return {"name": known or name, "host": host, "known": known is not None, "local": local}


def answer_address(address, **values):
    """The tool's address with an answer in it. iss says who answers (RFC 9207)."""
    values = {key: value for key, value in {**values, "iss": issuer()}.items() if value is not None}
    return address + ("" if address.endswith(("?", "&")) else "&" if "?" in address else "?") + urlencode(values)


# --- the question a teacher answers ---------------------------------------------------------------------------------

def read_question(sent):
    """Check what a tool asks for. Returns (address, state, error, packed): packed is the question as one signed text
    that survives the way through the sign-in page. Raises Refused when nobody can be answered at all."""
    known = client(sent.get("client_id"))
    if not known:
        raise Refused("invalid_client", "This tool is not registered here.")
    address = registered_address(known[1], sent.get("redirect_uri"))
    if not address:
        raise Refused("invalid_redirect_uri", "The tool did not register this redirect_uri.")
    state = sent.get("state")
    too_long = address, None, ("invalid_request", "state is too long. 1000 characters always fit."), None
    if len(answer_address(address, code="x" * 50, state=state)) > LONGEST:
        return too_long
    if sent.get("response_type") != "code":
        return address, state, ("unsupported_response_type", "Only response_type=code."), None
    if sent.get("code_challenge_method") != "S256" or not CHALLENGE.fullmatch(sent.get("code_challenge") or ""):
        return address, state, ("invalid_request", "PKCE with code_challenge_method=S256 is needed."), None
    if any(asked != resource() for asked in sent.getlist("resource")):
        return address, state, ("invalid_target", "The resource here is " + resource()), None
    packed = _questions().dumps({"n": known[0], "a": address, "s": state, "p": sent["code_challenge"],
                                 "c": hash_token(sent["client_id"])})
    return too_long if len(packed) > LONGEST else (address, state, None, packed)


def question(packed):
    """An opened question, or None when it was changed or has run out."""
    try:
        read = _questions().loads(packed, max_age=QUESTION_SECONDS)
    except BadSignature:
        return None
    return {"address": read["a"], "state": read["s"], "challenge": read["p"], "client": read["c"],
            "maker": maker(read["n"], read["a"])}


def allow(db, user, asked, may_publish):
    """The teacher pressed Allow: one connection and the code that the tool turns into tokens. Returns the code."""
    now = utcnow()
    grant_id = execute(db, """INSERT INTO connector_grants
        (user_id, client_sha256, tool, returns_to, may_publish, resource, auth_version, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (user["id"], asked["client"], asked["maker"]["name"][:80], asked["maker"]["host"][:255], int(bool(may_publish)),
         resource(), user["auth_version"], iso(now))).lastrowid
    code = _keep(db, grant_id, "code", CODE, challenge=asked["challenge"], redirect_uri=asked["address"])
    audit(db, user["id"], "connector.allow", "connector", str(grant_id),
          {"tool": asked["maker"]["name"], "host": asked["maker"]["host"], "publish": bool(may_publish)})
    return code


# --- tokens ---------------------------------------------------------------------------------------------------------

def _keep(db, grant_id, kind, lasts, *, challenge=None, redirect_uri=None):
    token = {"code": "tgc_", "access": "tga_", "refresh": "tgr_"}[kind] + new_token()
    execute(db, """INSERT INTO connector_tokens (token_sha256, grant_id, kind, challenge, redirect_uri, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)""", (hash_token(token), grant_id, kind, challenge, redirect_uri, iso(utcnow() + lasts)))
    return token


def _find(db, token, kind):
    if not isinstance(token, str) or not 20 <= len(token) <= 200:
        return None
    return fetchone(db, """SELECT t.*, c.user_id, c.client_sha256, c.tool, c.may_publish, c.resource, c.auth_version,
        c.used_at AS seen_at, c.ended_at FROM connector_tokens t JOIN connector_grants c ON c.id = t.grant_id
        WHERE t.token_sha256 = ? AND t.kind = ?""", (hash_token(token), kind))


def _over(row):
    return parse_iso(row["expires_at"]) <= utcnow()


def _teacher(db, found):
    """The teacher behind a token, as long as the account is open and its password is still the one of that day."""
    user = fetchone(db, "SELECT * FROM users WHERE id = ?", (found["user_id"],))
    if (not user or user["status"] != "active" or not user["email_verified_at"]
            or user["auth_version"] != found["auth_version"]):
        return None
    return dict(user)


def end(db, grant_id, why):
    """Close a connection. Its tokens go; the row stays, so that the teacher's list and the log agree."""
    execute(db, "UPDATE connector_grants SET ended_at = ?, ended_why = ? WHERE id = ? AND ended_at IS NULL",
            (iso(), why, grant_id))
    execute(db, "DELETE FROM connector_tokens WHERE grant_id = ?", (grant_id,))


def _spend(db, row):
    """Mark a code or a refresh token as used. True for exactly one caller, also when two ask at the same moment."""
    return execute(db, "UPDATE connector_tokens SET used_at = ? WHERE token_sha256 = ? AND used_at IS NULL",
                   (iso(), row["token_sha256"])).rowcount == 1


def _pair(db, found):
    now = utcnow()
    execute(db, "UPDATE connector_grants SET used_at = ? WHERE id = ?", (iso(now), found["grant_id"]))
    # The hourly tokens of this connection that ran out, and its older used ones.
    execute(db, "DELETE FROM connector_tokens WHERE grant_id = ? AND (expires_at < ? OR used_at < ?)",
            (found["grant_id"], iso(now), iso(now - KEEP_USED)))
    return {"access_token": _keep(db, found["grant_id"], "access", ACCESS), "token_type": "Bearer",
            "expires_in": int(ACCESS.total_seconds()), "scope": SCOPE,
            "refresh_token": _keep(db, found["grant_id"], "refresh", REFRESH)}


# A refusal must not roll back what it found out: these return it, tokens() commits and raises it.
def _gone():
    return Refused("invalid_grant", "This connection has ended. The teacher has to connect the tool again.")


def _first(db, sent):
    row = _find(db, sent.get("code"), "code")
    if not row or row["client_sha256"] != hash_token(sent.get("client_id") or ""):
        return Refused("invalid_grant", "This code is unknown here, or it was given to another tool.")
    if sent.get("redirect_uri") is not None and sent["redirect_uri"] != row["redirect_uri"]:
        return Refused("invalid_grant", "The redirect_uri is not the one of the question.")
    verifier = sent.get("code_verifier") or ""
    proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "replace")).digest()).rstrip(b"=").decode()
    if not VERIFIER.fullmatch(verifier) or not constant_time_eq(proof, row["challenge"]):
        return Refused("invalid_grant", "The code_verifier does not match.")
    if not _spend(db, row):
        # The right tool with the right proof, but the second time: somebody else has a copy of both.
        end(db, row["grant_id"], "twice")
        return Refused("invalid_grant", "This code was used before.")
    if _over(row) or row["ended_at"] or not _teacher(db, row):
        end(db, row["grant_id"], "late")
        return Refused("invalid_grant", "This code has run out.")
    _make_room(db, row["user_id"], row["grant_id"])
    return _pair(db, row)


def _again(db, sent):
    row = _find(db, sent.get("refresh_token"), "refresh")
    if not row or row["client_sha256"] != hash_token(sent.get("client_id") or "") or row["ended_at"] or _over(row):
        return _gone()
    if row["resource"] != resource() or not _teacher(db, row):
        end(db, row["grant_id"], "account")
        return _gone()
    # When it was unused a moment ago, the other question of the same tool came in between.
    if not _spend(db, row) and row["used_at"] and parse_iso(row["used_at"]) + TWICE < utcnow():
        end(db, row["grant_id"], "twice")
        return _gone()
    return _pair(db, row)


def tokens(db, sent):
    """The tokens for a code or for a refresh token. Raises Refused; what a refusal found out is committed first."""
    kind = sent.get("grant_type")
    if kind not in ("authorization_code", "refresh_token"):
        raise Refused("unsupported_grant_type", "Only authorization_code and refresh_token.")
    if not sent.get("client_id"):
        raise Refused("invalid_request", "client_id is missing.")
    if any(asked != resource() for asked in sent.getlist("resource")):
        raise Refused("invalid_target", "The resource here is " + resource())
    result = _first(db, sent) if kind == "authorization_code" else _again(db, sent)
    if isinstance(result, Refused):
        db.commit()
        raise result
    return result


def revoke(db, sent):
    """A tool that says goodbye. The answer is always the same, whether the token was known or not (RFC 7009)."""
    for kind in ("refresh", "access"):
        row = _find(db, sent.get("token"), kind)
        # Whoever holds the token could do more with it than end it, so a missing client_id is no reason to refuse.
        if row and (not sent.get("client_id") or row["client_sha256"] == hash_token(sent["client_id"])):
            end(db, row["grant_id"], "tool")
            audit(db, row["user_id"], "connector.end", "connector", str(row["grant_id"]), {"by": "tool"})


def holder(db, token):
    """The connection behind an access token, with its teacher: {"id", "tool", "may_publish", "user"}, or None."""
    row = _find(db, token, "access")
    if not row or row["ended_at"] or _over(row) or row["resource"] != resource():
        return None
    user = _teacher(db, row)
    if not user:
        return None
    if not row["seen_at"] or parse_iso(row["seen_at"]) + timedelta(minutes=5) < utcnow():
        execute(db, "UPDATE connector_grants SET used_at = ? WHERE id = ?", (iso(), row["grant_id"]))
    return {"id": row["grant_id"], "tool": row["tool"], "may_publish": bool(row["may_publish"]), "user": user}


# --- the teacher's list ---------------------------------------------------------------------------------------------

def of_teacher(db, user):
    """The tools that can post for this teacher now, the last used one first."""
    quiet = iso(utcnow() - REFRESH)
    return [dict(row) for row in fetchall(db, """SELECT id, tool, returns_to, may_publish, created_at, used_at
        FROM connector_grants WHERE user_id = ? AND ended_at IS NULL AND used_at IS NOT NULL AND used_at > ?
        AND auth_version = ? AND resource = ? ORDER BY used_at DESC, id DESC""",
        (user["id"], quiet, user["auth_version"], resource()))]


def disconnect(db, user, grant_id):
    """The teacher's own button. The name of the tool, or None when this teacher has no such open connection."""
    row = fetchone(db, "SELECT id, tool FROM connector_grants WHERE id = ? AND user_id = ? AND ended_at IS NULL",
                   (grant_id, user["id"]))
    if not row:
        return None
    end(db, row["id"], "teacher")
    audit(db, user["id"], "connector.end", "connector", str(row["id"]), {"by": "teacher"})
    return row["tool"]


def _make_room(db, user_id, newest):
    """At most MOST_TOOLS open connections of one teacher; and the rows of old ones go after a while."""
    rows = fetchall(db, """SELECT id FROM connector_grants WHERE user_id = ? AND ended_at IS NULL AND id <> ?
        ORDER BY COALESCE(used_at, created_at) DESC, id DESC""", (user_id, newest))
    for row in rows[MOST_TOOLS - 1:]:
        end(db, row["id"], "room")
    old = iso(utcnow() - REFRESH - KEEP_USED)
    for row in fetchall(db, """SELECT id FROM connector_grants WHERE user_id = ? AND id <> ?
            AND COALESCE(ended_at, used_at, created_at) < ? LIMIT 200""", (user_id, newest, old)):
        execute(db, "DELETE FROM connector_tokens WHERE grant_id = ?", (row["id"],))
        execute(db, "DELETE FROM connector_grants WHERE id = ?", (row["id"],))
