from __future__ import annotations

from fastapi import APIRouter, Depends

from ..deps import AppContext, get_ctx
from ..languages import LANGUAGES

router = APIRouter()


@router.get("/v1/config")
async def get_config(ctx: AppContext = Depends(get_ctx)) -> dict:
    s = ctx.settings
    return {
        "languages": LANGUAGES,
        "limits": {
            "welcome_seconds": s.welcome_seconds,
            "daily_seconds": s.daily_seconds,
            "plan_seconds": s.plan_seconds,
            "trip_seconds": s.trip_seconds,
        },
        "min_app_version": s.min_app_version,
        # Songs mode: lyrics with a line-for-line translation
        "songs": s.songs_enabled and ctx.lyrics is not None,
        # v1.1: `available` = what `start.engine` may name on this server
        "engines": {"default": ctx.engines.default, "available": ctx.engines.available()},
        # v1.1: true only when a language model / a capable engine is configured
        "features": {
            "refine": ctx.llm is not None,
            "clarify": ctx.llm is not None,
            "auto_target": ctx.engines.auto_target,
        },
    }
