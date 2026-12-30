from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from contextlib import suppress

from fastapi import WebSocket

SOCKET_TIMEOUT = 2
QUEUE_LIMIT = 16


class ConnectionManager:
    def __init__(self) -> None:
        self._limit = int(os.getenv("NEXTUP_MAX_WEBSOCKETS", "100"))
        if self._limit < 1:
            raise ValueError("NEXTUP_MAX_WEBSOCKETS must be a positive integer")
        self._slots_used = 0
        self._connections: dict[WebSocket, tuple[asyncio.Queue[str], asyncio.Task[None]]] = {}

    async def serve(self, websocket: WebSocket, snapshot: Callable[[], dict]) -> None:
        if self._slots_used >= self._limit:
            await websocket.close(code=1013)
            return
        self._slots_used += 1
        try:
            await self._serve(websocket, snapshot)
        finally:
            self._slots_used -= 1

    async def _serve(self, websocket: WebSocket, snapshot: Callable[[], dict]) -> None:
        await websocket.accept()
        pending: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_LIMIT)
        pending.put_nowait(json.dumps(snapshot()))
        sender = asyncio.create_task(self._send(websocket, pending))
        receiver = asyncio.create_task(self._receive(websocket))
        self._connections[websocket] = (pending, sender)
        try:
            done, _ = await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
        finally:
            self._connections.pop(websocket, None)
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)

        if receiver not in done:
            with suppress(Exception):
                async with asyncio.timeout(SOCKET_TIMEOUT):
                    await websocket.close(code=1013)

    def broadcast(self, message: dict) -> None:
        if not self._connections:
            return
        payload = json.dumps(message)
        for websocket, (pending, sender) in tuple(self._connections.items()):
            try:
                pending.put_nowait(payload)
            except asyncio.QueueFull:
                del self._connections[websocket]
                sender.cancel()

    async def _send(self, websocket: WebSocket, pending: asyncio.Queue[str]) -> None:
        while True:
            payload = await pending.get()
            async with asyncio.timeout(SOCKET_TIMEOUT):
                await websocket.send_text(payload)

    async def _receive(self, websocket: WebSocket) -> None:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
