"""The language-model seam: one small text-in, text-out call.

Used by the refined pass (app/refine.py) and tap to clarify (app/clarify.py).
Three implementations, chosen with LLM=none|mock|anthropic:

  * none       no model: build_llm returns None and both features are off
  * MockLLM    deterministic, no network: tests and local demos
  * AnthropicLLM  the Anthropic Messages API over httpx

AnthropicLLM was written from the official docs (December 2026). No API key
was available, so it is tested only against an httpx mock transport; it has
never talked to the real service. Doc pages used:

  https://platform.claude.com/docs/en/api/messages/create
      POST /v1/messages; body: model, max_tokens, messages, optional `system`
      (string) and `output_config.effort` (low|medium|high|xhigh|max)
  https://platform.claude.com/docs/en/api/versioning
      the `anthropic-version` header is required; current version 2026-10-21
      (on it `temperature`, `top_p` and `top_k` are rejected, so none is sent)
  https://platform.claude.com/docs/en/build-with-claude/structured-outputs
      the documented curl example: host api.anthropic.com, headers
      `content-type: application/json`, `x-api-key`, `anthropic-version`

Rules for callers and implementations: never log prompts, completions or keys.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Mapping, Optional, Protocol

import httpx

from .config import ANTHROPIC_MESSAGES_URL, Settings

log = logging.getLogger("oris.llm")

ANTHROPIC_VERSION = "2026-10-21"


class LLMError(Exception):
    """The model could not produce an answer (network, HTTP error, refusal, cut off)."""


class LLM(Protocol):
    name: str

    async def complete(self, system: str, user: str, max_tokens: int, timeout: float) -> str:
        """One completion. Raises LLMError; may take up to `timeout` seconds."""

    async def aclose(self) -> None: ...


# ------------------------------------------------------------------------- mock

# What the mock "hears better": whole words, in any language of the turn.
MOCK_FIXES: dict[str, str] = {"ten": "10", "diez": "10", "dix": "10", "zehn": "10", "dez": "10"}

MOCK_NOTES = {
    "polite": "Mock: made more polite.",
    "casual": "Mock: made more casual.",
    "simpler": "Mock: made simpler.",
}


class MockLLM:
    """Deterministic stand-in. It understands the two JSON requests this
    service sends (see app/refine.py and app/clarify.py) by their shape:

      * refine: replaces whole words found in `fixes` in both lines, and
        returns everything else unchanged
      * clarify: "nuance" returns one fixed sentence; the rewrites return the
        translation with the action in brackets, plus a one-line note

    `delay` (seconds) and `fail` let tests exercise timeouts and errors.
    `calls` records (system, user) of every request, for tests.
    """

    name = "mock"

    def __init__(
        self,
        fixes: Optional[Mapping[str, str]] = None,
        *,
        delay: float = 0.0,
        fail: bool = False,
        reply: Optional[str] = None,
    ) -> None:
        self.fixes = dict(MOCK_FIXES if fixes is None else fixes)
        self.delay = delay
        self.fail = fail
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def _fix(self, text: str) -> str:
        for wrong, right in self.fixes.items():
            text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", right, text)
        return text

    async def complete(self, system: str, user: str, max_tokens: int, timeout: float) -> str:
        self.calls.append((system, user))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise LLMError("mock failure")
        if self.reply is not None:
            return self.reply
        try:
            request = json.loads(user)
        except ValueError:
            raise LLMError("mock: the request is not JSON") from None
        if "action" in request:
            action = request["action"]
            if action == "nuance":
                return json.dumps(
                    {"text": "Mock: a plain, neutral line. Nothing here needs special care.", "note": None}
                )
            return json.dumps(
                {"text": f"{request.get('translation', '')} [{action}]", "note": MOCK_NOTES.get(action, "Mock.")},
                ensure_ascii=False,
            )
        if "lyrics" in request:
            target = request.get("target", "")
            return json.dumps(
                {"language": "und", "translations": [f"{line} [{target}]" for line in request["lyrics"]]},
                ensure_ascii=False,
            )
        turn = request.get("turn") or {}
        return json.dumps(
            {
                "source": self._fix(str(turn.get("source", ""))),
                "translation": self._fix(str(turn.get("translation", ""))),
            },
            ensure_ascii=False,
        )

    async def aclose(self) -> None:
        return None


# -------------------------------------------------------------------- anthropic


class AnthropicLLM:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "claude-haiku-5-5",
        effort: str = "low",
        url: str = ANTHROPIC_MESSAGES_URL,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is empty")
        self._model = model
        self._effort = effort
        self._url = url
        self._client = httpx.AsyncClient(
            headers={
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            transport=transport,
        )

    def _body(self, system: str, user: str, max_tokens: int) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self._effort:
            # Thinking is on by default on current models and counts toward
            # max_tokens; a low effort keeps these short jobs fast.
            body["output_config"] = {"effort": self._effort}
        return body

    async def complete(self, system: str, user: str, max_tokens: int, timeout: float) -> str:
        try:
            resp = await self._client.post(
                self._url, json=self._body(system, user, max_tokens), timeout=timeout
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"request failed: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            # error body: {"type": "error", "error": {"type": "...", "message": "..."}}
            kind = ""
            try:
                kind = str((resp.json().get("error") or {}).get("type", ""))[:60]
            except Exception:  # noqa: BLE001 - body may not be JSON
                pass
            log.warning("llm http error", extra={"status": resp.status_code, "error_type": kind})
            raise LLMError(f"http {resp.status_code} {kind}".strip())
        try:
            message = resp.json()
            stop_reason = message.get("stop_reason")
            blocks = message.get("content") or []
            # the answer is the text blocks; thinking blocks may come first
            text = "".join(
                b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
            )
        except Exception as exc:  # noqa: BLE001
            raise LLMError("unreadable response") from exc
        if stop_reason in ("refusal", "max_tokens"):
            log.warning("llm stopped early", extra={"stop_reason": stop_reason})
            raise LLMError(f"stopped: {stop_reason}")
        if not text.strip():
            raise LLMError("empty response")
        return text

    async def aclose(self) -> None:
        await self._client.aclose()


def build_llm(settings: Settings) -> Optional[LLM]:
    if settings.llm == "mock":
        return MockLLM()
    if settings.llm == "anthropic":
        return AnthropicLLM(
            settings.anthropic_api_key,
            model=settings.llm_model,
            effort=settings.llm_effort,
            url=settings.anthropic_url,
        )
    return None


# ----------------------------------------------------------------- JSON answers


def parse_json_object(text: str) -> dict[str, Any]:
    """The single JSON object in a model answer (tolerates a code fence or stray prose).

    Raises LLMError when there is none."""
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", candidate).strip()
    try:
        value = json.loads(candidate)
    except ValueError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("answer is not JSON") from None
        try:
            value = json.loads(candidate[start : end + 1])
        except ValueError:
            raise LLMError("answer is not JSON") from None
    if not isinstance(value, dict):
        raise LLMError("answer is not a JSON object")
    return value
