"""WS /v1/interpret with the mock engine, through FastAPI's WebSocket test client.

Audio is sent as fast as the test can push it; the mock engine and the meter
are paced by bytes, so nothing here depends on wall-clock time. The relay's
wall-clock timers (idle, max length) use the injected FakeMonotonic.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Optional

import pytest

from app.engines.base import EngineError, SpeechActivity, StreamParams, Turn
from app.engines.mock import MockEngine, MockLine
from app.store import MemoryStore, StoreError

from .conftest import (
    BYTES_PER_SECOND,
    FRAME,
    drain,
    of_type,
    read_until,
    recv,
    send_audio,
    sign_in,
    start_message,
)

WS = "/v1/interpret"
LONG_LINE = MockLine("you", " ".join(f"word{i}" for i in range(2000)), " ".join(f"palabra{i}" for i in range(2000)))


def mock_turns(seconds: float, stream_id: str, *, source="en", target="es", mode="conversation",
               engine: Optional[MockEngine] = None, finish: bool = False) -> list[dict]:
    """The `turn` messages the mock engine emits for `seconds` of audio."""

    async def run() -> list[dict]:
        stream = await (engine or MockEngine()).open(
            StreamParams(source=source, target=target, mode=mode, stream_id=stream_id)
        )
        out: list[dict] = []

        async def collect() -> None:
            async for event in stream.events():
                if isinstance(event, Turn):
                    out.append(event.message())

        task = asyncio.create_task(collect())
        for _ in range(round(seconds * BYTES_PER_SECOND / FRAME)):
            await stream.send_audio(b"\x00" * FRAME)
        if finish:
            await stream.finish()  # as after {"type":"stop"}: the open turn is flushed as final
        else:
            await stream.aclose()
        await task
        return out

    return asyncio.run(run())


def ledger_seconds(store: MemoryStore) -> int:
    return sum(r.seconds for r in store.ledger if r.kind == "debit")


def wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition not reached in time")


# ---------------------------------------------------------------- happy path


def test_ready_turns_usage_ended(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        ready = recv(ws)
        assert ready == {
            "type": "ready",
            "stream_id": ready["stream_id"],
            "engine": "mock",
            "plan": "free",
            "remaining_seconds": 1800,
        }
        uuid.UUID(ready["stream_id"])
        send_audio(ws, 12.5)
        ws.send_text(json.dumps({"type": "stop"}))
        messages, code = drain(ws)

    assert code == 1000
    # exact, deterministic transcript: identical to driving the mock engine directly
    expected = mock_turns(12.5, ready["stream_id"], finish=True)
    assert of_type(messages, "turn") == expected
    assert len(expected) > 30
    first = expected[0]
    assert first == {
        "type": "turn", "id": first["id"], "speaker": "you", "from": "en", "to": "es",
        "source": "Hello,", "translation": "", "final": False,
    }
    finals = [m for m in expected if m["final"]]
    assert finals[0]["source"] == "Hello, could you help me find the train station?"
    assert finals[0]["translation"] == "Hola, ¿podría ayudarme a encontrar la estación de tren?"
    assert (finals[1]["speaker"], finals[1]["from"], finals[1]["to"]) == ("them", "es", "en")
    assert finals[1]["translation"] == "Of course. Go straight ahead and turn left at the corner."
    # stop mid-turn: the engine flushed the open turn as final before `ended`
    assert expected[-1]["final"] is True and messages[-1]["type"] == "ended"

    # metering: one debit per 10 s of audio, then the partial at close (whole seconds only)
    assert of_type(messages, "usage") == [
        {"type": "usage", "used_seconds": 10, "remaining_seconds": 1790},
        {"type": "usage", "used_seconds": 12, "remaining_seconds": 1788},
    ]
    assert messages[-1] == {"type": "ended", "seconds": 12, "remaining_seconds": 1788}
    assert of_type(messages, "warning") == [] and of_type(messages, "limit") == []
    sid = ready["stream_id"]
    assert [(r.idempotency_key, r.bucket, r.seconds) for r in env.store.ledger] == [
        (f"{sid}:0", "welcome", 10),
        (f"{sid}:1", "welcome", 2),
    ]
    me = env.client.get("/v1/me", headers=user.headers).json()
    assert me["usage"]["remaining_seconds"] == 1788 and me["usage"]["used_today_seconds"] == 12


def test_listen_mode_and_other_languages(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message(source="ar", target="ja", mode="listen", tone="Formal"))
        ready = recv(ws)
        send_audio(ws, 4)
        ws.send_text('{"type":"stop"}')
        messages, code = drain(ws)
    turns = of_type(messages, "turn")
    assert turns == mock_turns(4, ready["stream_id"], source="ar", target="ja", mode="listen", finish=True)
    # listen mode: only the other side is heard, translated into the user's language
    assert {(t["speaker"], t["from"], t["to"]) for t in turns} == {("them", "ja", "ar")}
    assert turns[0]["source"] == "こん"
    assert code == 1000


def test_start_defaults_and_ping_pong(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(json.dumps({"type": "start", "source": "en", "target": "fr"}))  # everything else defaults
        assert recv(ws)["type"] == "ready"
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}
        ws.send_text('{"type":"something-from-a-newer-app"}')  # ignored
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}
        ws.send_text('{"type":"stop"}')
        messages, code = drain(ws)
    assert messages == [{"type": "ended", "seconds": 0, "remaining_seconds": 1800}]
    assert code == 1000 and env.store.ledger == []


# ------------------------------------------------------------- start failures


def test_no_token_closes_4401(env):
    with env.client.websocket_connect(WS) as ws:
        messages, code = drain(ws)
    assert code == 4401
    assert messages == [{"type": "error", "code": "unauthorized", "message": "Missing or invalid access token."}]


def test_bad_or_expired_token_closes_4401(env, clock):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers={"Authorization": "Bearer garbage"}) as ws:
        assert drain(ws)[1] == 4401
    clock.advance(hours=1, seconds=1)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        assert drain(ws)[1] == 4401


def test_deleted_user_closes_4401(env):
    user = sign_in(env.client)
    assert env.client.delete("/v1/me", headers=user.headers).status_code == 204
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        assert drain(ws)[1] == 4401


@pytest.mark.parametrize(
    "first, error_code",
    [
        ("this is not json", "bad_request"),
        (json.dumps({"type": "stop"}), "bad_request"),
        (json.dumps(["start"]), "bad_request"),
        (start_message(source="en", target="xx"), "unsupported_pair"),
        (start_message(source="tlh", target="es"), "unsupported_pair"),
        (start_message(source="en", target="en"), "unsupported_pair"),
        (json.dumps({"type": "start", "source": "en"}), "bad_request"),
        (start_message(mode="telepathy"), "bad_request"),
        (start_message(tone="Sarcastic"), "bad_request"),
        (start_message(client_session_id="not-a-uuid"), "bad_request"),
        (start_message(audio={"format": "opus", "sample_rate": 16000, "channels": 1}), "bad_request"),
        (start_message(audio={"format": "pcm_s16le", "sample_rate": 12345, "channels": 1}), "bad_request"),
        (start_message(audio={"format": "pcm_s16le", "sample_rate": 16000, "channels": 2}), "bad_request"),
    ],
)
def test_bad_start_closes_4400(env, first, error_code):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(first)
        messages, code = drain(ws)
    assert code == 4400
    assert len(messages) == 1
    assert (messages[0]["type"], messages[0]["code"]) == ("error", error_code)
    assert env.store.ledger == []


def test_binary_before_start_closes_4400(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_bytes(b"\x00" * FRAME)
        messages, code = drain(ws)
    assert code == 4400 and messages[0]["code"] == "bad_request"


def test_no_start_message_times_out_with_4400(make_app):
    env = make_app(start_timeout_seconds=0.05)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        messages, code = drain(ws)
    assert code == 4400 and messages[0]["code"] == "bad_request"


def test_zero_balance_at_start_sends_limit_and_closes_4402(make_app):
    env = make_app(daily_seconds=0, welcome_seconds=0)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        messages, code = drain(ws)
    assert code == 4402
    assert messages == [
        {"type": "limit", "code": "daily_limit", "resets_at": "2026-12-07T00:00:00Z", "grace_seconds": 0}
    ]
    assert env.store.ledger == []


# ----------------------------------------------------------- running out


def test_running_out_mid_stream_warning_limit_grace_ended(make_app):
    """70 s allowance, one endless turn: warning at 60, limit at 0, a full
    20 s of unbilled grace, then ended + 4402. Exactly 70 s are billed."""
    env = make_app(daily_seconds=70, welcome_seconds=0, engine=MockEngine([LONG_LINE]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        ready = recv(ws)
        assert ready["remaining_seconds"] == 70
        send_audio(ws, 1)
        read_until(ws, lambda m: m["type"] == "turn")  # a turn is open before the limit
        send_audio(ws, 69)  # 70 s in total: the balance is gone
        before = read_until(ws, lambda m: m["type"] == "limit")
        send_audio(ws, 30)  # the client keeps talking; only 20 s of it is accepted
        after, code = drain(ws)

    assert code == 4402
    assert of_type(before, "warning") == [{"type": "warning", "code": "low_balance", "remaining_seconds": 60}]
    assert of_type(before, "usage") == [
        {"type": "usage", "used_seconds": 10 * n, "remaining_seconds": 70 - 10 * n} for n in range(1, 8)
    ]
    # the warning comes right after the first debit, i.e. at exactly 60 s left
    kinds = [m["type"] for m in before if m["type"] != "turn"]
    assert kinds == ["usage", "warning"] + ["usage"] * 6 + ["limit"]
    assert before[-1] == {
        "type": "limit", "code": "daily_limit", "resets_at": "2026-12-07T00:00:00Z", "grace_seconds": 20,
    }
    # grace: turns keep flowing, nothing more is billed, no second warning
    assert [m["type"] for m in after if m["type"] != "turn"] == ["ended"]
    assert after[-1] == {"type": "ended", "seconds": 70, "remaining_seconds": 0}
    grace_turns = of_type(after, "turn")
    assert grace_turns and grace_turns[-1]["final"] is True  # flushed when grace ran out
    # the mock speaks one word per 300 ms: 70 s billed + 20 s grace = 90 s -> 300 words, not 333
    assert len(grace_turns[-1]["source"].split()) == 300

    assert ledger_seconds(env.store) == 70
    assert [r.seconds for r in env.store.ledger] == [10] * 7
    sid = ready["stream_id"]
    assert [r.idempotency_key for r in env.store.ledger] == [f"{sid}:{n}" for n in range(7)]

    # and the next attempt is refused at start
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        messages, code = drain(ws)
    assert (messages[0]["type"], messages[0]["grace_seconds"], code) == ("limit", 0, 4402)


def test_grace_ends_as_soon_as_the_current_turn_finishes(make_app):
    """25 s allowance with the default script: at 25.0 s the third line is
    mid-sentence; it becomes final at 27.0 s of audio, so grace lasts 2 s, not 20."""
    env = make_app(daily_seconds=25, welcome_seconds=0)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        ready = recv(ws)
        sid = ready["stream_id"]
        # starting under 60 s: the warning is sent straight away, once
        assert recv(ws) == {"type": "warning", "code": "low_balance", "remaining_seconds": 25}
        expected_before = mock_turns(24.9, sid)
        send_audio(ws, 24.9)
        seen = read_until(ws, lambda m: m == expected_before[-1])
        assert expected_before[-1]["final"] is False  # somebody is mid-sentence
        send_audio(ws, 0.1)  # 25.0 s: the last 5 s are debited and the balance is 0
        seen += read_until(ws, lambda m: m["type"] == "limit")
        send_audio(ws, 10)
        after, code = drain(ws)

    assert code == 4402
    assert seen[-1]["grace_seconds"] == 20 and seen[-1]["code"] == "daily_limit"
    assert of_type(seen, "usage")[-1] == {"type": "usage", "used_seconds": 25, "remaining_seconds": 0}
    assert of_type(seen, "warning") == []  # only the one at the start
    all_turns = of_type(seen, "turn") + of_type(after, "turn")
    full = mock_turns(27.0, sid)
    assert all_turns == full  # every snapshot up to the end of that sentence, nothing after
    assert all_turns[-1]["final"] is True
    assert all_turns[-1]["source"] == "Thank you. How long does it take to walk there?"
    assert after[-1] == {"type": "ended", "seconds": 25, "remaining_seconds": 0}
    assert [r.seconds for r in env.store.ledger] == [10, 10, 5]


def test_limit_with_nobody_speaking_ends_immediately(make_app):
    silent = MockEngine([])  # an engine that never hears anything
    env = make_app(daily_seconds=3, welcome_seconds=0, engine=silent)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 5)
        messages, code = drain(ws)
    assert code == 4402
    assert [m["type"] for m in messages] == ["warning", "usage", "limit", "ended"]
    assert messages[-1] == {"type": "ended", "seconds": 3, "remaining_seconds": 0}
    assert ledger_seconds(env.store) == 3


def test_welcome_used_code_when_this_stream_finishes_the_welcome_allowance(make_app):
    env = make_app(daily_seconds=5, welcome_seconds=7, engine=MockEngine([]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 13)
        messages, code = drain(ws)
    limit = of_type(messages, "limit")[0]
    assert (limit["code"], code) == ("welcome_used", 4402)
    assert [(r.bucket, r.seconds) for r in env.store.ledger] == [("welcome", 7)]
    assert messages[-1]["seconds"] == 7  # the 5 daily seconds wait for tomorrow
    # still the paywall on the next try today; tomorrow the daily seconds are there
    usage = env.client.get("/v1/me", headers=user.headers).json()["usage"]
    assert (usage["remaining_seconds"], usage["phase"], usage["limit_code"]) == (0, "daily", "welcome_used")


def test_paid_plan_bills_the_plan_bucket_and_reports_plan_limit(make_app, clock):
    from app.models import TransactionUpdate

    env = make_app(plan_seconds=15, engine=MockEngine([]))
    user = sign_in(env.client)
    asyncio.run(env.store.apply_transaction(
        TransactionUpdate("otid-9", "tx-9", "com.xectalabs.oris.premium.monthly", "monthly",
                          clock(), clock().replace(year=2027)),
        user_id=user.user_id,
    ))
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        ready = recv(ws)
        assert (ready["plan"], ready["remaining_seconds"]) == ("monthly", 15)
        send_audio(ws, 16)
        messages, code = drain(ws)
    limit = of_type(messages, "limit")[0]
    assert (limit["code"], limit["resets_at"], code) == ("plan_limit", "2027-01-06T12:00:00Z", 4402)
    assert [(r.bucket, r.seconds, r.entitlement_id) for r in env.store.ledger] == [
        ("plan", 10, "otid-9"), ("plan", 5, "otid-9")]


# ------------------------------------------------------- client disappears


def test_client_vanishing_still_writes_the_final_debit(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        ready = recv(ws)
        send_audio(ws, 13.7)
        ws.send_text('{"type":"ping"}')
        seen = read_until(ws, lambda m: m["type"] == "pong")  # the server has received all of it
        assert of_type(seen, "usage") == [{"type": "usage", "used_seconds": 10, "remaining_seconds": 1790}]
        # ... and the client just goes away: no stop message
    wait_for(lambda: ledger_seconds(env.store) == 13)
    sid = ready["stream_id"]
    assert [(r.idempotency_key, r.seconds) for r in env.store.ledger] == [(f"{sid}:0", 10), (f"{sid}:1", 3)]


def test_client_vanishing_before_any_tick_is_billed_for_whole_seconds_only(env):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 0.9)
        ws.send_text('{"type":"ping"}')
        read_until(ws, lambda m: m["type"] == "pong")
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 4.2)
        ws.send_text('{"type":"ping"}')
        read_until(ws, lambda m: m["type"] == "pong")
    wait_for(lambda: ledger_seconds(env.store) == 4)
    assert [r.seconds for r in env.store.ledger] == [4]  # the 0.9 s stream cost nothing


# --------------------------------------------------------------- timers


class SilentEngine:
    """Accepts audio, never reports speech."""

    name = "silent"

    def __init__(self) -> None:
        self.closed = 0

    async def open(self, params: StreamParams) -> "SilentEngine._Stream":
        return self._Stream(self)

    async def aclose(self) -> None:
        return None

    class _Stream:
        def __init__(self, engine: "SilentEngine") -> None:
            self._engine = engine
            self._done = asyncio.Event()

        async def send_audio(self, pcm: bytes) -> None:
            return None

        async def finish(self) -> None:
            self._done.set()

        async def events(self):
            await self._done.wait()
            return
            yield  # pragma: no cover

        async def aclose(self) -> None:
            self._engine.closed += 1
            self._done.set()


def test_silence_never_ends_a_conversation(make_app, mono):
    env = make_app(engine=SilentEngine())
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        mono.advance(3600)  # an hour without a word
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}
        ws.send_text('{"type":"stop"}')
        _, code = drain(ws)
    assert code == 1000


def test_idle_timeout_when_configured_closes_4408(make_app, mono):
    engine = SilentEngine()
    env = make_app(engine=engine, idle_timeout_seconds=90)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        assert recv(ws)["engine"] == "silent"
        send_audio(ws, 3.5)
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}
        mono.advance(89)
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}  # still open at 89 s
        mono.advance(2)
        messages, code = drain(ws)
    assert code == 4408
    assert messages == [
        {"type": "usage", "used_seconds": 3, "remaining_seconds": 1797},
        {"type": "ended", "seconds": 3, "remaining_seconds": 1797},
    ]
    assert engine.closed == 1


def test_speech_keeps_the_stream_alive_past_90_seconds(env, mono):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        for _ in range(3):
            mono.advance(60)
            send_audio(ws, 1)  # the mock engine reports speech on every word
            read_until(ws, lambda m: m["type"] == "turn")
        ws.send_text('{"type":"ping"}')
        read_until(ws, lambda m: m["type"] == "pong")
        ws.send_text('{"type":"stop"}')
        _, code = drain(ws)
    assert code == 1000


def test_max_stream_length(env, mono):
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 2)
        read_until(ws, lambda m: m["type"] == "turn")
        mono.advance(17400)
        messages, code = drain(ws)
    assert code == 1000
    assert messages[-1] == {"type": "ended", "seconds": 2, "remaining_seconds": 1798}


# ------------------------------------------------------- engine failures


class FailingEngine:
    name = "flaky"

    def __init__(self, fail_open: bool = False, fail_after_bytes: int = 0) -> None:
        self.fail_open = fail_open
        self.fail_after_bytes = fail_after_bytes

    async def open(self, params: StreamParams):
        if self.fail_open:
            raise EngineError("vendor is down")
        return self._Stream(self.fail_after_bytes)

    async def aclose(self) -> None:
        return None

    class _Stream:
        def __init__(self, fail_after: int) -> None:
            self._left = fail_after
            self._queue: asyncio.Queue = asyncio.Queue()

        async def send_audio(self, pcm: bytes) -> None:
            self._left -= len(pcm)
            if self._left <= 0:
                await self._queue.put(EngineError("socket dropped"))

        async def finish(self) -> None:
            await self._queue.put(None)

        async def events(self):
            yield SpeechActivity()
            while True:
                item = await self._queue.get()
                if item is None:
                    return
                raise item

        async def aclose(self) -> None:
            return None


def test_engine_unavailable_at_start_closes_4500(make_app):
    env = make_app(engine=FailingEngine(fail_open=True))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        messages, code = drain(ws)
    assert code == 4500
    assert [(m["type"], m["code"]) for m in messages] == [("error", "engine_unavailable")]


def test_engine_failure_mid_stream_bills_what_was_received_and_closes_4500(make_app):
    env = make_app(engine=FailingEngine(fail_after_bytes=int(12.5 * BYTES_PER_SECOND)))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 12.5)
        messages, code = drain(ws)
    assert code == 4500
    assert [m["type"] for m in messages] == ["usage", "usage", "error", "ended"]
    assert messages[2]["code"] == "engine_unavailable"
    assert messages[3]["seconds"] == 12 and ledger_seconds(env.store) == 12


def test_routed_engine_that_is_not_configured_closes_4500(make_app):
    env = make_app()
    env.app.state.ctx.engines.default = "soniox"  # no key configured in this app
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        messages, code = drain(ws)
    assert code == 4500 and messages[0]["code"] == "engine_unavailable"


# ------------------------------------------------------- misbehaving clients


def test_oversized_audio_frame_closes_4400(make_app):
    env = make_app(max_audio_frame_bytes=64_000)
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 2)
        ws.send_bytes(b"\x00" * 64_002)
        messages, code = drain(ws)
    assert code == 4400
    assert [m["type"] for m in messages if m["type"] != "turn"] == ["usage", "error", "ended"]
    assert messages[-1]["seconds"] == 2 and ledger_seconds(env.store) == 2


def test_second_start_or_garbage_text_closes_4400(env):
    user = sign_in(env.client)
    for bad in (start_message(), "not json"):
        with env.client.websocket_connect(WS, headers=user.headers) as ws:
            ws.send_text(start_message())
            recv(ws)
            ws.send_text(bad)
            messages, code = drain(ws)
        assert code == 4400 and messages[0]["code"] == "bad_request"


def test_one_big_frame_is_metered_like_many_small_ones(make_app):
    env = make_app(daily_seconds=25, welcome_seconds=0, engine=MockEngine([]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        recv(ws)  # warning
        ws.send_bytes(b"\x00" * (8 * BYTES_PER_SECOND - 2))  # 7.99.. s -> 7 whole seconds so far
        ws.send_bytes(b"\x00" * (8 * BYTES_PER_SECOND))
        ws.send_bytes(b"\x00" * (8 * BYTES_PER_SECOND))
        ws.send_bytes(b"\x00" * (8 * BYTES_PER_SECOND))  # 32 s received, 25 available
        messages, code = drain(ws)
    assert code == 4402
    assert [r.seconds for r in env.store.ledger] == [10, 10, 5]
    assert messages[-1] == {"type": "ended", "seconds": 25, "remaining_seconds": 0}


# ------------------------------------------------------- store trouble


class FlakyStore(MemoryStore):
    """Fails the next `fail_next` debits; optionally AFTER writing them
    (the response was lost, the charge happened)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fail_next = 0
        self.commit_before_failing = False
        self.calls: list[tuple[str, int]] = []

    async def debit(self, user_id, install_hash, seconds, idempotency_key):
        self.calls.append((idempotency_key, seconds))
        if self.fail_next > 0:
            self.fail_next -= 1
            if self.commit_before_failing:
                await super().debit(user_id, install_hash, seconds, idempotency_key)
            raise StoreError("database unreachable", transient=True)
        return await super().debit(user_id, install_hash, seconds, idempotency_key)


