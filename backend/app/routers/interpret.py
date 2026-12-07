from __future__ import annotations

from fastapi import APIRouter, WebSocket

router = APIRouter()


@router.websocket("/v1/interpret")
async def interpret(websocket: WebSocket) -> None:
    await websocket.app.state.ctx.relay.handle(websocket)
