"""The Soniox adapter: config building, token -> turn assembly (pure), and the
WebSocket stream against a fake server that replays documented message shapes."""

from __future__ import annotations

import asyncio
import itertools
import json
from typing import Any

import pytest

from app.engines import soniox as soniox_module
from app.engines.base import EngineError, SpeechActivity, StreamParams, Turn
from app.engines.soniox import CONTEXT_TEXT, SonioxEngine, TurnAssembler, build_config

from .conftest import FRAME, drain, of_type, read_until, recv, send_audio, sign_in, start_message
from .fake_soniox import API_KEY, END, FakeSoniox, ThreadedFakeSoniox, resp, tok, tr

PARAMS = StreamParams(source="en", target="es", mode="conversation", tone="Formal",
                      sample_rate=16000, channels=1, stream_id="stream-1")
LISTEN = StreamParams(source="en", target="es", mode="listen", stream_id="stream-2")


def assembler(params: StreamParams = PARAMS) -> TurnAssembler:
    ids = (f"turn-{n}" for n in itertools.count(1))
    return TurnAssembler(params, id_factory=lambda: next(ids))


def turns(events: list[Any]) -> list[tuple]:
    return [(e.id, e.speaker, e.from_lang, e.to_lang, e.source, e.translation, e.final)
            for e in events if isinstance(e, Turn)]


# -------------------------------------------------------------------- config


def test_config_for_conversation_mode_is_two_way():
    config = build_config(PARAMS, "stt-rt-v6")
    assert config == {
        "model": "stt-rt-v6",
        "audio_format": "pcm_s16le",
        "sample_rate": 16000,
        "num_channels": 1,
        "language_hints": ["en", "es"],
        "language_hints_strict": True,
        "enable_language_identification": True,
        "enable_endpoint_detection": True,
        "endpoint_sensitivity": -0.4,
        "max_endpoint_delay_ms": 3000,
        "translation": {"type": "two_way", "language_a": "en", "language_b": "es"},
        "context": {"general": [
            {"key": "setting", "value": "Live interpreted conversation between two people"},
            {"key": "languages", "value": "English and Spanish"},
            {"key": "translation style", "value": "formal and polite register"},
        ], "text": CONTEXT_TEXT},
        "client_reference_id": "stream-1",
    }
    assert "api_key" not in config  # the key travels with the connection, never in the config


def test_config_for_listen_mode_is_one_way_into_the_users_language():
    config = build_config(LISTEN)
    assert config["translation"] == {"type": "one_way", "target_language": "en"}
    assert config["language_hints"] == ["es", "en"]
    assert config["model"] == "stt-rt-v6"
    assert config["context"]["general"][2]["value"] == "natural, everyday spoken language"


# ------------------------------------------------------- tokens -> turns (pure)


def test_non_final_tokens_are_replaced_and_final_tokens_accumulate():
    a = assembler()
    first = a.feed(resp(tok("Hel", False, "en"), tok("lo", False, "en")))
    assert isinstance(first[0], SpeechActivity)
    assert turns(first) == [("turn-1", "you", "en", "es", "Hello", "", False)]
    # the model changes its mind about the non-final part
    second = a.feed(resp(tok("Hello", True, "en"), tok(" every", False, "en")))
    assert turns(second) == [("turn-1", "you", "en", "es", "Hello every", "", False)]
    third = a.feed(resp(tok(" everyone", True, "en"), tr("Hola", False, "es", "en")))
    assert turns(third) == [("turn-1", "you", "en", "es", "Hello everyone", "Hola", False)]
    fourth = a.feed(resp(tr("Hola", True, "es", "en"), tr(" a todos", True, "es", "en"), END))
    assert turns(fourth) == [("turn-1", "you", "en", "es", "Hello everyone", "Hola a todos", True)]
    assert not any(isinstance(e, SpeechActivity) for e in fourth)  # translation is not speech
    assert a.feed(resp()) == []  # nothing new: nothing emitted


def test_speaker_is_you_for_source_language_and_them_otherwise():
    a = assembler()
    a.feed(resp(tok("Hi", True, "en"), tr("Hola", True, "es", "en"), END))
    them = a.feed(resp(tok("Buenos", True, "es"), tok(" días", True, "es"),
                       tr("Good morning", True, "en", "es"), END))
    assert turns(them) == [("turn-2", "them", "es", "en", "Buenos días", "Good morning", True)]
    # a third language is not translated (translation_status none): still "them"
    other = a.feed(resp(tok("Bonjour", True, "fr", status="none"), END))
    assert turns(other) == [("turn-3", "them", "es", "en", "Bonjour", "", True)]