@pytest.mark.parametrize("committed", [False, True], ids=["write-lost", "response-lost"])
def test_a_failed_debit_is_retried_with_the_same_key_and_never_double_charges(make_app, clock, mono, committed):
    store = FlakyStore(clock=clock)
    env = make_app(store=store, engine=MockEngine([]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        sid = recv(ws)["stream_id"]
        store.fail_next, store.commit_before_failing = 1, committed
        send_audio(ws, 10)  # tick 0 is attempted and fails
        ws.send_text('{"type":"ping"}')
        assert recv(ws) == {"type": "pong"}
        mono.advance(3)  # past the retry backoff
        send_audio(ws, 12)  # 22 s in total
        ws.send_text('{"type":"stop"}')
        messages, code = drain(ws)
    assert code == 1000
    assert store.calls == [(f"{sid}:0", 10), (f"{sid}:0", 10), (f"{sid}:1", 10), (f"{sid}:2", 2)]
    assert [(r.idempotency_key, r.seconds) for r in store.ledger] == [
        (f"{sid}:0", 10), (f"{sid}:1", 10), (f"{sid}:2", 2)]
    assert messages[-1] == {"type": "ended", "seconds": 22, "remaining_seconds": 1778}


def test_store_down_for_good_ends_the_stream_with_4500(make_app, clock, mono):
    store = FlakyStore(clock=clock)
    env = make_app(store=store, engine=MockEngine([]))
    user = sign_in(env.client)
    with env.client.websocket_connect(WS, headers=user.headers) as ws:
        ws.send_text(start_message())
        sid = recv(ws)["stream_id"]
        store.fail_next = 10**6
        send_audio(ws, 10)  # attempt 1
        for backoff in (2, 4, 8):  # attempts 2, 3, 4: each only after its backoff has passed
            ws.send_text('{"type":"ping"}')
            assert recv(ws) == {"type": "pong"}
            mono.advance(backoff + 1)
            send_audio(ws, 1)
        messages, code = drain(ws)
    assert code == 4500
    assert [(m["type"], m.get("code")) for m in messages] == [("error", "engine_unavailable"), ("ended", None)]
    assert messages[-1] == {"type": "ended", "seconds": 0, "remaining_seconds": 1800}
    assert store.ledger == []
    # 4 live attempts + 3 at close, always the same tick with the same amount
    assert store.calls == [(f"{sid}:0", 10)] * 7
