from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .. import errors
from ..appstore import (
    AppStoreError,
    AppStoreUnavailable,
    update_from_notification,
    update_from_transaction,
)
from ..deps import AppContext, Principal, current_principal, get_ctx, plan_and_usage
from ..models import TransactionUpdate
from ..store.base import TX_DUPLICATE

log = logging.getLogger("oris.appstore")
router = APIRouter()

MAX_JWS = 32 * 1024
MAX_RESTORE = 50


class VerifyBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    signed_transaction: str = Field(min_length=1, max_length=MAX_JWS)


class RestoreBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    signed_transactions: list[str] = Field(default_factory=list, max_length=MAX_RESTORE)


class NotificationBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    signedPayload: str = Field(min_length=1, max_length=256 * 1024)


async def _verified_update(ctx: AppContext, signed_transaction: str) -> TransactionUpdate:
    """Signed transaction -> entitlement update. Raises ApiError."""
    try:
        info = await run_in_threadpool(ctx.appstore.verify_transaction, signed_transaction)
        return update_from_transaction(info, ctx.settings.product_plans)
    except AppStoreUnavailable:
        raise errors.unavailable(
            "Purchases cannot be verified right now.", "appstore_unavailable"
        ) from None
    except AppStoreError as exc:
        log.info("transaction rejected", extra={"reason": exc.code})
        raise errors.bad_request("The transaction could not be verified.", "invalid_transaction") from None


@router.post("/v1/subscriptions/verify")
async def verify(
    body: VerifyBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    update = await _verified_update(ctx, body.signed_transaction)
    await ctx.store.apply_transaction(update, user_id=principal.user.id)
    plan, usage = await plan_and_usage(ctx, principal)
    return {"plan": plan, "usage": usage}


@router.post("/v1/subscriptions/restore")
async def restore(
    body: RestoreBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    applied = 0
    for signed in body.signed_transactions:
        if not signed or len(signed) > MAX_JWS:
            continue
        try:
            update = await _verified_update(ctx, signed)
        except errors.ApiError as exc:
            if exc.status == 503:
                raise
            continue  # one bad transaction must not block the others
        await ctx.store.apply_transaction(update, user_id=principal.user.id)
        applied += 1
    if body.signed_transactions and applied == 0:
        raise errors.bad_request("None of the transactions could be verified.", "invalid_transaction")
    plan, usage = await plan_and_usage(ctx, principal)
    return {"plan": plan, "usage": usage}


@router.post("/v1/app-store/notifications")
async def notifications(body: NotificationBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """App Store Server Notifications V2. No user auth: trust comes from the signature."""
    try:
        note = await run_in_threadpool(ctx.appstore.verify_notification, body.signedPayload)
        update = update_from_notification(note, ctx.settings.product_plans, ctx.store.now())
    except AppStoreUnavailable:
        # 503 makes Apple retry later instead of dropping the notification.
        raise errors.unavailable(
            "Notifications cannot be verified right now.", "appstore_unavailable"
        ) from None
    except AppStoreError as exc:
        log.warning("notification rejected", extra={"reason": exc.code})
        raise errors.bad_request("The notification could not be verified.", "invalid_notification") from None

    if update is None:
        fresh = await ctx.store.record_notification(note.meta)
        status = "ignored" if fresh else TX_DUPLICATE
    else:
        status = await ctx.store.apply_transaction(update, notification=note.meta)
    log.info(
        "notification handled",
        extra={"notification_type": note.type, "subtype": note.subtype, "result": status},
    )
    return {"ok": True}
