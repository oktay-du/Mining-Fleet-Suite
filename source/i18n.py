"""English source strings with per-user translations. Restart to change language."""

import json
from pathlib import Path

import fleet

LANGUAGES = {"en": "English", "de": "Deutsch", "tr": "Türkçe", "ar": "العربية"}


def language():
    try:
        code = fleet.read("desktop-ui.json", {}).get("language")
        return code if isinstance(code, str) and code in LANGUAGES else "en"
    except (AttributeError, ValueError, OSError):
        return "en"


def load(code):
    if code == "en" or code not in LANGUAGES:
        return {}
    return json.loads(
        Path(__file__).with_name(f"locale-{code}.json").read_text(encoding="utf-8")
    )


LANGUAGE = language()
MESSAGES = load(LANGUAGE)


def tr(text):
    return MESSAGES.get(text, text)
