"""The production presentation catalog, for server-rendered navigation too."""
import json
from functools import lru_cache
from pathlib import Path
import re
from ..i18n import current_locale, plural_form


@lru_cache(maxsize=10)
def messages(locale):
    path = Path(__file__).parents[1] / "static/revival/locales" / (locale + ".json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if locale == "zh-TW":
        publication = Path(__file__).with_name("data") / "publication.zh-TW.json"
        catalog.update(json.loads(publication.read_text(encoding="utf-8")))
    lesson = catalog["Lesson"]
    return {
        key: (value.replace("[[lesson]]", lesson) if isinstance(value, str) else {
            form: phrase.replace("[[lesson]]", lesson) for form, phrase in value.items()
        })
        for key, value in catalog.items()
    }


def rt(key, **values):
    locale = current_locale()
    value = messages(locale).get(key, key)
    if isinstance(value, dict):
        value = value.get(plural_form(locale, values.get("count")), value["other"])
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), value)


def rt_forms(key):
    """A phrase's plural forms in the page's language, as JSON text, for a count only the browser knows.

    Templates escape it like any other text (templates never use |tojson), and the page reads it back with
    JSON.parse."""
    value = messages(current_locale()).get(key, key)
    return json.dumps(value if isinstance(value, dict) else {"other": value}, ensure_ascii=False)
