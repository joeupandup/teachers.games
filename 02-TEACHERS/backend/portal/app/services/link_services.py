"""The services teachers make games with: what the address of a finished game looks like, and where it can play.

Looked up in the services' own help pages and tried with real public links on 28 December 2026 (see the handover of
3.5.3). This file only compares text: nothing here resolves or requests an address. A new service is one entry in
SERVICES; the publish form, the link review, the play pages and the Game Well all read it from here.
"""
import re
from typing import NamedTuple
from urllib.parse import urlsplit

_ID = r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
# One name in front of the service's ending. A service's own pages (www, docs …) are no project.
_NAME = (r"(?!(?:xn--|www\.|app\.|admin\.|api\.|login\.|docs\.|support\.|dashboard\.))"
         r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
# The start of a site, or a plain page or folder on it. Encoded paths, and pages for signing in or managing, wait for
# a person.
_PLAIN = r"/(?:[a-zA-Z0-9_-]{1,100}/){0,4}(?:[a-zA-Z0-9_-]{1,100}(?:\.html?)?)?"
_PRIVATE = re.compile(r"/(?:log-?(?:in|out)|sign-?(?:in|up|out)|register|auth|oauth|admin|dashboard|settings|account|"
                      r"api|callback|redirect|checkout|pay|pricing|invite|reset|verify)(?:[/.]|$)", re.I)


class Service(NamedTuple):
    name: str
    example: str              # the shape of a published address, shown to the teacher
    projects: str = ""        # hosts of published games
    pages: tuple = ()         # (host, path) of shared pages on the service's own address
    inside: bool = True       # the service lets its games play inside other websites
    workshop: str = ""        # host and path of places where only the maker can see the game
    claim: bool = False       # a site that was dropped there without an account disappears unless it is claimed


SERVICES = (
    Service("Lovable", "my-game.lovable.app", rf"(?!(?:id-)?preview--){_NAME}\.lovable\.app",
            workshop=rf"(?:lovable\.dev/projects/.*|{_LABEL}\.lovableproject\.com/.*|(?:id-)?preview--{_LABEL}\.lovable\.app/.*)"),
    Service("Base44", "my-game.base44.app", rf"(?!preview-){_NAME}\.base44\.app",
            workshop=rf"(?:app\.base44\.com/.*|preview-{_LABEL}\.base44\.app/.*)"),
    Service("Bolt", "my-game.bolt.host", rf"{_NAME}\.bolt\.host",
            workshop=r"(?:(?:www\.)?bolt\.new/.+|[a-z0-9.-]+\.webcontainer(?:-api)?\.io/.*)"),
    Service("Replit", "my-game.replit.app", rf"{_NAME}\.replit\.app",
            workshop=r"(?:(?:www\.)?replit\.com/.+|[a-z0-9.-]+\.replit\.dev/.*)"),
    Service("Google AI Studio", "my-game.ai.studio", rf"{_NAME}\.ai\.studio",
            workshop=rf"(?:aistudio\.google\.com/.*|(?:www\.)?ai\.studio/.*|ais-dev-{_LABEL}\.[a-z0-9-]+\.run\.app/.*)"),
    Service("Google Cloud Run", "my-game-123.us-west1.run.app",
            rf"(?!ais-(?:dev|pre)-){_NAME}\.(?:a|[a-z]+-[a-z]+\d{{1,2}})\.run\.app"),
    Service("YouWare", "my-game.youware.app", rf"{_NAME}\.youware\.app",
            workshop=r"(?:www\.)?youware\.com/editor.*"),
    Service("Websim", "my-game--my-name.on.websim.com", r"[a-z0-9-]{1,63}--[a-z0-9-]{1,63}\.on\.websim\.com"),
    # A project page there shows the game with the comments around it, and no other website may show that page.
    # playable() below turns it into the address of the game alone; a name it cannot turn opens in a new tab.
    Service("Websim", "my-game--my-name.on.websim.com", pages=(("websim.com", r"/@[A-Za-z0-9_-]{1,60}/[A-Za-z0-9_-]{1,100}"),),
            inside=False),
    Service("Netlify", "my-game.netlify.app", rf"{_NAME}\.netlify\.app", workshop=r"app\.netlify\.com/.*", claim=True),
    Service("Cloudflare", "my-game.pages.dev", rf"(?:{_LABEL}\.)?{_NAME}\.pages\.dev|{_NAME}\.{_LABEL}\.workers\.dev",
            workshop=r"dash\.cloudflare\.com/.*", claim=True),
    Service("tiiny.host", "my-game.tiiny.site", rf"{_NAME}\.tiiny\.site", workshop=r"(?:www\.)?tiiny\.host/.+"),
    Service("GitHub Pages", "my-name.github.io/my-game", rf"{_NAME}\.github\.io",
            workshop=r"(?:(?:www\.|gist\.)?github\.com|raw\.githubusercontent\.com)/.+"),
    Service("EdgeOne Pages", "my-game.edgeone.app", rf"{_NAME}\.edgeone\.(?:app|dev)",
            workshop=r"console\.(?:tencentcloud\.com|cloud\.tencent\.com)/.*"),
    Service("Vercel", "my-game.vercel.app", rf"{_NAME}\.vercel\.app", workshop=r"vercel\.com/.+"),
    Service("v0", "my-game.vercel.app", rf"{_NAME}\.v0\.app",
            workshop=r"(?:v0\.(?:app|dev)/chat/.*|[a-z0-9.-]+\.vusercontent\.net/.*)"),
    # Claude shows an artifact inside another website only through its embed address, and only on websites the teacher
    # named there under Allowed domains.
    Service("Claude", "claude.ai/public/artifacts/…", pages=(("claude.site", rf"/public/artifacts/{_ID}/embed"),)),
    Service("Claude", "claude.ai/public/artifacts/…",
            pages=(("claude.ai", rf"/(?:public/artifacts|(?:code/)?artifact)/{_ID}"), ("claude.site", rf"/artifacts/{_ID}")),
            inside=False, workshop=r"claude\.ai/(?:chat|project|share|new|recents|artifacts)(?:/.*)?"),
    Service("ChatGPT", "my-game.my-name.chatgpt.site", rf"{_NAME}(?:\.{_LABEL})?\.chatgpt\.site",
            workshop=r"(?:chatgpt\.com/(?:c|share|g|gpts|sites|codex)(?:/.*)?|chat\.openai\.com/.*)"),
    Service("ChatGPT", "my-game.my-name.chatgpt.site", pages=(("chatgpt.com", r"/canvas/shared/[a-fA-F0-9]{32}"),),
            inside=False),
    Service("Gemini", "gemini.google.com/share/…",
            pages=(("gemini.google.com", r"/share/[a-zA-Z0-9_-]{8,64}"), ("share.gemini.google", r"/[A-Za-z0-9_-]{12}"),
                   ("g.co", r"/gemini/share/[a-zA-Z0-9_-]{8,64}")),
            inside=False, workshop=r"gemini\.google\.com/(?:u/\d+/)?(?:app|gem)(?:/.*)?"),
    Service("Canva", "my-game.my.canva.site", rf"{_NAME}\.my\.canva\.site",
            pages=(("www.canva.com", r"/design/[a-zA-Z0-9_-]{6,64}/[a-zA-Z0-9_-]{6,128}/view"),), inside=False,
            workshop=r"www\.canva\.com/design/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)?/edit"),
)


# What a teacher reads when a link leads to the workshop. The website's ten language books hold it.
WORKSHOP_NOTE = ("This link opens the place where you make your game, so nobody else can play there. Publish the game "
                 "in {service}, then paste the address it gives you. It looks like this: {example}")


def published(url):
    """The service whose published address this is, or None: then a person looks at the link before it goes public."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.fragment or (
            parts.query and not re.fullmatch(r"(?:lang|hl)=[a-zA-Z-]{2,12}", parts.query)):
        return None
    host, path = parts.hostname or "", parts.path or "/"
    for service in SERVICES:
        if any(host == at and re.fullmatch(shape + "/?", path) for at, shape in service.pages):
            return service
        if service.projects and re.fullmatch(service.projects, host):
            return service if re.fullmatch(_PLAIN, path) and not _PRIVATE.search(path) else None
    return None


def workshop(url):
    """The service whose workshop this link leads to: the place where the teacher builds the game, for them alone."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    place = host + (parts.path or "/")
    # A preview of EdgeOne stops after three hours; its address carries a key that says so.
    if re.search(r"(?:^|&)eo_token=", parts.query) and re.search(r"(?:^|\.)edgeone\.(?:app|dev|site)$", host):
        return next(service for service in SERVICES if service.name == "EdgeOne Pages")
    return next((service for service in SERVICES if service.workshop and re.fullmatch(service.workshop, place, re.I)), None)


def playable(url):
    """The address of the game itself, where a service gives a game a page with other things around it."""
    parts = urlsplit(url)
    page = re.fullmatch(r"/@([A-Za-z0-9-]{1,60})/([A-Za-z0-9-]{1,100})/?", parts.path or "")
    if parts.hostname in {"websim.com", "websim.ai"} and page and not parts.query and not parts.fragment:
        name = f"{page[2]}--{page[1]}".lower()
        if len(name) <= 63:
            return f"https://{name}.on.websim.com/"
    return url


def may_play_inside(url):
    """False where the service refuses to be shown inside another website. Another website may; its teacher tried it."""
    service = published(url)
    return service is None or service.inside


def describe(url):
    """For the publish form, while the teacher is still in it: what this link is and what will happen with it."""
    maker = workshop(url)
    if maker:
        return {"workshop": True, "service": maker.name, "example": maker.example}
    address = playable(url)
    service = published(address)
    if not service:
        return {"known": False}
    return {"known": True, "service": service.name, "address": address, "inside": service.inside, "claim": service.claim}


def names():
    """Every service once, in the order of the list, for the publish form."""
    return list(dict.fromkeys(service.name for service in SERVICES if service.name not in {"v0", "Google Cloud Run"}))
