from __future__ import annotations

import asyncio
import json
from contextlib import suppress

from fastapi import WebSocket

SOCKET_TIMEOUT = 2


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict) -> None:
        if not self._connections:
            return
        payload = json.dumps(message)
        await asyncio.gather(*(self._send(connection, payload) for connection in self._connections))

    async def _send(self, connection: WebSocket, payload: str) -> None:
        try:
            async with asyncio.timeout(SOCKET_TIMEOUT):
                await connection.send_text(payload)
        except TimeoutError:
            self.disconnect(connection)
            with suppress(Exception):
                async with asyncio.timeout(SOCKET_TIMEOUT):
                    await connection.close()
        except Exception:
            self.disconnect(connection)
