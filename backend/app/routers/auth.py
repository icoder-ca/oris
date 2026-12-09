from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import errors
from ..auth import AuthError, AuthUnavailable, TokenPair
from ..deps import AppContext, Principal, current_principal, get_ctx, rate_limit
from ..models import User, hash_install, hash_subject

log = logging.getLogger("oris.auth")
router = APIRouter(prefix="/v1/auth", dependencies=[Depends(rate_limit("auth"))])


class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class DeviceBody(_Body):
    install_id: uuid.UUID
    platform: str = Field(default="unknown", max_length=32)
    app_version: str = Field(default="unknown", max_length=32)


class AppleBody(_Body):
    identity_token: str = Field(min_length=1, max_length=8192)
    nonce: str = Field(min_length=1, max_length=256)
    install_id: uuid.UUID
    name: Optional[str] = Field(default=None, max_length=200)
    # DeviceCheck token (base64) and Apple's one-time authorization code
    device_token: Optional[str] = Field(default=None, max_length=16384)
    authorization_code: Optional[str] = Field(default=None, max_length=2048)


class RefreshBody(_Body):
    refresh_token: str = Field(min_length=1, max_length=512)


def _session(pair: TokenPair, user: User) -> dict:
    return {
        "access_token": pair.access_token,
        "refresh_token": pair.refresh_token,
        "expires_in": pair.expires_in,
        "user": user.public(),
    }


@router.post("/device")
async def device(body: DeviceBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    install_hash = hash_install(str(body.install_id))
    user = await ctx.store.device_sign_in(install_hash, body.platform, body.app_version)
    return _session(await ctx.tokens.issue_pair(user, install_hash), user)


@router.post("/apple")
async def apple(body: AppleBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    try:
        identity = await ctx.identity["apple"].verify(body.identity_token, nonce=body.nonce)
    except AuthUnavailable as exc:
        log.warning("apple sign-in unavailable", extra={"reason": exc.reason})
        raise errors.unavailable("Sign in with Apple is temporarily unavailable.") from None
    except AuthError as exc:
        log.info("apple sign-in rejected", extra={"reason": exc.reason})
        raise errors.unauthorized("The Apple identity token could not be verified.") from None
    install_hash = hash_install(str(body.install_id))
    user = await ctx.store.apple_sign_in(
        install_hash, identity.subject, identity.email, body.name or None
    )
    if ctx.apple_server is not None:
        await ctx.apple_server.settle_install(
            ctx.store, install_hash, hash_subject(identity.subject), body.device_token
        )
        if body.authorization_code:
            apple_refresh = await ctx.apple_server.exchange_code(body.authorization_code)
            if apple_refresh:
                await ctx.store.save_apple_token(user.id, apple_refresh)
    return _session(await ctx.tokens.issue_pair(user, install_hash), user)


@router.post("/refresh")
async def refresh(body: RefreshBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    try:
        pair, user = await ctx.tokens.refresh(body.refresh_token)
    except AuthError as exc:
        log.info("refresh rejected", extra={"reason": exc.reason})
        raise errors.unauthorized("The refresh token is no longer valid.") from None
    return _session(pair, user)


@router.post("/signout", status_code=204)
async def signout(
    principal: Principal = Depends(current_principal), ctx: AppContext = Depends(get_ctx)
) -> Response:
    await ctx.tokens.sign_out(principal.family_id)
    return Response(status_code=204)
