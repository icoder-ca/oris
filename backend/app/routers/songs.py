"""POST /v1/songs/lyrics: a song's lyrics, translated line for line.

A song costs listening time once per person, per target language, per UTC
day: min(its length or 240 s, 600 s). Nothing is charged when the song is
unknown or could not be translated.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx, rate_limit, usage_view
from ..languages import is_supported
from ..llm import LLMError
from ..lyrics import Lyrics, SongBook, translate
from ..metering import limit_code

log = logging.getLogger("oris.songs")

router = APIRouter()

DEFAULT_SONG_SECONDS = 240
MAX_SONG_SECONDS = 600


class LyricsBody(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    artist: str = Field(min_length=1, max_length=200)
    album: Optional[str] = Field(default=None, max_length=200)
    duration_seconds: Optional[float] = Field(default=None, ge=0, le=24 * 3600)
    target: str

    @field_validator("target")
    @classmethod
    def _language(cls, value: str) -> str:
        if not is_supported(value):
            raise ValueError("is not a supported language")
        return value


def _view(lyrics: Optional[Lyrics], body: LyricsBody, charged: int, usage: dict) -> dict:
    if lyrics is None:
        return {
            "found": False, "synced": False, "title": body.title, "artist": body.artist,
            "source_language": None, "lines": [], "charged_seconds": 0, "usage": usage,
        }
    return {
        "found": True,
        "synced": lyrics.synced,
        "title": lyrics.title or body.title,
        "artist": lyrics.artist or body.artist,
        "source_language": lyrics.source_language,
        "lines": [{"at": l.at, "text": l.text, "translation": l.translation} for l in lyrics.lines],
        "charged_seconds": charged,
        "usage": usage,
    }


@router.post("/v1/songs/lyrics", dependencies=[Depends(rate_limit("songs"))])
async def post_lyrics(
    body: LyricsBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    if not ctx.settings.songs_enabled or ctx.lyrics is None:
        raise errors.not_found("Songs aren’t available.", "songs_disabled")
    if principal.user.is_anonymous:
        raise errors.forbidden("Sign in to translate songs.", "sign_in_required")

    user_id, install_hash = principal.user.id, principal.install_hash
    balance = await ctx.store.get_balance(user_id, install_hash)
    if balance.remaining <= 0:
        raise errors.ApiError(402, limit_code(balance), "You’re out of minutes.")

    book: SongBook = ctx.songs
    key = book.key(body.title, body.artist, body.target)
    lyrics = book.get(key)
    if lyrics is None:
        duration = round(body.duration_seconds) if body.duration_seconds else None
        lyrics = await ctx.lyrics.find(body.title, body.artist, body.album, duration)
        if lyrics is None:
            return _view(None, body, 0, usage_view(balance))
        if ctx.llm is not None:
            try:
                lyrics = await translate(ctx.llm, lyrics, body.target, ctx.settings.songs_timeout_seconds)
                book.put(key, lyrics)  # only finished work is remembered
            except LLMError as exc:
                log.warning("songs: translation failed", extra={"error": str(exc)[:80]})

    # Only a song that came back translated costs time.
    if not any(line.translation for line in lyrics.lines):
        return _view(lyrics, body, 0, usage_view(balance))

    seconds = min(round(body.duration_seconds) if body.duration_seconds else DEFAULT_SONG_SECONDS, MAX_SONG_SECONDS)
    song = hashlib.sha256("\x1f".join(key[:2]).encode()).hexdigest()[:20]
    day = ctx.store.now().strftime("%Y%m%d")
    result = await ctx.store.debit(
        user_id, install_hash, seconds, f"song:{user_id}:{song}:{body.target}:{day}"
    )
    fresh = await ctx.store.get_balance(user_id, install_hash)
    return _view(lyrics, body, 0 if result.replayed else result.debited, usage_view(fresh))
