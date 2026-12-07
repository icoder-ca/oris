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
        "engines": {"default": ctx.engines.default},
    }
