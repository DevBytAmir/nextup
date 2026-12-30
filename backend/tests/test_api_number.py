import asyncio
import errno
import os
import stat
from threading import Event

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from backend.app import queue_logic, routes, store
from backend.app.store import load_state, save_state


def _login(client, page, pin, counter=None):
    res = client.post("/api/login", json={"page": page, "pin": pin, "counter": counter})
    return res.json()["token"]


def test_get_state_requires_no_auth_and_starts_empty(client):
    res = client.get("/api/state")
    assert res.status_code == 200
    assert res.json() == {
        "tickets": [],
        "next_number": 1,
        "counter_count": 2,
        "revision": 1,
        "lineage_id": res.json()["lineage_id"],
        "stream_id": res.json()["stream_id"],
        "day": 0,
        "call_sequences": {},
        "waiting_count": 0,
        "staffed_counter_count": 0,
        "typical_service_seconds": None,
        "estimated_wait_seconds": None,
        "sound_mode": "off",
    }


def test_issue_without_token_returns_401(client):
    res = client.post("/api/number/issue")
    assert res.status_code == 401


def test_issue_with_valid_token_creates_ticket_and_updates_state(client):
    token = _login(client, "number", "1111")

    res = client.post("/api/number/issue", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 200
    ticket = res.json()
    assert ticket["number"] == 1
    assert ticket["status"] == "waiting"

    state = client.get("/api/state").json()
    assert state["next_number"] == 2
    assert state["tickets"][0]["number"] == 1


def test_issue_persists_to_disk(client, data_path):
    import json

    token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers={"Authorization": f"Bearer {token}"})

    raw = json.loads(data_path.read_text(encoding="utf-8"))
    assert raw["next_number"] == 2


async def test_cancelled_issue_holds_lock_until_save_finishes(client, app, data_path, monkeypatch):
    token = _login(client, "number", "1111")
    headers = {"Authorization": f"Bearer {token}"}
    started = asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()

    def slow_first_save(path, state):
        if state.next_number == 2:
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=5)
        save_state(path, state)

    monkeypatch.setattr(routes, "save_state", slow_first_save)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        first = asyncio.create_task(api.post("/api/number/issue", headers=headers))
        second = None
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            for _ in range(2):
                first.cancel()
                await asyncio.sleep(0)
                assert app.state.lock.locked()

            second = asyncio.create_task(api.post("/api/number/issue", headers=headers))
            await asyncio.sleep(0)
            assert not second.done()
            assert (await api.get("/api/state")).json()["tickets"] == []

            release.set()
            with pytest.raises(asyncio.CancelledError):
                await first
            response = await second
            assert response.status_code == 200
            assert response.json()["number"] == 2
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
            if second is not None:
                await asyncio.gather(second, return_exceptions=True)

    assert [ticket.number for ticket in load_state(data_path).tickets] == [1, 2]


def test_wait_info_is_saved_and_broadcast_after_enough_completions(client, data_path, monkeypatch):
    number = {"Authorization": f"Bearer {_login(client, 'number', '1111')}"}
    login = client.post("/api/login", json={"page": "counter", "counter": 1, "pin": "2222"})
    counter = {"Authorization": f"Bearer {login.json()['token']}"}
    now = iter((100, 140, 200, 260, 300, 380))
    monkeypatch.setattr(queue_logic, "time", lambda: next(now))

    for _ in range(5):
        assert client.post("/api/number/issue", headers=number).status_code == 200

    for _ in range(2):
        assert client.post("/api/counter/call-next", headers=counter).status_code == 200
        assert client.post("/api/counter/done", headers=counter).status_code == 200

    assert client.post("/api/counter/call-next", headers=counter).status_code == 200
    with client.websocket_connect("/ws") as ws:
        initial = ws.receive_json()
        assert initial["waiting_count"] == 2
        assert initial["estimated_wait_seconds"] is None
        assert client.post("/api/counter/done", headers=counter).status_code == 200
        update = ws.receive_json()

    assert update["waiting_count"] == 2
    assert update["staffed_counter_count"] == 1
    assert update["typical_service_seconds"] == 60
    assert update["estimated_wait_seconds"] == 120
    assert update == client.get("/api/state").json()
    saved = load_state(data_path)
    assert saved.tickets[2].called_at == 300
    assert saved.tickets[2].served_at == 380


@pytest.mark.parametrize(
    ("page", "pin", "path", "body"),
    [
        ("number", "1111", "number/issue", {}),
        ("admin", "9999", "admin/new-day", {}),
        ("admin", "9999", "admin/skip", {"number": 1, "day": 0}),
        ("admin", "9999", "admin/requeue", {"number": 1, "day": 0}),
        ("admin", "9999", "admin/delete", {"number": 1, "day": 0}),
        ("admin", "9999", "admin/reorder", {"number": 1, "day": 0, "direction": "up"}),
        ("admin", "9999", "admin/issue-bulk", {"count": 1}),
        ("admin", "9999", "admin/counters", {"counter_pins": ["5555"]}),
        ("admin", "9999", "admin/sound-mode", {"sound_mode": "beep"}),
    ],
)
async def test_queued_mutation_rechecks_session_after_logout(client, app, page, pin, path, body):
    headers = {"Authorization": f"Bearer {_login(client, page, pin)}"}
    waiting = asyncio.Event()

    class ObservedLock(asyncio.Lock):
        async def acquire(self):
            if self.locked():
                waiting.set()
            return await super().acquire()

    lock = app.state.lock = ObservedLock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        before = (await api.get("/api/state")).json()
        async with lock:
            request = asyncio.create_task(api.post(f"/api/{path}", headers=headers, json=body))
            try:
                await asyncio.wait_for(waiting.wait(), timeout=5)
                assert (await api.post("/api/logout", headers=headers)).status_code == 200
            except BaseException:
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)
                raise

        assert (await request).status_code == 401
        assert (await api.get("/api/state")).json() == before


