"""SonioxEngine: real-time speech-to-text with translation over Soniox's
WebSocket API.

Written from the public docs (December 2026); no API key was available, so
this adapter is tested against a fake server that replays messages in the
documented shape (tests/fake_soniox.py). Doc pages used:

  https://docs.soniox.com/stt/api-reference/websocket-api
      endpoint wss://stt-rt.soniox.com/transcribe-websocket; API key sent with
      the connection as `Authorization: Bearer <key>` (the `api_key` field in
      the start message is deprecated and refused from 15 Jan 2027); config
      fields; binary audio frames; empty text frame ends the stream; response
      {tokens[], final_audio_proc_ms, total_audio_proc_ms}; `finished: true`;
      error {error_code, error_type, error_message}.
  https://docs.soniox.com/stt/rt/real-time-translation
  https://docs.soniox.com/translation/stt-translation
      translation {type: "two_way", language_a, language_b} or
      {type: "one_way", target_language}; token.translation_status is
      none | original | translation; translation tokens carry
      source_language and no timestamps, and follow their spoken tokens.
  https://docs.soniox.com/stt/concepts/language-identification
      enable_language_identification -> token.language
  https://docs.soniox.com/stt/rt/endpoint-detection
      enable_endpoint_detection -> a final token with text "<end>"
  https://docs.soniox.com/stt/rt/manual-finalization
      {"type": "finalize"} -> tokens become final, then a "<fin>" token
  https://docs.soniox.com/stt/rt/connection-keepalive
      {"type": "keepalive"} at least every 20 s while no audio is sent
  https://docs.soniox.com/stt/concepts/context
      context {general: [{key, value}], text, terms: [str],
      translation_terms: [{source, target}]}; at most 8,000 tokens (about
      10,000 characters) or the request fails with invalid_request.
      v1.1 `hints` are sent as context.terms ("words and names to recognize
      and spell as given").
  https://docs.soniox.com/stt/models
      current real-time model: stt-rt-v6
  https://docs.soniox.com/stt/concepts/supported-languages
      the 60 language codes below. Cantonese (yue) is not one of them.

`target: "auto"` (v1.1) is NOT supported by this engine. What the docs allow:
language identification plus `translation: {type: "one_way", target_language:
source}` would transcribe the other person, tag their language and translate
them into the user's language. But translating the user's own speech into the
language that was just detected needs `two_way` with both languages named, the
configuration is only described as the first message of a connection (nothing
documents changing it mid-stream), and no documented value means "unknown" for
language_a / language_b. One stream therefore cannot do it, so `supports()`
says no and the registry answers `unsupported_pair` (or picks another engine).

How tokens become turns (the protocol's whole-turn snapshots):
  * Final tokens arrive once and are appended; non-final tokens are replaced
    by every response. A snapshot is final text + the current non-final text.
  * The spoken language of a turn is the `language` of its original tokens.
    speaker = "you" when that is `source`, otherwise "them".
  * A turn ends on the "<end>" (or "<fin>") token, or when a FINAL original
    token arrives in a different language. Non-final tokens in a different
    language are held back until they are final, because the docs say a
    real-time language tag "may be temporarily wrong and later revised".
  * Translation tokens are attached to the newest turn whose spoken language
    equals their `source_language`. If they arrive after "<end>", the turn is
    simply re-sent (same id, final) with the longer translation.
  * listen mode: one-way translation into `source`; turns spoken in `source`
    (the user's own voice) are dropped, and a turn is only shown once it has
    a final token, i.e. once its language is settled.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Optional

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from ..config import SONIOX_WS_URL
from ..languages import LANGUAGE_NAMES
from .base import (
    MODE_LISTEN,
    SPEAKER_THEM,
    SPEAKER_YOU,
    UNSUPPORTED_PAIR,
    EngineError,
    EngineEvent,
    SpeechActivity,
    StreamParams,
    Turn,
)

log = logging.getLogger("oris.engine.soniox")

DEFAULT_MODEL = "stt-rt-v6"
END_TOKENS = frozenset({"<end>", "<fin>"})
KEEPALIVE_AFTER_SECONDS = 5.0

# https://docs.soniox.com/stt/concepts/supported-languages (December 2026)
SONIOX_LANGUAGES = frozenset(
    "af sq ar az eu be bn bs bg ca zh hr cs da nl en et fi fr gl de el gu he hi hu is id it ja "
    "kn kk ko lv lt mk ms ml mr no fa pl pt pa ro ru sr sk sl es su sw sv tl ta te th tr uk ur "
    "uz vi cy".split()
)
MAX_TERMS_CHARS = 6000  # hints share the 10,000-character context budget

TONE_HINTS = {
    "Natural": "natural, everyday spoken language",
    "Formal": "formal and polite register",
    "Casual": "casual, friendly, informal register",
}

# https://docs.soniox.com/stt/rt/endpoint-detection: sensitivity -1.0...1.0
# (negative waits longer before ending a segment), delay 500...3000 ms.
ENDPOINT_SENSITIVITY = -0.4
MAX_ENDPOINT_DELAY_MS = 3000

CONTEXT_TEXT = (
    "Two people who do not share a language are talking face to face through an interpreter: "
    "travel, directions, hotels, restaurants, shopping, prices, appointments, work, family and "
    "health. Speech is everyday and informal, with names of people and places, numbers, dates, "
    "times, amounts of money and addresses, all of which must be carried over exactly. The "
    "translation gives the speaker's meaning in natural, idiomatic words, never word for word, "
    "and keeps who is being spoken to, negations, questions and politeness as they were said."
)

_END = object()


def build_config(params: StreamParams, model: str = DEFAULT_MODEL) -> dict[str, Any]:
    """The start (configuration) message. The API key is NOT in here: it is
    sent with the connection."""
    if params.mode == MODE_LISTEN:
        translation: dict[str, Any] = {"type": "one_way", "target_language": params.source}
        hints = [params.target, params.source]
    else:
        translation = {
            "type": "two_way",
            "language_a": params.source,
            "language_b": params.target,
        }
        hints = [params.source, params.target]
    names = " and ".join(LANGUAGE_NAMES.get(code, code) for code in (params.source, params.target))
    config: dict[str, Any] = {
        "model": model,
        "audio_format": "pcm_s16le",
        "sample_rate": params.sample_rate,
        "num_channels": params.channels,
        "language_hints": hints,
        "language_hints_strict": True,
        "enable_language_identification": True,
        "enable_endpoint_detection": True,
        # Accuracy before speed: wait for the whole thought. Fewer, longer
        # segments give the recogniser time to revise and the translator a
        # full sentence to work from. Words still appear live meanwhile.
        "endpoint_sensitivity": ENDPOINT_SENSITIVITY,
        "max_endpoint_delay_ms": MAX_ENDPOINT_DELAY_MS,
        "translation": translation,
        # The docs describe no tone/formality switch; this is a best-effort hint.
        "context": {
            "general": [
                {"key": "setting", "value": "Live interpreted conversation between two people"},
                {"key": "languages", "value": names},
                {"key": "translation style", "value": TONE_HINTS.get(params.tone, TONE_HINTS["Natural"])},
            ],
            "text": CONTEXT_TEXT,
        },
    }
    terms = context_terms(params.hints)
    if terms:
        config["context"]["terms"] = terms
    if params.stream_id:
        config["client_reference_id"] = params.stream_id
    return config


def context_terms(hints: tuple[str, ...]) -> list[str]:
    """The user's vocabulary as Soniox context terms, within the context size limit."""
    terms: list[str] = []
    used = 0
    for hint in hints:
        used += len(hint)
        if used > MAX_TERMS_CHARS:
            break
        terms.append(hint)
    return terms


