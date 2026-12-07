"""v1.1 stream start: `engine`, `hints`, `target: "auto"`, `detected`, the
routing rule and fallbacks, and the /v1/config additions."""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest

from app.config import ConfigError
from app.engines import EngineRegistry, build_registry
from app.engines.base import Detected, EngineError, StreamParams, Turn, engine_supports
from app.engines.mock import MockEngine, MockLine
from app.engines.qwen import QwenEngine
from app.engines.soniox import SonioxEngine, build_config
from app.models import TransactionUpdate
from app.relay import MAX_HINTS, StartError, parse_hints, parse_start

from .conftest import drain, make_settings, of_type, read_until, recv, send_audio, sign_in, start_message
from .fake_soniox import API_KEY, FakeSoniox, ThreadedFakeSoniox, resp, tok

WS = "/v1/interpret"


class Named(MockEngine):
    """A mock engine under another name, recording what it was opened with."""

    def __init__(self, name: str, *, pairs: Optional[set[str]] = None, auto: bool = True) -> None:
        super().__init__([MockLine("you", "hello", "hola")], loop=False)
        self.name = name
        self.auto_target = auto
        self.pairs = pairs
        self.opened: list[StreamParams] = []

    def supports(self, params: StreamParams) -> bool:
        if params.target == "auto":
            return self.auto_target
        return self.pairs is None or {params.source, params.target} <= self.pairs

    async def open(self, params: StreamParams):
        self.opened.append(params)
        return await super().open(params)


def params(source: str = "en", target: str = "es", plan: str = "free", mode: str = "conversation") -> StreamParams:
    return StreamParams(source=source, target=target, plan=plan, mode=mode)


def registry(default: str = "soniox", *, qwen: bool = True, routes: Any = None, **kw: Any) -> EngineRegistry:
    engines: dict[str, Any] = {"mock": Named("mock"), "soniox": Named("soniox", auto=False, **kw)}
    if qwen:
        engines["qwen"] = Named("qwen")
    return EngineRegistry(default, engines, routes=routes if routes is not None else {})


# ------------------------------------------------------------- routing (pure)


def test_auto_routes_cjk_pairs_to_qwen_for_paid_plans_when_qwen_is_configured():
    reg = registry()
    for source, target in [("en", "zh"), ("yue", "en"), ("ja", "ko"), ("es", "ko"), ("ja", "auto")]:
        assert reg.select(params(source, target, "monthly")).name == "qwen", (source, target)
        assert reg.select(params(source, target, "monthly"), "auto").name == "qwen"
    assert reg.select(params("en", "es", "annual")).name == "soniox"  # not a CJK pair
    assert reg.select(params("en", "zh", "free")).name == "soniox"  # qwen needs a paid plan
    assert registry(qwen=False).select(params("en", "zh", "trip")).name == "soniox"  # not configured


def test_a_named_engine_is_used_or_falls_back_to_the_default():
    reg = registry()
    assert reg.select(params(plan="monthly"), "qwen").name == "qwen"  # any pair, when asked for
    assert reg.select(params("en", "zh", "monthly"), "soniox").name == "soniox"  # the person's pick wins
    assert reg.select(params(plan="free"), "qwen").name == "soniox"  # free users get the default
    assert registry(qwen=False).select(params(plan="monthly"), "qwen").name == "soniox"  # not configured
    assert reg.select(params(plan="monthly"), "whisper-9000").name == "soniox"  # unknown name
    assert reg.select(params(), "").name == "soniox"
    # configured, allowed, but it does not support the pair
    picky = EngineRegistry("soniox", {"soniox": Named("soniox"), "qwen": Named("qwen", pairs={"en", "zh"})}, routes={})
    assert picky.select(params("en", "es", "monthly"), "qwen").name == "soniox"
    assert picky.select(params("en", "zh", "monthly"), "qwen").name == "qwen"


