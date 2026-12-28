"""The teacher's side of the connector: the page with the Allow button, and the list of connected tools.

A tool sends the teacher's browser to /connect/allow with its question. The question is checked before anybody signs
in, then packed into one signed text, because the way through the sign-in page keeps a path but no query. The teacher
sees which tool asks and where the answer goes, chooses what may happen with the games, and presses Allow or Not now.

This page always comes, also for a tool that was allowed before: whoever registers a tool here is a stranger, and only
the teacher can know whether they started it. The address a teacher is sent back to is the one part of a tool that
cannot be made up, so the page shows it, and for the tools we know it shows our name for them instead of their own.
"""
import base64
import json

from flask import abort, flash, g, make_response, redirect, render_template, request, url_for
from werkzeug.exceptions import TooManyRequests

from ..db import get_db
from ..services import connections
from ..services.auth_service import login_required
from ..services.rate_limit import check_rate_limit
from ..services.revival_copy import rt

# Where each tool keeps its connectors, in the words of its own menus. Read in the tools' own help pages on this day;
# docs/CONNECTOR.md names the pages. A new tool needs one entry here and one in connections.KNOWN.
READ_ON = "2026-12-28"
PLACES = (
    {"name": "Claude", "logo": "claude", "opens": "https://claude.ai/customize/connectors",
     "menus": ("Customize", "Connectors", "Add", "Add custom connector"),
     "plans": "Works with every plan, also the free one. In a team, its owner adds it first."},
    {"name": "ChatGPT", "logo": "chatgpt", "opens": "https://chatgpt.com/plugins",
     "menus": ("Plugins", "+", "Add custom MCP server", "Create as a plugin"),
     "plans": "For business and school plans, in the browser. An administrator adds it first."},
    {"name": "Lovable", "logo": "lovable", "opens": "https://lovable.dev/dashboard?connectors",
     "menus": ("Connectors", "Add custom", "MCP server"), "plans": "Works with every plan, also the free one."},
    {"name": "Replit", "logo": "replit", "opens": "https://replit.com/integrations",
     "menus": ("Settings", "Integrations", "Your integrations", "Add custom", "Add personal MCP server"), "plans": ""},
    {"name": "Base44", "logo": "base44", "opens": "https://app.base44.com/",
     "menus": ("Connectors", "Add custom MCP"), "plans": "Needs the Builder plan or a higher one."},
    {"name": "Bolt", "logo": "bolt", "opens": "https://bolt.new/",
     "menus": ("+", "Connectors", "Manage connectors", "Custom MCP server"), "plans": ""},
    {"name": "v0", "logo": "v0", "opens": "https://v0.app/", "menus": ("+", "MCPs"), "plans": ""},
)
LOGOS = {place["name"]: place["logo"] for place in PLACES}


def register_routes(app, prefix):
    # Only while the connector is open. On the dashboard blueprint, so that sign-in, language and forms are its own.
    for path, view, methods in (("/connect/allow", connect_question, ["GET"]),
                                ("/connect/allow/<packed>", connect_allow, ["GET", "POST"]),
                                ("/settings/connections", connected_tools, ["GET", "POST"])):
        app.add_url_rule(prefix + path, "dashboard." + view.__name__, view, methods=methods)


def _quiet(answer):
    """The address of these pages holds a tool's question: no other website gets to see it."""
    answer.headers["Referrer-Policy"] = "no-referrer"
    return answer


def _back(address):
    """Send the teacher back to the tool. factory.py lets exactly this address leave the site."""
    answer = redirect(address)
    answer.connector_answer = answer.headers["Location"]
    return _quiet(answer)


def _stopped(problem=None, back=None, host=None):
    """A question nobody can answer. The sentence for the makers of the tool stays in English."""
    return _quiet(make_response(render_template("connect/stopped.html", problem=problem, back=back, host=host), 400))


def connect_question():
    try:
        address, state, wrong, packed = connections.read_question(request.args)
    except connections.Refused as problem:
        return _stopped(problem)
    if not wrong:
        return _quiet(redirect(url_for("dashboard.connect_allow", packed=packed)))
    answer = connections.answer_address(address, error=wrong[0], error_description=wrong[1], state=state)
    maker = connections.maker("", address)
    if maker["known"] or maker["local"]:
        return _back(answer)
    # Anybody can register an address here. The site must not send people there on its own (RFC 9700, 4.11.2).
    return _stopped(connections.Refused(*wrong), back=answer, host=maker["host"])


@login_required
def connect_allow(packed):
    asked = connections.question(packed)
    if not asked:
        return _stopped()
    maker, error = asked["maker"], None
    if request.method == "POST":
        if request.form.get("answer") != "allow":
            return _back(connections.answer_address(asked["address"], error="access_denied",
                                                    error_description="The teacher did not allow it.", state=asked["state"]))
        if request.form.get("games") not in ("online", "drafts"):
            error = rt("Choose what happens with the games.")
        elif not maker["known"] and not request.form.get("mine"):
            error = rt("Tick the box if you started this yourself. If you did not, choose “Not now”.")
        else:
            accepted, wait = check_rate_limit("connector_allow", key=str(g.user["id"]), key_limit=30, limit=300,
                                              window_seconds=3600)
            if not accepted:
                raise TooManyRequests(retry_after=wait)
            with get_db() as db:
                code = connections.allow(db, g.user, asked, request.form["games"] == "online")
            return _back(connections.answer_address(asked["address"], code=code, state=asked["state"]))
    return _quiet(make_response(render_template(
        "connect/allow.html", maker=maker, logo=LOGOS.get(maker["name"]) if maker["known"] else None, error=error,
        chosen=request.form.get("games")), 400 if error else 200))


@login_required
def connected_tools():
    if request.method == "POST":
        with get_db() as db:
            tool = connections.disconnect(db, g.user, request.form.get("connection", type=int) or 0)
        if not tool:
            abort(404)
        flash(rt("{tool} is disconnected.", tool=tool), "success")
        return redirect(url_for("dashboard.connected_tools"))
    with get_db() as db:
        tools = connections.of_teacher(db, g.user)
    address = connections.resource()
    # Replit adds a server from a link. The others are opened, and the teacher pastes the address.
    ready = base64.b64encode(json.dumps({"displayName": "Teachers.games", "baseUrl": address}).encode()).decode()
    places = [{**place, "opens": f"{place['opens']}?mcp={ready}"} if place["name"] == "Replit" else place for place in PLACES]
    # A logo goes with the address, not with the name: any tool can call itself Claude.
    tools = [{**tool, "logo": LOGOS.get(connections.KNOWN.get(tool["returns_to"]))} for tool in tools]
    return render_template("dashboard/connected_tools.html", tools=tools, address=address, places=places, read_on=READ_ON)
