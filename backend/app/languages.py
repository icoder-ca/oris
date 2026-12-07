"""Language catalog served by /v1/config and checked at `start`."""

from __future__ import annotations

# (id, English name, native name). `cloud: true` = interpretable by the cloud engine.
_CATALOG = [
    ("en", "English", "English"),
    ("ar", "Arabic", "العربية"),
    ("ur", "Urdu", "اردو"),
    ("es", "Spanish", "Español"),
    ("fr", "French", "Français"),
    ("zh", "Chinese", "中文"),
    ("yue", "Cantonese", "廣東話"),
    ("hi", "Hindi", "हिन्दी"),
    ("tr", "Turkish", "Türkçe"),
    ("de", "German", "Deutsch"),
    ("pt", "Portuguese", "Português"),
    ("ja", "Japanese", "日本語"),
    ("ko", "Korean", "한국어"),
    ("id", "Indonesian", "Bahasa Indonesia"),
    ("bn", "Bengali", "বাংলা"),
    ("fa", "Persian", "فارسی"),
    ("ru", "Russian", "Русский"),
    ("az", "Azerbaijani", "Azərbaycanca"),
    ("af", "Afrikaans", "Afrikaans"),
]

LANGUAGES: list[dict] = [
    {"id": code, "name": name, "native_name": native, "cloud": True}
    for code, name, native in _CATALOG
]
LANGUAGE_IDS: frozenset[str] = frozenset(code for code, _, _ in _CATALOG)
LANGUAGE_NAMES: dict[str, str] = {code: name for code, name, _ in _CATALOG}


def is_supported(code: str) -> bool:
    return code in LANGUAGE_IDS
