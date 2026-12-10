"""Request-scoped helpers shared by the routers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from fastapi import Depends, Request

from . import errors
from .apple_server import AppleServer
from .appstore import AppStoreVerifier
from .auth import AuthError, IdentityProvider, TokenService
from .config import Settings
from .engines import EngineRegistry
from .llm import LLM
from .lyrics import LyricsProvider, SongBook
from .metering import Balance, Entitlement, entitlement_status, limit_code, pick_display_entitlement
from .models import User, iso
from .ratelimit import RateLimiter
from .relay import Relay
from .store.base import Store


@dataclass
class AppContext:
    settings: Settings
    store: Store
    tokens: TokenService
    identity: dict[str, IdentityProvider]
    appstore: AppStoreVerifier
    engines: EngineRegistry
    relay: Relay
    limiters: dict[str, RateLimiter] = field(default_factory=dict)
    apple_server: Optional[AppleServer] = None  # None until the Apple key is configured
    llm: Optional[LLM] = None  # None when LLM=none: refine and clarify are off
    lyrics: Optional[LyricsProvider] = None  # None when songs are off
    songs: SongBook = field(default_factory=SongBook)


@dataclass(frozen=True)
class Principal:
    user: User
    install_hash: str
    family_id: str


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


async def current_principal(request: Request, ctx: AppContext = Depends(get_ctx)) -> Principal:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise errors.unauthorized()
    try:
        claims = ctx.tokens.verify_access(token.strip())
    except AuthError:
        raise errors.unauthorized() from None
    user = await ctx.store.get_user(claims.user_id)
    if user is None:
        raise errors.unauthorized()
    request.state.user_id = user.id
    return Principal(user, claims.install_hash, claims.family_id)


def client_ip(request: Request) -> str:
    # Fly's proxy sets Fly-Client-IP; locally fall back to the socket peer.
    forwarded = request.headers.get("fly-client-ip")
    if forwarded:
        return forwarded.strip()
    return request.client.host if request.client else "unknown"


def rate_limit(name: str) -> Callable[..., Any]:
    """Per-IP burst guard for a group of routes."""

    async def check(request: Request, ctx: AppContext = Depends(get_ctx)) -> None:
        limiter = ctx.limiters.get(name)
        if limiter is not None and not limiter.allow(client_ip(request)):
            raise errors.rate_limited()

    return check


# ------------------------------------------------------------------ JSON views


def usage_view(balance: Balance) -> dict[str, Any]:
    return {
        "remaining_seconds": balance.remaining,
        "allowance_seconds": balance.allowance_seconds,
        "period": balance.period,
        "resets_at": iso(balance.resets_at),
        "daily_remaining_seconds": balance.daily_remaining,
        "welcome_remaining_seconds": balance.welcome_remaining,
        "bonus_remaining_seconds": balance.bonus_remaining,
        "used_today_seconds": balance.used_today,
        # welcome = still on the one-time minutes; daily = on (or waiting for)
        # the daily ones, which start at resets_at when the welcome ended today
        "phase": balance.phase,
        # why there is nothing left: welcome_used | daily_limit | plan_limit
        "limit_code": limit_code(balance) if balance.remaining <= 0 else None,
    }


def plan_view(balance: Balance, entitlements: list[Entitlement], now) -> dict[str, Any]:  # noqa: ANN001
    ent = None
    if balance.entitlement_id is not None:
        ent = next(
            (e for e in entitlements if e.original_transaction_id == balance.entitlement_id), None
        )
    if ent is None:
        ent = pick_display_entitlement(entitlements, now)
    if ent is None:
        return {"id": "free", "product_id": None, "renews_at": None, "expires_at": None, "status": "none"}
    status = entitlement_status(ent, now)
    live = status in ("active", "grace")
    ends = ent.grace_expires_at if status == "grace" else ent.expires_at
    return {
        "id": ent.plan if live else "free",
        "product_id": ent.product_id,
        "renews_at": iso(ent.expires_at) if status == "active" and ent.auto_renew else None,
        "expires_at": iso(ends),
        "status": status,
    }


async def clarify_free_remaining(ctx: AppContext, principal: Principal, balance: Balance) -> Optional[int]:
    """Free clarifications left; None for paid plans (they are not counted)."""
    if balance.paid:
        return None
    return await ctx.store.clarify_free_remaining(principal.user.id, principal.install_hash)


async def plan_and_usage(ctx: AppContext, principal: Principal) -> tuple[dict[str, Any], dict[str, Any]]:
    balance = await ctx.store.get_balance(principal.user.id, principal.install_hash)
    entitlements = await ctx.store.list_entitlements(principal.user.id)
    return plan_view(balance, entitlements, ctx.store.now()), usage_view(balance)
