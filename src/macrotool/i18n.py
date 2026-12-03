"""Bilingual UI strings loaded from JSON catalogs.

English is the source language: every visible string is written in English in
the code and passed through :func:`tr`. The catalog for each language lives in
``macrotool/locales/<code>.json``. A missing entry falls back to the English
catalog and then to the source text, so a partial translation degrades to
English instead of raising.

The language is process-wide. ``QUICKINPUT_MACRO_LANG`` overrides it at startup
(useful for tests) and the window stores the user's choice through
:func:`apply_settings_language`.
"""

from __future__ import annotations

import json
import os
import sys
import weakref
from importlib import resources

DEFAULT_LANGUAGE = "zh"
SOURCE_LANGUAGE = "en"
ENV_VAR = "QUICKINPUT_MACRO_LANG"
LANGUAGE_ORDER = ("zh", "en")

_catalogs: dict[str, dict] = {}


def _empty_catalog(code: str) -> dict:
    return {
        "meta": {"code": code, "name": code},
        "ui": {},
        "errors": {},
        "error_prefixes": {},
    }


def _load_catalog(code: str) -> dict:
    """Read one catalog, cached. A broken file never takes the UI down."""
    cached = _catalogs.get(code)
    if cached is not None:
        return cached
    try:
        raw = resources.files("macrotool.locales").joinpath(f"{code}.json").read_text("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("a catalog must be a JSON object")
    except (OSError, ValueError) as e:
        print(f"[i18n] can't load {code}.json: {e}", file=sys.stderr)
        data = _empty_catalog(code)
    for section in ("ui", "errors", "error_prefixes"):
        if not isinstance(data.get(section), dict):
            data[section] = {}
    if not isinstance(data.get("meta"), dict):
        data["meta"] = {"code": code, "name": code}
    _catalogs[code] = data
    return data


def _discover_codes() -> tuple[str, ...]:
    """Known catalog codes, with the configured order first."""
    try:
        names = {p.name for p in resources.files("macrotool.locales").iterdir() if p.name.endswith(".json")}
    except (OSError, ModuleNotFoundError):
        names = set()
    found = [code for code in LANGUAGE_ORDER if f"{code}.json" in names]
    found.extend(sorted(name[:-5] for name in names if name[:-5] not in found))
    return tuple(found) or LANGUAGE_ORDER


def _build_languages() -> dict[str, str]:
    return {code: str(_load_catalog(code)["meta"].get("name") or code) for code in _discover_codes()}


#: code -> display name, taken from each catalog's ``meta.name``.
LANGUAGES: dict[str, str] = _build_languages()


def reload_catalogs():
    """Re-read the JSON files, e.g. after editing a translation."""
    _catalogs.clear()
    LANGUAGES.clear()
    LANGUAGES.update(_build_languages())


class _Language:
    def __init__(self):
        self.code = _initial_language()
        self._listeners: list[weakref.WeakMethod] = []

    def set(self, code: str):
        code = normalize_language(code)
        if code == self.code:
            return
        self.code = code
        self._notify()

    def subscribe(self, callback):
        try:
            ref = weakref.WeakMethod(callback)
        except TypeError:
            ref = weakref.ref(callback)
        self._listeners.append(ref)

    def _notify(self):
        alive = []
        for ref in self._listeners:
            callback = ref()
            if callback is not None:
                alive.append(ref)
                callback(self.code)
        self._listeners = alive


def normalize_language(code: str | None) -> str:
    code = (code or "").strip().lower().replace("_", "-")
    if not code:
        return DEFAULT_LANGUAGE
    for known in LANGUAGES:
        if code == known or code.startswith(known + "-"):
            return known
    return DEFAULT_LANGUAGE


def _initial_language() -> str:
    env = os.environ.get(ENV_VAR, "")
    return normalize_language(env) if env else DEFAULT_LANGUAGE


_state = _Language()


def current_language() -> str:
    return _state.code


def set_language(code: str):
    """Switch language and notify every subscribed window."""
    _state.set(code)


def subscribe(callback):
    """Register ``callback(language)`` to run after a language change."""
    _state.subscribe(callback)


def apply_settings_language(settings):
    """Adopt a stored language choice when one exists.

    An explicitly stored choice wins over the environment; without one the
    startup default (Chinese, or ``QUICKINPUT_MACRO_LANG``) stays in effect.
    """
    try:
        stored = settings.value("ui/language", None)
    except Exception:
        stored = None
    if stored:
        _state.set(str(stored))


def tr_error(message: str) -> str:
    """Translate a core validation message using the active catalog."""
    catalog = _load_catalog(_state.code)
    errors = catalog["errors"]
    translated = errors.get(message)
    if translated is not None:
        return translated
    if message.startswith("unknown step kind: "):
        template = errors.get("unknown step kind: {kind}")
        if template:
            return template.format(kind=message.split(": ", 1)[1])
    for prefix, template in catalog["error_prefixes"].items():
        if message.startswith(prefix):
            rest = message[len(prefix) :]
            try:
                return template.format(value=rest, rest=rest)
            except (KeyError, IndexError, ValueError):
                return template
    return message


def tr(text: str, **values) -> str:
    """Translate ``text``, then format it when values are supplied."""
    translated = _load_catalog(_state.code)["ui"].get(text)
    if translated is None:
        translated = _load_catalog(SOURCE_LANGUAGE)["ui"].get(text, text)
    if values:
        try:
            return translated.format(**values)
        except (KeyError, IndexError, ValueError):
            return translated
    return translated