def test_a_final_language_switch_ends_the_turn_without_an_endpoint():
    a = assembler()
    a.feed(resp(tok("Where is it", True, "en")))
    events = a.feed(resp(tr("¿Dónde está?", True, "es", "en"), tok("Allí", True, "es")))
    assert turns(events) == [
        ("turn-1", "you", "en", "es", "Where is it", "¿Dónde está?", True),
        ("turn-2", "them", "es", "en", "Allí", "", False),
    ]
    # the reply's translation lands on the reply, not on the finished turn
    more = a.feed(resp(tr("There", True, "en", "es"), END))
    assert turns(more) == [("turn-2", "them", "es", "en", "Allí", "There", True)]


def test_non_final_tokens_in_the_other_language_wait_until_they_are_final():
    a = assembler()
    a.feed(resp(tok("Thank you", True, "en")))
    # real-time language tags can be wrong until final: do not show or split yet
    held = a.feed(resp(tok(" very", False, "en"), tok(" Mu", False, "es")))
    assert turns(held) == [("turn-1", "you", "en", "es", "Thank you very", "", False)]
    settled = a.feed(resp(tok(" very much", True, "en"), tok(" Mucho", False, "es")))
    assert turns(settled) == [("turn-1", "you", "en", "es", "Thank you very much", "", False)]


def test_a_turn_opened_by_non_final_tokens_can_change_language():
    a = assembler()
    guess = a.feed(resp(tok("No", False, "en")))
    assert turns(guess) == [("turn-1", "you", "en", "es", "No", "", False)]
    fixed = a.feed(resp(tok("No", True, "es"), tok(" gracias", False, "es")))
    assert turns(fixed) == [("turn-1", "them", "es", "en", "No gracias", "", False)]  # same id, corrected


def test_translation_arriving_after_the_endpoint_updates_the_finished_turn():
    a = assembler()
    done = a.feed(resp(tok("Good night", True, "en"), tr("Buenas", True, "es", "en"), END))
    assert turns(done) == [("turn-1", "you", "en", "es", "Good night", "Buenas", True)]
    late = a.feed(resp(tr(" noches", True, "es", "en")))
    assert turns(late) == [("turn-1", "you", "en", "es", "Good night", "Buenas noches", True)]


def test_finalize_marker_also_ends_the_turn_and_empty_endpoints_are_ignored():
    a = assembler()
    assert a.feed(resp(END)) == []
    events = a.feed(resp(tok("Okay", True, "en"), {"text": "<fin>", "is_final": True}))
    assert turns(events) == [("turn-1", "you", "en", "es", "Okay", "", True)]


def test_flush_makes_the_open_turn_final():
    a = assembler()
    a.feed(resp(tok("See you", True, "en"), tok(" tomor", False, "en"), tr("Hasta", False, "es", "en")))
    assert turns(a.flush()) == [("turn-1", "you", "en", "es", "See you tomor", "Hasta", True)]
    assert a.flush() == []


def test_listen_mode_keeps_only_the_other_language():
    a = assembler(LISTEN)
    # the user's own voice (already in the target language of the one-way translation)
    own = a.feed(resp(tok("Excuse me", True, "en", status="none"), END))
    assert turns(own) == []
    assert isinstance(own[0], SpeechActivity)  # it is still speech for the idle timer
    # nothing is shown until the language is settled by a final token
    assert turns(a.feed(resp(tok("El tren", False, "es")))) == []
    heard = a.feed(resp(tok("El tren sale", True, "es"), tr("The train leaves", True, "en", "es")))
    assert turns(heard) == [("turn-2", "them", "es", "en", "El tren sale", "The train leaves", False)]
    assert turns(a.feed(resp(END))) == [("turn-2", "them", "es", "en", "El tren sale", "The train leaves", True)]


def test_missing_language_tags_do_not_break_assembly():
    a = assembler()
    events = a.feed(resp(tok("Hello", True, None, status=None), END))
    assert turns(events) == [("turn-1", "them", "es", "en", "Hello", "", True)]


# ----------------------------------------------- the stream, against the fake


@pytest.fixture
async def fake():
    servers: list[FakeSoniox] = []

    async def start(script=None, **kw) -> FakeSoniox:
        server = await FakeSoniox(script, **kw).start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        await server.stop()


async def collect(stream) -> list[Any]:
    return [event async for event in stream.events()]


