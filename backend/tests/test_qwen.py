"""The Qwen live-translate adapter: session config, events -> turns (pure), and
the WebSocket stream against a fake server that replays documented event shapes."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app.engines.base import Detected, EngineError, SpeechActivity, StreamParams, Turn
from app.engines.qwen import (
    QWEN_LANGUAGES,
    ROLE_THEM,
    QwenEngine,
    SessionState,
    normalize_language,
    realtime_url,
    session_update,
)
from app.languages import LANGUAGE_IDS

from .conftest import FRAME, drain, of_type, read_until, recv, send_audio, sign_in, start_message
from .fake_qwen import (
    API_KEY,
    MODEL,
    FakeQwen,
    ThreadedFakeQwen,
    heard,
    heard_done,
    response_done,
    said,
    said_done,
    speech,
    translating,
    utterance,
)

PARAMS = StreamParams(source="en", target="es", mode="conversation", sample_rate=16000, stream_id="s-1",
                      plan="monthly", hints=("Oris", "Dr. Okafor"))
LISTEN = StreamParams(source="en", target="es", mode="listen", stream_id="s-2")
AUTO = StreamParams(source="en", target="auto", mode="conversation", stream_id="s-3")
AUTO_LISTEN = StreamParams(source="en", target="auto", mode="listen", stream_id="s-4")

# What each one-directional session produces for the same two utterances:
# "Hello there" (English, the user) and "¿Qué tal?" (Spanish, the other person).
TO_ES = utterance(1, "Hello there", "en", "Hola ahí") + utterance(2, "¿Qué tal?", "es", "¿Qué tal?")
TO_EN = utterance(1, "Hello there", "en", "Hello there") + utterance(2, "¿Qué tal?", "es", "How are you?")


@pytest.fixture
async def fake():
    servers: list[FakeQwen] = []

    async def start(scripts=None, **kw) -> FakeQwen:
        server = await FakeQwen(scripts, **kw).start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        await server.stop()


def engine_for(server: FakeQwen, **kw: Any) -> QwenEngine:
    return QwenEngine(API_KEY, base_url=server.base_url, model=MODEL, **kw)


async def run(stream, frames: int) -> list[Any]:
    events: list[Any] = []

    async def read() -> None:
        async for event in stream.events():
            events.append(event)

    reader = asyncio.create_task(read())
    for _ in range(frames):
        await stream.send_audio(b"\x01\x02" * (FRAME // 2))
    await stream.finish()
    await asyncio.wait_for(reader, 5)
    await stream.aclose()
    return events


def turns(events: list[Any], speaker: str) -> list[tuple]:
    return [(e.from_lang, e.to_lang, e.source, e.translation, e.final)
            for e in events if isinstance(e, Turn) and e.speaker == speaker]


async def until(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached in time"
        await asyncio.sleep(0.005)


# ------------------------------------------------------------ config and pure


def test_url_and_session_update_follow_the_documented_shape():
    assert realtime_url("wss://ws-1.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime", MODEL) == (
        "wss://ws-1.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime?model=qwen3.8-livetranslate-flash-realtime")
    assert realtime_url("wss://host/realtime?x=1", "m").endswith("?x=1&model=m")
    update = session_update("ja", 16000)
    assert update["type"] == "session.update" and update["event_id"].startswith("event_")
    assert update["session"] == {
        "input_modalities": ["audio"],
        "output_modalities": ["text"],  # no synthesized audio: the app shows text
        "audio": {"input": {"format": {"type": "pcm", "sample_rate": 16000}}},
        "translation": {"language": "ja"},
    }


def test_every_catalog_language_is_a_qwen_language_including_cantonese():
    assert LANGUAGE_IDS <= QWEN_LANGUAGES and "yue" in QWEN_LANGUAGES
    engine = QwenEngine("k", base_url="ws://127.0.0.1:1/x")
    assert engine.supports(PARAMS) and engine.supports(AUTO) and engine.supports(LISTEN)
    assert not engine.supports(StreamParams(source="xx", target="en"))
    assert not engine.supports(StreamParams(source="en", target="xx"))
    assert (engine.name, engine.auto_target) == ("qwen", True)
    with pytest.raises(ValueError):
        QwenEngine("", base_url="ws://x")
    with pytest.raises(ValueError):
        QwenEngine("k", base_url="")


def test_language_codes_are_normalized():
    assert [normalize_language(v) for v in ("zh", "ZH-cn", "yue", " en_US ", "", None, 5)] == [
        "zh", "zh", "yue", "en", None, None, None]


def test_state_pairs_a_translation_with_its_source_item():
    state = SessionState(ROLE_THEM, "en")
    assert state.feed(speech("a1")) is True
    assert state.feed(heard("a1", "¿Qué")) is True
    state.feed(translating("t1", "a1"))
    state.feed(said("t1", "How "))
    state.feed(heard("a1", " tal?"))
    segment = state.segments["a1"]
    assert (segment.text, segment.lang, segment.translation, segment.src_done, segment.tr_done) == (
        "¿Qué tal?", None, "How ", False, False)
    state.feed(heard_done("a1", "¿Qué tal?", "es"))
    state.feed(said("t1", "are you?"))
    state.feed(said_done("t1", "How are you?"))
    assert (segment.lang, segment.translation, segment.src_done, segment.tr_done) == (
        "es", "How are you?", True, True)


def test_state_without_item_links_pairs_in_order_and_response_done_closes():
    state = SessionState(ROLE_THEM, "en")
    state.feed(heard_done("a1", "uno", "es"))
    state.feed(heard_done("a2", "dos", "es"))
    state.feed(said("t1", "one"))  # no conversation.item.created seen: oldest unpaired utterance
    state.feed(said("t2", "two"))
    state.feed(response_done("t1"))
    assert [(s.text, s.translation, s.tr_done) for s in state.segments.values()] == [
        ("uno", "one", True), ("dos", "two", False)]
    state.feed({"type": "conversation.item.input_audio_transcription.failed", "item_id": "a3",
                "error": {"code": "x", "message": "y"}})
    assert state.segments["a3"].src_done and state.segments["a3"].lang is None
    state.feed({"type": "session.finished"})
    assert state.finished
    state.flush()
    assert all(s.src_done and s.tr_done for s in state.segments.values())


# ----------------------------------------------------- against the fake server


async def test_conversation_uses_one_session_per_direction_and_keeps_each_utterance_once(fake):
    server = await fake({"es": TO_ES, "en": TO_EN})
    stream = await engine_for(server).open(PARAMS)
    events = await run(stream, frames=len(TO_ES))

    # the user's English is kept from the into-Spanish session only...
    # (first shown when the transcript completes; the translation then streams in)
    assert turns(events, "you") == [
        ("en", "es", "Hello there", "Hola", False),
        ("en", "es", "Hello there", "Hola ahí", False),
        ("en", "es", "Hello there", "Hola ahí", True),
    ]
    # ...and the Spanish from the into-English session only (no same-language echoes)
    assert turns(events, "them") == [
        ("es", "en", "¿Qué tal?", "How ar", False),
        ("es", "en", "¿Qué tal?", "How are you?", False),
        ("es", "en", "¿Qué tal?", "How are you?", True),
    ]
    ids = {e.speaker: e.id for e in events if isinstance(e, Turn)}
    assert len({e.id for e in events if isinstance(e, Turn)}) == 2 and ids["you"] != ids["them"]
    assert any(isinstance(e, SpeechActivity) for e in events)
    assert not any(isinstance(e, Detected) for e in events)

    # what the vendor saw: two sessions, the same audio in both, a clean finish
    assert sorted(s["target"] for s in server.sessions) == ["en", "es"]
    for record in server.sessions:
        assert record["authorization"] == f"Bearer {API_KEY}"
        assert (record["path"], record["model"]) == ("/api-ws/v1/realtime", MODEL)
        assert record["update"]["session"] == session_update(record["target"], 16000)["session"]
        assert (record["audio_frames"], record["audio_bytes"]) == (len(TO_ES), len(TO_ES) * FRAME)
        assert record["finished_by_client"] is True
        assert record["event_types"][0] == "session.update" and record["event_types"][-1] == "session.finish"
        sent = json.dumps(record["update"])
        assert API_KEY not in sent and "Oris" not in sent and "corpus" not in sent  # hints are not sent


async def test_listen_mode_is_one_session_and_drops_the_users_own_voice(fake):
    server = await fake({"en": TO_EN})
    events = await run(await engine_for(server).open(LISTEN), frames=len(TO_EN))
    assert [s["target"] for s in server.sessions] == ["en"]
    assert turns(events, "you") == []
    assert turns(events, "them") == [
        ("es", "en", "¿Qué tal?", "How ar", False),
        ("es", "en", "¿Qué tal?", "How are you?", False),
        ("es", "en", "¿Qué tal?", "How are you?", True),
    ]


async def test_a_turn_is_held_until_its_language_is_known_and_flushed_at_the_end(fake):
    script = [
        [speech("a1"), heard("a1", "¿Dónde está")],
        [translating("t1", "a1"), said("t1", "Where is")],
        [heard_done("a1", "¿Dónde está la estación?", "es")],
    ]
    stream = await engine_for(await fake({"en": script})).open(LISTEN)
    events: list[Any] = []

    async def read() -> None:
        async for event in stream.events():
            events.append(event)

    reader = asyncio.create_task(read())
    await stream.send_audio(b"\x00" * FRAME)
    await stream.send_audio(b"\x00" * FRAME)
    await until(lambda: len(events) >= 1)
    await asyncio.sleep(0.05)
    assert not any(isinstance(e, Turn) for e in events)  # Spanish? English? not known yet
    await stream.send_audio(b"\x00" * FRAME)
    await until(lambda: any(isinstance(e, Turn) for e in events))
    await stream.finish()  # the translation never completed: the turn is closed with what there is
    await asyncio.wait_for(reader, 5)
    await stream.aclose()
    assert turns(events, "them") == [
        ("es", "en", "¿Dónde está la estación?", "Where is", False),
        ("es", "en", "¿Dónde está la estación?", "Where is", True),
    ]


async def test_a_transcript_without_a_language_is_never_shown(fake):
    script = [[heard_done("a1", "mystery words", None), translating("t1", "a1"), said_done("t1", "???")]]
    events = await run(await engine_for(await fake({"en": script})).open(LISTEN), frames=1)
    assert not any(isinstance(e, Turn) for e in events)


async def test_auto_target_listen_reports_the_detected_language_once(fake):
    script = (utterance(1, "Hello there", "en", "Hello there")
              + utterance(2, "こんにちは", "ja", "Hello")
              + utterance(3, "ありがとう", "ja", "Thank you"))
    server = await fake({"en": script})
    events = await run(await engine_for(server).open(AUTO_LISTEN), frames=len(script))
    assert len(server.sessions) == 1
    assert [e.language for e in events if isinstance(e, Detected)] == ["ja"]
    assert turns(events, "you") == []
    assert [t for t in turns(events, "them") if t[-1]] == [
        ("ja", "en", "こんにちは", "Hello", True), ("ja", "en", "ありがとう", "Thank you", True)]
    kinds = [type(e).__name__ for e in events if not isinstance(e, SpeechActivity)]
    assert kinds.index("Detected") == 1  # right after the first sight of their first turn


async def test_auto_target_conversation_opens_the_second_direction_once_the_language_is_known(fake):
    into_en = (utterance(1, "Hello", "en", "Hello")
               + utterance(2, "こんにちは", "ja", "Hello")
               + utterance(3, "Where is the station?", "en", "Where is the station?"))
    into_ja = utterance(3, "Where is the station?", "en", "駅はどこですか？")
    server = await fake({"en": into_en, "ja": into_ja})
    stream = await engine_for(server).open(AUTO)
    assert [s["target"] for s in server.sessions] == ["en"]  # the other language is unknown
    events: list[Any] = []

    async def read() -> None:
        async for event in stream.events():
            events.append(event)

    reader = asyncio.create_task(read())
    for _ in range(8):
        await stream.send_audio(b"\x00" * FRAME)
    await until(stream._has_you_session)  # detected "ja": the into-Japanese session is live
    for _ in range(4):
        await stream.send_audio(b"\x00" * FRAME)
    await stream.finish()
    await asyncio.wait_for(reader, 5)
    await stream.aclose()

    assert [s["target"] for s in server.sessions] == ["en", "ja"]
    assert [e.language for e in events if isinstance(e, Detected)] == ["ja"]
    assert turns(events, "you") == [
        ("en", "auto", "Hello", "", True),  # before detection: nothing to translate into
        ("en", "ja", "Where is the station?", "駅はどこ", False),
        ("en", "ja", "Where is the station?", "駅はどこですか？", False),
        ("en", "ja", "Where is the station?", "駅はどこですか？", True),
    ]
    assert [t for t in turns(events, "them") if t[-1]] == [("ja", "en", "こんにちは", "Hello", True)]
    assert server.session("ja")["audio_frames"] == 4 and server.session("en")["audio_frames"] == 12


async def test_a_language_outside_the_catalog_is_not_reported_as_detected(fake):
    script = utterance(1, "Buongiorno a tutti", "it", "Good morning everyone")
    events = await run(await engine_for(await fake({"en": script})).open(AUTO_LISTEN), frames=len(script))
    assert not any(isinstance(e, Detected) for e in events)
    assert turns(events, "them")[-1] == ("it", "en", "Buongiorno a tutti", "Good morning everyone", True)


# -------------------------------------------------------------------- failures


async def test_wrong_key_rejected_update_and_unreachable_vendor_fail_at_open(fake):
    server = await fake({})
    with pytest.raises(EngineError):
        await QwenEngine("wrong-key", base_url=server.base_url, open_timeout=2).open(LISTEN)
    rejecting = await fake({}, reject_update=True)
    with pytest.raises(EngineError) as excinfo:
        await engine_for(rejecting, open_timeout=2).open(PARAMS)
    assert excinfo.value.code == "invalid_value"
    with pytest.raises(EngineError):
        await QwenEngine(API_KEY, base_url="ws://127.0.0.1:9/realtime", open_timeout=1).open(LISTEN)
    with pytest.raises(EngineError) as unsupported:
        await engine_for(server).open(StreamParams(source="xx", target="en"))
    assert unsupported.value.code == "unsupported_pair"


async def test_vendor_dropping_the_connection_is_an_engine_error(fake):
    server = await fake({"en": TO_EN, "es": TO_ES}, drop_after_frames=2)
    stream = await engine_for(server).open(PARAMS)
    with pytest.raises(EngineError):
        async def pump() -> None:
            for _ in range(50):
                await stream.send_audio(b"\x00" * FRAME)
                await asyncio.sleep(0.01)

        task = asyncio.create_task(pump())
        try:
            async for _ in stream.events():
                pass
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    await stream.aclose()
    await stream.aclose()  # safe twice


async def test_vendor_error_event_becomes_an_engine_error_with_its_code(fake):
    server = await fake({"en": TO_EN}, error_after_frames=1)
    stream = await engine_for(server).open(LISTEN)
    await stream.send_audio(b"\x00" * FRAME)
    with pytest.raises(EngineError) as excinfo:
        async for _ in stream.events():
            pass
    assert excinfo.value.code == "internal_error"
    with pytest.raises(EngineError):
        await stream.send_audio(b"\x00" * FRAME)
    await stream.aclose()


# --------------------------------- client -> relay -> QwenEngine -> fake vendor


def test_relay_with_the_qwen_engine_end_to_end(make_app):
    with ThreadedFakeQwen(FakeQwen({"es": TO_ES, "en": TO_EN})) as server:
        env = make_app(engine=QwenEngine(API_KEY, base_url=server.base_url, model=MODEL))
        user = sign_in(env.client)
        with env.client.websocket_connect("/v1/interpret", headers=user.headers) as ws:
            ws.send_text(start_message(engine="qwen", hints=["Oris"]))
            ready = recv(ws)
            assert ready["engine"] == "qwen"
            send_audio(ws, len(TO_ES) * 0.1)
            seen = read_until(ws, lambda m: m["type"] == "turn" and m["speaker"] == "them" and m["final"])
            ws.send_text('{"type":"stop"}')
            rest, code = drain(ws)
        assert code == 1000
        finals = [m for m in of_type(seen + rest, "turn") if m["final"]]
        assert sorted((m["speaker"], m["from"], m["to"], m["source"], m["translation"]) for m in finals) == [
            ("them", "es", "en", "¿Qué tal?", "How are you?"),
            ("you", "en", "es", "Hello there", "Hola ahí"),
        ]
        assert rest[-1] == {"type": "ended", "seconds": 0, "remaining_seconds": 2100}
        assert all(s["finished_by_client"] and s["audio_bytes"] == len(TO_ES) * FRAME for s in server.sessions)


def test_relay_reports_a_qwen_failure_as_engine_unavailable(make_app):
    with ThreadedFakeQwen(FakeQwen({}, drop_after_frames=3)) as server:
        env = make_app(engine=QwenEngine(API_KEY, base_url=server.base_url))
        user = sign_in(env.client)
        with env.client.websocket_connect("/v1/interpret", headers=user.headers) as ws:
            ws.send_text(start_message())
            recv(ws)
            send_audio(ws, 0.5)
            messages, code = drain(ws)
        assert code == 4500
        assert [(m["type"], m.get("code")) for m in messages] == [("error", "engine_unavailable"), ("ended", None)]
