"""Strict colour values; custom themes never accept CSS or remote resources."""
from ..i18n import t
import json
import re

THEME_DEFAULTS = {"background": "#101d35", "accent": "#67c9c2",
                  "card": "#182a46", "text": "#f2f6ff"}
THEME_LABELS = {"background": "Background", "accent": "Accent and buttons",
                "card": "Cards", "text": "Text"}
THEME_PRESETS = ("#18324a", "#467c72", "#8064aa", "#c56849", "#ddae57")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def read_theme(raw):
    try:
        values = json.loads(raw or "{}")
    except (TypeError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    return {key: values[key].lower() if isinstance(values.get(key), str) and HEX.fullmatch(values[key]) else default
            for key, default in THEME_DEFAULTS.items()}


def theme_from_form(form, existing):
    values = dict(existing)
    for key in THEME_DEFAULTS:
        raw = form.get("theme_" + key, values[key]).strip()
        if not HEX.fullmatch(raw):
            raise ValueError(t('val.theme.hexField', field=(THEME_LABELS[key].lower())))
        values[key] = raw.lower()
    return values


def luminance(colour):
    channels = [int(colour[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))


def contrast(a, b):
    bright, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (bright + .05) / (dark + .05)


def button_text(colour):
    return "#000000" if contrast(colour, "#000000") >= contrast(colour, "#ffffff") else "#ffffff"


def theme_style(theme):
    # Validate even caller-supplied dictionaries before producing CSS.
    theme = read_theme(json.dumps(theme))
    values = {**theme, "background-secondary": theme["card"], "button": theme["accent"],
              "button-text": button_text(theme["accent"])}
    return ";".join(f"--profile-{key}:{value}" for key, value in values.items())
