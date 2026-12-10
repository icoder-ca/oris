"""Songs mode: find a song's lyrics, translate them line for line.

The lyrics source sits behind `LyricsProvider` so it can be swapped (a
licensed catalogue later) or switched off (LYRICS_PROVIDER=none). LRCLIB is
a free community database; it gives no licence to the lyrics themselves.

Nothing here logs lyrics or translations.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Protocol

import httpx

from .config import Settings
from .languages import LANGUAGE_NAMES
from .llm import LLM, LLMError

log = logging.getLogger("oris.lyrics")

MAX_LINES = 200
MAX_LINE_CHARS = 300
CACHE_SIZE = 500
LRCLIB_URL = "https://lrclib.net"


@dataclass(frozen=True)
class LyricLine:
    at: Optional[float]  # seconds from the start; None when the lyrics are not synced
    text: str
    translation: Optional[str] = None


@dataclass(frozen=True)
class Lyrics:
    title: str
    artist: str
    synced: bool
    lines: tuple[LyricLine, ...]
    source_language: Optional[str] = None
    translated: bool = False  # a model call succeeded (even if nothing needed translating)


class LyricsProvider(Protocol):
    name: str

    async def find(
        self, title: str, artist: str, album: Optional[str], duration_seconds: Optional[int]
    ) -> Optional[Lyrics]:
        """The song's lyrics, or None when it is unknown. Never raises."""

    async def aclose(self) -> None: ...


# ------------------------------------------------------------------- parsing

_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text: str) -> list[LyricLine]:
    """`[mm:ss.xx] words` lines, in time order. Lines without a time tag
    (headers such as [ar:...]) and empty lines are dropped."""
    out: list[LyricLine] = []
    for raw in text.splitlines():
        tags = list(_TAG.finditer(raw))
        if not tags:
            continue
        words = _TAG.sub("", raw).strip()[:MAX_LINE_CHARS]
        if not words:
            continue
        for tag in tags:  # one line of words may carry several times
            fraction = tag.group(3) or ""
            seconds = int(tag.group(1)) * 60 + int(tag.group(2))
            if fraction:
                seconds += int(fraction) / (10 ** len(fraction))
            out.append(LyricLine(round(float(seconds), 2), words))
    out.sort(key=lambda line: line.at or 0.0)
    return out[:MAX_LINES]


def parse_plain(text: str) -> list[LyricLine]:
    lines = [raw.strip()[:MAX_LINE_CHARS] for raw in text.splitlines()]
    return [LyricLine(None, line) for line in lines if line][:MAX_LINES]


def from_record(record: Any) -> Optional[Lyrics]:
    """One LRCLIB record -> Lyrics, preferring the synced text."""
    if not isinstance(record, dict) or record.get("instrumental"):
        return None
    title = str(record.get("trackName") or record.get("name") or "")
    artist = str(record.get("artistName") or "")
    synced = record.get("syncedLyrics")
    if isinstance(synced, str):
        lines = parse_lrc(synced)
        if lines:
            return Lyrics(title, artist, True, tuple(lines))
    plain = record.get("plainLyrics")
    if isinstance(plain, str):
        lines = parse_plain(plain)
        if lines:
            return Lyrics(title, artist, False, tuple(lines))
    return None


# ------------------------------------------------------------------ providers


class LRCLibLyrics:
    name = "lrclib"

    def __init__(
        self, url: str = LRCLIB_URL, *, timeout: float = 8.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=url, timeout=timeout, transport=transport,
            headers={"User-Agent": "Oris", "Accept": "application/json"},
        )

    async def find(
        self, title: str, artist: str, album: Optional[str], duration_seconds: Optional[int]
    ) -> Optional[Lyrics]:
        try:
            params: dict[str, Any] = {"track_name": title, "artist_name": artist}
            if album:
                params["album_name"] = album
            if duration_seconds:
                params["duration"] = duration_seconds
            resp = await self._client.get("/api/get", params=params)
            if resp.status_code == 200:
                found = from_record(resp.json())
                if found is not None and found.synced:
                    return found
            else:
                found = None
            resp = await self._client.get(
                "/api/search", params={"track_name": title, "artist_name": artist}
            )
            if resp.status_code != 200:
                return found
            records = resp.json()
            if not isinstance(records, list):
                return found
            candidates = [c for c in (from_record(r) for r in records[:10]) if c is not None]
            best = next((c for c in candidates if c.synced), None)
            return best or found or (candidates[0] if candidates else None)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("lyrics: lookup failed", extra={"error": type(exc).__name__})
            return None

    async def aclose(self) -> None:
        await self._client.aclose()


