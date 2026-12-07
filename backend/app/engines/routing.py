"""Which engine serves which language pair.

A tiny table so a second vendor can be slotted in per pair (or per plan)
without touching the relay or shipping an app update. Empty today: every
pair uses the configured default engine.

Keys are (source, target, plan); "*" matches anything. The pair is tried in
both directions. Most specific match wins:
    (source, target, plan) > (source, target, "*") > ("*", "*", plan) > default
"""

from __future__ import annotations

from typing import Mapping, Optional

Route = tuple[str, str, str]

ROUTES: dict[Route, str] = {
    # ("en", "ja", "*"): "othervendor",
    # ("*", "*", "annual"): "premium-engine",
}


def resolve_engine_name(
    source: str,
    target: str,
    plan: str,
    default: str,
    routes: Optional[Mapping[Route, str]] = None,
) -> str:
    table = ROUTES if routes is None else routes
    for key in (
        (source, target, plan),
        (target, source, plan),
        (source, target, "*"),
        (target, source, "*"),
        ("*", "*", plan),
    ):
        name = table.get(key)
        if name:
            return name
    return default