def test_when_the_default_cannot_serve_the_request_another_allowed_engine_is_tried():
    reg = registry()  # soniox (the default) cannot do target "auto"
    assert reg.select(params("en", "auto", "monthly")).name == "qwen"
    assert reg.select(params("en", "auto", "monthly"), "soniox").name == "qwen"
    for plan, kw in [("free", {}), ("monthly", {"qwen": False})]:
        with pytest.raises(EngineError) as excinfo:  # never the dev mock as a silent stand-in
            registry(**kw).select(params("en", "auto", plan))
        assert excinfo.value.code == "unsupported_pair"
    # Cantonese: not a Soniox language
    only_soniox = EngineRegistry("soniox", {"soniox": SonioxEngine("k")}, routes={})
    with pytest.raises(EngineError) as excinfo:
        only_soniox.select(params("en", "yue"))
    assert excinfo.value.code == "unsupported_pair"
    assert only_soniox.select(params("en", "zh")).name == "soniox"


def test_the_operators_routing_table_still_comes_first_and_a_missing_default_is_an_error():
    reg = registry(routes={("en", "ja", "*"): "mock"})
    assert reg.select(params("en", "ja", "monthly")).name == "mock"  # table beats the CJK rule
    assert reg.select(params("en", "ja", "monthly"), "qwen").name == "qwen"  # but not the person's pick
    with pytest.raises(EngineError) as excinfo:
        registry(routes={("en", "fr", "*"): "nowhere"}).select(params("en", "fr"))
    assert excinfo.value.code is None  # engine_unavailable, as in v1
    with pytest.raises(EngineError):
        EngineRegistry("soniox", {"mock": MockEngine()}, routes={}).select(params())
    assert reg.resolve("en", "es", "free").name == "soniox"  # the v1 method is unchanged


def test_engine_supports_defaults_for_engines_that_do_not_say():
    class Bare:
        name = "bare"

    assert engine_supports(Bare(), params()) and not engine_supports(Bare(), params(target="auto"))
    assert engine_supports(MockEngine(), params(target="auto"))


def test_build_registry_offers_qwen_only_with_key_and_url():
    dev = build_registry(make_settings())
    assert dev.available() == [{"id": "mock", "label": "Mock (dev)", "requires_paid": False}]
    assert dev.auto_target is True
    with pytest.raises(ConfigError):
        make_settings(qwen_api_key="k").validate_runtime()
    full = build_registry(make_settings(
        engine="soniox", soniox_api_key="s", qwen_api_key="q",
        qwen_base_url="wss://ws-1.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime"))
    assert full.available() == [
        {"id": "soniox", "label": "Soniox", "requires_paid": False},
        {"id": "qwen", "label": "Qwen Live Translate", "requires_paid": True},
    ]  # the default first; the dev mock is not offered next to real engines
    assert full.auto_target is True and isinstance(full.select(params("en", "ja", "annual")), QwenEngine)
    soniox_only = build_registry(make_settings(engine="soniox", soniox_api_key="s"))
    assert soniox_only.auto_target is False and [e["id"] for e in soniox_only.available()] == ["soniox"]


# --------------------------------------------------------------- start parsing


def start(**overrides: Any):
    return parse_start(start_message(**overrides))


def test_start_accepts_the_new_optional_fields_and_v1_starts_are_unchanged():
    v1 = start()
    assert (v1.engine, v1.hints, v1.target) == ("auto", (), "es")
    v11 = start(engine="Qwen", hints=["Oris", "Dr. Okafor"], target="auto")
    assert (v11.engine, v11.hints, v11.target, v11.source) == ("qwen", ("Oris", "Dr. Okafor"), "auto", "en")
    assert start(engine=None).engine == "auto" and start(engine="").engine == "auto"
    assert start(engine="something-new").engine == "something-new"  # falls back later, not an error
    for bad in (5, ["qwen"], "x" * 33):
        with pytest.raises(StartError) as excinfo:
            start(engine=bad)
        assert excinfo.value.code == "bad_request"


def test_source_must_be_a_real_language_and_auto_is_not_a_pair_with_itself():
    for source, target in [("auto", "es"), ("auto", "auto"), ("en", "klingon")]:
        with pytest.raises(StartError) as excinfo:
            start(source=source, target=target)
        assert excinfo.value.code == "unsupported_pair"
    assert start(source="yue", target="en").source == "yue"  # Cantonese is in the catalog


def test_hints_are_capped_and_everything_else_is_dropped_silently():
    assert parse_hints(["Oris", "  Dr.   Okafor ", "Oris", "", "   ", 5, None, ["x"], "y" * 60, "z" * 61]) == (
        "Oris", "Dr. Okafor", "y" * 60)
    many = parse_hints([f"term {i}" for i in range(250)])
    assert len(many) == MAX_HINTS == 100 and many[-1] == "term 99"
    for junk in (None, "Oris", 7, {"a": 1}):
        assert parse_hints(junk) == ()
    assert start(hints="not a list").hints == ()