class FakeLyrics:
    """For tests and local demos: songs keyed by (title, artist), lower case."""

    name = "fake"

    def __init__(self, songs: Optional[dict[tuple[str, str], Lyrics]] = None) -> None:
        self.songs = dict(songs or {})
        self.calls = 0

    def add(self, title: str, artist: str, lrc: Optional[str] = None, plain: Optional[str] = None) -> None:
        found = from_record({"trackName": title, "artistName": artist, "syncedLyrics": lrc, "plainLyrics": plain})
        assert found is not None
        self.songs[(title.lower(), artist.lower())] = found

    async def find(
        self, title: str, artist: str, album: Optional[str], duration_seconds: Optional[int]
    ) -> Optional[Lyrics]:
        self.calls += 1
        return self.songs.get((title.lower(), artist.lower()))

    async def aclose(self) -> None:
        return None


def build_lyrics(settings: Settings) -> Optional[LyricsProvider]:
    if not settings.songs_enabled or settings.lyrics_provider == "none":
        return None
    return LRCLibLyrics()


# ---------------------------------------------------------------- translation

SYSTEM = (
    "You translate song lyrics for a listener following along. You get JSON: "
    '{"target": language, "lyrics": [line, ...]}. Reply with JSON only: '
    '{"language": the ISO 639-1 code of the language the lyrics are mostly in, '
    '"translations": [one string per input line, same order, same count]}. '
    "Translate each line naturally and faithfully into the target language, keeping "
    "its tone; do not merge, split, explain or censor lines. A line already in the "
    "target language is returned unchanged. If the whole song is already in the "
    'target language, reply {"language": code, "translations": []}.'
)


def _unfence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text


async def translate(llm: LLM, lyrics: Lyrics, target: str, timeout: float) -> Lyrics:
    """Lyrics with `translation` filled in. Raises LLMError."""
    request = json.dumps(
        {"target": LANGUAGE_NAMES.get(target, target), "lyrics": [line.text for line in lyrics.lines]},
        ensure_ascii=False,
    )
    raw = await llm.complete(SYSTEM, request, max_tokens=12000, timeout=timeout)
    try:
        answer = json.loads(_unfence(raw))
    except ValueError:
        raise LLMError("lyrics: the answer is not JSON") from None
    if not isinstance(answer, dict) or not isinstance(answer.get("translations"), list):
        raise LLMError("lyrics: the answer has the wrong shape")
    language = answer.get("language")
    language = language.lower()[:8] if isinstance(language, str) and language else None
    translations = answer["translations"]
    if not translations and language is not None and language.split("-")[0] == target.split("-")[0]:
        return replace(lyrics, source_language=language, translated=True)
    if len(translations) != len(lyrics.lines) or not all(isinstance(t, str) for t in translations):
        raise LLMError("lyrics: the line count does not match")
    lines = tuple(
        replace(line, translation=t.strip()[:MAX_LINE_CHARS] or None)
        for line, t in zip(lyrics.lines, translations)
    )
    return replace(lyrics, lines=lines, source_language=language, translated=True)


# ----------------------------------------------------------------------- cache


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class SongBook:
    """Finished, translated songs kept in memory so a repeat costs nothing."""

    size: int = CACHE_SIZE
    _songs: "OrderedDict[tuple[str, str, str], Lyrics]" = field(default_factory=OrderedDict)

    @staticmethod
    def key(title: str, artist: str, target: str) -> tuple[str, str, str]:
        return (normalise(title), normalise(artist), target)

    def get(self, key: tuple[str, str, str]) -> Optional[Lyrics]:
        found = self._songs.get(key)
        if found is not None:
            self._songs.move_to_end(key)
        return found

    def put(self, key: tuple[str, str, str], lyrics: Lyrics) -> None:
        self._songs[key] = lyrics
        self._songs.move_to_end(key)
        while len(self._songs) > self.size:
            self._songs.popitem(last=False)
