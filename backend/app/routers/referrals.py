from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx, rate_limit, usage_view
from ..store import base as store_base

router = APIRouter()


class ClaimBody(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=32)


@router.post("/v1/referrals/claim", dependencies=[Depends(rate_limit("referral"))])
async def claim(
    body: ClaimBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    if ctx.settings.referral_require_signed_in and principal.user.is_anonymous:
        raise errors.forbidden("Sign in to claim a referral code.", "sign_in_required")
    status = await ctx.store.claim_referral(principal.user.id, principal.install_hash, body.code)
    if status == store_base.CLAIM_INVALID_CODE:
        raise errors.not_found("That referral code does not exist.", "invalid_code")
    if status == store_base.CLAIM_OWN_CODE:
        raise errors.bad_request("You cannot claim your own code.", "own_code")
    if status == store_base.CLAIM_ALREADY:
        raise errors.conflict("A referral code was already claimed here.", "already_claimed")
    if status == store_base.CLAIM_WINDOW_CLOSED:
        raise errors.forbidden(
            "Referral codes can only be claimed in the first 14 days.", "claim_window_closed"
        )
    balance = await ctx.store.get_balance(principal.user.id, principal.install_hash)
    return {"bonus_seconds": ctx.settings.referral_bonus_seconds, "usage": usage_view(balance)}
