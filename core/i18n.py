"""The catalogue is shared by the server, template and browser."""
import json
from pathlib import Path

CATALOGUE = json.loads((Path(__file__).resolve().parents[1] / "locales.json").read_text(encoding="utf-8"))
LOCALE_COOKIE = "weather_locale"


def language_tag(value):
    if not isinstance(value, str):
        return None
    language = value.casefold().split("-", 1)[0]
    return {"zh": "zh-CN", "en": "en"}.get(language)


def choose_locale(query, saved, preferences):
    """An explicit selection wins; then saved choice, then browser languages."""
    for value in [query, saved, *preferences]:
        tag = language_tag(value)
        if tag:
            return tag
    return "en"


def tr(locale, key, **values):
    text = CATALOGUE[locale][key]
    return text.format(**values) if values else text
