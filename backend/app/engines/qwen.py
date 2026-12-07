"""QwenEngine: Alibaba Cloud Model Studio "Qwen-LiveTranslate-Realtime" over
its WebSocket API (model qwen3.8-livetranslate-flash-realtime).

Written from the public docs (December 2026); no API key was available, so
this adapter is tested against a fake server that replays events in the
documented shape (tests/fake_qwen.py). It has never talked to the real
service. Doc pages used:

  https://www.alibabacloud.com/help/en/model-studio/qwen3-5-livetranslate-flash-realtime
      model names; Singapore endpoint
      wss://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime?model=<model>
      (the workspace id is part of the host, hence QWEN_BASE_URL has no
      default); `Authorization: Bearer <key>`; 16 kHz PCM input by default;
      the 60 languages below (Cantonese and a few others are text-only
      output, which is all this adapter asks for); the source language is
      detected automatically and cannot be set on the 3.8 model; ONE target
      language per session (`session.translation.language`).
  https://www.alibabacloud.com/help/en/model-studio/livetranslate-realtime-websocket-access
      flow: connect, wait for `session.created`, send `session.update`, wait
      for `session.updated`, send audio, send `session.finish`, keep reading
      until `session.finished`, then close.
  https://www.alibabacloud.com/help/en/model-studio/live-translator-client-events
      `session.update` fields of the 3.8 model (input_modalities,
      output_modalities, audio.input.format.{type, sample_rate},
      translation.language, translation.corpus.phrases);
      `input_audio_buffer.append` {audio: base64}; `session.finish`.
  https://www.alibabacloud.com/help/en/model-studio/live-translator-server-events
      `conversation.item.input_audio_transcription.delta` {item_id, delta},
      `.completed` {item_id, transcript, language}, `.failed`;
      `conversation.item.created` {previous_item_id, item: {id, role}} links a
      translation item to the source item; `response.text.delta` {item_id,
      delta}, `response.text.done` {item_id, text}; `response.done`
      {response: {status, output: [{id}]}}; `input_audio_buffer.speech_started`;
      `error` {error: {type, code, message, param}}; `session.finished`.

How one-directional sessions become a two-way conversation
----------------------------------------------------------
A session translates everything it hears into ONE language and reports the
language it heard (only when the utterance's transcript is complete). So:

  * "them" session: target = the user's language (`source`). Every utterance
    that is NOT in `source` becomes a `them` turn.
  * "you" session (conversation mode only): target = the other language.
    Every utterance that IS in `source` becomes a `you` turn.

Both sessions get the same audio. Each utterance is therefore kept by exactly
one session and dropped by the other (which only produced a same-language
"translation" of it). `listen` mode opens the "them" session alone.

Consequences, by design and worth knowing:
  * A turn is first shown when its transcript completes, because that is
    when its language is known (the Soniox adapter also waits for the
    language to settle in listen mode). Live word-by-word source text is
    not shown with this engine; the translation still streams.
  * Conversation mode costs two sessions.
  * `target: "auto"`: the "them" session alone can start (its target is the
    user's language). The first utterance in another language sets the
    detected language; the "you" session is opened then. Until it is ready,
    the user's own utterances are shown from the "them" session with an
    empty translation and `to: "auto"`.

`hints` are not sent: the only vocabulary feature documented for this model
is `translation.corpus.phrases`, a map from a source phrase to a fixed
target rendering, which a plain list of terms cannot fill honestly.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional
from urllib.parse import quote

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from ..languages import LANGUAGE_IDS
from .base import (
    MODE_LISTEN,
    SPEAKER_THEM,
    SPEAKER_YOU,
    TARGET_AUTO,
    UNSUPPORTED_PAIR,
    Detected,
    EngineError,
    EngineEvent,
    SpeechActivity,
    StreamParams,
    Turn,
)

log = logging.getLogger("oris.engine.qwen")

DEFAULT_MODEL = "qwen3.8-livetranslate-flash-realtime"

# https://www.alibabacloud.com/help/en/model-studio/qwen3-5-livetranslate-flash-realtime (December 2026)
QWEN_LANGUAGES = frozenset(
    "zh en ar de fr es pt id it ko ru th vi ja tr hi ms nl ur nb sv da he fi pl is cs fil fa "
    "yue el af ast be bg bn bs ca ceb et gl gu hr hu jv kk kn ky lv mk ml mr pa ro sk sl sw tg "
    "az uk".split()
)

KEEP_SEGMENTS = 8

ROLE_YOU = "you"  # translates the user's speech into the other language
ROLE_THEM = "them"  # translates everybody else into the user's language

_END = object()


def realtime_url(base_url: str, model: str) -> str:
    joiner = "&" if "?" in base_url else "?"
    return f"{base_url}{joiner}model={quote(model, safe='')}"


def session_update(target_language: str, sample_rate: int) -> dict[str, Any]:
    """The `session.update` event for the 3.8 model: text out, PCM in, one target language."""
    return {
        "event_id": f"event_{uuid.uuid4().hex[:20]}",
        "type": "session.update",
        "session": {
            "input_modalities": ["audio"],
            "output_modalities": ["text"],
            "audio": {"input": {"format": {"type": "pcm", "sample_rate": sample_rate}}},
            "translation": {"language": target_language},
        },
    }


def normalize_language(value: Any) -> Optional[str]:
    """`language` of a completed transcript as a bare lowercase code ("zh-CN" -> "zh")."""
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().lower().replace("_", "-").split("-")[0] or None


# ------------------------------------------------------------ events -> segments


@dataclass
class _Segment:
    """One utterance as one session heard it."""

    turn_id: str
    seq: int
    before_handover: bool  # first heard before the "you" session was ready (auto target)
    text: str = ""
    lang: Optional[str] = None  # known when the transcript completes
    src_done: bool = False
    translation: str = ""
    tr_done: bool = False
    emitted: Optional[tuple] = field(default=None, repr=False)


class SessionState:
    """Pure state machine for one Qwen session: server events in, segments out."""

    def __init__(self, role: str, target: str) -> None:
        self.role = role
        self.target = target
        self.segments: dict[str, _Segment] = {}  # by source (transcription) item id
        self._by_translation: dict[str, str] = {}  # translation item id -> source item id
        self._seq = itertools.count()
        self.handover_done = False  # set on the "them" session once the "you" session is live
        self.finished = False

    def _segment(self, item_id: str) -> _Segment:
        segment = self.segments.get(item_id)
        if segment is None:
            segment = _Segment(str(uuid.uuid4()), next(self._seq), not self.handover_done)
            self.segments[item_id] = segment
        return segment

    def retire(self) -> list[str]:
        """Only the last few utterances can still change: close the older ones.

        Returns their ids; the caller drops them after a last render."""
        old = list(self.segments)[:-KEEP_SEGMENTS]
        for item_id in old:
            self.segments[item_id].src_done = True
            self.segments[item_id].tr_done = True
        return old

    def _for_translation(self, item_id: Optional[str]) -> Optional[_Segment]:
        if item_id is None:
            return None
        source_id = self._by_translation.get(item_id)
        if source_id is None:
            # No `conversation.item.created` linked this item: pair it with the
            # oldest utterance that has no translation yet (they arrive in order).
            taken = set(self._by_translation.values())
            source_id = next((k for k in self.segments if k not in taken), None)
            if source_id is None:
                return None
            self._by_translation[item_id] = source_id
        return self.segments.get(source_id)

    def feed(self, event: dict[str, Any]) -> bool:
        """Apply one server event. True when it shows that somebody is speaking."""
        kind = event.get("type")
        if kind == "input_audio_buffer.speech_started":
            return True
        if kind == "conversation.item.input_audio_transcription.delta":
            item_id = event.get("item_id")
            if isinstance(item_id, str):
                segment = self._segment(item_id)
                if not segment.src_done:
                    segment.text += str(event.get("delta") or "")
            return True
        if kind == "conversation.item.input_audio_transcription.completed":
            item_id = event.get("item_id")
            if isinstance(item_id, str):
                segment = self._segment(item_id)
                transcript = event.get("transcript")
                if isinstance(transcript, str):
                    segment.text = transcript
                segment.lang = normalize_language(event.get("language"))
                segment.src_done = True
            return False
        if kind == "conversation.item.input_audio_transcription.failed":
            item_id = event.get("item_id")
            if isinstance(item_id, str):
                self._segment(item_id).src_done = True  # language unknown: never shown
            return False
        if kind == "conversation.item.created":
            item = event.get("item") or {}
            previous = event.get("previous_item_id")
            if (
                isinstance(item, dict)
                and item.get("role") == "assistant"
                and isinstance(item.get("id"), str)
                and isinstance(previous, str)
            ):
                self._segment(previous)
                self._by_translation[item["id"]] = previous
                for old in list(self._by_translation)[:-16]:
                    del self._by_translation[old]
            return False
        if kind in ("response.text.delta", "response.audio_transcript.delta"):
            segment = self._for_translation(event.get("item_id"))
            if segment is not None and not segment.tr_done:
                segment.translation += str(event.get("delta") or "")
            return False
        if kind in ("response.text.done", "response.audio_transcript.done"):
            segment = self._for_translation(event.get("item_id"))
            if segment is not None:
                full = event.get("text") if kind == "response.text.done" else event.get("transcript")
                if isinstance(full, str):
                    segment.translation = full
                segment.tr_done = True
            return False
        if kind == "response.done":
            response = event.get("response") or {}
            for item in response.get("output") or []:
                if isinstance(item, dict):
                    segment = self._for_translation(item.get("id"))
                    if segment is not None:
                        segment.tr_done = True
            return False
        if kind == "session.finished":
            self.finished = True
        return False

    def flush(self) -> None:
        """End of session: nothing more will arrive for any utterance."""
        for segment in self.segments.values():
            segment.src_done = True
            segment.tr_done = True


# ------------------------------------------------------------------------ stream


class _Connection:
    def __init__(self, ws: ClientConnection, state: SessionState) -> None:
        self.ws = ws
        self.state = state
        self.reader: Optional[asyncio.Task] = None


class QwenStream:
    def __init__(self, engine: "QwenEngine", params: StreamParams, connections: list[_Connection]) -> None:
        self._engine = engine
        self._params = params
        self._auto = params.target == TARGET_AUTO
        self._conversation = params.mode != MODE_LISTEN
        self._detected: Optional[str] = None
        self._connections: list[_Connection] = []
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._event_ids = itertools.count(1)
        self._opener: Optional[asyncio.Task] = None
        self._finishing = False
        self._closed = False
        self._ended = False
        self._error: Optional[EngineError] = None
        self._warned_no_language = False
        for connection in connections:
            self._attach(connection)

    # ---- sessions

    def _attach(self, connection: _Connection) -> None:
        self._connections.append(connection)
        connection.reader = asyncio.create_task(self._read(connection), name=f"qwen-{connection.state.role}")

    def _has_you_session(self) -> bool:
        return any(c.state.role == ROLE_YOU for c in self._connections)

    async def _read(self, connection: _Connection) -> None:
        state = connection.state
        try:
            async for raw in connection.ws:
                if isinstance(raw, (bytes, bytearray)):
                    continue
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "error":
                    self._fail(_vendor_error(event))
                    break
                spoke = state.feed(event)
                await self._emit(state, spoke)
                if state.finished:
                    break
        except ConnectionClosed:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("qwen read failed", extra={"error": type(exc).__name__})
            self._fail(EngineError("speech engine connection failed"))
        if self._error is None:
            state.flush()
            await self._emit(state, False)
            if not state.finished and not self._finishing and not self._closed:
                self._fail(EngineError("speech engine closed the connection"))
        await self._maybe_end()

    def _fail(self, error: EngineError) -> None:
        if self._error is None:
            self._error = error

    async def _maybe_end(self) -> None:
        """Close the event stream once every session is done (or one failed)."""
        if self._ended:
            return
        current = asyncio.current_task()
        readers_done = all(c.reader is None or c.reader.done() or c.reader is current for c in self._connections)
        opening = self._opener is not None and not self._opener.done() and self._opener is not current
        if self._error is not None:
            self._ended = True
            await self._queue.put(self._error)
        elif readers_done and not opening:
            self._ended = True
            await self._queue.put(_END)

    # ---- segments -> protocol events

    def _render(self, state: SessionState, segment: _Segment) -> Optional[Turn]:
        p = self._params
        if segment.lang is None:
            return None  # language not known yet (or never reported)
        source = segment.text.strip()
        translation = segment.translation.strip()
        if not source:
            return None
        in_source = segment.lang == p.source
        if state.role == ROLE_YOU:
            if not in_source:
                return None  # the "them" session owns everything else
            return Turn(segment.turn_id, SPEAKER_YOU, p.source, state.target, source, translation,
                        segment.src_done and segment.tr_done)
        if not in_source:
            spoken = (self._detected or segment.lang) if self._auto else p.target
            return Turn(segment.turn_id, SPEAKER_THEM, spoken, p.source, source, translation,
                        segment.src_done and segment.tr_done)
        # The user's own voice, heard by the "them" session.
        if self._auto and self._conversation and segment.before_handover:
            # no "you" session yet: show what was said, nothing to translate into
            return Turn(segment.turn_id, SPEAKER_YOU, p.source, TARGET_AUTO, source, "", segment.src_done)
        return None

    async def _emit(self, state: SessionState, spoke: bool) -> None:
        if spoke:
            await self._queue.put(SpeechActivity())
        retired = state.retire()
        try:
            await self._emit_changed(state)
        finally:
            for item_id in retired:
                state.segments.pop(item_id, None)

    async def _emit_changed(self, state: SessionState) -> None:
        for segment in list(state.segments.values()):
            if segment.src_done and segment.lang is None and segment.text.strip() and not self._warned_no_language:
                self._warned_no_language = True
                log.warning("qwen transcript without a language; such turns are not shown")
            turn = self._render(state, segment)
            if turn is None:
                continue
            key = (turn.speaker, turn.to_lang, turn.source, turn.translation, turn.final)
            if key == segment.emitted:
                continue
            segment.emitted = key
            await self._queue.put(turn)
            if (
                self._auto
                and self._detected is None
                and turn.speaker == SPEAKER_THEM
                and segment.lang in QWEN_LANGUAGES
                and segment.lang in LANGUAGE_IDS  # only languages the app can name
                and len(turn.source) >= 2
            ):
                self._detected = segment.lang
                await self._queue.put(Detected(segment.lang))
                if self._conversation and not self._finishing and not self._closed:
                    self._opener = asyncio.create_task(self._open_you_session(segment.lang), name="qwen-open-you")

    async def _open_you_session(self, language: str) -> None:
        """Auto target, conversation mode: the other language is known now."""
        try:
            connection = await self._engine.connect(ROLE_YOU, language, self._params)
        except EngineError as exc:
            self._fail(exc)
            await self._maybe_end()
            return
        if self._finishing or self._closed:
            await _close(connection.ws)
            await self._maybe_end()
            return
        for existing in self._connections:
            existing.state.handover_done = True  # from here on the "you" session owns the user's speech
        self._attach(connection)

    # ---- EngineStream

    async def send_audio(self, pcm: bytes) -> None:
        if self._error is not None:
            raise self._error
        if self._finishing or self._closed or not pcm:
            return
        message = json.dumps(
            {
                "event_id": f"event_{next(self._event_ids)}",
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            }
        )
        for connection in list(self._connections):
            if connection.state.finished:
                continue
            try:
                await connection.ws.send(message)
            except ConnectionClosed as exc:
                raise self._error or EngineError("speech engine closed the connection") from exc

    async def finish(self) -> None:
        if self._finishing or self._closed:
            return
        self._finishing = True
        if self._opener is not None and not self._opener.done():
            self._opener.cancel()
            await asyncio.gather(self._opener, return_exceptions=True)
        for connection in list(self._connections):
            try:
                await connection.ws.send(
                    json.dumps({"event_id": f"event_{next(self._event_ids)}", "type": "session.finish"})
                )
            except ConnectionClosed:
                pass
        await self._maybe_end()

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
        tasks = [c.reader for c in self._connections if c.reader is not None]
        if self._opener is not None:
            tasks.append(self._opener)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for connection in self._connections:
            await _close(connection.ws)
        while True:  # wake a reader blocked on events()
            try:
                self._queue.put_nowait(_END)
                return
            except asyncio.QueueFull:
                self._queue.get_nowait()


async def _close(ws: ClientConnection) -> None:
    try:
        await asyncio.wait_for(ws.close(), timeout=2.0)
    except Exception:  # noqa: BLE001 - closing a dead socket
        pass


def _vendor_error(event: dict[str, Any]) -> EngineError:
    # error.message is vendor text about the request, not transcript; still not logged
    detail = event.get("error") if isinstance(event.get("error"), dict) else {}
    code = str(detail.get("code") or detail.get("type") or "error")
    log.warning("qwen error", extra={"error_code": detail.get("code"), "error_type": detail.get("type")})
    return EngineError("speech engine reported an error", code=code)


class QwenEngine:
    name = "qwen"
    auto_target = True

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str,
        model: str = DEFAULT_MODEL,
        open_timeout: float = 10.0,
    ) -> None:
        if not api_key:
            raise ValueError("QWEN_API_KEY is empty")
        if not base_url:
            raise ValueError("QWEN_BASE_URL is empty")
        self._api_key = api_key
        self._url = realtime_url(base_url, model)
        self._open_timeout = open_timeout

    def supports(self, params: StreamParams) -> bool:
        if params.source not in QWEN_LANGUAGES:
            return False
        return params.target == TARGET_AUTO or params.target in QWEN_LANGUAGES

    async def connect(self, role: str, target: str, params: StreamParams) -> _Connection:
        """One configured session: connected, `session.created` seen, `session.updated` seen."""
        ws: Optional[ClientConnection] = None
        try:
            ws = await connect(
                self._url,
                additional_headers={"Authorization": f"Bearer {self._api_key}"},
                open_timeout=self._open_timeout,
                max_size=4 * 1024 * 1024,
                max_queue=64,
            )
            await asyncio.wait_for(self._handshake(ws, target, params.sample_rate), self._open_timeout)
        except (OSError, asyncio.TimeoutError, WebSocketException) as exc:
            if ws is not None:
                await _close(ws)
            log.warning("qwen connect failed", extra={"error": type(exc).__name__})
            raise EngineError("speech engine is unavailable") from exc
        except BaseException:  # EngineError from the handshake, or cancellation
            if ws is not None:
                await _close(ws)
            raise
        return _Connection(ws, SessionState(role, target))

    @staticmethod
    async def _handshake(ws: ClientConnection, target: str, sample_rate: int) -> None:
        sent = False
        async for raw in ws:
            if isinstance(raw, (bytes, bytearray)):
                continue
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            kind = event.get("type") if isinstance(event, dict) else None
            if kind == "error":
                raise _vendor_error(event)
            if kind == "session.created" and not sent:
                await ws.send(json.dumps(session_update(target, sample_rate)))
                sent = True
            elif kind == "session.updated" and sent:
                return
        raise EngineError("speech engine closed the connection")

    async def open(self, params: StreamParams) -> QwenStream:
        if not self.supports(params):
            raise EngineError("qwen does not support this pair", code=UNSUPPORTED_PAIR)
        wanted = [(ROLE_THEM, params.source)]
        if params.mode != MODE_LISTEN and params.target != TARGET_AUTO:
            wanted.append((ROLE_YOU, params.target))
        results = await asyncio.gather(
            *(self.connect(role, target, params) for role, target in wanted), return_exceptions=True
        )
        failed = next((r for r in results if isinstance(r, BaseException)), None)
        if failed is not None:
            for result in results:
                if isinstance(result, _Connection):
                    await _close(result.ws)
            if isinstance(failed, EngineError):
                raise failed
            raise EngineError("speech engine is unavailable") from failed
        return QwenStream(self, params, [r for r in results if isinstance(r, _Connection)])

    async def aclose(self) -> None:
        return None
