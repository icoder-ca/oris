"""WS /v1/interpret: the live interpreting relay.

One `_Stream` per connection. Five small tasks:

    receive loop   client -> (meter, audio queue)         [the handler itself]
    audio pump     audio queue -> engine
    event pump     engine events -> outbox
    writer         outbox -> client (the only task that writes to the socket)
    watchdog       idle / max length / grace deadlines (wall clock)

Money rules enforced here (see PROTOCOL.md):
  * seconds = PCM bytes received / (sample_rate * 2); only whole seconds are billed
  * one debit per `debit_tick_seconds` of audio, idempotency key "<stream_id>:<tick>",
    plus a final partial debit when the stream ends, however it ends
  * when the balance reaches 0: `limit`, then up to `grace_seconds` of UNBILLED
    audio so the current turn can finish, then `ended` and close 4402
  * audio received after the limit is never billed

Backpressure: both queues are bounded. When the engine cannot keep up the
receive loop stops reading the socket (TCP pushes back on the client); if the
engine stays stuck the stream ends with 4500. Audio is never buffered without
a bound.

Nothing in this module logs audio, transcript text or tokens.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional

from starlette.websockets import WebSocket, WebSocketState

from .auth import AuthError, TokenService
from .config import Settings
from .engines import EngineRegistry
from .engines.base import (
    MODE_CONVERSATION,
    MODES,
    TONES,
    EngineError,
    EngineStream,
    SpeechActivity,
    StreamParams,
    Turn,
)
from .languages import is_supported
from .metering import BUCKET_WELCOME, Balance, limit_code
from .models import User, iso
from .store.base import Store

log = logging.getLogger("oris.relay")

CLOSE_NORMAL = 1000
CLOSE_BAD_START = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_LIMIT = 4402
CLOSE_IDLE = 4408
CLOSE_ENGINE = 4500

SAMPLE_RATES = frozenset({8000, 16000, 22050, 24000, 32000, 44100, 48000})
MAX_DEBIT_FAILURES = 4  # consecutive failed debits (with backoff) before the stream is ended
FINAL_DEBIT_ATTEMPTS = 3  # tries for the closing debit before logging the seconds as unbilled
ENQUEUE_TIMEOUT_SECONDS = 5.0
SEND_TIMEOUT_SECONDS = 10.0

_FINISH = object()  # audio queue: no more audio
_STOP = object()  # outbox: writer should exit

# why a stream ended -> (close code, error to send first)
_ENDINGS: dict[str, tuple[int, Optional[tuple[str, str]]]] = {
    "stop": (CLOSE_NORMAL, None),
    "max_duration": (CLOSE_NORMAL, None),
    "limit": (CLOSE_LIMIT, None),
    "idle": (CLOSE_IDLE, None),
    "bad_request": (CLOSE_BAD_START, ("bad_request", "Unexpected message.")),
    "engine": (CLOSE_ENGINE, ("engine_unavailable", "The interpreter engine failed.")),
    "billing": (CLOSE_ENGINE, ("engine_unavailable", "The service is temporarily unavailable.")),
    "gone": (CLOSE_NORMAL, None),
}


class StartError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class StartRequest:
    source: str
    target: str
    mode: str
    tone: str
    client_session_id: Optional[str]
    sample_rate: int
    channels: int


def parse_start(text: Optional[str]) -> StartRequest:
    """Validate the first client message. Raises StartError(code, message)."""
    if text is None:
        raise StartError("bad_request", "The first message must be a JSON start message.")
    try:
        msg = json.loads(text)
    except ValueError:
        raise StartError("bad_request", "The start message is not valid JSON.") from None
    if not isinstance(msg, dict) or msg.get("type") != "start":
        raise StartError("bad_request", "The first message must have type \"start\".")

    source, target = msg.get("source"), msg.get("target")
    if not isinstance(source, str) or not isinstance(target, str):
        raise StartError("bad_request", "source and target are required.")
    if not is_supported(source) or not is_supported(target):
        raise StartError("unsupported_pair", "That language pair is not supported.")
    if source == target:
        raise StartError("unsupported_pair", "source and target must be different languages.")

    mode = msg.get("mode", MODE_CONVERSATION)
    if mode not in MODES:
        raise StartError("bad_request", "mode must be conversation or listen.")
    tone = msg.get("tone", "Natural")
    if tone not in TONES:
        raise StartError("bad_request", "tone must be Natural, Formal or Casual.")

    client_session_id = msg.get("client_session_id")
    if client_session_id is not None:
        try:
            client_session_id = str(uuid.UUID(str(client_session_id)))
        except ValueError:
            raise StartError("bad_request", "client_session_id must be a UUID.") from None

    audio = msg.get("audio") or {}
    if not isinstance(audio, dict):
        raise StartError("bad_request", "audio must be an object.")
    if audio.get("format", "pcm_s16le") != "pcm_s16le":
        raise StartError("bad_request", "audio.format must be pcm_s16le.")
    sample_rate = audio.get("sample_rate", 16000)
    if isinstance(sample_rate, bool) or sample_rate not in SAMPLE_RATES:
        raise StartError("bad_request", "audio.sample_rate is not supported.")
    channels = audio.get("channels", 1)
    if isinstance(channels, bool) or channels != 1:
        raise StartError("bad_request", "audio.channels must be 1.")

    return StartRequest(source, target, mode, tone, client_session_id, int(sample_rate), 1)


class Relay:
    """Application-level object; one per app. `handle` serves one WebSocket."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        tokens: TokenService,
        engines: EngineRegistry,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        watchdog_interval: float = 0.5,
    ) -> None:
        self.settings = settings
        self.store = store
        self.tokens = tokens
        self.engines = engines
        self.monotonic = monotonic
        self.watchdog_interval = watchdog_interval
        self._closers: set[asyncio.Future] = set()

    def track(self, closer: asyncio.Future) -> None:
        self._closers.add(closer)
        closer.add_done_callback(self._closers.discard)

    async def aclose(self, timeout: float = 15.0) -> None:
        """Server shutdown: let streams that are finishing write their final debit."""
        if self._closers:
            await asyncio.wait(set(self._closers), timeout=timeout)

    async def _reject(self, ws: WebSocket, message: dict[str, Any], code: int) -> None:
        try:
            await ws.send_text(json.dumps(message))
            await ws.close(code=code)
        except Exception:  # noqa: BLE001 - the client may already be gone
            pass

    async def _authenticate(self, ws: WebSocket) -> tuple[User, str]:
        header = ws.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AuthError("missing bearer token")
        claims = self.tokens.verify_access(token.strip())
        user = await self.store.get_user(claims.user_id)
        if user is None:
            raise AuthError("user no longer exists")
        return user, claims.install_hash

    async def handle(self, ws: WebSocket) -> None:
        # A WebSocket close code can only be sent after the handshake, so we
        # accept first and then close with 4401 / 4400 / 4402 as the protocol asks.
        await ws.accept()
        try:
            user, install_hash = await self._authenticate(ws)
        except AuthError:
            await self._reject(
                ws,
                {"type": "error", "code": "unauthorized", "message": "Missing or invalid access token."},
                CLOSE_UNAUTHORIZED,
            )
            return
        except Exception:  # noqa: BLE001 - store unreachable
            log.exception("interpret: auth lookup failed")
            await self._reject(
                ws,
                {"type": "error", "code": "engine_unavailable", "message": "The service is temporarily unavailable."},
                CLOSE_ENGINE,
            )
            return

        try:
            first = await asyncio.wait_for(ws.receive(), self.settings.start_timeout_seconds)
        except asyncio.TimeoutError:
            await self._reject(
                ws,
                {"type": "error", "code": "bad_request", "message": "No start message received."},
                CLOSE_BAD_START,
            )
            return
        if first.get("type") == "websocket.disconnect":
            return
        try:
            start = parse_start(first.get("text"))
        except StartError as exc:
            await self._reject(
                ws, {"type": "error", "code": exc.code, "message": exc.message}, CLOSE_BAD_START
            )
            return

        stream_id = str(uuid.uuid4())
        engine_stream: Optional[EngineStream] = None
        try:
            balance = await self.store.get_balance(user.id, install_hash)
            if balance.remaining <= 0:
                await self._reject(
                    ws,
                    {
                        "type": "limit",
                        "code": limit_code(balance),
                        "resets_at": iso(balance.resets_at),
                        "grace_seconds": 0,  # nothing was in progress, so no grace
                    },
                    CLOSE_LIMIT,
                )
                return
            engine = self.engines.resolve(start.source, start.target, balance.plan)
            engine_stream = await engine.open(
                StreamParams(
                    source=start.source,
                    target=start.target,
                    mode=start.mode,
                    tone=start.tone,
                    sample_rate=start.sample_rate,
                    channels=start.channels,
                    stream_id=stream_id,
                    plan=balance.plan,
                )
            )
        except EngineError:
            log.warning("interpret: engine unavailable", extra={"stream_id": stream_id})
            await self._reject(
                ws,
                {"type": "error", "code": "engine_unavailable", "message": "The interpreter engine is unavailable."},
                CLOSE_ENGINE,
            )
            return
        except Exception:  # noqa: BLE001 - store unreachable
            log.exception("interpret: could not start", extra={"stream_id": stream_id})
            await self._reject(
                ws,
                {"type": "error", "code": "engine_unavailable", "message": "The service is temporarily unavailable."},
                CLOSE_ENGINE,
            )
            return

        stream = _Stream(self, ws, user, install_hash, start, stream_id, engine.name, engine_stream, balance)
        await stream.run()


