"""A fake Qwen-LiveTranslate-Realtime WebSocket server for tests.

It speaks the wire protocol of qwen3.8-livetranslate-flash-realtime as
documented at alibabacloud.com/help/en/model-studio (December 2026):

  * the API key arrives with the connection: `Authorization: Bearer <key>`;
    the model is the `model` query parameter
  * the server speaks first: {"type": "session.created", "session": {...}}
  * the client answers with `session.update`; the server confirms with
    `session.updated` (or an `error` event)
  * audio: {"type": "input_audio_buffer.append", "audio": "<base64 PCM>"}
  * server events used by the adapter:
      input_audio_buffer.speech_started            {item_id, speaker_id}
      conversation.item.input_audio_transcription.delta      {item_id, delta}
      conversation.item.input_audio_transcription.completed  {item_id, transcript, language}
      conversation.item.created     {previous_item_id, item: {id, role: "assistant"}}
      response.text.delta           {item_id, delta}
      response.text.done            {item_id, text}
      response.done                 {response: {status, output: [{id}]}}
      error                         {error: {type, code, message}}
  * {"type": "session.finish"} -> the rest of the results, then
    {"type": "session.finished"}, then the server closes

One session translates into ONE language, so the app opens one connection
per direction. A script is therefore keyed by the session's target language:
`{"en": [[event, ...], ...], "es": [...]}`. One batch of events is sent after
each audio frame, so tests are deterministic; whatever is left is flushed
when the client finishes.
"""

from __future__ import annotations

import asyncio
import base64
import json
import threading
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

API_KEY = "test-qwen-key"
MODEL = "qwen3.8-livetranslate-flash-realtime"

Batch = list[dict[str, Any]]


def speech(item: str, speaker: int = 0) -> dict[str, Any]:
    return {"type": "input_audio_buffer.speech_started", "audio_start_ms": 0, "item_id": item,
            "speaker_id": speaker}


def heard(item: str, delta: str) -> dict[str, Any]:
    return {"type": "conversation.item.input_audio_transcription.delta", "item_id": item,
            "content_index": 0, "delta": delta}


def heard_done(item: str, transcript: str, language: Optional[str]) -> dict[str, Any]:
    event = {"type": "conversation.item.input_audio_transcription.completed", "item_id": item,
             "content_index": 0, "transcript": transcript, "emotion": "neutral"}
    if language is not None:
        event["language"] = language
    return event


def translating(item: str, source_item: str) -> dict[str, Any]:
    return {"type": "conversation.item.created", "previous_item_id": source_item,
            "item": {"id": item, "object": "realtime.item", "type": "message", "status": "in_progress",
                     "role": "assistant", "content": []}}


def said(item: str, delta: str) -> dict[str, Any]:
    return {"type": "response.text.delta", "response_id": "resp_1", "item_id": item,
            "output_index": 0, "content_index": 0, "delta": delta}


def said_done(item: str, text: str) -> dict[str, Any]:
    return {"type": "response.text.done", "response_id": "resp_1", "item_id": item,
            "output_index": 0, "content_index": 0, "text": text}


def response_done(item: str, status: str = "completed") -> dict[str, Any]:
    return {"type": "response.done", "response": {"id": "resp_1", "object": "realtime.response",
            "status": status, "output": [{"id": item, "object": "realtime.item", "type": "message",
                                          "status": status, "role": "assistant"}]}}


def utterance(n: int, transcript: str, language: str, translation: str) -> list[Batch]:
    """One utterance as four batches: speech, transcript, translation streaming, done."""
    src, out = f"item_asr_{n}", f"item_tr_{n}"
    half = len(translation) // 2
    return [
        [speech(src), heard(src, transcript[: len(transcript) // 2])],
        [heard(src, transcript[len(transcript) // 2 :]), translating(out, src), said(out, translation[:half])],
        [heard_done(src, transcript, language), said(out, translation[half:])],
        [said_done(out, translation), response_done(out)],
    ]


class FakeQwen:
    def __init__(self, scripts: Optional[dict[str, list[Batch]]] = None, *, api_key: str = API_KEY,
                 reject_update: bool = False, drop_after_frames: Optional[int] = None,
                 error_after_frames: Optional[int] = None) -> None:
        self.scripts = {k: list(v) for k, v in (scripts or {}).items()}
        self.api_key = api_key
        self.reject_update = reject_update
        self.drop_after_frames = drop_after_frames
        self.error_after_frames = error_after_frames
        self.sessions: list[dict[str, Any]] = []  # one record per connection, in order
        self._server: Any = None
        self.port = 0

    @property
    def base_url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/api-ws/v1/realtime"

    def session(self, target: str) -> dict[str, Any]:
        return next(s for s in self.sessions if s["target"] == target)

    async def start(self) -> "FakeQwen":
        self._server = await serve(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, ws: ServerConnection) -> None:
        url = urlsplit(ws.request.path)
        record: dict[str, Any] = {
            "authorization": ws.request.headers.get("Authorization"),
            "path": url.path,
            "model": (parse_qs(url.query).get("model") or [None])[0],
            "update": None, "target": None, "audio_bytes": 0, "audio_frames": 0,
            "finished_by_client": False, "event_types": [],
        }
        self.sessions.append(record)
        try:
            if record["authorization"] != f"Bearer {self.api_key}":
                await ws.close(code=1008, reason="invalid api key")
                return
            await ws.send(json.dumps({"event_id": "event_0", "type": "session.created",
                                      "session": {"id": "sess_1", "object": "realtime.session",
                                                  "model": record["model"]}}))
            pending: list[Batch] = []
            async for frame in ws:
                event = json.loads(frame)
                kind = event.get("type")
                record["event_types"].append(kind)
                if kind == "session.update":
                    record["update"] = event
                    if self.reject_update:
                        await ws.send(json.dumps({"type": "error", "error": {
                            "type": "invalid_request_error", "code": "invalid_value",
                            "message": "Invalid value.", "param": "session.translation.language"}}))
                        return
                    record["target"] = event["session"]["translation"]["language"]
                    pending = list(self.scripts.get(record["target"], []))
                    await ws.send(json.dumps({"type": "session.updated", "session": event["session"]}))
                elif kind == "input_audio_buffer.append":
                    record["audio_bytes"] += len(base64.b64decode(event["audio"]))
                    record["audio_frames"] += 1
                    if self.drop_after_frames is not None and record["audio_frames"] >= self.drop_after_frames:
                        await ws.close(code=1011)  # the vendor's connection dies mid-stream
                        return
                    if self.error_after_frames is not None and record["audio_frames"] >= self.error_after_frames:
                        await ws.send(json.dumps({"type": "error", "error": {
                            "type": "server_error", "code": "internal_error", "message": "boom"}}))
                        return
                    if pending:
                        for out in pending.pop(0):
                            await ws.send(json.dumps(out))
                elif kind == "session.finish":
                    record["finished_by_client"] = True
                    for batch in pending:
                        for out in batch:
                            await ws.send(json.dumps(out))
                    await ws.send(json.dumps({"type": "session.finished"}))
                    return
        except ConnectionClosed:
            return


class ThreadedFakeQwen:
    """The fake on its own event loop/thread, for tests where the app runs in another loop."""

    def __init__(self, fake: FakeQwen) -> None:
        self.fake = fake
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)

    def __enter__(self) -> FakeQwen:
        self._thread.start()
        asyncio.run_coroutine_threadsafe(self.fake.start(), self._loop).result(5)
        return self.fake

    def __exit__(self, *exc: Any) -> None:
        asyncio.run_coroutine_threadsafe(self.fake.stop(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()
