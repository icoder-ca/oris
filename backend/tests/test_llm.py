"""The language-model seam: MockLLM, AnthropicLLM against an httpx mock
transport (no key exists, so the real API is never called), answer parsing,
and configuration."""

from __future__ import annotations

import json
from typing import Any, Callable

import httpx
import pytest

from app.config import ConfigError
from app.llm import (
    ANTHROPIC_VERSION,
    AnthropicLLM,
    LLMError,
    MockLLM,
    build_llm,
    parse_json_object,
)

from .conftest import make_settings

KEY = "sk-ant-test-key"


def anthropic(handler: Callable[[httpx.Request], httpx.Response], **kw: Any) -> tuple[AnthropicLLM, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return AnthropicLLM(KEY, transport=httpx.MockTransport(record), **kw), seen


def message(*blocks: dict, stop_reason: str = "end_turn") -> httpx.Response:
    return httpx.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": list(blocks), "stop_reason": stop_reason,
        "usage": {"input_tokens": 10, "output_tokens": 5}})


# ------------------------------------------------------------------ anthropic


async def test_anthropic_request_is_the_documented_messages_call():
    llm, seen = anthropic(lambda r: message({"type": "text", "text": '{"ok": true}'}))
    out = await llm.complete("SYSTEM PROMPT", "USER TEXT", 512, 3.0)
    assert out == '{"ok": true}'
    request = seen[0]
    assert (request.method, str(request.url)) == ("POST", "https://api.anthropic.com/v1/messages")
    assert request.headers["x-api-key"] == KEY
    assert request.headers["anthropic-version"] == ANTHROPIC_VERSION == "2026-10-21"
    assert request.headers["content-type"] == "application/json"
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "model": "claude-haiku-5-5",
        "max_tokens": 512,
        "system": "SYSTEM PROMPT",
        "messages": [{"role": "user", "content": "USER TEXT"}],
        "output_config": {"effort": "low"},
    }  # no temperature / top_p / top_k (rejected on this API version), no prefill
    assert request.extensions["timeout"]["read"] == 3.0
    await llm.aclose()


async def test_anthropic_model_and_effort_are_configurable_and_text_is_read_by_block_type():
    llm, seen = anthropic(
        lambda r: message({"type": "thinking", "thinking": "", "signature": "sig"},
                          {"type": "text", "text": "Hello "}, {"type": "text", "text": "world"}),
        model="claude-sonnet-5-5", effort="")
    assert await llm.complete("s", "u", 100, 1.0) == "Hello world"  # thinking blocks come first: skipped
    body = json.loads(seen[0].content)
    assert body["model"] == "claude-sonnet-5-5" and "output_config" not in body
    await llm.aclose()


@pytest.mark.parametrize("response", [
    httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}),
    httpx.Response(429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}),
    httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}),
    httpx.Response(500, content=b"not json"),
    httpx.Response(200, content=b"not json"),
])
async def test_anthropic_http_errors_become_llm_errors(response, caplog):
    llm, _ = anthropic(lambda r: response)
    with pytest.raises(LLMError) as excinfo:
        await llm.complete("s", "the user's words", 100, 1.0)
    assert KEY not in str(excinfo.value) and "the user's words" not in str(excinfo.value)
    assert KEY not in caplog.text and "the user's words" not in caplog.text
    await llm.aclose()


async def test_anthropic_refusal_truncation_empty_and_network_failures_are_llm_errors():
    for response in (
        message({"type": "text", "text": "I can't help with that"}, stop_reason="refusal"),
        message({"type": "text", "text": '{"source": "cut'}, stop_reason="max_tokens"),
        message({"type": "thinking", "thinking": "", "signature": "s"}),
        message(),
    ):
        llm, _ = anthropic(lambda r, response=response: response)
        with pytest.raises(LLMError):
            await llm.complete("s", "u", 100, 1.0)
        await llm.aclose()

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    llm, _ = anthropic(timeout)
    with pytest.raises(LLMError) as excinfo:
        await llm.complete("s", "u", 100, 0.01)
    assert "ReadTimeout" in str(excinfo.value)
    await llm.aclose()
    with pytest.raises(ValueError):
        AnthropicLLM("")


# ----------------------------------------------------------------------- mock


async def test_mock_llm_is_deterministic_for_both_request_shapes():
    llm = MockLLM()
    refine = json.dumps({"turn": {"source": "Unos diez minutos.", "translation": "About ten minutes, often."}})
    first = await llm.complete("sys", refine, 100, 1.0)
    assert first == await llm.complete("sys", refine, 100, 1.0)
    # whole words only ("often" keeps its "ten")
    assert json.loads(first) == {"source": "Unos 10 minutos.", "translation": "About 10 minutes, often."}
    same = json.dumps({"turn": {"source": "Hello", "translation": "Hola"}})
    assert json.loads(await llm.complete("sys", same, 100, 1.0)) == {"source": "Hello", "translation": "Hola"}
    assert json.loads(await llm.complete("sys", json.dumps({"action": "nuance", "translation": "x"}), 9, 1.0)) == {
        "text": "Mock: a plain, neutral line. Nothing here needs special care.", "note": None}
    assert json.loads(await llm.complete("sys", json.dumps({"action": "polite", "translation": "Pasa"}), 9, 1.0)) == {
        "text": "Pasa [polite]", "note": "Mock: made more polite."}
    assert len(llm.calls) == 5 and llm.calls[0] == ("sys", refine)
    custom = MockLLM({"wreck a nice beach": "recognize speech"})
    out = json.loads(await custom.complete("s", json.dumps({"turn": {"source": "ten wreck a nice beach", "translation": "t"}}), 9, 1))
    assert out["source"] == "ten recognize speech"
    with pytest.raises(LLMError):
        await MockLLM(fail=True).complete("s", "{}", 9, 1)
    with pytest.raises(LLMError):
        await llm.complete("s", "not json", 9, 1)
    assert await MockLLM(reply="fixed").complete("s", "u", 9, 1) == "fixed"


# -------------------------------------------------------------------- parsing


def test_parse_json_object_accepts_fences_and_surrounding_prose_only():
    assert parse_json_object('{"a": 1}') == {"a": 1}
    assert parse_json_object('```json\n{"a": "é"}\n```') == {"a": "é"}
    assert parse_json_object('Here you go: {"a": {"b": 2}} hope it helps') == {"a": {"b": 2}}
    for bad in ("", "nothing here", "[1, 2]", '{"a": ', "}{"):
        with pytest.raises(LLMError):
            parse_json_object(bad)


# --------------------------------------------------------------- configuration


async def test_llm_configuration():
    assert build_llm(make_settings()) is None  # LLM=none is the default
    assert isinstance(build_llm(make_settings(llm="mock")), MockLLM)
    real = build_llm(make_settings(llm="anthropic", anthropic_api_key=KEY))
    assert isinstance(real, AnthropicLLM) and real._model == "claude-haiku-5-5"
    await real.aclose()
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        make_settings(llm="anthropic").validate_runtime()
    with pytest.raises(ConfigError, match="QWEN_BASE_URL"):
        make_settings(qwen_api_key="k").validate_runtime()
    problems = make_settings(env="prod", llm="mock", store="supabase", supabase_url="https://x.supabase.co",
                             supabase_service_role_key="k", engine="soniox", soniox_api_key="k",
                             appstore_env="sandbox").problems()
    assert problems == ["ENV=prod must not run LLM=mock (it would show made-up text)"]