# ------------------------------------------------------------------ the relay


def app_with(make_app, engines: dict[str, Any], default: str, **settings: Any):
    env = make_app(**settings)
    env.app.state.ctx.engines._engines = engines
    env.app.state.ctx.engines.default = default
    env.app.state.ctx.engines._routes = {}
    return env


def make_paid(env, user, clock) -> None:
    asyncio.run(env.store.apply_transaction(
        TransactionUpdate("otid-1", "tx-1", "com.xectalabs.oris.premium.monthly", "monthly",
                          clock(), clock().replace(year=2027)),
        user_id=user.user_id))


def ready_for(env, user, **overrides: Any) -> dict:
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message(**overrides))
        first = recv(ws)
        if first["type"] == "ready":
            ws.send_text('{"type":"stop"}')
        drain(ws)
    return first


def test_ready_reports_the_engine_really_used(make_app, clock):
    engines = {"soniox": Named("soniox", auto=False), "qwen": Named("qwen")}
    env = app_with(make_app, engines, "soniox")
    free, paid = sign_in(env.client), sign_in(env.client)
    make_paid(env, paid, clock)

    assert ready_for(env, paid)["engine"] == "soniox"  # v1 start, non-CJK
    assert ready_for(env, paid, target="ja")["engine"] == "qwen"  # auto routing
    assert ready_for(env, paid, target="ja", engine="auto")["engine"] == "qwen"
    assert ready_for(env, paid, engine="qwen")["engine"] == "qwen"  # the person's pick
    assert ready_for(env, paid, target="ja", engine="soniox")["engine"] == "soniox"
    assert ready_for(env, free, target="ja")["engine"] == "soniox"  # qwen needs a paid plan
    assert ready_for(env, free, engine="qwen")["engine"] == "soniox"
    assert ready_for(env, paid, engine="no-such-engine")["engine"] == "soniox"
    assert set(ready_for(env, paid)) == {"type", "stream_id", "engine", "plan", "remaining_seconds"}

    config = env.client.get("/v1/config").json()
    assert config["engines"] == {"default": "soniox", "available": [
        {"id": "soniox", "label": "Soniox", "requires_paid": False},
        {"id": "qwen", "label": "Qwen Live Translate", "requires_paid": True}]}
    assert config["features"]["auto_target"] is True
    assert env.client.get("/healthz").json()["engine"] == "soniox"


def test_hints_reach_the_engine(make_app):
    engine = Named("mock")
    env = make_app(engine=engine)
    user = sign_in(env.client)
    ready_for(env, user, hints=["Oris", "Dr. Okafor", "x" * 61, 3])
    ready_for(env, user)
    assert [p.hints for p in engine.opened] == [("Oris", "Dr. Okafor"), ()]


def test_no_engine_for_the_pair_is_unsupported_pair(make_app, clock):
    env = app_with(make_app, {"soniox": Named("soniox", auto=False), "qwen": Named("qwen")}, "soniox")
    free, paid = sign_in(env.client), sign_in(env.client)
    make_paid(env, paid, clock)
    with env.client.websocket_connect(WS, headers=free.headers) as ws:
        ws.send_text(start_message(target="auto"))
        messages, code = drain(ws)
    assert code == 4400 and [(m["type"], m["code"]) for m in messages] == [("error", "unsupported_pair")]
    assert ready_for(env, paid, target="auto")["engine"] == "qwen"  # the capable engine, when allowed
    assert env.store.ledger == []


def test_soniox_answers_unsupported_pair_for_auto_and_cantonese(make_app):
    with ThreadedFakeSoniox(FakeSoniox([])) as server:
        env = make_app(engine=SonioxEngine(API_KEY, url=server.url))
        user = sign_in(env.client)
        for overrides in ({"target": "auto"}, {"target": "yue"}, {"source": "yue", "target": "en"}):
            with env.client.websocket_connect(WS, headers=user.headers) as ws:
                ws.send_text(start_message(**overrides))
                messages, code = drain(ws)
            assert (code, messages[0]["code"]) == (4400, "unsupported_pair"), overrides
        assert server.connections == 0  # refused before anything was opened
        assert env.client.get("/v1/config").json()["features"]["auto_target"] is False


