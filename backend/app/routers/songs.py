"""POST /v1/songs/lyrics: a song's lyrics, translated line for line.

Songs never cost listening time. Paid plans get the language model's
translation, up to SONGS_PER_DAY new songs a day; everyone else (and a paid
user past that) gets the lyrics alone, which the app translates on the iPhone.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx, rate_limit, usage_view
from ..languages import is_supported
from ..llm import LLMError
from ..lyrics import Lyrics, SongBook, translate

log = logging.getLogger("oris.songs")

router = APIRouter()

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


def _view(lyrics: Optional[Lyrics], body: LyricsBody, usage: dict) -> dict:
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
        "charged_seconds": 0,  # songs are free; kept for v1 clients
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

    user_id = principal.user.id
    balance = await ctx.store.get_balance(user_id, principal.install_hash)
    usage = usage_view(balance)

    book: SongBook = ctx.songs
    key = book.key(body.title, body.artist, body.target)
    lyrics = book.get(key) if balance.paid else None
    if lyrics is not None:
        return _view(lyrics, body, usage)

    duration = round(body.duration_seconds) if body.duration_seconds else None
    lyrics = await ctx.lyrics.find(body.title, body.artist, body.album, duration)
    if lyrics is None:
        return _view(None, body, usage)
    if balance.paid and ctx.llm is not None and ctx.limiters["song_translations"].allow(user_id):
        try:
            lyrics = await translate(ctx.llm, lyrics, body.target, ctx.settings.songs_timeout_seconds)
            book.put(key, lyrics)  # only finished work is remembered
        except LLMError as exc:
            log.warning("songs: translation failed", extra={"error": str(exc)[:80]})
    return _view(lyrics, body, usage)
