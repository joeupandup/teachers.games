"""Request-local Classboard translations. No database or game-content writes."""
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import json
import re

from flask import g, has_request_context, request, url_for
from markupsafe import Markup, escape

LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
LANGUAGE_NAMES = {"en": "English", "zh-TW": "國語", "es": "Español", "ru": "Русский",
                  "vi": "Tiếng Việt", "th": "ไทย", "ms-MY": "Bahasa Melayu", "ko": "한국어", "ja": "日本語", "zh-Hans": "普通话"}
HTML_LANG = {"en": "en", "zh-TW": "zh-Hant-TW", "es": "es", "ru": "ru", "vi": "vi", "th": "th",
             "ms-MY": "ms", "ko": "ko", "ja": "ja", "zh-Hans": "zh-Hans"}
COOKIE = "cbg_language"
_PARAM = re.compile(r"\{([a-zA-Z_][a-zA-Z_0-9]*)\}")


def normalize_locale(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    tag = value.strip().lower().replace("_", "-")
    if tag in {"zh", "zh-tw", "zh-hant", "zh-hant-tw"}:
        return "zh-TW"
    if tag in {"zh-cn", "zh-sg", "zh-hans", "zh-hans-cn", "zh-hans-sg"}:
        return "zh-Hans"
    if tag in {"ms", "ms-my"}:
        return "ms-MY"
    if re.fullmatch(r"(?:en|es|ru|vi|th|ko|ja)(?:-[a-z0-9]{2,8})*", tag):
        return tag.split("-")[0]
    return None


@lru_cache(maxsize=10)
def catalog(locale):
    locale = normalize_locale(locale) or "en"
    path = Path(__file__).parent / "static" / "i18n" / (locale + ".json")
    return json.loads(path.read_text(encoding="utf-8"))["messages"]


def current_locale():
    return getattr(g, "cbg_locale", "en") if has_request_context() else "en"


def plural_form(locale, count):
    try:
        number = float(count)
    except (ValueError, TypeError, OverflowError):
        return "other"
    if locale in {"zh-TW", "zh-Hans", "vi", "th", "ms-MY", "ko", "ja"}:
        return "other"
    if locale != "ru":
        return "one" if number == 1 else "other"
    if not number.is_integer():
        return "other"
    value = abs(int(number))
    if value % 10 == 1 and value % 100 != 11:
        return "one"
    if value % 10 in (2, 3, 4) and value % 100 not in (12, 13, 14):
        return "few"
    return "many"


def t(key, _locale=None, **values):
    locale = normalize_locale(_locale) if _locale is not None else current_locale()
    locale = locale or "en"
    message = catalog(locale).get(key) or catalog("en").get(key)
    if message is None:
        raise KeyError("Unknown Classboard translation key: " + key)
    if message["kind"] == "plural":
        forms = message["forms"]
        value = forms.get(plural_form(locale, values.get(message["selector"])), forms["other"])
    else:
        value = message["value"]
    # Return plain text; React/Jinja/DOM renderers retain responsibility for escaping.
    return _PARAM.sub(lambda match: str(values[match.group(1)]) if match.group(1) in values else match.group(0), value)


@lru_cache(maxsize=1)
def _english_keys():
    result = {}
    for key, message in catalog("en").items():
        if "value" in message:
            result.setdefault(message["value"], key)
    return result


def system_text(value):
    """Only for explicitly identified platform labels, never arbitrary user text."""
    key = _english_keys().get(str(value))
    return t(key) if key else value


def count_message(key, count):
    """Keep the existing emphasized counter with translator-controlled word order."""
    number = int(count)
    return escape(t(key, count=number)).replace(str(number), Markup("<strong>{}</strong>").format(number), 1)


@lru_cache(maxsize=1)
def _error_patterns():
    patterns = []
    for key, message in catalog("en").items():
        if not key.startswith(("val.", "auth.error.", "errors.", "flash.")) or "value" not in message:
            continue
        names = _PARAM.findall(message["value"])
        if not names:
            continue
        parts = _PARAM.split(message["value"])
        expression = "".join("(.{0,2000}?)" if index % 2 else re.escape(part) for index, part in enumerate(parts))
        patterns.append((key, names, re.compile(expression, re.S)))
    return patterns


def sentence_gap():
    """Two sentences side by side: Mandarin and Japanese put no space after their full stop (。); other languages do."""
    return "" if current_locale() in ("zh-TW", "zh-Hans", "ja") else " "


def platform_message(value, _depth=0):
    """Localize legacy validator copy only at its UI boundary, never game content."""
    value = str(value)
    exact = system_text(value)
    if exact != value or current_locale() == "en":
        return exact
    if len(value) > 5000:
        return value
    for key, names, pattern in _error_patterns():
        match = pattern.fullmatch(value)
        if match:
            return t(key, **dict(zip(names, match.groups())))
    # ZIP validators prefix a message with the unchanged source filename.
    if _depth < 3 and ": " in value:
        filename, message = value.split(": ", 1)
        return filename + ": " + platform_message(message, _depth + 1)
    return value


def status_label(value):
    key = {"pending_review": "status.pendingReview", "open": "admin.reportStatus.open", "resolved": "admin.reportStatus.resolved"}.get(str(value), "status." + str(value))
    return t(key) if key in catalog("en") else str(value).replace("_", " ")


def report_reason(value):
    key = "game.report." + str(value)
    return t(key) if key in catalog("en") else value


def with_locale(url, locale=None):
    """Explicitly called only for trusted application links, never player assets."""
    locale = normalize_locale(locale) or current_locale()
    if locale == "en":
        return url
    parts = urlsplit(url)
    if parts.scheme and parts.scheme not in ("http", "https"):
        return url
    if parts.netloc and parts.hostname not in {"classboardgames.com", "portal.classboardgames.com"}:
        return url
    if parts.path.startswith(("/Wellesley", "/play-frame/", "/player-preview/", "/game-asset/", "/download/")):
        return url
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "lang"]
    query.append(("lang", locale))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def localized_url_for(endpoint, **values):
    result = url_for(endpoint, **values)
    if endpoint.startswith(("public.", "auth.", "dashboard.", "admin.")) and endpoint not in {
        "public.profile_photo", "public.profile_cover", "public.health", "public.readiness"
    }:
        return with_locale(result)
    return result