# ---------------------------------------------------------------- token -> turns


@dataclass
class _TurnState:
    id: str
    lang: Optional[str]
    src_final: str = ""
    tr_final: str = ""
    src_live: str = ""  # non-final text, replaced by every response
    tr_live: str = ""
    closed: bool = False
    emitted: Optional[tuple] = field(default=None, repr=False)


class TurnAssembler:
    """Pure state machine: Soniox responses in, protocol events out."""

    def __init__(self, params: StreamParams, id_factory: Callable[[], str] = lambda: str(uuid.uuid4())):
        self._params = params
        self._new_id = id_factory
        self._turns: list[_TurnState] = []  # the last few, oldest first

    # ---- helpers

    def _current(self) -> Optional[_TurnState]:
        if self._turns and not self._turns[-1].closed:
            return self._turns[-1]
        return None

    def _open(self, lang: Optional[str]) -> _TurnState:
        turn = _TurnState(id=self._new_id(), lang=lang)
        self._turns.append(turn)
        del self._turns[:-3]  # late translation tokens only ever reach back one turn
        return turn

    def _turn_for_translation(self, source_language: Optional[str]) -> Optional[_TurnState]:
        for turn in reversed(self._turns):
            if source_language is None or turn.lang == source_language:
                return turn
        return self._turns[-1] if self._turns else None

    def _render(self, turn: _TurnState) -> Optional[Turn]:
        p = self._params
        listen = p.mode == MODE_LISTEN
        if listen:
            if turn.lang == p.source:
                return None  # the user's own voice is not interpreted in listen mode
            if not turn.src_final:
                return None  # language not settled yet
        source = (turn.src_final + turn.src_live).strip()
        translation = (turn.tr_final + turn.tr_live).strip()
        if not source and not translation:
            return None
        is_you = (not listen) and turn.lang == p.source
        return Turn(
            id=turn.id,
            speaker=SPEAKER_YOU if is_you else SPEAKER_THEM,
            from_lang=p.source if is_you else p.target,
            to_lang=p.target if is_you else p.source,
            source=source,
            translation=translation,
            final=turn.closed,
        )

    def _emit_changed(self) -> list[EngineEvent]:
        out: list[EngineEvent] = []
        for turn in self._turns:
            rendered = self._render(turn)
            if rendered is None:
                continue
            key = (rendered.speaker, rendered.source, rendered.translation, rendered.final)
            if key != turn.emitted:
                turn.emitted = key
                out.append(rendered)
        return out

    # ---- input

    def feed(self, message: dict[str, Any]) -> list[EngineEvent]:
        tokens = message.get("tokens") or []
        for turn in self._turns:
            turn.src_live = ""
            turn.tr_live = ""

        spoke = False
        live_src: list[tuple[Optional[str], str]] = []
        live_tr: list[tuple[Optional[str], str]] = []

        for token in tokens:
            text = token.get("text") or ""
            final = bool(token.get("is_final"))
            if text in END_TOKENS:
                current = self._current()
                if current is not None:
                    current.closed = True
                continue
            if token.get("translation_status") == "translation":
                if final:
                    target = self._turn_for_translation(token.get("source_language"))
                    if target is not None:
                        target.tr_final += text
                else:
                    live_tr.append((token.get("source_language"), text))
                continue

            # a spoken ("original" or untranslated "none") token
            if text.strip():
                spoke = True
            lang = token.get("language")
            if not final:
                live_src.append((lang, text))
                continue
            current = self._current()
            if current is not None and current.src_final and lang and current.lang and lang != current.lang:
                current.closed = True  # the other person started speaking
                current = None
            if current is None:
                current = self._open(lang)
            if not current.src_final and lang:
                current.lang = lang  # the first final token settles the language
            current.src_final += text

        if live_src:
            current = self._current()
            if current is None:
                current = self._open(live_src[0][0])
            if not current.src_final and live_src[0][0]:
                current.lang = live_src[0][0]  # provisional until a final token arrives
            for lang, text in live_src:
                if lang and current.lang and lang != current.lang:
                    break  # other-language tail: wait until it is final
                current.src_live += text
        for source_language, text in live_tr:
            target = self._turn_for_translation(source_language)
            if target is not None:
                target.tr_live += text

        events: list[EngineEvent] = [SpeechActivity()] if spoke else []
        events.extend(self._emit_changed())
        return events

    def flush(self) -> list[EngineEvent]:
        """End of stream: whatever is open becomes final."""
        current = self._current()
        if current is not None:
            current.src_final += current.src_live
            current.tr_final += current.tr_live
            current.src_live = current.tr_live = ""
            current.closed = True
        return self._emit_changed()


