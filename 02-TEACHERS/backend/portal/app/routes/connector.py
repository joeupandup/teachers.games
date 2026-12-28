"""The connector: a tool that has made a game posts it here in the teacher's name (the owner, 28 Dec 2026).

These addresses are for programs, never for a browser: /mcp speaks the Model Context Protocol, the two well-known
documents tell a tool where a teacher signs in, and /connect/register, /connect/token and /connect/revoke are the
machine side of that sign-in (services/connections.py). The teacher's own pages are in routes/connected_tools.py, what
a tool can do is in routes/connector_tools.py. They exist only while TEACHERS_CONNECTOR_OPEN is "1".

No request here reads or sets a cookie. Who is asking follows from the access token alone, so the form guard of the
website is not needed, and a page in the teacher's browser cannot act through these addresses.

/mcp answers every version since the standard has this form. Up to 2025-11-25 a tool opens with "initialize"; from
2026-07-28 on every request says for itself which version it speaks, and the headers must repeat what the body says.
There is no session in either case: nothing is kept between two requests, whichever worker answers them.
"""
import base64
import binascii
import json

from flask import Blueprint, current_app, g, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from .. import config
from ..db import get_db
from ..services import connections
from . import connector_tools

bp = Blueprint("connector", __name__)

MODERN = ("2026-07-28",)
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
KEY = "io.modelcontextprotocol/"
MOST_BYTES = 8 * 1024 * 1024  # one game as text; a bigger one goes through the publish form
MOST_IN_ONE = 20
RESOURCE = "/.well-known/oauth-protected-resource"
SIGN_IN = "/.well-known/oauth-authorization-server"
ADDRESSES = frozenset({"/mcp", "/connect/register", "/connect/token", "/connect/revoke",
                       RESOURCE, RESOURCE + "/mcp", SIGN_IN})

# The first 512 characters have to stand on their own: that is what ChatGPT reads.
INSTRUCTIONS = (
    "Teachers.games is a website where teachers share classroom games. Use post_game when the teacher wants a finished "
    "game there: send the complete HTML page, or the link of a game that is published already. Use update_game for a new "
    "version of one of the teacher's own games, and my_games to find its number. Everything is posted in the name of the "
    "teacher who connected this tool, so post only what the teacher asked for. Nothing can be deleted here.")


def is_machine(local_path):
    """One of the addresses above: no session, no cookie, no form guard."""
    return config.CLEAN_CONNECTOR_OPEN and local_path in ADDRESSES


def limit_body(asked):
    asked.max_content_length = MOST_BYTES + 64 * 1024 if asked.endpoint == "connector.mcp" else 64 * 1024
    asked.max_form_memory_size = 64 * 1024
    asked.max_form_parts = 32


def asked_by_a_program():
    """This request is for one of the addresses above, whatever its method."""
    path = request.path
    if config.BASE_PATH and path.startswith(config.BASE_PATH + "/"):
        path = path[len(config.BASE_PATH):]
    return is_machine(path)


def install(app, prefix):
    app.register_blueprint(bp, url_prefix=prefix)

    @app.after_request
    def no_page_for_a_program(response):
        # The site's own error pages are for people. A tool gets the same status with one plain sentence.
        if response.mimetype == "text/html" and asked_by_a_program():
            response.set_data(json.dumps({"error": "server_error" if response.status_code >= 500 else "invalid_request",
                                          "error_description": f"The website answered with {response.status_code}."}))
            response.mimetype = "application/json"
        return response


def _json(data, status=200, **headers):
    # Not jsonify: it sorts the fields, and a tool reads the fields of a game in the order they are written here.
    # "replace": an answer may repeat what a tool sent, and half of a character has no place in UTF-8.
    text = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
    answer = current_app.response_class(text, status, mimetype="application/json")
    for name, value in headers.items():
        answer.headers[name.replace("_", "-")] = value
    return answer


# --- where a teacher signs in ---------------------------------------------------------------------------------------

@bp.get(RESOURCE)
@bp.get(RESOURCE + "/mcp")
def protected_resource():
    return _json({"resource": connections.resource(), "authorization_servers": [connections.issuer()],
                  "scopes_supported": [connections.SCOPE], "bearer_methods_supported": ["header"],
                  "resource_name": "Teachers.games"})


@bp.get(SIGN_IN)
def authorization_server():
    site = connections.issuer()
    return _json({"issuer": site, "authorization_endpoint": site + "/connect/allow",
                  "token_endpoint": site + "/connect/token", "registration_endpoint": site + "/connect/register",
                  "revocation_endpoint": site + "/connect/revoke", "scopes_supported": list(connections.SCOPES),
                  "response_types_supported": ["code"], "response_modes_supported": ["query"],
                  "grant_types_supported": ["authorization_code", "refresh_token"],
                  "token_endpoint_auth_methods_supported": ["none"],
                  "revocation_endpoint_auth_methods_supported": ["none"],
                  "code_challenge_methods_supported": ["S256"],
                  "authorization_response_iss_parameter_supported": True})


