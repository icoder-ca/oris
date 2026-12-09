from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from ..apple_server import UNVERIFIED
from ..deps import (
    AppContext,
    Principal,
    clarify_free_remaining,
    current_principal,
    get_ctx,
    plan_view,
    usage_view,
)
from ..models import hash_subject

log = logging.getLogger("oris.me")
router = APIRouter()


class DeviceCheckBody(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    device_token: str = Field(min_length=1, max_length=16384)


class DeleteBody(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    reason: Optional[
        Literal["not_needed", "accuracy", "price", "minutes", "languages", "other_app", "privacy", "other"]
    ] = None
    comment: Optional[str] = Field(default=None, max_length=1000)


async def needs_device_check(ctx: AppContext, principal: Principal) -> bool:
    if ctx.apple_server is None or principal.user.is_anonymous:
        return False
    return await ctx.store.install_access(principal.install_hash) in (None, UNVERIFIED)


@router.get("/v1/me")
async def get_me(
    principal: Principal = Depends(current_principal), ctx: AppContext = Depends(get_ctx)
) -> dict:
    balance = await ctx.store.get_balance(principal.user.id, principal.install_hash)
    entitlements = await ctx.store.list_entitlements(principal.user.id)
    referral = await ctx.store.referral_summary(principal.user.id, principal.install_hash)
    return {
        "user": principal.user.public(),
        "plan": plan_view(balance, entitlements, ctx.store.now()),
        "usage": usage_view(balance),
        # the app answers this with POST /v1/me/device
        "needs_device_check": await needs_device_check(ctx, principal),
        "referral": {
            "code": referral.code,
            "claimed": referral.claimed,
            "bonus_seconds_each": ctx.settings.referral_bonus_seconds,
            "can_claim": referral.can_claim
            and not (ctx.settings.referral_require_signed_in and principal.user.is_anonymous),
        },
        # v1.1: free "tap to clarify" uses left; null on a paid plan
        "clarify_free_remaining": await clarify_free_remaining(ctx, principal, balance),
    }


@router.post("/v1/me/device")
async def check_device(
    body: DeviceCheckBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    """A second chance for an install that signed in without a usable device token."""
    if ctx.apple_server is not None and principal.user.apple_sub:
        await ctx.apple_server.settle_install(
            ctx.store, principal.install_hash, hash_subject(principal.user.apple_sub), body.device_token
        )
    balance = await ctx.store.get_balance(principal.user.id, principal.install_hash)
    return {"usage": usage_view(balance)}


async def _delete(ctx: AppContext, principal: Principal, body: DeleteBody) -> Response:
    user = principal.user
    apple_refresh = await ctx.store.apple_token(user.id) if ctx.apple_server is not None else None
    if body.reason or body.comment:
        balance = await ctx.store.get_balance(user.id, principal.install_hash)
        age = max(0, (ctx.store.now() - user.created_at).days)
        await ctx.store.add_deletion_reason(body.reason, body.comment or None, balance.plan, age)
    await ctx.store.delete_user(user.id)
    if ctx.apple_server is not None and apple_refresh:
        if not await ctx.apple_server.revoke(apple_refresh):
            log.warning("apple revoke failed after account deletion")
    return Response(status_code=204)


@router.post("/v1/me/delete", status_code=204)
async def delete_me_with_reason(
    body: DeleteBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    return await _delete(ctx, principal, body)


@router.delete("/v1/me", status_code=204)
async def delete_me(
    principal: Principal = Depends(current_principal), ctx: AppContext = Depends(get_ctx)
) -> Response:
    return await _delete(ctx, principal, DeleteBody())
