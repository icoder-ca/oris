from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .. import errors
from ..deps import AppContext, Principal, current_principal, get_ctx
from ..models import UTC, iso, parse_iso
from ..store.base import SESSION_FORBIDDEN

router = APIRouter()

MAX_SESSION_BYTES = 256 * 1024
MAX_TURNS = 2000


class TurnBody(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    id: str = Field(min_length=1, max_length=64)
    speaker: Literal["you", "them"]
    from_: str = Field(alias="from", min_length=1, max_length=16)
    to: str = Field(min_length=1, max_length=16)
    source: str = ""
    translation: str = ""


class SessionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: uuid.UUID
    source: str = Field(min_length=1, max_length=16)
    target: str = Field(min_length=1, max_length=16)
    started_at: datetime
    seconds: int = Field(default=0, ge=0, le=10_000_000)
    title: str = Field(default="", max_length=200)
    turns: list[TurnBody] = Field(default_factory=list, max_length=MAX_TURNS)

    @field_validator("started_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("started_at must include a UTC offset")
        return value.astimezone(UTC)


def _out(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(session["id"]),
        "source": session["source"],
        "target": session["target"],
        "started_at": iso(session["started_at"]),
        "seconds": session["seconds"],
        "title": session["title"],
        "turns": session["turns"],
    }


@router.get("/v1/sessions")
async def list_sessions(
    since: Optional[str] = None,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    since_dt = None
    if since:
        try:
            since_dt = parse_iso(since)
        except ValueError:
            raise errors.bad_request("since must be an ISO 8601 UTC timestamp.") from None
    sessions = await ctx.store.list_sessions(principal.user.id, since_dt)
    return {"sessions": [_out(s) for s in sessions]}


@router.put("/v1/sessions/{session_id}", status_code=204)
async def put_session(
    session_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    raw = await request.body()
    if len(raw) > MAX_SESSION_BYTES:
        raise errors.too_large("A session may be at most 256 KB.")
    try:
        body = SessionBody.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise errors.bad_request(f"Invalid session: {where}: {first.get('msg', 'invalid')}") from None
    if body.id != session_id:
        raise errors.bad_request("The session id in the body does not match the URL.")
    record = {
        "id": str(body.id),
        "source": body.source,
        "target": body.target,
        "started_at": body.started_at,
        "seconds": body.seconds,
        "title": body.title,
        "turns": [t.model_dump(by_alias=True) for t in body.turns],
    }
    status = await ctx.store.upsert_session(principal.user.id, record)
    if status == SESSION_FORBIDDEN:
        raise errors.forbidden("That session belongs to another account.")
    return Response(status_code=204)


@router.delete("/v1/sessions/{session_id}", status_code=204)
async def delete_session(
    session_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    await ctx.store.delete_session(principal.user.id, str(session_id))
    return Response(status_code=204)


@router.delete("/v1/sessions", status_code=204)
async def delete_all_sessions(
    principal: Principal = Depends(current_principal), ctx: AppContext = Depends(get_ctx)
) -> Response:
    await ctx.store.delete_all_sessions(principal.user.id)
    return Response(status_code=204)
