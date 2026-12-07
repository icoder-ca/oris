#!/usr/bin/env python3
"""End-to-end smoke test against a running server.

Does device auth, opens WS /v1/interpret, streams N seconds of PCM
(silence or a sine tone) in real time as 100 ms frames, prints every server
message, then stops and shows /v1/me.

    python scripts/ws_smoke.py                       # 6 s of silence, en -> es
    python scripts/ws_smoke.py --seconds 15 --wave sine --source en --target ja
    python scripts/ws_smoke.py --fast                # do not wait between frames

v1.1 start fields:

    python scripts/ws_smoke.py --engine qwen         # ask for an engine; `ready.engine` says what was used
    python scripts/ws_smoke.py --hints "Oris,Dr. Okafor"   # custom vocabulary, comma separated
    python scripts/ws_smoke.py --target-auto --seconds 15  # target "auto": watch for `detected`

With LLM=mock (the default of scripts/dev.sh) a refined turn shows up as a
second `turn` message with the same id and "refined": true: in the default
en/es script, "ten" / "diez" become "10" (15 s in: use --seconds 17 or more).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import struct
import sys
import uuid

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

SAMPLE_RATE = 16000
FRAME_MS = 100
SAMPLES_PER_FRAME = SAMPLE_RATE * FRAME_MS // 1000


def frames(seconds: float, wave: str):
    total = round(seconds * 1000 / FRAME_MS)
    for index in range(total):
        if wave == "sine":
            base = index * SAMPLES_PER_FRAME
            samples = (
                int(8000 * math.sin(2 * math.pi * 440 * (base + n) / SAMPLE_RATE))
                for n in range(SAMPLES_PER_FRAME)
            )
            yield struct.pack(f"<{SAMPLES_PER_FRAME}h", *samples)
        else:
            yield b"\x00" * (SAMPLES_PER_FRAME * 2)


def show(direction: str, message: object) -> None:
    text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
    print(f"{direction} {text}", flush=True)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:8787")
    parser.add_argument("--seconds", type=float, default=6.0)
    parser.add_argument("--source", default="en")
    parser.add_argument("--target", default="es")
    parser.add_argument("--mode", default="conversation", choices=["conversation", "listen"])
    parser.add_argument("--tone", default="Natural", choices=["Natural", "Formal", "Casual"])
    parser.add_argument("--wave", default="silence", choices=["silence", "sine"])
    parser.add_argument("--fast", action="store_true", help="send without real-time pacing")
    parser.add_argument("--install-id", default=str(uuid.uuid4()))
    parser.add_argument("--engine", default=None, help="start.engine: auto, soniox, qwen (default: not sent)")
    parser.add_argument("--hints", default=None, help="start.hints: comma-separated terms")
    parser.add_argument("--target-auto", action="store_true", help='send target "auto" (overrides --target)')
    args = parser.parse_args()

    base = args.url.rstrip("/")
    async with httpx.AsyncClient(base_url=base, timeout=10) as http:
        health = (await http.get("/healthz")).json()
        show("<- /healthz", health)
        auth = await http.post(
            "/v1/auth/device",
            json={"install_id": args.install_id, "platform": "smoke", "app_version": "0.0.0"},
        )
        auth.raise_for_status()
        session = auth.json()
        show("<- /v1/auth/device", {"user": session["user"], "expires_in": session["expires_in"]})
        headers = {"Authorization": f"Bearer {session['access_token']}"}

        ws_url = base.replace("http", "ws", 1) + "/v1/interpret"
        close_code = None
        async with connect(ws_url, additional_headers=headers) as ws:
            start = {
                "type": "start",
                "source": args.source,
                "target": args.target,
                "mode": args.mode,
                "tone": args.tone,
                "client_session_id": str(uuid.uuid4()),
                "audio": {"format": "pcm_s16le", "sample_rate": SAMPLE_RATE, "channels": 1},
            }
            if args.engine is not None:
                start["engine"] = args.engine
            if args.hints is not None:
                start["hints"] = [term.strip() for term in args.hints.split(",") if term.strip()]
            if args.target_auto:
                start["target"] = "auto"
            await ws.send(json.dumps(start))
            show("->", start)

            async def reader() -> None:
                nonlocal close_code
                try:
                    async for raw in ws:
                        show("<-", raw)
                except ConnectionClosed:
                    pass
                close_code = ws.close_code

            read_task = asyncio.create_task(reader())
            sent = 0
            try:
                for chunk in frames(args.seconds, args.wave):
                    await ws.send(chunk)
                    sent += len(chunk)
                    if not args.fast:
                        await asyncio.sleep(FRAME_MS / 1000)
                show("->", f"[{sent} bytes of {args.wave} PCM = {sent / (SAMPLE_RATE * 2):.1f} s]")
                await ws.send(json.dumps({"type": "stop"}))
                show("->", {"type": "stop"})
            except ConnectionClosed:
                show("->", f"[server closed after {sent / (SAMPLE_RATE * 2):.1f} s of audio]")
            await asyncio.wait_for(read_task, 15)
        print(f"-- closed with code {close_code}", flush=True)

        me = (await http.get("/v1/me", headers=headers)).json()
        show("<- /v1/me usage", me.get("usage"))
        show("<- /v1/me clarify_free_remaining", me.get("clarify_free_remaining"))
    return 0 if close_code in (1000, 4402) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
