import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app import ws_manager
from backend.app.models import public_view
from backend.app.ws_manager import ConnectionManager


def test_broadcast_reaches_all_connected_clients_in_order(client):
    login = client.post("/api/login", json={"page": "number", "pin": "1111"})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
        initial = first.receive_json()
        assert second.receive_json() == initial
        for _ in range(3):
            assert client.post("/api/number/issue", headers=headers).status_code == 200

        revisions = [initial["revision"] + offset for offset in (1, 2, 3)]
        assert [first.receive_json()["revision"] for _ in revisions] == revisions
        assert [second.receive_json()["revision"] for _ in revisions] == revisions


def test_broadcast_with_no_connections_does_not_raise():
    ConnectionManager().broadcast({"hello": "world"})


class FakeSocket:
    def __init__(self, mode="normal"):
        self.mode = mode
        self.received = asyncio.Queue()
        self.sending = asyncio.Event()
        self.disconnect = asyncio.Event()
        self.close_code = None

    async def accept(self):
        pass

    async def receive(self):
        await self.disconnect.wait()
        return {"type": "websocket.disconnect"}

    async def send_text(self, text):
        self.sending.set()
        if self.mode == "stall":
            await asyncio.Event().wait()
        if self.mode == "fail":
            raise OSError("send failed")
        self.received.put_nowait(json.loads(text))

    async def close(self, code):
        self.close_code = code


@pytest.mark.parametrize("mode", ["stall", "fail"])
async def test_sender_closes_and_removes_a_failed_socket(monkeypatch, mode):
    monkeypatch.setattr(ws_manager, "SOCKET_TIMEOUT", 0.01)
    manager = ConnectionManager()
    socket = FakeSocket(mode)

    await asyncio.wait_for(manager.serve(socket, lambda: {"revision": 1}), timeout=1)

    assert socket.close_code == 1013
    assert not manager._connections


async def test_stalled_socket_does_not_delay_saves_or_healthy_clients(app, monkeypatch):
    monkeypatch.setattr(ws_manager, "QUEUE_LIMIT", 2)
    monkeypatch.setattr(ws_manager, "SOCKET_TIMEOUT", 30)
    manager = app.state.manager

    def snapshot():
        return public_view(app.state.queue_state, app.state.stream_id)

    stalled = FakeSocket("stall")
    healthy = FakeSocket()
    stalled_task = asyncio.create_task(manager.serve(stalled, snapshot))
    healthy_task = asyncio.create_task(manager.serve(healthy, snapshot))
    try:
        await asyncio.wait_for(stalled.sending.wait(), timeout=2)
        first = await asyncio.wait_for(healthy.received.get(), timeout=2)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
            login = await api.post("/api/login", json={"page": "number", "pin": "1111"})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            for number in range(1, 5):
                issued = await asyncio.wait_for(api.post("/api/number/issue", headers=headers), 2)
                update = await asyncio.wait_for(healthy.received.get(), timeout=2)
                assert issued.json()["number"] == number
                assert update["revision"] == first["revision"] + number
                assert update["next_number"] == number + 1

        await asyncio.wait_for(stalled_task, timeout=2)
        assert stalled.close_code == 1013
        assert healthy in manager._connections
    finally:
        stalled.disconnect.set()
        healthy.disconnect.set()
        await asyncio.gather(stalled_task, healthy_task)


async def test_connection_limit_reserves_handshakes_and_releases_slots(monkeypatch):
    monkeypatch.setenv("NEXTUP_MAX_WEBSOCKETS", "1")
    manager = ConnectionManager()
    accepting = asyncio.Event()
    allow_accept = asyncio.Event()

    class SlowHandshake(FakeSocket):
        async def accept(self):
            accepting.set()
            await allow_accept.wait()

    first = SlowHandshake()
    task = asyncio.create_task(manager.serve(first, lambda: {"revision": 1}))
    try:
        await asyncio.wait_for(accepting.wait(), timeout=2)
        rejected = FakeSocket()
        await asyncio.wait_for(manager.serve(rejected, lambda: {"revision": 1}), timeout=2)
        assert rejected.close_code == 1013
        assert not rejected.sending.is_set()
    finally:
        allow_accept.set()
        first.disconnect.set()
        await task

    replacement = FakeSocket("fail")
    await asyncio.wait_for(manager.serve(replacement, lambda: {"revision": 2}), timeout=2)
    assert replacement.sending.is_set()