def _refused(problem, status=400):
    return _json({"error": problem.error, "error_description": problem.description}, status)


@bp.post("/connect/register")
def register():
    try:
        sent = json.loads(request.get_data(cache=False))
    except (ValueError, RecursionError):
        return _refused(connections.Refused("invalid_client_metadata", "Send one JSON object."))
    try:
        return _json(connections.register(sent), 201)
    except connections.Refused as problem:
        return _refused(problem)


@bp.post("/connect/token")
def token():
    if request.mimetype != "application/x-www-form-urlencoded":
        return _refused(connections.Refused("invalid_request", "Send application/x-www-form-urlencoded."))
    try:
        with get_db() as db:
            return _json(connections.tokens(db, request.form))
    except connections.Refused as problem:
        return _refused(problem)


@bp.post("/connect/revoke")
def revoke():
    with get_db() as db:
        connections.revoke(db, request.form)
    return _json({})


# --- the Model Context Protocol -------------------------------------------------------------------------------------

def _server():
    site = connections.issuer()
    return {"name": "teachers.games", "title": "Teachers.games", "version": config.PORTAL_VERSION, "websiteUrl": site,
            "icons": [{"src": site + "/apple-touch-icon.png", "mimeType": "image/png", "sizes": ["180x180"]}]}


def _problem(message_id, code, text, data=None):
    error = {"code": code, "message": text}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": message_id, "error": error}


def _unsupported(message_id, asked):
    return _problem(message_id, -32022, "Unsupported protocol version",
                    {"supported": [*MODERN, *LEGACY], "requested": asked})


def _sign_in_first(sent):
    """401 with the way to the sign-in. Never 200: a tool would not look at the way then."""
    say = ['error="invalid_token"', 'error_description="This connection has ended or run out."'] if sent else []
    say += [f'resource_metadata="{connections.issuer()}{RESOURCE}/mcp"', f'scope="{connections.SCOPE}"']
    return _json({"error": "invalid_token" if sent else "unauthorized",
                  "error_description": "A teacher has to connect this tool first."}, 401,
                 WWW_Authenticate="Bearer " + ", ".join(say))


def _own_page(origin):
    """Programs send no Origin. A browser does, and only a page of this site or of a tool we know may ask here."""
    return origin == connections.issuer() or (
        origin.startswith("https://") and origin.removeprefix("https://") in connections.KNOWN)


@bp.route("/mcp", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], provide_automatic_options=False)
def mcp():
    if request.method != "POST":
        return _json(_problem(None, -32600, "Send your message with POST."), 405, Allow="POST")
    if request.headers.get("Origin") and not _own_page(request.headers["Origin"]):
        return _json(_problem(None, -32600, "This page may not use the connector."), 403)
    kind, _, sent = request.headers.get("Authorization", "").partition(" ")
    sent = sent.strip() if kind.lower() == "bearer" else ""
    if not sent:
        return _sign_in_first(False)
    with get_db() as db:
        g.connection = connections.holder(db, sent)
    if g.connection is None:
        return _sign_in_first(True)
    g.user = g.connection["user"]
    if request.mimetype != "application/json":
        return _json(_problem(None, -32600, "Send application/json."), 415)
    try:
        message = json.loads(request.get_data(cache=False))
    except RequestEntityTooLarge:
        return _json(_problem(None, -32600, "This is too big. A game can have 8 MB here. "
                                            "The teacher can upload a bigger one on the website."), 413)
    except (ValueError, RecursionError):
        return _json(_problem(None, -32700, "This is not JSON."), 400)
    return _answer(message, request.headers.get("MCP-Protocol-Version", "").strip())


def _answer(message, version):
    if isinstance(message, list):
        # Only the first version of this form let a tool send several messages at once.
        if version not in ("", "2025-03-26") or not 1 <= len(message) <= MOST_IN_ONE:
            return _json(_problem(None, -32600, "Send one message at a time."), 400)
        answers = [answer for answer, _status in map(_legacy, message) if answer is not None]
        return _json(answers) if answers else _accepted()
    if not isinstance(message, dict):
        return _json(_problem(None, -32600, "Send one JSON-RPC message."), 400)
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    if message.get("method") != "initialize" and (KEY + "protocolVersion" in meta or version in MODERN):
        answer, status = _modern(message, params, meta, version)
    elif message.get("method") != "initialize" and version and version not in LEGACY:
        answer, status = _unsupported(_id(message), version), 400
    else:
        answer, status = _legacy(message)
    return _json(answer, status) if answer is not None else _accepted()