CONVERSATION = [
    resp(tok("Hel", False, "en"), tok("lo", False, "en")),
    resp(tok("Hello", True, "en"), tok(" there", False, "en")),
    resp(tok(" there", True, "en"), tr("Hola", True, "es", "en"), tr(" ahí", False, "es", "en")),
    resp(tr(" ahí", True, "es", "en"), END),
    resp(),  # silence
    resp(tok("¿Qué", True, "es"), tok(" tal?", True, "es"), tr("How are you?", True, "en", "es")),
    resp(END),
]


async def test_stream_end_to_end_against_the_fake_server(fake):
    server = await fake(CONVERSATION)
    engine = SonioxEngine(API_KEY, url=server.url, model="stt-rt-v6")
    stream = await engine.open(PARAMS)
    reader = asyncio.create_task(collect(stream))
    for _ in range(len(CONVERSATION)):
        await stream.send_audio(b"\x01\x02" * (FRAME // 2))
    await stream.finish()
    events = await asyncio.wait_for(reader, 5)
    await stream.aclose()

    got = [(e.speaker, e.from_lang, e.to_lang, e.source, e.translation, e.final) for e in events if isinstance(e, Turn)]
    assert got == [
        ("you", "en", "es", "Hello", "", False),
        ("you", "en", "es", "Hello there", "", False),
        ("you", "en", "es", "Hello there", "Hola ahí", False),
        ("you", "en", "es", "Hello there", "Hola ahí", True),
        ("them", "es", "en", "¿Qué tal?", "How are you?", False),
        ("them", "es", "en", "¿Qué tal?", "How are you?", True),
    ]
    ids = [e.id for e in events if isinstance(e, Turn)]
    assert len(set(ids[:4])) == 1 and len(set(ids[4:])) == 1 and ids[0] != ids[4]
    assert sum(isinstance(e, SpeechActivity) for e in events) == 4  # responses that carried speech

    # what the vendor saw
    assert server.authorization == f"Bearer {API_KEY}"
    assert server.config == build_config(PARAMS, "stt-rt-v6")
    assert "api_key" not in json.dumps(server.config) and API_KEY not in json.dumps(server.config)
    assert (server.audio_frames, server.audio_bytes) == (len(CONVERSATION), len(CONVERSATION) * FRAME)
    assert server.ended_by_client is True  # the empty text frame
    assert server.controls == []


async def test_finish_flushes_the_open_turn_as_final(fake):
    server = await fake([resp(tok("I am still tal", False, "en")), resp(tok("I am still talking", True, "en"))])
    stream = await SonioxEngine(API_KEY, url=server.url).open(PARAMS)
    reader = asyncio.create_task(collect(stream))
    await stream.send_audio(b"\x00" * FRAME)
    await stream.finish()  # the second response and `finished` arrive after the end-of-audio frame
    events = await asyncio.wait_for(reader, 5)
    await stream.aclose()
    assert turns(events)[-1][4:] == ("I am still talking", "", True)


async def test_vendor_error_response_becomes_an_engine_error(fake):
    server = await fake([
        resp(tok("Hi", True, "en")),
        {"tokens": [], "error_code": 429, "error_type": "limit_exceeded",
         "error_message": "Rate limit exceeded.", "request_id": "req-9"},
    ])
    stream = await SonioxEngine(API_KEY, url=server.url).open(PARAMS)
    await stream.send_audio(b"\x00" * FRAME)
    await stream.send_audio(b"\x00" * FRAME)
    seen: list[Any] = []
    with pytest.raises(EngineError) as failure:
        async for event in stream.events():
            seen.append(event)
    assert failure.value.code == "limit_exceeded"
    assert turns(seen) == [(seen[1].id, "you", "en", "es", "Hi", "", False)]
    with pytest.raises(EngineError):
        await stream.send_audio(b"\x00" * FRAME)  # the stream is dead for good
    await stream.aclose()


async def test_wrong_api_key_is_reported_as_an_engine_error(fake):
    server = await fake([], api_key="the-real-key")
    stream = await SonioxEngine("a-wrong-key", url=server.url).open(PARAMS)
    with pytest.raises(EngineError) as failure:
        await asyncio.wait_for(collect(stream), 5)
    assert failure.value.code == "unauthenticated"
    await stream.aclose()


async def test_vendor_dropping_the_connection_is_an_engine_error(fake):
    server = await fake([resp(tok("Hi", False, "en"))], drop_after_frames=2)
    stream = await SonioxEngine(API_KEY, url=server.url).open(PARAMS)
    reader = asyncio.create_task(collect(stream))
    await stream.send_audio(b"\x00" * FRAME)
    await stream.send_audio(b"\x00" * FRAME)
    with pytest.raises(EngineError):
        await asyncio.wait_for(reader, 5)
    await stream.aclose()
    await stream.aclose()  # idempotent


async def test_unreachable_vendor_fails_at_open():
    engine = SonioxEngine(API_KEY, url="ws://127.0.0.1:9/transcribe-websocket", open_timeout=2)
    with pytest.raises(EngineError):
        await engine.open(PARAMS)
    with pytest.raises(ValueError):
        SonioxEngine("")


async def test_keepalive_is_sent_while_no_audio_flows(fake, monkeypatch):
    monkeypatch.setattr(soniox_module, "KEEPALIVE_AFTER_SECONDS", 0.05)
    server = await fake([])
    stream = await SonioxEngine(API_KEY, url=server.url).open(PARAMS)
    for _ in range(100):
        if server.controls:
            break
        await asyncio.sleep(0.01)
    assert server.controls and server.controls[0] == {"type": "keepalive"}
    await stream.aclose()


async def test_finalize_control_message(fake):
    server = await fake([resp(tok("Stop here", True, "en"))])
    stream = await SonioxEngine(API_KEY, url=server.url).open(PARAMS)
    reader = asyncio.create_task(collect(stream))
    await stream.send_audio(b"\x00" * FRAME)
    await stream.finalize()
    for _ in range(200):
        if server.controls:
            break
        await asyncio.sleep(0.01)
    await stream.finish()
    events = await asyncio.wait_for(reader, 5)
    await stream.aclose()
    assert server.controls == [{"type": "finalize"}]
    assert turns(events)[-1][4:] == ("Stop here", "", True)


async def test_listen_mode_end_to_end(fake):
    server = await fake([
        resp(tok("Sorry", True, "en", status="none"), END),
        resp(tok("Próxima", True, "es"), tok(" parada", True, "es"), tr("Next stop", True, "en", "es"), END),
    ])
    stream = await SonioxEngine(API_KEY, url=server.url).open(LISTEN)
    reader = asyncio.create_task(collect(stream))
    await stream.send_audio(b"\x00" * FRAME)
    await stream.send_audio(b"\x00" * FRAME)
    await stream.finish()
    events = await asyncio.wait_for(reader, 5)
    await stream.aclose()
    assert server.config["translation"] == {"type": "one_way", "target_language": "en"}
    assert [t[1:] for t in turns(events)] == [("them", "es", "en", "Próxima parada", "Next stop", True)]


# ------------------------------- client -> relay -> SonioxEngine -> fake vendor


def test_relay_with_the_soniox_engine_end_to_end(make_app):
    with ThreadedFakeSoniox(FakeSoniox(CONVERSATION)) as server:
        env = make_app(engine=SonioxEngine(API_KEY, url=server.url))
        user = sign_in(env.client)
        with env.client.websocket_connect("/v1/interpret", headers=user.headers) as ws:
            ws.send_text(start_message(tone="Casual"))
            ready = recv(ws)
            assert ready["engine"] == "soniox"
            send_audio(ws, len(CONVERSATION) * 0.1)
            seen = read_until(ws, lambda m: m["type"] == "turn" and m["speaker"] == "them" and m["final"])
            ws.send_text('{"type":"stop"}')
            rest, code = drain(ws)
        assert code == 1000
        finals = [m for m in of_type(seen + rest, "turn") if m["final"]]
        assert [(m["speaker"], m["from"], m["to"], m["source"], m["translation"]) for m in finals] == [
            ("you", "en", "es", "Hello there", "Hola ahí"),
            ("them", "es", "en", "¿Qué tal?", "How are you?"),
        ]
        assert rest[-1] == {"type": "ended", "seconds": 0, "remaining_seconds": 1800}
        assert server.config["client_reference_id"] == ready["stream_id"]
        assert server.config["context"]["general"][2]["value"] == "casual, friendly, informal register"
        assert server.audio_bytes == len(CONVERSATION) * FRAME and server.ended_by_client


def test_relay_reports_a_vendor_failure_as_engine_unavailable(make_app):
    with ThreadedFakeSoniox(FakeSoniox([], drop_after_frames=3)) as server:
        env = make_app(engine=SonioxEngine(API_KEY, url=server.url))
        user = sign_in(env.client)
        with env.client.websocket_connect("/v1/interpret", headers=user.headers) as ws:
            ws.send_text(start_message())
            recv(ws)
            send_audio(ws, 0.5)  # under a second, so no debit races with the failure
            messages, code = drain(ws)
        assert code == 4500
        assert [(m["type"], m.get("code")) for m in messages] == [("error", "engine_unavailable"), ("ended", None)]
        assert messages[-1] == {"type": "ended", "seconds": 0, "remaining_seconds": 1800}
