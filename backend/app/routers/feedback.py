from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx, rate_limit

router = APIRouter()

MAX_CONTEXT_BYTES = 8 * 1024


class FeedbackBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: str = Field(min_length=1, max_length=4000)
    email: Optional[str] = Field(default=None, max_length=320)
    context: Optional[Any] = None

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message is empty")
        return value

    @field_validator("email")
    @classmethod
    def _email(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if "@" not in value or " " in value:
            raise ValueError("email is not valid")
        return value

    @field_validator("context")
    @classmethod
    def _small(cls, value: Any) -> Any:
        if value is not None and len(json.dumps(value)) > MAX_CONTEXT_BYTES:
            raise ValueError("context is too large")
        return value


@router.post("/v1/feedback", status_code=204, dependencies=[Depends(rate_limit("feedback"))])
async def feedback(
    body: FeedbackBody,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    stored = await ctx.store.add_feedback(principal.user.id, body.message, body.email, body.context)
    if not stored:
        raise errors.rate_limited("You have reached today's feedback limit.", retry_after=3600)
    return Response(status_code=204)