# ------------------------------------------------------------------------ stream


class SonioxStream:
    def __init__(self, ws: ClientConnection, params: StreamParams) -> None:
        self._ws = ws
        self._assembler = TurnAssembler(params)
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._last_send = time.monotonic()
        self._finishing = False
        self._closed = False
        self._error: Optional[EngineError] = None
        self._reader = asyncio.create_task(self._read(), name="soniox-reader")
        self._keepalive = asyncio.create_task(self._keepalive_loop(), name="soniox-keepalive")

    async def _read(self) -> None:
        finished = False
        try:
            async for raw in self._ws:
                if isinstance(raw, (bytes, bytearray)):
                    continue
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if message.get("error_code") is not None or message.get("error_type"):
                    # error_message is vendor text about the request, not transcript
                    code = str(message.get("error_type") or message.get("error_code"))
                    log.warning(
                        "soniox error",
                        extra={"error_code": message.get("error_code"), "error_type": message.get("error_type")},
                    )
                    self._error = EngineError("speech engine reported an error", code=code)
                    break
                for event in self._assembler.feed(message):
                    await self._queue.put(event)
                if message.get("finished"):
                    finished = True
                    break
        except ConnectionClosed:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("soniox read failed", extra={"error": type(exc).__name__})
            self._error = EngineError("speech engine connection failed")
        if self._error is None:
            for event in self._assembler.flush():
                await self._queue.put(event)
            if not finished and not self._finishing and not self._closed:
                self._error = EngineError("speech engine closed the connection")
        await self._queue.put(self._error if self._error is not None else _END)

    async def _keepalive_loop(self) -> None:
        """Soniox drops a stream after 20 s without any message."""
        try:
            while True:
                await asyncio.sleep(KEEPALIVE_AFTER_SECONDS / 2)
                if self._finishing or self._closed:
                    return
                if time.monotonic() - self._last_send >= KEEPALIVE_AFTER_SECONDS:
                    await self._ws.send(json.dumps({"type": "keepalive"}))
                    self._last_send = time.monotonic()
        except (ConnectionClosed, asyncio.CancelledError):
            return

    async def send_audio(self, pcm: bytes) -> None:
        if self._error is not None:
            raise self._error
        if self._finishing or self._closed or not pcm:
            return
        try:
            await self._ws.send(pcm)
            self._last_send = time.monotonic()
        except ConnectionClosed as exc:
            raise self._error or EngineError("speech engine closed the connection") from exc

    async def finalize(self) -> None:
        """Ask Soniox to finalize everything heard so far (answers with "<fin>")."""
        if self._finishing or self._closed:
            return
        try:
            await self._ws.send(json.dumps({"type": "finalize"}))
            self._last_send = time.monotonic()
        except ConnectionClosed:
            pass

    async def finish(self) -> None:
        if self._finishing or self._closed:
            return
        self._finishing = True
        try:
            await self._ws.send("")  # empty text frame = end of audio
        except ConnectionClosed:
            pass

    async def events(self) -> AsyncIterator[EngineEvent]:
        while True:
            item = await self._queue.get()
            if item is _END:
                return
            if isinstance(item, EngineError):
                raise item
            yield item

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in (self._keepalive, self._reader):
            task.cancel()
        await asyncio.gather(self._keepalive, self._reader, return_exceptions=True)
        try:
            await asyncio.wait_for(self._ws.close(), timeout=2.0)
        except Exception:  # noqa: BLE001 - closing a dead socket
            pass
        while True:  # wake a reader blocked on events()
            try:
                self._queue.put_nowait(_END)
                return
            except asyncio.QueueFull:
                self._queue.get_nowait()