def category_text(category, field="name"):
    # Only canonical built-in copy is localized. Admin-authored labels survive.
    aliases = {"team-games": "teamGames", "hybrid-movement": "hybrid", "warm-ups": "warmup", "esl-efl": "esl", "interactive-whiteboard": "iwb"}
    slug = category["slug"]
    key = "category." + aliases.get(slug, slug) + "." + field
    original = catalog("en").get(key, {}).get("value")
    return t(key) if category[field] == original else category[field]


def init_i18n(app):
    from . import config
    from .routes.api_play import player_session_blocked, portal_local_path

    def interface_request():
        endpoint = request.endpoint or ""
        if config.CLEAN_CONNECTOR_OPEN:
            from .routes.connector import asked_by_a_program
            if asked_by_a_program():
                return False
        return (not player_session_blocked(request.path, endpoint)
                and endpoint != "static" and not endpoint.startswith(("play_api.", "discovery.", "game_well."))
                and endpoint not in {"terminal_integration.staging_identity", "public.profile_photo", "public.profile_cover", "public.health", "public.readiness"}
                and not portal_local_path(request.path).startswith((
                    "/static/", "/avatars/", "/covers/", "/download/", "/game-thumb/",
                    "/player-preview/", "/health", "/api/library/", "/api/profile/", "/api/teacher-shares/",
                )))

    @app.before_request
    def resolve_language():
        g.cbg_locale = "en"
        if not interface_request():
            return
        chosen = normalize_locale(request.args.get("lang")) or normalize_locale(request.cookies.get(COOKIE))
        if not chosen:
            for language, quality in request.accept_languages:
                if quality > 0 and (chosen := normalize_locale(language)):
                    break
        g.cbg_locale = chosen or "en"

    @app.after_request
    def language_headers(response):
        if interface_request():
            response.headers["Content-Language"] = HTML_LANG[current_locale()]
            response.vary.add("Accept-Language")
            response.vary.add("Cookie")
            # Only a page the visitor opens remembers a language. The page script asks the server in English
            # (lang=en) in the background, for /api/ reads and for its form saves, and translates the answer itself;
            # remembering that put every visitor back in English at the next page (12 Dec 2026). Browsers mark a
            # background call with a Sec-Fetch-Mode other than "navigate"; /api/ never remembers, whatever the client.
            opened = request.headers.get("Sec-Fetch-Mode", "navigate") == "navigate"
            if (normalize_locale(request.args.get("lang")) and opened
                    and not portal_local_path(request.path).startswith("/api/")):
                response.set_cookie(COOKIE, current_locale(), max_age=31536000, secure=request.is_secure, httponly=True, samesite="Lax", path="/")
        return response

    app.jinja_env.globals.update(t=t, count_message=count_message, system_text=system_text, sentence_gap=sentence_gap, category_text=category_text, report_reason=report_reason, status_label=status_label, url_for=localized_url_for)
    app.jinja_env.filters["system_text"] = system_text
    app.jinja_env.filters["platform_message"] = platform_message

    @app.context_processor
    def translation_context():
        locale = current_locale()
        return {"locale": locale, "html_lang": HTML_LANG[locale], "language_names": LANGUAGE_NAMES,
                "language_query": [(k, v) for k, v in request.args.items(multi=True) if k != "lang" and (k != "token" or request.endpoint == "auth.reset_password")],
                "language_action": url_for("auth.login") if request.endpoint == "auth.verify_email" else request.path,
                "brand_emphasis": catalog(locale)["brand.slogan"]["emphasis"],
                "localized_main_site": "https://classboardgames.com/" + (locale + "/" if locale != "en" else "")}