class _Stream:
    def __init__(
        self,
        relay: Relay,
        ws: WebSocket,
        user: User,
        install_hash: str,
        start: StartRequest,
        stream_id: str,
        engine_name: str,
        engine_stream: EngineStream,
        balance: Balance,
    ) -> None:
        self.relay = relay
        self.settings = relay.settings
        self.store = relay.store
        self.mono = relay.monotonic
        self.ws = ws
        self.user = user
        self.install_hash = install_hash
        self.start = start
        self.stream_id = stream_id
        self.engine_name = engine_name
        self.engine = engine_stream

        self.bytes_per_second = start.sample_rate * 2 * start.channels
        self.outbox: asyncio.Queue = asyncio.Queue(maxsize=256)
        self.audio: asyncio.Queue = asyncio.Queue(maxsize=self.settings.audio_queue_frames)
        self.end = asyncio.Event()
        self.engine_done = asyncio.Event()
        self.reason: Optional[str] = None
        self.client_gone = False

        # metering
        self.balance = balance
        self.remaining = balance.remaining  # as of the last debit
        self.metered_bytes = 0  # billable audio (stops at the limit)
        self.grace_bytes = 0  # unbilled audio after the limit
        self.submitted = 0  # whole seconds already sent to the store
        self.billed = 0  # seconds the store actually charged
        self.tick = 0
        self.retry_amount: Optional[int] = None  # a failed tick is retried with the same amount
        self.debit_failures = 0
        self.next_debit_at = 0.0
        self.welcome_spent = 0
        self.warned = False
        self.in_grace = False
        self.grace_deadline = 0.0

        # engine state
        self.open_turns: set[str] = set()
        now = self.mono()
        self.started_at = now
        self.last_speech_at = now

    # ---------------------------------------------------------------- plumbing

    def finish(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason
            self.end.set()

    async def send(self, message: dict[str, Any]) -> None:
        if self.client_gone:
            return
        try:
            await asyncio.wait_for(self.outbox.put(message), SEND_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            # The client is not reading. Treat it as gone rather than buffer.
            self.client_gone = True
            self.finish("gone")

    async def writer(self) -> None:
        while True:
            item = await self.outbox.get()
            if item is _STOP:
                return
            if self.client_gone:
                continue  # keep draining so producers never block
            try:
                await self.ws.send_text(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
            except Exception:  # noqa: BLE001 - socket closed under us
                self.client_gone = True
                self.finish("gone")

    async def audio_pump(self) -> None:
        try:
            while True:
                item = await self.audio.get()
                if item is _FINISH:
                    await self.engine.finish()
                    return
                await self.engine.send_audio(item)
        except EngineError:
            self.finish("engine")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("interpret: audio pump failed", extra={"stream_id": self.stream_id})
            self.finish("engine")

    async def event_pump(self) -> None:
        try:
            async for event in self.engine.events():
                if isinstance(event, SpeechActivity):
                    self.last_speech_at = self.mono()
                    continue
                if isinstance(event, Turn):
                    if event.final:
                        self.open_turns.discard(event.id)
                    else:
                        self.open_turns.add(event.id)
                    await self.send(event.message())
                    if self.in_grace and not self.open_turns:
                        self.finish("limit")  # the turn in progress has finished
        except EngineError:
            self.finish("engine")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("interpret: event pump failed", extra={"stream_id": self.stream_id})
            self.finish("engine")
        finally:
            self.engine_done.set()

    async def watchdog(self) -> None:
        s = self.settings
        while not self.end.is_set():
            await asyncio.sleep(self.relay.watchdog_interval)
            now = self.mono()
            if self.in_grace:
                if now >= self.grace_deadline:
                    self.finish("limit")
            elif now - self.started_at >= s.max_stream_seconds:
                self.finish("max_duration")
            elif now - self.last_speech_at >= s.idle_timeout_seconds:
                self.finish("idle")

    # ---------------------------------------------------------------- metering

    def _estimated_remaining(self) -> int:
        return self.remaining - (self.metered_bytes // self.bytes_per_second - self.submitted)

    async def _debit(self, amount: int) -> bool:
        """One store debit for the current tick. False if the store failed."""
        key = f"{self.stream_id}:{self.tick}"
        try:
            result = await self.store.debit(self.user.id, self.install_hash, amount, key)
        except Exception as exc:  # noqa: BLE001 - network or database
            self.debit_failures += 1
            self.retry_amount = amount  # the same key must carry the same amount
            self.next_debit_at = self.mono() + min(2 ** self.debit_failures, 10)
            log.warning(
                "interpret: debit failed",
                extra={"stream_id": self.stream_id, "tick": self.tick, "error": type(exc).__name__,
                       "failures": self.debit_failures},
            )
            return False
        self.debit_failures = 0
        self.retry_amount = None
        self.tick += 1
        self.submitted += amount
        self.billed += result.debited
        self.welcome_spent += result.by_bucket.get(BUCKET_WELCOME, 0)
        self.balance = result.balance
        self.remaining = result.balance.remaining
        await self.send(
            {"type": "usage", "used_seconds": self.billed, "remaining_seconds": self.remaining}
        )
        return True

    async def meter(self) -> None:
        """Called after every billable audio frame."""
        tick_seconds = self.settings.debit_tick_seconds
        while not self.in_grace and self.reason is None:
            pending = self.metered_bytes // self.bytes_per_second - self.submitted
            # due: a full tick of audio, or exactly as much as the balance has left
            if pending <= 0 or (pending < tick_seconds and pending < self.remaining):
                break
            if self.debit_failures and self.mono() < self.next_debit_at:
                break
            amount = self.retry_amount or min(pending, tick_seconds, self.remaining)
            if not await self._debit(amount):
                if self.debit_failures >= MAX_DEBIT_FAILURES:
                    self.finish("billing")
                break
            if self.remaining <= 0:
                await self._enter_grace()
                break

        if not self.warned and not self.in_grace:
            estimate = self._estimated_remaining()
            if 0 < estimate <= self.settings.low_balance_warning_seconds:
                self.warned = True
                await self.send(
                    {"type": "warning", "code": "low_balance", "remaining_seconds": estimate}
                )

    async def _enter_grace(self) -> None:
        grace = self.settings.grace_seconds
        self.in_grace = True
        self.grace_deadline = self.mono() + grace
        await self.send(
            {
                "type": "limit",
                "code": limit_code(self.balance, self.welcome_spent),
                "resets_at": iso(self.balance.resets_at),
                "grace_seconds": grace,
            }
        )
        if not self.open_turns or grace <= 0:
            self.finish("limit")  # nobody is mid-sentence: nothing to wait for

    async def final_debit(self) -> None:
        """Charge whatever whole seconds were received but not yet debited.

        Runs however the stream ended (stop, limit, idle, client vanished,
        engine failure, server shutdown). Grace audio is not in metered_bytes.
        """
        tick_seconds = self.settings.debit_tick_seconds
        failures = 0
        while self.remaining > 0:
            pending = self.metered_bytes // self.bytes_per_second - self.submitted
            if pending <= 0:
                break
            amount = self.retry_amount or min(pending, tick_seconds)
            if not await self._debit(amount):
                failures += 1
                if failures >= FINAL_DEBIT_ATTEMPTS:
                    break
                await asyncio.sleep(0.2 * failures)
        left = self.metered_bytes // self.bytes_per_second - self.submitted
        if left > 0 and self.remaining > 0:
            log.error(
                "interpret: UNBILLED seconds, final debit failed",
                extra={"stream_id": self.stream_id, "user_id": self.user.id, "seconds": left},
            )

    # ----------------------------------------------------------- client input

    async def _enqueue_audio(self, data: bytes) -> None:
        try:
            self.audio.put_nowait(data)
        except asyncio.QueueFull:
            # Engine is behind: wait (the socket is not read meanwhile, so TCP
            # pushes back on the client). If it stays stuck, give up.
            try:
                await asyncio.wait_for(self.audio.put(data), ENQUEUE_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                self.finish("engine")

    async def on_audio(self, data: bytes) -> None:
        if not data:
            return
        if len(data) > self.settings.max_audio_frame_bytes:
            self.finish("bad_request")
            return
        if self.in_grace:
            self.grace_bytes += len(data)
            await self._enqueue_audio(data)
            if self.grace_bytes >= self.settings.grace_seconds * self.bytes_per_second:
                self.finish("limit")
            return
        self.metered_bytes += len(data)
        await self._enqueue_audio(data)
        await self.meter()

    async def on_text(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except ValueError:
            self.finish("bad_request")
            return
        kind = msg.get("type") if isinstance(msg, dict) else None
        if kind == "ping":
            await self.send({"type": "pong"})
        elif kind == "stop":
            self.finish("stop")
        elif kind == "start":
            self.finish("bad_request")  # a stream is started exactly once
        # anything else: ignored, so newer clients can send new message types

    async def receive_loop(self) -> None:
        end_wait = asyncio.ensure_future(self.end.wait())
        try:
            while not self.end.is_set():
                recv = asyncio.ensure_future(self.ws.receive())
                done, _ = await asyncio.wait({recv, end_wait}, return_when=asyncio.FIRST_COMPLETED)
                if recv not in done:
                    recv.cancel()
                    await asyncio.gather(recv, return_exceptions=True)
                    break
                try:
                    message = recv.result()
                except Exception:  # noqa: BLE001 - receive after disconnect
                    self.client_gone = True
                    self.finish("gone")
                    break
                if message.get("type") == "websocket.disconnect":
                    self.client_gone = True
                    self.finish("gone")
                    break
                data = message.get("bytes")
                if data is not None:
                    await self.on_audio(data)
                elif message.get("text") is not None:
                    await self.on_text(message["text"])
        finally:
            end_wait.cancel()

    # ------------------------------------------------------------------- run

    async def run(self) -> None:
        tasks = {
            "writer": asyncio.create_task(self.writer()),
            "audio": asyncio.create_task(self.audio_pump()),
            "events": asyncio.create_task(self.event_pump()),
            "watchdog": asyncio.create_task(self.watchdog()),
        }
        log.info(
            "interpret: started",
            extra={"stream_id": self.stream_id, "user_id": self.user.id, "engine": self.engine_name,
                   "plan": self.balance.plan, "source": self.start.source, "target": self.start.target,
                   "mode": self.start.mode},
        )
        try:
            await self.send(
                {
                    "type": "ready",
                    "stream_id": self.stream_id,
                    "engine": self.engine_name,
                    "plan": self.balance.plan,
                    "remaining_seconds": self.remaining,
                }
            )
            await self.meter()  # sends the low-balance warning if we start under it
            await self.receive_loop()
            await self._wind_down()
        except asyncio.CancelledError:
            # The server is shutting down (or the ASGI server cancelled us).
            self.client_gone = True
            self.finish("gone")
            raise
        except Exception:  # noqa: BLE001
            log.exception("interpret: stream crashed", extra={"stream_id": self.stream_id})
            self.finish("engine")
        finally:
            # Cleanup (final debit included) runs in its own task: if this
            # handler is cancelled while waiting, the closer still completes.
            closer = asyncio.ensure_future(self._close(tasks))
            self.relay.track(closer)
            await asyncio.shield(closer)

    async def _wind_down(self) -> None:
        """Let the engine flush its last snapshots to a client that is still there."""
        if self.reason not in ("stop", "limit", "idle", "max_duration") or self.client_gone:
            return
        timeout = self.settings.drain_timeout_seconds
        try:
            await asyncio.wait_for(self.audio.put(_FINISH), timeout)
            await asyncio.wait_for(self.engine_done.wait(), timeout)
        except asyncio.TimeoutError:
            pass

    async def _close(self, tasks: dict[str, asyncio.Task]) -> None:
        for name in ("audio", "events", "watchdog"):
            tasks[name].cancel()
        await asyncio.gather(tasks["audio"], tasks["events"], tasks["watchdog"], return_exceptions=True)

        try:
            await self.final_debit()
        except Exception:  # noqa: BLE001
            log.exception("interpret: final debit crashed", extra={"stream_id": self.stream_id})

        reason = self.reason or "gone"
        code, error = _ENDINGS.get(reason, (CLOSE_ENGINE, None))
        if not self.client_gone and reason != "gone":
            if error is not None:
                await self.send({"type": "error", "code": error[0], "message": error[1]})
            await self.send(
                {"type": "ended", "seconds": self.billed, "remaining_seconds": max(self.remaining, 0)}
            )
        try:
            self.outbox.put_nowait(_STOP)
            await asyncio.wait_for(tasks["writer"], SEND_TIMEOUT_SECONDS)
        except (asyncio.QueueFull, asyncio.TimeoutError, asyncio.CancelledError):
            tasks["writer"].cancel()
        except Exception:  # noqa: BLE001
            pass
        if not self.client_gone and self.ws.application_state != WebSocketState.DISCONNECTED:
            try:
                await self.ws.close(code=code)
            except Exception:  # noqa: BLE001 - already closed
                pass
        try:
            await self.engine.aclose()
        except Exception:  # noqa: BLE001
            log.warning("interpret: engine close failed", extra={"stream_id": self.stream_id})

        log.info(
            "interpret: ended",
            extra={
                "stream_id": self.stream_id,
                "user_id": self.user.id,
                "engine": self.engine_name,
                "reason": reason,
                "billed_seconds": self.billed,
                "audio_seconds": round(self.metered_bytes / self.bytes_per_second, 1),
                "grace_seconds": round(self.grace_bytes / self.bytes_per_second, 1),
                "duration_seconds": round(self.mono() - self.started_at, 1),
            },
        )
