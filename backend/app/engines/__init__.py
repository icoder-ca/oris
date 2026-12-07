"""Speech engines and the registry the relay asks for one."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from ..config import Settings
from .base import (
    UNSUPPORTED_PAIR,
    EngineError,
    InterpreterEngine,
    StreamParams,
    engine_supports,
)
from .mock import MockEngine
from .qwen import QwenEngine
from .routing import (
    ENGINE_AUTO,
    ENGINE_LABELS,
    PAID_ONLY_ENGINES,
    Route,
    prefers_qwen,
    resolve_engine_name,
)
from .soniox import SonioxEngine

log = logging.getLogger("oris.engine")


class EngineRegistry:
    def __init__(
        self,
        default: str,
        engines: Mapping[str, InterpreterEngine],
        routes: Optional[Mapping[Route, str]] = None,
    ) -> None:
        self.default = default
        self._engines = dict(engines)
        self._routes = routes

    def resolve(self, source: str, target: str, plan: str) -> InterpreterEngine:
        """v1 behaviour: routing table, then the default. No fallback."""
        name = resolve_engine_name(source, target, plan, self.default, self._routes)
        engine = self._engines.get(name)
        if engine is None:
            raise EngineError(f"engine '{name}' is not configured")
        return engine

    def _usable(self, name: str, params: StreamParams) -> Optional[InterpreterEngine]:
        """The engine `name` if it is configured, this plan may use it and it supports the request."""
        engine = self._engines.get(name)
        if engine is None:
            return None
        if name in PAID_ONLY_ENGINES and params.plan == "free":
            return None
        return engine if engine_supports(engine, params) else None

    def select(self, params: StreamParams, requested: str = ENGINE_AUTO) -> InterpreterEngine:
        """The engine for one stream (v1.1). `requested` is `start.engine`.

        * a named engine is used when it is configured, the plan may use it
          and it supports the pair; otherwise the default engine is used
        * "auto": the operator's routing table first (a route to an engine
          that is not configured is an error, as in v1), then qwen for pairs
          touching zh / yue / ja / ko (paid plans, when configured), else the default
        * if the default engine cannot serve the request (for example
          `target: "auto"`), any other real engine this plan may use is tried
          before giving up with UNSUPPORTED_PAIR
        """
        wanted: Optional[str] = None
        if requested and requested != ENGINE_AUTO:
            wanted = requested
        else:
            routed = resolve_engine_name(
                params.source, params.target, params.plan, self.default, self._routes
            )
            if routed != self.default:
                engine = self._engines.get(routed)
                if engine is None:
                    raise EngineError(f"engine '{routed}' is not configured")
                wanted = routed
            elif prefers_qwen(params.source, params.target):
                wanted = "qwen"

        if wanted is not None and wanted != self.default:
            engine = self._usable(wanted, params)
            if engine is not None:
                return engine

        default = self._engines.get(self.default)
        if default is None:
            raise EngineError(f"engine '{self.default}' is not configured")
        if engine_supports(default, params):
            return default
        for name in self._engines:
            if name in (self.default, wanted, "mock"):
                continue
            engine = self._usable(name, params)
            if engine is not None:
                return engine
        raise EngineError("no engine supports this request", code=UNSUPPORTED_PAIR)

    def _listed(self) -> list[str]:
        """Engines a client may name: the default first; the mock only when it is the default."""
        names = [self.default] if self.default in self._engines else []
        names += [n for n in self._engines if n != self.default and n != "mock"]
        return names

    def available(self) -> list[dict[str, Any]]:
        return [
            {
                "id": name,
                "label": ENGINE_LABELS.get(name, name),
                "requires_paid": name in PAID_ONLY_ENGINES,
            }
            for name in self._listed()
        ]

    @property
    def auto_target(self) -> bool:
        """Can any listed engine identify an unknown target language?"""
        return any(getattr(self._engines[name], "auto_target", False) for name in self._listed())

    async def aclose(self) -> None:
        for engine in self._engines.values():
            await engine.aclose()


def build_registry(settings: Settings, override: Optional[InterpreterEngine] = None) -> EngineRegistry:
    """`override` (tests) serves every pair. Otherwise: the engines this
    configuration can actually run, with ENGINE as the default."""
    if override is not None:
        return EngineRegistry(override.name, {override.name: override}, routes={})
    engines: dict[str, InterpreterEngine] = {}
    if not settings.is_prod:
        engines["mock"] = MockEngine()
    if settings.soniox_api_key:
        engines["soniox"] = SonioxEngine(
            settings.soniox_api_key, url=settings.soniox_url, model=settings.soniox_model
        )
    if settings.qwen_api_key and settings.qwen_base_url:
        engines["qwen"] = QwenEngine(
            settings.qwen_api_key, base_url=settings.qwen_base_url, model=settings.qwen_model
        )
    return EngineRegistry(settings.engine, engines)


__all__ = [
    "EngineError",
    "EngineRegistry",
    "InterpreterEngine",
    "MockEngine",
    "QwenEngine",
    "SonioxEngine",
    "StreamParams",
    "build_registry",
]
