"""POST /v1/clarify: "tap to clarify" (PROTOCOL.md, v1.1).

Order of checks: auth, body shape (400), language model configured (503),
then the plan: paid plans are rate limited per user per hour (429); free
users have a fixed allowance per user and per install (402 when it is used
up). A free use is only spent once the model has answered, so a failure of
ours never costs the user one.

Nothing here logs the submitted text or the answer.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import errors
from ..clarify import ACTIONS, MAX_CONTEXT, MAX_INPUT_CHARS, clarify
from ..deps import AppContext, Principal, current_principal, get_ctx
from ..languages import is_supported
from ..llm import LLMError

log = logging.getLogger("oris.clarify")

router = APIRouter()


class ContextLine(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str = Field(max_length=MAX_INPUT_CHARS)
    translation: str = Field(max_length=MAX_INPUT_CHARS)


class ClarifyBody(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    action: str
    source: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    translation: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    from_lang: str = Field(alias="from")
    to_lang: str = Field(alias="to")
    context: Optional[list[ContextLine]] = Field(default=None, max_length=MAX_CONTEXT)

    @field_validator("action")
    @classmethod
    def _action(cls, value: str) -> str:
        if value not in ACTIONS:
            raise ValueError("must be nuance, polite, casual or simpler")
        return value

    @field_validator("source", "translation")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("is empty")
        return value

    @field_validator("from_lang", "to_lang")
    @classmethod
    def _language(cls, value: str) -> str:
        if not is_supported(value):
            raise ValueError("is not a supported language")
        return value


@router.post("/v1/clarify")
async def post_clarify(
    body: ClarifyBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    if ctx.llm is None:
        raise errors.unavailable("Clarify is not available on this server.")

    user_id, install_hash = principal.user.id, principal.install_hash
    balance = await ctx.store.get_balance(user_id, install_hash)
    if ctx.settings.require_sign_in and principal.user.is_anonymous and not balance.paid:
        raise errors.forbidden("Sign in to use Oris.", "sign_in_required")
    if balance.paid:
        limiter = ctx.limiters.get("clarify")
        if limiter is not None and not limiter.allow(user_id):
            raise errors.rate_limited("You have reached this hour's clarify limit.", retry_after=600)
    elif await ctx.store.clarify_free_remaining(user_id, install_hash) <= 0:
        raise errors.premium_required("You have used your free clarifications.")

    context = [(line.source, line.translation) for line in body.context or []]
    try:
        text, note = await clarify(
            ctx.llm,
            body.action,
            body.source,
            body.translation,
            body.from_lang,
            body.to_lang,
            context,
            ctx.settings.clarify_timeout_seconds,
        )
    except LLMError as exc:
        log.warning("clarify: model failed", extra={"action": body.action, "error": str(exc)[:80]})
        raise errors.unavailable("Clarify is temporarily unavailable.") from None

    free_remaining: Optional[int] = None
    if not balance.paid:
        free_remaining = await ctx.store.use_free_clarify(user_id, install_hash)
        if free_remaining is None:  # a concurrent request took the last one
            raise errors.premium_required("You have used your free clarifications.")
    return {"text": text, "note": note, "free_remaining": free_remaining}
