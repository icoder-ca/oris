"""Speech engines and the registry the relay asks for one."""

from __future__ import annotations

import logging
from typing import Mapping, Optional

from ..config import Settings
from .base import EngineError, InterpreterEngine, StreamParams
from .mock import MockEngine
from .routing import Route, resolve_engine_name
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
        name = resolve_engine_name(source, target, plan, self.default, self._routes)
        engine = self._engines.get(name)
        if engine is None:
            raise EngineError(f"engine '{name}' is not configured")
        return engine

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
    return EngineRegistry(settings.engine, engines)


__all__ = [
    "EngineError",
    "EngineRegistry",
    "InterpreterEngine",
    "MockEngine",
    "SonioxEngine",
    "StreamParams",
    "build_registry",
]