def test_soniox_gets_hints_as_context_terms(make_app):
    plain = StreamParams(source="en", target="es")
    assert "terms" not in build_config(plain)["context"]
    hinted = StreamParams(source="en", target="es", hints=("Oris", "Dr. Okafor"))
    config = build_config(hinted)
    assert config["context"]["terms"] == ["Oris", "Dr. Okafor"]
    assert config["context"]["general"] == build_config(plain)["context"]["general"]
    # the documented context budget (about 10,000 characters) is respected
    huge = StreamParams(source="en", target="es", hints=tuple(f"{i:03d}" + "x" * 57 for i in range(150)))
    terms = build_config(huge)["context"]["terms"]
    assert len(terms) == 100 and sum(map(len, terms)) <= 6000

    with ThreadedFakeSoniox(FakeSoniox([resp(tok("Hi", True, "en"))])) as server:
        env = make_app(engine=SonioxEngine(API_KEY, url=server.url))
        assert ready_for(env, sign_in(env.client), hints=["Oris"], engine="soniox")["engine"] == "soniox"
        assert server.config["context"]["terms"] == ["Oris"]


# --------------------------------------------------------------- target: auto


def test_auto_target_on_the_mock_detects_japanese_after_their_first_turn(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message(target="auto", engine="mock"))
        assert recv(ws)["engine"] == "mock"
        send_audio(ws, 14)
        seen = read_until(ws, lambda m: m["type"] == "turn" and m["final"] and m["to"] == "ja")
        ws.send_text('{"type":"stop"}')
        rest, code = drain(ws)
    assert code == 1000
    messages = seen + rest
    detected = of_type(messages, "detected")
    assert detected == [{"type": "detected", "language": "ja"}]  # exactly once
    at = messages.index(detected[0])
    before, after = of_type(messages[:at], "turn"), of_type(messages[at:], "turn")

    # until then: "you" turns have no translation and to "auto"; "them" turns carry their language
    you_before = [m for m in before if m["speaker"] == "you"]
    assert you_before and all((m["from"], m["to"], m["translation"]) == ("en", "auto", "") for m in you_before)
    assert you_before[-1]["final"] and you_before[-1]["source"] == "Hello, could you help me find the train station?"
    them_before = [m for m in before if m["speaker"] == "them"]
    assert all((m["from"], m["to"]) == ("ja", "en") for m in them_before)
    assert before[-1]["final"] and before[-1]["speaker"] == "them"  # `detected` right after their final turn
    assert before[-1]["source"] == "もちろんです。まっすぐ進んで、角を左に曲がってください。"
    assert before[-1]["translation"] == "Of course. Go straight ahead and turn left at the corner."
    # afterwards the detected language is the target
    final_you = [m for m in after if m["speaker"] == "you" and m["final"]]
    assert (final_you[0]["from"], final_you[0]["to"]) == ("en", "ja")
    assert final_you[0]["translation"] == "ありがとうございます。そこまで歩いてどのくらいかかりますか？"


def test_auto_target_in_listen_mode_and_with_a_japanese_speaking_user(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message(target="auto", mode="listen"))
        recv(ws)
        send_audio(ws, 5)
        seen = read_until(ws, lambda m: m["type"] == "detected")
        ws.send_text('{"type":"stop"}')
        drain(ws)
    assert seen[-1] == {"type": "detected", "language": "ja"}
    assert all((m["speaker"], m["from"], m["to"]) == ("them", "ja", "en") for m in of_type(seen, "turn"))

    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message(source="ja", target="auto", mode="listen"))
        recv(ws)
        send_audio(ws, 6)
        seen = read_until(ws, lambda m: m["type"] == "detected")
        ws.send_text('{"type":"stop"}')
        drain(ws)
    assert seen[-1]["language"] == "en"  # never the user's own language


def test_a_detected_event_on_a_fixed_pair_stream_is_ignored(make_app):
    from .test_refine import Replaying

    turn = Turn("t1", "them", "es", "en", "Hola", "Hello", True)
    env = make_app(engine=Replaying([[Detected("ja"), turn, Detected("ko")]]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 0.1)
        read_until(ws, lambda m: m["type"] == "turn")
        ws.send_text('{"type":"stop"}')
        rest, _ = drain(ws)
    assert of_type(rest, "detected") == []
