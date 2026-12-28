"""Provider-independent creation metadata and URL runtimes. Never fetch user URLs."""
from ..i18n import t
import re
from urllib.parse import urlsplit, urlunsplit

from .. import config
from ..db import fetchall
from . import link_services

CREATION_TYPES = {
    "game": "Game", "storybook": "Storybook", "question_set": "Question set",
    "flashcards": "Flashcards", "classroom_tool": "Classroom tool",
    "activity": "Interactive activity", "presentation": "Presentation",
    "simulation": "Simulation", "quiz": "Quiz", "reading": "Reading activity",
    "teacher_utility": "Teacher utility",
}
CREATION_SECTIONS = {
    "game": "Games", "storybook": "Storybooks", "question_set": "Question sets",
    "flashcards": "Flashcards", "classroom_tool": "Classroom tools",
    "activity": "Interactive activities", "presentation": "Presentations",
    "simulation": "Simulations", "quiz": "Quizzes", "reading": "Reading activities",
    "teacher_utility": "Teacher utilities",
}
if config.CLEAN_INSTANCE:
    CREATION_TYPES["paper"] = CREATION_SECTIONS["paper"] = "Paper & Whiteboard Activities"

EXTERNAL_RUNTIMES = {"external_launch", "external_embed"}
PROVIDERS = {
    "claude.ai": "Claude", "claude.site": "Claude",
    "chatgpt.com": "ChatGPT", "gemini.google.com": "Gemini",
    "share.gemini.google": "Gemini", "g.co": "Google",
    "canva.com": "Canva", "lovable.app": "Lovable", "lovable.dev": "Lovable",
    "base44.app": "Base44", "vercel.app": "Vercel", "chatgpt.site": "ChatGPT",
    "v0.app": "v0", "v0.dev": "v0", "replit.app": "Replit", "replit.com": "Replit",
    "bolt.host": "Bolt", "ai.studio": "Google AI Studio", "run.app": "Google Cloud Run", "youware.app": "YouWare",
    "websim.com": "Websim", "netlify.app": "Netlify", "pages.dev": "Cloudflare", "workers.dev": "Cloudflare",
    "tiiny.site": "tiiny.host", "github.io": "GitHub Pages", "edgeone.app": "EdgeOne Pages",
    "edgeone.dev": "EdgeOne Pages",
}


def public_creation_url(raw):
    """Accept public HTTPS DNS URLs, without browser/parser ambiguities.

    This is syntax validation, not proof of availability, ownership, or public
    DNS resolution. No server request, DNS lookup, scraping or proxy is involved.
    """
    value = (raw or "").strip()
    if not value or len(value) > 2048 or re.search(r'[\s\\<>\x00-\x1f\x7f]', value):
        raise ValueError(t('val.publicHttpsUrl'))
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or parts.username is not None or parts.password is not None:
            raise ValueError
        if parts.port not in (None, 443) or parts.netloc.lower() not in (host, host + ":443"):
            raise ValueError
        # Excludes IP literals (including alternate numeric IPv4 spellings),
        # private/local names, wildcards, encoded hosts and header delimiters.
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
            raise ValueError
        if host.rsplit(".", 1)[-1] in {"localhost", "local", "internal", "test", "invalid", "example", "onion", "home", "lan"}:
            raise ValueError
        if len(host) > 253:
            raise ValueError
        own_hosts = {"classboardgames.com"}
        if config.CLEAN_INSTANCE:
            own_hosts.add("teachers.games")  # leads to this site, and the Game Well may live under it
        for setting in (config.PUBLIC_BASE_URL, config.PLAYER_BASE_URL):
            if setting:
                own_hosts.add(urlsplit(setting).hostname or "")
        if any(host == own or host.endswith("." + own) for own in own_hosts if own):
            raise ValueError
    except ValueError:
        raise ValueError(t('val.externalPublicHttps')) from None
    return urlunsplit(("https", host, parts.path or "/", parts.query, parts.fragment))


def external_card_ids(db, game_ids):
    """The cards of games on other websites, without their addresses: id -> True where the game plays inside our page."""
    if not game_ids:
        return {}
    marks = ",".join("?" for _ in game_ids)
    rows = fetchall(db, f"""SELECT g.id, v.runtime_type, v.external_url FROM games g
        LEFT JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
        WHERE g.id IN ({marks}) AND COALESCE(v.runtime_type, (
            SELECT latest.runtime_type FROM game_versions latest
            WHERE latest.game_id=g.id ORDER BY latest.version_number DESC LIMIT 1
        )) IN ('external_launch','external_embed')""", game_ids)
    return {row["id"]: bool((external_runtime(row) or {}).get("inside")) for row in rows}


def external_runtime(version):
    """Revalidate stored URLs before putting them into links or CSP headers."""
    version = dict(version or {})
    if version.get("runtime_type", "hosted") not in EXTERNAL_RUNTIMES:
        return None
    try:
        url = public_creation_url(version.get("external_url"))
    except ValueError:
        return {"type": version["runtime_type"], "url": "", "host": "", "provider": "", "origin": "", "inside": False}
    host = urlsplit(url).hostname
    provider = next((name for domain, name in PROVIDERS.items()
                     if host == domain or host.endswith("." + domain)), host)
    runtime = {"type": version["runtime_type"], "url": url, "host": host,
               "provider": provider, "origin": "https://" + host}
    # On Teachers.games the game plays inside our page when its teacher saw it work there and its service allows it.
    runtime["inside"] = (config.CLEAN_INSTANCE and version["runtime_type"] == "external_embed"
                         and link_services.may_play_inside(url))
    return runtime


def validate_creation_fields(form, errors):
    # Only the structured activity form can create a paper version.
    if form.get("creation_type", "game") not in CREATION_TYPES or form.get("creation_type") == "paper":
        errors.append(t('val.creationType'))
    if len(form.get("learning_objective", "")) > 600:
        errors.append(t('val.learningObjectiveLen'))


def legacy_ingest_path(form):
    # Existing CHECK/ENUM constraints and integrations use this field only for
    # hosted byte formats. Runtime dispatch lives on each immutable version;
    # external versions have no HTML/source paths. Avoid rebuilding games.
    if form.get("ingest_path") == "external":
        return "paste"
    return "static_zip" if form.get("ingest_path") == "folder" else form["ingest_path"]
