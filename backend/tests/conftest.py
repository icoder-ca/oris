"""Shared fixtures. Nothing here touches the network or sleeps for real time
(the only waits are bounded polls on in-process queues)."""

from __future__ import annotations

import json
import queue
import threading
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable, Optional

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.store import MemoryStore

UTC = timezone.utc
T0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)  # a Sunday noon, mid-month
SECRET = "test-secret-" + "x" * 40

BYTES_PER_SECOND = 32000  # 16 kHz, 16-bit, mono
FRAME = 3200  # 100 ms


class FakeClock:
    """Wall clock for the store / tokens. Call it to read, advance() to move."""

    def __init__(self, start: datetime = T0) -> None:
        self.t = start

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kwargs: float) -> None:
        self.t += timedelta(**kwargs)

    def set(self, value: datetime) -> None:
        self.t = value


class FakeMonotonic:
    """Monotonic clock for the relay's idle / max-length / grace timers."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


from app.lyrics import FakeLyrics  # noqa: E402


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = dict(
        env="dev",
        auth_secret=SECRET,
        store="memory",
        engine="mock",
        appstore_env="xcode",
        rate_auth_per_minute=10_000,
        rate_feedback_per_minute=10_000,
        rate_referral_per_minute=10_000,
        drain_timeout_seconds=2.0,
    )
    base.update(overrides)
    return Settings(_env_file=None, **base)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def mono() -> FakeMonotonic:
    return FakeMonotonic()


@pytest.fixture
def make_app(clock: FakeClock, mono: FakeMonotonic):
    """Factory: make_app(engine=..., store=..., llm=..., **settings) -> namespace(client, store, settings, app)."""
    opened: list[TestClient] = []

    def _make(
        *,
        engine: Any = None,
        store: Any = None,
        apple_jwks_fetcher: Optional[Callable] = None,
        llm: Any = None,
        lyrics: Any = None,
        **overrides: Any,
    ) -> SimpleNamespace:
        if isinstance(llm, str):
            overrides["llm"] = llm
        settings = make_settings(**overrides)
        the_store = store if store is not None else MemoryStore(settings.store_config, clock=clock)
        app = create_app(
            settings,
            store=the_store,
            engine=engine,
            apple_jwks_fetcher=apple_jwks_fetcher,
            monotonic=mono,
            watchdog_interval=0.01,
            llm=None if isinstance(llm, str) else llm,  # a string is the LLM setting
            lyrics=lyrics if lyrics is not None else FakeLyrics(),  # never the network
        )
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return SimpleNamespace(client=client, store=the_store, settings=settings, app=app)

    yield _make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def env(make_app):
    """The default app: memory store, mock engine, xcode App Store."""
    return make_app()


def sign_in(client: TestClient, install_id: Optional[str] = None) -> SimpleNamespace:
    install_id = install_id or str(uuid.uuid4())
    resp = client.post(
        "/v1/auth/device",
        json={"install_id": install_id, "platform": "ios", "app_version": "1.0.0"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return SimpleNamespace(
        install_id=install_id,
        user_id=body["user"]["id"],
        headers={"Authorization": f"Bearer {body['access_token']}"},
        access_token=body["access_token"],
        refresh_token=body["refresh_token"],
        body=body,
    )


# ----------------------------------------------------------------- websocket


def start_message(**overrides: Any) -> str:
    msg = {
        "type": "start",
        "source": "en",
        "target": "es",
        "mode": "conversation",
        "tone": "Natural",
        "client_session_id": str(uuid.uuid4()),
        "audio": {"format": "pcm_s16le", "sample_rate": 16000, "channels": 1},
    }
    msg.update(overrides)
    return json.dumps(msg)


def send_audio(ws: Any, seconds: float, frame: int = FRAME) -> None:
    """Send `seconds` of silence as 100 ms frames (exact to the frame)."""
    frames = round(seconds * BYTES_PER_SECOND / frame)
    chunk = b"\x00" * frame
    for _ in range(frames):
        ws.send_bytes(chunk)


class Closed(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"closed {code}")
        self.code = code


def recv(ws: Any, timeout: float = 5.0) -> dict:
    """ws.receive_json() that fails instead of hanging. Raises Closed(code)."""
    box: queue.Queue = queue.Queue()

    def run() -> None:
        try:
            box.put(("msg", ws.receive_json()))
        except WebSocketDisconnect as exc:
            box.put(("closed", exc.code))
        except Exception as exc:  # noqa: BLE001
            box.put(("error", exc))

    threading.Thread(target=run, daemon=True).start()
    try:
        kind, value = box.get(timeout=timeout)
    except queue.Empty:
        raise AssertionError("no message from the server within the timeout") from None
    if kind == "closed":
        raise Closed(value)
    if kind == "error":
        raise value
    return value


def read_until(ws: Any, predicate: Callable[[dict], bool], limit: int = 5000) -> list[dict]:
    """Messages up to and including the first one matching `predicate`."""
    seen: list[dict] = []
    for _ in range(limit):
        msg = recv(ws)
        seen.append(msg)
        if predicate(msg):
            return seen
    raise AssertionError("predicate never matched")


def drain(ws: Any, limit: int = 5000) -> tuple[list[dict], int]:
    """Everything until the server closes: (messages, close code)."""
    seen: list[dict] = []
    for _ in range(limit):
        try:
            seen.append(recv(ws))
        except Closed as closed:
            return seen, closed.code
    raise AssertionError("server never closed")


def of_type(messages: list[dict], kind: str) -> list[dict]:
    return [m for m in messages if m.get("type") == kind]