class SonioxEngine:
    name = "soniox"
    auto_target = False  # see the module docstring

    def supports(self, params: StreamParams) -> bool:
        return params.source in SONIOX_LANGUAGES and params.target in SONIOX_LANGUAGES

    def __init__(
        self,
        api_key: str,
        *,
        url: str = SONIOX_WS_URL,
        model: str = DEFAULT_MODEL,
        open_timeout: float = 10.0,
    ) -> None:
        if not api_key:
            raise ValueError("SONIOX_API_KEY is empty")
        self._api_key = api_key
        self._url = url
        self._model = model
        self._open_timeout = open_timeout

    async def open(self, params: StreamParams) -> SonioxStream:
        if not self.supports(params):
            raise EngineError("soniox does not support this pair", code=UNSUPPORTED_PAIR)
        try:
            ws = await connect(
                self._url,
                additional_headers={"Authorization": f"Bearer {self._api_key}"},
                open_timeout=self._open_timeout,
                max_size=4 * 1024 * 1024,
                max_queue=64,
            )
            await ws.send(json.dumps(build_config(params, self._model)))
        except (OSError, asyncio.TimeoutError, WebSocketException) as exc:
            log.warning("soniox connect failed", extra={"error": type(exc).__name__})
            raise EngineError("speech engine is unavailable") from exc
        return SonioxStream(ws, params)

    async def aclose(self) -> None:
        return None
