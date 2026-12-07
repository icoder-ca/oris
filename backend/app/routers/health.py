from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import __version__
from ..deps import AppContext, get_ctx

router = APIRouter()


@router.get("/healthz")
async def healthz(ctx: AppContext = Depends(get_ctx)) -> dict:
    return {"ok": True, "version": __version__, "engine": ctx.engines.default}