@pytest.mark.skipif(os.name != "posix", reason="requires directory fsync")
@pytest.mark.parametrize("after_replace", [False, True])
def test_save_error_keeps_disk_and_memory_on_the_same_revision(
    client, app, data_path, monkeypatch, caplog, after_replace
):
    headers = {"Authorization": f"Bearer {_login(client, 'number', '1111')}"}
    before = client.get("/api/state").json()
    real_fsync = os.fsync

    def failing_fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) == after_replace:
            raise OSError(errno.EIO, "injected sync error")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(store.os, "fsync", failing_fsync)
        api = TestClient(app, raise_server_exceptions=False)
        result = api.post("/api/number/issue", headers=headers)

    view = client.get("/api/state").json()
    saved = load_state(data_path)
    expected_number = 2 if after_replace else 1
    assert result.status_code == (200 if after_replace else 500)
    assert saved.next_number == view["next_number"] == expected_number
    assert saved.revision == view["revision"] == before["revision"] + int(after_replace)
    assert ("could not sync its directory" in caplog.text) is after_replace
    assert client.post("/api/number/issue", headers=headers).json()["number"] == expected_number


def test_retry_replays_original_ticket_without_saving_again(client, data_path):
    headers = {"Authorization": f"Bearer {_login(client, 'number', '1111')}"}
    initial = client.get("/api/state").json()
    attempt = {
        "request_id": "19f4cbc358044cc3a51d768f88c3c0ec",
        "day": initial["day"],
        "stream_id": initial["stream_id"],
    }

    first = client.post("/api/number/issue", headers=headers, json=attempt)
    after = client.get("/api/state").json()
    persisted = data_path.read_bytes()
    retry = client.post("/api/number/issue", headers=headers, json=attempt)

    assert first.status_code == retry.status_code == 200
    assert first.json() == retry.json()
    assert len(after["tickets"]) == 1
    assert client.get("/api/state").json() == after
    assert data_path.read_bytes() == persisted
    assert len(load_state(data_path).issue_requests) == 1


def test_issue_retry_survives_restart_but_cannot_issue_into_a_new_day(client, data_path):
    from backend.app.main import create_app

    headers = {"Authorization": f"Bearer {_login(client, 'number', '1111')}"}
    initial = client.get("/api/state").json()
    attempt = {
        "request_id": "19f4cbc358044cc3a51d768f88c3c0ec",
        "day": initial["day"],
        "stream_id": initial["stream_id"],
    }
    assert client.post("/api/number/issue", headers=headers, json=attempt).status_code == 200

    with TestClient(create_app(data_path)) as restarted:
        headers = {"Authorization": f"Bearer {_login(restarted, 'number', '1111')}"}
        admin = {"Authorization": f"Bearer {_login(restarted, 'admin', '9999')}"}
        before = restarted.get("/api/state").json()
        replay = restarted.post("/api/number/issue", headers=headers, json=attempt)
        assert replay.status_code == 200
        assert replay.json()["number"] == 1
        assert replay.json()["stream_id"] != attempt["stream_id"]
        unknown = {**attempt, "request_id": "92bd3cf883b4403aa1621d2ab6fac06b"}
        assert restarted.post("/api/number/issue", headers=headers, json=unknown).status_code == 409
        assert restarted.get("/api/state").json() == before

        restarted.post("/api/admin/new-day", headers=admin).raise_for_status()
        assert restarted.post("/api/number/issue", headers=headers, json=attempt).status_code == 409
        assert restarted.get("/api/state").json()["tickets"] == []


async def test_concurrent_issue_retries_create_a_single_ticket(client, app):
    headers = {"Authorization": f"Bearer {_login(client, 'number', '1111')}"}
    initial = client.get("/api/state").json()
    attempt = {
        "request_id": "19f4cbc358044cc3a51d768f88c3c0ec",
        "day": initial["day"],
        "stream_id": initial["stream_id"],
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        results = await asyncio.gather(
            *(api.post("/api/number/issue", headers=headers, json=attempt) for _ in range(3))
        )
        assert [result.status_code for result in results] == [200, 200, 200]
        assert [result.json()["number"] for result in results] == [1, 1, 1]
        assert (await api.get("/api/state")).json()["revision"] == initial["revision"] + 1


def test_staffing_counts_live_counter_sessions_once_and_does_not_touch_them(client, monkeypatch):
    from backend.app import auth

    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    first = {"Authorization": f"Bearer {_login(client, 'counter', '2222', counter=1)}"}
    _login(client, "counter", "2222", counter=1)
    _login(client, "counter", "3333", counter=2)
    _login(client, "number", "1111")

    assert client.get("/api/state").json()["staffed_counter_count"] == 2
    client.post("/api/logout", headers=first).raise_for_status()
    assert client.get("/api/state").json()["staffed_counter_count"] == 2
    now += 1799
    assert client.get("/api/state").json()["staffed_counter_count"] == 2
    now += 1
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["staffed_counter_count"] == 0
    assert client.get("/api/state").json()["estimated_wait_seconds"] is None
