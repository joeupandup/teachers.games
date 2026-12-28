"""Stateless search discovery of the public portal, never private previews."""
from urllib.parse import urlsplit, urlunsplit
from xml.etree.ElementTree import Element, SubElement, tostring

from flask import current_app, Blueprint, Response, abort, url_for

from .. import config
from ..db import get_db, fetchall, fetchone
from ..i18n import LOCALES
from ..services import well_address
from ..services.public_profile_urls import public_profile_url
from .community import LISTED as LISTED_RECIPE

bp = Blueprint("discovery", __name__)
NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"
PAGE_SIZE = 1000

# Each collection is queried in bounded pages. No teacher-authored text is
# copied or rewritten, and no play/download URL (or shuffled filter) is listed.
COLLECTIONS = {
    "games": ("g.slug", "FROM games g WHERE g.status = 'published' AND NOT EXISTS (SELECT 1 FROM copyright_checks"
              " cq WHERE cq.game_id = g.id AND cq.state = 'open')",
              "public.game_detail", "slug"),
    "creators": ("u.username", """FROM users u WHERE u.status = 'active'
        AND EXISTS (SELECT 1 FROM games g
                    WHERE g.owner_id = u.id AND g.status = 'published')""",
                 "public.teacher_profile", "username"),
    "categories": ("c.slug", """FROM categories c WHERE c.is_active = 1
        AND EXISTS (SELECT 1 FROM game_categories gc JOIN games g ON g.id = gc.game_id
                    WHERE gc.category_id = c.id AND g.status = 'published')""",
                   "public.category_page", "slug"),
    "recipes": ("r.id", "FROM community_recipes r JOIN users u ON u.id=r.owner_id "
                "LEFT JOIN games gm ON gm.id=r.game_id AND gm.slug=r.source_game_slug WHERE " + LISTED_RECIPE,
                "revival.recipe", "recipe_id"),
}


def public_url(endpoint, **values):
    """Ignore Host and retain an optional legacy mount exactly once."""
    if endpoint == "public.teacher_profile" and getattr(config, "SHORT_PROFILE_URLS_ENABLED", False):
        return public_profile_url(**values)
    base = urlsplit(config.PUBLIC_BASE_URL)
    relative = urlsplit(url_for(endpoint, **values))
    path = relative.path
    mount = base.path.rstrip("/")
    if mount and path != mount and not path.startswith(mount + "/"):
        path = mount + path
    return urlunsplit((base.scheme, base.netloc, path, relative.query, ""))


def xml_response(urls, *, index=False):
    root = Element("sitemapindex" if index else "urlset", xmlns=NAMESPACE)
    for url in urls:
        entry = SubElement(root, "sitemap" if index else "url")
        SubElement(entry, "loc").text = url
    return Response(tostring(root, encoding="utf-8", xml_declaration=True),
                    content_type="application/xml; charset=utf-8")


@bp.get("/robots.txt")
def robots_txt():
    if config.CBG_ENVIRONMENT == "demo" or current_app.config.get("DEMO_SIGNUP_CLOSED"):
        return Response("User-agent: *\nDisallow: /\n", content_type="text/plain; charset=utf-8")
    if config.CLEAN_INSTANCE and well_address.at_the_well():
        from .identity import FILES, PREVIEW_AGENTS
        return Response(well_address.robots(PREVIEW_AGENTS, FILES), content_type="text/plain; charset=utf-8")
    if config.CLEAN_INSTANCE and not config.CLEAN_SEARCH_INDEX:
        from .identity import preview_robots
        return Response(preview_robots(), content_type="text/plain; charset=utf-8")
    return Response("User-agent: *\nAllow: /\n\nSitemap: "
                    + public_url("discovery.sitemap_index") + "\n",
                    content_type="text/plain; charset=utf-8")


@bp.get("/sitemap.xml")
def sitemap_index():
    if config.CLEAN_INSTANCE and not config.CLEAN_SEARCH_INDEX:
        abort(404)
    urls = [public_url("discovery.sitemap_pages")]
    with get_db() as db:
        for collection, (_, query, _, _) in COLLECTIONS.items():
            count = fetchone(db, "SELECT COUNT(*) AS n " + query)["n"]
            for page in range(1, (count + PAGE_SIZE - 1) // PAGE_SIZE + 1):
                urls.append(public_url("discovery.sitemap_collection", collection=collection, page=page))
    return xml_response(urls, index=True)


@bp.get("/sitemaps/pages.xml")
def sitemap_pages():
    if config.CLEAN_INSTANCE and not config.CLEAN_SEARCH_INDEX:
        abort(404)
    pages = ("home", "explore", "about", "how_it_works", "publish_guide",
             "terms", "privacy", "community_guidelines")
    urls = [
        public_url("public." + page, lang=locale,
                   **({"sort": "newest"} if page == "explore" else {}))
        for page in pages for locale in LOCALES
    ]
    urls.extend(public_url(endpoint, lang=locale) for endpoint in ("revival.recipes", "revival.creators", "revival.make_game", "revival.make_lesson", "revival.school_it") for locale in LOCALES)
    return xml_response(urls)


@bp.get("/sitemaps/<collection>/<int:page>.xml")
def sitemap_collection(collection, page):
    if config.CLEAN_INSTANCE and not config.CLEAN_SEARCH_INDEX:
        abort(404)
    if collection not in COLLECTIONS or not 1 <= page <= 50000:
        abort(404)
    column, query, endpoint, parameter = COLLECTIONS[collection]
    with get_db() as db:
        rows = fetchall(db, "SELECT " + column + " AS value " + query
                        + " ORDER BY " + column + " LIMIT ? OFFSET ?",
                        (PAGE_SIZE, (page - 1) * PAGE_SIZE))
    if not rows:
        abort(404)
    return xml_response(public_url(endpoint, **{parameter: row["value"]}) for row in rows)
