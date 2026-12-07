"""The speech-engine seam.

An engine opens one stream per interpreting session. The relay pushes raw PCM
in and reads normalized events out; it knows nothing about any vendor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Optional, Protocol, Union

MODE_CONVERSATION = "conversation"
MODE_LISTEN = "listen"
MODES = (MODE_CONVERSATION, MODE_LISTEN)
TONES = ("Natural", "Formal", "Casual")

SPEAKER_YOU = "you"
SPEAKER_THEM = "them"

# `target` when the other person's language is not known yet (v1.1). The
# engine identifies it and reports it once with a `Detected` event.
TARGET_AUTO = "auto"
UNSUPPORTED_PAIR = "unsupported_pair"  # EngineError.code: this engine cannot serve the request


@dataclass(frozen=True)
class StreamParams:
    source: str  # the user's language
    target: str  # the other person's language, or "auto" (TARGET_AUTO)
    mode: str = MODE_CONVERSATION  # conversation | listen
    tone: str = "Natural"  # Natural | Formal | Casual
    sample_rate: int = 16000
    channels: int = 1
    stream_id: str = ""
    plan: str = "free"
    hints: tuple[str, ...] = ()  # custom vocabulary (names, places, product terms)


@dataclass(frozen=True)
class Turn:
    """A whole-turn snapshot (not a delta): replaces any earlier turn with this id."""

    id: str
    speaker: str  # you | them
    from_lang: str  # spoken language
    to_lang: str  # language of `translation`
    source: str  # everything said so far in this turn
    translation: str  # everything translated so far
    final: bool

    def message(self) -> dict:
        return {
            "type": "turn",
            "id": self.id,
            "speaker": self.speaker,
            "from": self.from_lang,
            "to": self.to_lang,
            "source": self.source,
            "translation": self.translation,
            "final": self.final,
        }


@dataclass(frozen=True)
class SpeechActivity:
    """Somebody is speaking. Resets the relay's idle timer."""


@dataclass(frozen=True)
class Detected:
    """`target` was "auto" and the engine has identified the other language.

    Sent at most once per stream. Turns after it use `language` as the target.
    """

    language: str


EngineEvent = Union[Turn, SpeechActivity, Detected]


class EngineError(Exception):
    """The engine failed mid-stream or could not be opened."""

    def __init__(self, message: str, *, code: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code


class EngineStream(Protocol):
    async def send_audio(self, pcm: bytes) -> None:
        """Push one chunk of pcm_s16le. May wait (backpressure). Raises EngineError."""

    async def finish(self) -> None:
        """No more audio. The engine flushes; `events()` ends after the last event."""

    def events(self) -> AsyncIterator[EngineEvent]:
        """Normalized events in order. Raises EngineError if the engine fails."""

    async def aclose(self) -> None:
        """Release everything now. Safe to call more than once."""


class InterpreterEngine(Protocol):
    name: str

    async def open(self, params: StreamParams) -> EngineStream:
        """Open a stream. Raises EngineError if the engine is unavailable
        (code UNSUPPORTED_PAIR when it cannot serve these languages / this mode)."""

    async def aclose(self) -> None: ...

    # Optional (see engine_supports): `supports(params) -> bool` says whether
    # the engine can serve the pair and mode, so the registry can fall back
    # before anything is opened. `auto_target = True` marks an engine that can
    # identify an unknown target language.


def engine_supports(engine: object, params: StreamParams) -> bool:
    """An engine without a `supports` method serves everything except target "auto"."""
    check = getattr(engine, "supports", None)
    if check is not None:
        return bool(check(params))
    return params.target != TARGET_AUTO or bool(getattr(engine, "auto_target", False))
