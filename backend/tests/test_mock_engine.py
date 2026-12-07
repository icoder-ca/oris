"""The mock engine is a test fixture and a demo tool: it must be exact."""

from __future__ import annotations

import asyncio

from app.engines.base import Detected, SpeechActivity, StreamParams, Turn
from app.engines.mock import PHRASES, MockEngine, MockLine, default_script
from app.languages import LANGUAGE_IDS

TICK = 16000 * 2 * 300 // 1000  # bytes of audio per word


async def run(engine: MockEngine, params: StreamParams, ticks: int, chunk: int = TICK, finish: bool = True):
    stream = await engine.open(params)
    events: list = []

    async def read() -> None:
        async for event in stream.events():
            events.append(event)

    reader = asyncio.create_task(read())
    total = ticks * TICK
    for offset in range(0, total, chunk):
        await stream.send_audio(b"\x00" * min(chunk, total - offset))
    await (stream.finish() if finish else stream.aclose())
    await reader
    return events


def test_every_catalog_language_has_the_four_lines():
    assert set(PHRASES) == set(LANGUAGE_IDS)
    assert all(len(lines) == 4 and all(lines) for lines in PHRASES.values())


async def test_one_word_per_300ms_then_final_then_next_speaker():
    script = [MockLine("you", "one two three", "uno dos tres"), MockLine("them", "cuatro", "four")]
    events = await run(MockEngine(script, loop=False), StreamParams("en", "es", stream_id="s"), ticks=12)
    turns = [(e.speaker, e.from_lang, e.to_lang, e.source, e.translation, e.final) for e in events if isinstance(e, Turn)]
    assert turns == [
        ("you", "en", "es", "one", "", False),  # the translation trails by one word
        ("you", "en", "es", "one two", "uno", False),
        ("you", "en", "es", "one two three", "uno dos", False),
        ("you", "en", "es", "one two three", "uno dos tres", True),
        ("them", "es", "en", "cuatro", "", False),
        ("them", "es", "en", "cuatro", "four", True),
    ]
    assert sum(isinstance(e, SpeechActivity) for e in events) == 4  # one per spoken word
    ids = [e.id for e in events if isinstance(e, Turn)]
    assert len(set(ids[:4])) == 1 and len(set(ids[4:])) == 1 and ids[0] != ids[4]


async def test_output_depends_only_on_the_amount_of_audio_not_on_chunking():
    params = StreamParams("en", "fr", stream_id="same")
    a = await run(MockEngine(), params, ticks=60, chunk=TICK)
    b = await run(MockEngine(), params, ticks=60, chunk=3200)
    c = await run(MockEngine(), params, ticks=60, chunk=7)
    assert a == b == c and len(a) > 60


async def test_script_loops_with_fresh_turn_ids_and_stops_when_asked():
    script = [MockLine("you", "hi", "hola")]
    looping = await run(MockEngine(script), StreamParams("en", "es", stream_id="s"), ticks=8)
    finals = [e for e in looping if isinstance(e, Turn) and e.final]
    assert len(finals) == 2 and finals[0].id != finals[1].id
    once = await run(MockEngine(script, loop=False), StreamParams("en", "es", stream_id="s"), ticks=40)
    assert len([e for e in once if isinstance(e, Turn) and e.final]) == 1


async def test_finish_mid_turn_flushes_what_was_said():
    script = [MockLine("you", "a b c d", "w x y z")]
    events = await run(MockEngine(script), StreamParams("en", "es", stream_id="s"), ticks=2)
    last = [e for e in events if isinstance(e, Turn)][-1]
    assert (last.source, last.translation, last.final) == ("a b", "w x", True)
    closed = await run(MockEngine(script), StreamParams("en", "es", stream_id="s"), ticks=2, finish=False)
    assert [e for e in closed if isinstance(e, Turn)][-1].final is False  # aclose() just stops


async def test_listen_mode_and_unspaced_languages():
    params = StreamParams("en", "zh", mode="listen", stream_id="s")
    assert [line.speaker for line in default_script(params)] == ["them"] * 4
    events = await run(MockEngine(), params, ticks=3)
    turns = [e for e in events if isinstance(e, Turn)]
    assert (turns[0].speaker, turns[0].from_lang, turns[0].to_lang) == ("them", "zh", "en")
    assert [t.source for t in turns[:3]] == ["你好", "你好，能", "你好，能帮我"]  # no spaces in Chinese


async def test_backpressure_queue_is_bounded():
    stream = await MockEngine().open(StreamParams("en", "es", stream_id="s"))
    feeder = asyncio.create_task(stream.send_audio(b"\x00" * (TICK * 5000)))  # nobody is reading
    await asyncio.sleep(0.05)
    assert not feeder.done()  # send_audio is waiting instead of buffering without bound
    assert stream._queue.qsize() <= 256
    await stream.aclose()
    feeder.cancel()
    await asyncio.gather(feeder, return_exceptions=True)


async def test_auto_target_script_detects_after_the_first_them_turn_and_hints_are_ignored():
    script = [MockLine("you", "good morning", "x x"), MockLine("them", "ねえ", "hello"),
              MockLine("you", "thank you", "はい")]
    params = StreamParams("en", "auto", stream_id="s", hints=("Oris",))
    events = await run(MockEngine(script, loop=False), params, ticks=20)
    seen = [(e.speaker, e.from_lang, e.to_lang, e.source, e.translation, e.final) if isinstance(e, Turn)
            else e for e in events if not isinstance(e, SpeechActivity)]
    assert seen == [
        ("you", "en", "auto", "good", "", False),
        ("you", "en", "auto", "good morning", "", False),
        ("you", "en", "auto", "good morning", "", True),  # the other language is not known yet
        ("them", "ja", "en", "ねえ", "", False),
        ("them", "ja", "en", "ねえ", "hello", True),
        Detected("ja"),
        ("you", "en", "ja", "thank", "", False),
        ("you", "en", "ja", "thank you", "", False),
        ("you", "en", "ja", "thank you", "はい", True),
    ]
    same = await run(MockEngine(script, loop=False), StreamParams("en", "auto", stream_id="s"), ticks=20)
    assert same == events  # hints change nothing

    # cut short in the middle of their first turn: it is flushed, then announced
    cut = await run(MockEngine([MockLine("them", "a b c", "x y z")]), StreamParams("fr", "auto", stream_id="s"), ticks=2)
    assert [type(e).__name__ for e in cut][-2:] == ["Turn", "Detected"] and cut[-1] == Detected("ja")
    fixed = await run(MockEngine(script, loop=False), StreamParams("en", "es", stream_id="s"), ticks=20)
    assert not any(isinstance(e, Detected) for e in fixed)
