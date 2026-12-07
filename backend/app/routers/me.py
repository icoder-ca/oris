from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from ..deps import (
    AppContext,
    Principal,
    clarify_free_remaining,
    current_principal,
    get_ctx,
    plan_view,
    usage_view,
)

router = APIRouter()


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


@router.delete("/v1/me", status_code=204)
async def delete_me(
    principal: Principal = Depends(current_principal), ctx: AppContext = Depends(get_ctx)
) -> Response:
    await ctx.store.delete_user(principal.user.id)
    return Response(status_code=204)
