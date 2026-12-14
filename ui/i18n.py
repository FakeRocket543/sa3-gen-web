"""Minimal JSON-file i18n for the SA3 template UI.

Locale files live in ui/locales/<lang>.json as flat key -> text maps.
Fallback chain: requested language -> en -> the key itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
FALLBACK_LANG = "en"
DEFAULT_LANG = "zh-Hant"

# Languages rendered right-to-left; the UI sets documentElement.dir from
# this set (see dir_for in sa3_template_ui.py boot/switch wiring).
RTL_LANGS = frozenset({"ar", "ur"})


def dir_for(lang: str | None = None) -> str:
    return "rtl" if (lang or _lang) in RTL_LANGS else "ltr"

_lang = DEFAULT_LANG
_cache: dict[str, dict] = {}


def available_languages() -> list[str]:
    if LOCALES_DIR.exists():
        langs = sorted(p.stem for p in LOCALES_DIR.glob("*.json"))
        if langs:
            return langs
    return [FALLBACK_LANG]


def language_names() -> dict[str, str]:
    """Display name per language code (self-named, not translated)."""
    return {
        "en": "English",
        "zh-Hant": "繁體中文",
        "hi": "हिन्दी",
        "es": "Español",
        "fr": "Français",
        "ar": "العربية",
        "bn": "বাংলা",
        "pt": "Português",
        "ru": "Русский",
        "ur": "اردو",
    }


def _load(lang: str) -> dict:
    if lang not in _cache:
        f = LOCALES_DIR / f"{lang}.json"
        try:
            _cache[lang] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        except Exception:
            _cache[lang] = {}
    return _cache[lang]


def set_language(lang: str) -> None:
    global _lang
    if lang in available_languages():
        _lang = lang


def get_language() -> str:
    return _lang


def t(key: str, lang: str | None = None, **kwargs) -> str:
    lang = lang or _lang
    text = _load(lang).get(key)
    if text is None and lang != FALLBACK_LANG:
        text = _load(FALLBACK_LANG).get(key)
    if text is None:
        text = key
    if kwargs:
        try:
            text = text.format(**kwargs)
        except Exception as exc:
            # Never leak raw {placeholders} to the UI: a missing/extra kwarg
            # at a call site is a bug, and the literal key is the clearest
            # signal (same convention as the unknown-key fallback above).
            print(f"WARNING: i18n key {key!r} format failed: {exc}", file=sys.stderr)
            return key
    elif "{" in text:
        # No kwargs supplied but the string has placeholders — also a caller
        # bug; same never-leak rule as above.
        print(f"WARNING: i18n key {key!r} has placeholders but no format args", file=sys.stderr)
        return key
    return text
