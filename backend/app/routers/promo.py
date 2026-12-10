"""POST /v1/promo/redeem: a code set by hand in promo_codes, redeemed once
per person. What it gives is whatever its row says: bonus time, a plan for a
number of days, or both."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx, plan_and_usage, rate_limit
from ..models import iso
from ..store import base as store_base

router = APIRouter()


class RedeemBody(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=40)


@router.post("/v1/promo/redeem", dependencies=[Depends(rate_limit("promo"))])
async def redeem(
    body: RedeemBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    # A code belongs to a person, not to a throwaway install.
    if principal.user.is_anonymous:
        raise errors.forbidden("Sign in to use a promo code.", "sign_in_required")
    result = await ctx.store.redeem_promo(principal.user.id, principal.install_hash, body.code)
    if result.status == store_base.PROMO_INVALID:
        raise errors.not_found("That code isn’t valid.", "invalid_code")
    if result.status == store_base.PROMO_EXPIRED:
        raise errors.forbidden("That code has expired.", "code_expired")
    if result.status == store_base.PROMO_USED_UP:
        raise errors.forbidden("That code has been used up.", "code_used_up")
    if result.status == store_base.PROMO_ALREADY:
        raise errors.conflict("You’ve already used that code.", "already_redeemed")
    plan, usage = await plan_and_usage(ctx, principal)
    return {
        "bonus_seconds": result.bonus_seconds,
        "plan": result.plan,
        "plan_days": result.plan_days,
        "plan_expires_at": iso(result.plan_expires_at) if result.plan_expires_at else None,
        "current_plan": plan,
        "usage": usage,
    }
