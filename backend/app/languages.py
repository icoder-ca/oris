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
    ("it", "Italian", "Italiano"),
    ("nl", "Dutch", "Nederlands"),
    ("pl", "Polish", "Polski"),
    ("uk", "Ukrainian", "Українська"),
    ("vi", "Vietnamese", "Tiếng Việt"),
    ("th", "Thai", "ไทย"),
    ("tl", "Tagalog", "Tagalog"),
    ("ms", "Malay", "Bahasa Melayu"),
    ("he", "Hebrew", "עברית"),
    ("el", "Greek", "Ελληνικά"),
    ("sv", "Swedish", "Svenska"),
    ("no", "Norwegian", "Norsk"),
    ("da", "Danish", "Dansk"),
    ("fi", "Finnish", "Suomi"),
    ("cs", "Czech", "Čeština"),
    ("sk", "Slovak", "Slovenčina"),
    ("hu", "Hungarian", "Magyar"),
    ("ro", "Romanian", "Română"),
    ("bg", "Bulgarian", "Български"),
    ("hr", "Croatian", "Hrvatski"),
    ("sr", "Serbian", "Српски"),
    ("sl", "Slovenian", "Slovenščina"),
    ("ca", "Catalan", "Català"),
    ("pa", "Punjabi", "ਪੰਜਾਬੀ"),
    ("gu", "Gujarati", "ગુજરાતી"),
    ("ta", "Tamil", "தமிழ்"),
    ("te", "Telugu", "తెలుగు"),
    ("mr", "Marathi", "मराठी"),
    ("ml", "Malayalam", "മലയാളം"),
    ("kn", "Kannada", "ಕನ್ನಡ"),
    ("sw", "Swahili", "Kiswahili"),
    ("kk", "Kazakh", "Қазақша"),
    ("lt", "Lithuanian", "Lietuvių"),
    ("lv", "Latvian", "Latviešu"),
    ("et", "Estonian", "Eesti"),
]

LANGUAGES: list[dict] = [
    {"id": code, "name": name, "native_name": native, "cloud": True}
    for code, name, native in _CATALOG
]
LANGUAGE_IDS: frozenset[str] = frozenset(code for code, _, _ in _CATALOG)
LANGUAGE_NAMES: dict[str, str] = {code: name for code, name, _ in _CATALOG}


def is_supported(code: str) -> bool:
    return code in LANGUAGE_IDS
