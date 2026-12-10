"""Application factory.

    uvicorn --factory app.main:create_app        # settings from the environment

Tests call `create_app(settings, store=..., engine=..., llm=...)` to inject fakes.
"""

from __future__ import annotations

import logging
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__, routers
from .apple_server import AppleServer
from .appstore import build_verifier
from .auth import AppleIdentityProvider, JwksFetcher, TokenService, fetch_apple_jwks
from .config import Settings
from .deps import AppContext
from .engines import InterpreterEngine, build_registry
from .errors import ApiError, error_body
from .llm import LLM, build_llm
from .logs import configure_logging, request_id_var
from .lyrics import LyricsProvider, build_lyrics
from .ratelimit import RateLimiter
from .relay import Relay
from .store import MemoryStore, Store, StoreError, SupabaseStore

log = logging.getLogger("oris.app")

MAX_BODY_BYTES = 1024 * 1024
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class BodyTooLarge(Exception):
    pass


class RequestContextMiddleware:
    """Request id, access log (path only: never the query string, headers or
    body) and a hard cap on request body size."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        incoming = headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.monotonic()
        status = 0
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise BodyTooLarge()
            return message

        async def tagged_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode()))
            await send(message)

        try:
            if scope["type"] == "websocket":
                log.info("ws open", extra={"path": scope["path"]})
                await self.app(scope, receive, send)
            else:
                await self.app(scope, limited_receive, tagged_send)
        finally:
            if scope["type"] == "http":
                log.info(
                    "request",
                    extra={
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "ms": round((time.monotonic() - started) * 1000, 1),
                    },
                )
            request_id_var.reset(token)


def build_store(settings: Settings) -> Store:
    if settings.store == "supabase":
        return SupabaseStore(
            settings.supabase_url, settings.supabase_service_role_key, settings.store_config
        )
    return MemoryStore(settings.store_config)


def create_app(
    settings: Optional[Settings] = None,
    store: Optional[Store] = None,
    engine: Optional[InterpreterEngine] = None,
    *,
    apple_jwks_fetcher: Optional[JwksFetcher] = None,
    apple_server: Optional[AppleServer] = None,
    monotonic: Callable[[], float] = time.monotonic,
    watchdog_interval: float = 0.5,
    setup_logging: Optional[bool] = None,
    llm: Optional[LLM] = None,
    lyrics: Optional[LyricsProvider] = None,
) -> FastAPI:
    from_env = settings is None
    settings = settings or Settings()
    if setup_logging if setup_logging is not None else from_env:
        configure_logging(settings.log_level)
    settings.validate_runtime()

    secret = settings.auth_secret
    if not secret:
        # dev only (prod refuses to start without AUTH_SECRET)
        secret = secrets.token_urlsafe(48)
        log.warning("AUTH_SECRET is not set: using a random key; tokens die when the server restarts")

    store = store if store is not None else build_store(settings)
    tokens = TokenService(
        secret,
        store,
        access_ttl_seconds=settings.access_token_ttl_seconds,
        refresh_ttl_days=settings.refresh_token_ttl_days,
    )
    apple = AppleIdentityProvider(
        settings.apple_bundle_id,
        clock=store.now,
        jwks_fetcher=apple_jwks_fetcher or fetch_apple_jwks,
    )
    if apple_server is None and settings.apple_private_key:
        apple_server = AppleServer(
            settings.apple_team_id, settings.apple_key_id, settings.apple_private_key, settings.apple_bundle_id
        )
    engines = build_registry(settings, engine)
    llm = llm if llm is not None else build_llm(settings)
    lyrics = lyrics if lyrics is not None else build_lyrics(settings)
    relay = Relay(
        settings, store, tokens, engines, monotonic=monotonic, watchdog_interval=watchdog_interval,
        llm=llm,
    )
    ctx = AppContext(
        settings=settings,
        store=store,
        tokens=tokens,
        identity={"apple": apple},
        appstore=build_verifier(settings),
        engines=engines,
        relay=relay,
        limiters={
            "auth": RateLimiter(settings.rate_auth_per_minute, 60, monotonic),
            "feedback": RateLimiter(settings.rate_feedback_per_minute, 60, monotonic),
            "referral": RateLimiter(settings.rate_referral_per_minute, 60, monotonic),
            "promo": RateLimiter(settings.rate_promo_per_minute, 60, monotonic),
            "songs": RateLimiter(settings.rate_songs_per_minute, 60, monotonic),
            # paid plans: songs the model translates, per user per day
            "song_translations": RateLimiter(settings.songs_per_day, 86400, monotonic),
            # paid plans: clarifications per user per hour (free users have a fixed allowance)
            "clarify": RateLimiter(settings.clarify_per_hour, 3600, monotonic),
        },
        apple_server=apple_server,
        llm=llm,
        lyrics=lyrics,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info(
            "oris api starting",
            extra={
                "version": __version__,
                "env": settings.env,
                "store": settings.store,
                "engine": engines.default,
                "engines": [e["id"] for e in engines.available()],
                "llm": llm.name if llm is not None else "none",
                "appstore_env": settings.appstore_env,
                "device_check": apple_server is not None,
            },
        )
        yield
        await relay.aclose()  # streams being torn down still write their final debit
        await engines.aclose()
        if llm is not None:
            await llm.aclose()
        if lyrics is not None:
            await lyrics.aclose()
        if apple_server is not None:
            await apple_server.aclose()
        await store.aclose()

    app = FastAPI(
        title="Oris API",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_prod else "/openapi.json",
    )
    app.state.ctx = ctx
    app.add_middleware(RequestContextMiddleware)
    for module in routers.ALL:
        app.include_router(module.router)
    _install_error_handlers(app)
    return app


def _json_error(status: int, code: str, message: str, headers: Optional[dict[str, str]] = None) -> JSONResponse:
    return JSONResponse(error_body(code, message), status_code=status, headers=headers)


_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "too_large",
    402: "premium_required",
    429: "rate_limited",
}


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _json_error(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field path and reason only: never echo the submitted value.
        first: dict[str, Any] = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        reason = str(first.get("msg", "invalid"))
        return _json_error(400, "bad_request", f"{where}: {reason}" if where else reason)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "error")
        return _json_error(exc.status_code, code, str(exc.detail))

    @app.exception_handler(BodyTooLarge)
    async def _too_large(_: Request, __: BodyTooLarge) -> JSONResponse:
        return _json_error(413, "too_large", "Request body is too large.")

    @app.exception_handler(StoreError)
    async def _store(_: Request, exc: StoreError) -> JSONResponse:
        log.error("store error", extra={"error": str(exc)})
        return _json_error(503, "unavailable", "The service is temporarily unavailable.")

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error", extra={"error": type(exc).__name__})
        return _json_error(500, "internal", "Something went wrong.")