def _accepted():
    """202 without a body: the answer to a message that is no question."""
    return current_app.response_class(b"", 202, mimetype="application/json")


def _id(message):
    value = message.get("id")
    return value if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def _broken(message):
    """What is wrong with the envelope of a message, whatever the version. None when it is a proper question."""
    if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _problem(_id(message), -32600, "This is no JSON-RPC 2.0 request.")
    if _id(message) is None:
        return _problem(None, -32600, "The id of a request is a text or a whole number.")
    if not isinstance(message.get("params", {}), dict):
        return _problem(_id(message), -32602, "params is one JSON object.")
    return None


def _legacy(message):
    """A message of the versions with a handshake: (answer or None, status)."""
    if isinstance(message, dict) and "id" not in message and isinstance(message.get("method"), str):
        return None, 202  # a notification
    if isinstance(message, dict) and "method" not in message and ("result" in message or "error" in message):
        return None, 202  # an answer, though we never ask a tool anything
    if not isinstance(message, dict):
        return _problem(None, -32600, "This is no JSON-RPC 2.0 request."), 400
    broken = _broken(message)
    if broken:
        return broken, 400
    method, params = message["method"], message.get("params", {})
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}},
                  "serverInfo": _server(), "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": connector_tools.definitions()}
    elif method == "tools/call":
        return _call(message["id"], params, {}), 200
    else:
        return _problem(message["id"], -32601, "Method not found: " + method[:80]), 200
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}, 200


def _header(name):
    """A header that repeats a value of the body. A value that no header can carry comes in Base64."""
    value = request.headers.get(name)
    if value is not None and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
        except (binascii.Error, ValueError):
            return None
    return value


def _modern(message, params, meta, version):
    """A message of the versions without a handshake: (answer or None, status)."""
    if "id" not in message and isinstance(message.get("method"), str):
        return None, 202
    broken = _broken(message)
    if broken:
        return broken, 400
    message_id, method, asked = message["id"], message["method"], meta.get(KEY + "protocolVersion")
    if not isinstance(asked, str) or not isinstance(meta.get(KEY + "clientCapabilities"), dict):
        missing = "protocolVersion" if not isinstance(asked, str) else "clientCapabilities"
        return _problem(message_id, -32602, f"_meta needs {KEY}{missing}."), 400
    if version != asked:
        return _problem(message_id, -32020, "Header mismatch: MCP-Protocol-Version is not the version in _meta."), 400
    if asked not in MODERN:
        return _unsupported(message_id, asked), 400
    if _header("Mcp-Method") != method:
        return _problem(message_id, -32020, "Header mismatch: Mcp-Method is not the method of the body."), 400
    if method == "tools/call" and _header("Mcp-Name") != params.get("name"):
        return _problem(message_id, -32020, "Header mismatch: Mcp-Name is not the name in the body."), 400
    about = {"_meta": {KEY + "serverInfo": _server()}}
    for_an_hour = {"ttlMs": 3600000, "cacheScope": "public"}
    if method == "server/discover":
        result = {"supportedVersions": [*MODERN, *LEGACY], "capabilities": {"tools": {}},
                  "instructions": INSTRUCTIONS, **for_an_hour}
    elif method == "tools/list":
        result = {"tools": connector_tools.definitions(), **for_an_hour}
    elif method == "tools/call":
        return _call(message_id, params, {"resultType": "complete", **about}), 200
    else:
        return _problem(message_id, -32601, "Method not found: " + method[:80]), 404
    return {"jsonrpc": "2.0", "id": message_id, "result": {"resultType": "complete", **result, **about}}, 200


def _call(message_id, params, extra):
    """Run one tool. Whatever goes wrong inside is an answer the tool can read, never a status of the connection: a
    401 or 403 from here would send the teacher to the sign-in page again."""
    name, sent = params.get("name"), params.get("arguments")
    if name not in connector_tools.NAMES:
        return _problem(message_id, -32602, f"Unknown tool: {str(name)[:80]}")
    if sent is not None and not isinstance(sent, dict):
        return _problem(message_id, -32602, "arguments is one JSON object.")
    try:
        said, result = connector_tools.run(name, sent or {}, g.connection)
        wrong = False
    except connector_tools.Problem as problem:
        said, result, wrong = str(problem), None, True
    except HTTPException as problem:
        said, result, wrong = connector_tools.in_words(problem), None, True
    except Exception:
        current_app.logger.exception("The connector could not finish %s", name)
        said, result, wrong = connector_tools.OUR_FAULT, None, True
    answer = {**extra, "content": [{"type": "text", "text": said}], "isError": wrong}
    if result is not None:
        answer["structuredContent"] = result
    return {"jsonrpc": "2.0", "id": message_id, "result": answer}
