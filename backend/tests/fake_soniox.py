"""A fake Soniox real-time WebSocket server for tests.

It speaks the wire protocol as documented at docs.soniox.com (December 2026):

  * the API key arrives with the connection: `Authorization: Bearer <key>`
  * first client frame: a JSON configuration (text)
  * then binary audio frames; control frames are JSON text
    ({"type":"keepalive"}, {"type":"finalize"}); an EMPTY text frame ends the audio
  * server frames: {"tokens":[{text,is_final,language,translation_status,
    source_language,...}], "final_audio_proc_ms", "total_audio_proc_ms"}
  * "<end>" token = endpoint, "<fin>" token = finalize done
  * last frame: {"tokens":[],"finished":true,...}, then the server closes
  * errors: {"tokens":[],"error_code":N,"error_type":"...","error_message":"..."}, then close

The script is a list of responses. One is sent after each audio frame the
client sends, so tests are deterministic; whatever is left is flushed when
the client ends the audio.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Optional

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

API_KEY = "test-soniox-key"


def tok(text: str, final: bool = True, lang: Optional[str] = None, status: Optional[str] = "original",
        source_language: Optional[str] = None) -> dict[str, Any]:
    """A spoken token (status original/none) or, with source_language, a translation token."""
    token: dict[str, Any] = {"text": text, "is_final": final}
    if source_language is not None:
        token.update(translation_status="translation", language=lang, source_language=source_language)
    else:
        token.update(start_ms=0, end_ms=0, confidence=0.97)
        if lang is not None:
            token["language"] = lang
        if status is not None:
            token["translation_status"] = status
    return token


def tr(text: str, final: bool, lang: str, source_language: str) -> dict[str, Any]:
    return tok(text, final, lang, source_language=source_language)


END = {"text": "<end>", "is_final": True}


def resp(*tokens: dict[str, Any]) -> dict[str, Any]:
    return {"tokens": list(tokens), "final_audio_proc_ms": 0, "total_audio_proc_ms": 0}


class FakeSoniox:
    def __init__(self, script: Optional[list[dict[str, Any]]] = None, *, api_key: str = API_KEY,
                 drop_after_frames: Optional[int] = None) -> None:
        self.script = list(script or [])
        self.api_key = api_key
        self.drop_after_frames = drop_after_frames
        self.connections = 0
        self.authorization: Optional[str] = None
        self.config: Optional[dict[str, Any]] = None
        self.audio_bytes = 0
        self.audio_frames = 0
        self.controls: list[dict[str, Any]] = []
        self.ended_by_client = False
        self._server: Any = None
        self.port = 0

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/transcribe-websocket"

    async def start(self) -> "FakeSoniox":
        self._server = await serve(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, ws: ServerConnection) -> None:
        self.connections += 1
        self.authorization = ws.request.headers.get("Authorization")
        pending = list(self.script)
        try:
            self.config = json.loads(await ws.recv())
            if self.authorization != f"Bearer {self.api_key}":
                await ws.send(json.dumps({
                    "tokens": [], "error_code": 401, "error_type": "unauthenticated",
                    "error_message": "Missing or invalid API key.", "request_id": "req-1"}))
                return
            async for frame in ws:
                if isinstance(frame, (bytes, bytearray)):
                    self.audio_bytes += len(frame)
                    self.audio_frames += 1
                    if self.drop_after_frames is not None and self.audio_frames >= self.drop_after_frames:
                        await ws.close(code=1011)  # the vendor's connection dies mid-stream
                        return
                    if pending:
                        await ws.send(json.dumps(pending.pop(0)))
                elif frame == "":
                    self.ended_by_client = True
                    for message in pending:
                        await ws.send(json.dumps(message))
                    await ws.send(json.dumps({"tokens": [], "final_audio_proc_ms": 0,
                                              "total_audio_proc_ms": 0, "finished": True}))
                    return
                else:
                    control = json.loads(frame)
                    self.controls.append(control)
                    if control.get("type") == "finalize":
                        await ws.send(json.dumps(resp({"text": "<fin>", "is_final": True})))
        except ConnectionClosed:
            return


class ThreadedFakeSoniox:
    """The fake on its own event loop/thread, for tests where the app runs in another loop."""

    def __init__(self, fake: FakeSoniox) -> None:
        self.fake = fake
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)

    def __enter__(self) -> FakeSoniox:
        self._thread.start()
        asyncio.run_coroutine_threadsafe(self.fake.start(), self._loop).result(5)
        return self.fake

    def __exit__(self, *exc: Any) -> None:
        asyncio.run_coroutine_threadsafe(self.fake.stop(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()
