def test_health_check_returns_ok(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_ws_sends_public_view_on_connect(client):
    with client.websocket_connect("/ws") as ws:
        message = ws.receive_json()
    assert message == {
        "tickets": [],
        "next_number": 1,
        "counter_count": 2,
        "revision": 1,
        "lineage_id": message["lineage_id"],
        "stream_id": message["stream_id"],
        "day": 0,
        "call_sequences": {},
        "waiting_count": 0,
        "staffed_counter_count": 0,
        "typical_service_seconds": None,
        "estimated_wait_seconds": None,
        "sound_mode": "off",
    }


def test_ws_disconnect_always_removes_the_connection(client, app):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        assert len(app.state.manager._connections) == 1

    assert len(app.state.manager._connections) == 0


def test_app_loads_existing_state_from_disk(data_path, app):
    from backend.app.main import create_app
    from backend.app.models import AppState, Ticket
    from backend.app.store import save_state

    save_state(data_path, AppState(tickets=[Ticket(number=5, order=5)], next_number=6))

    reloaded = create_app(data_path)
    assert reloaded.state.queue_state.next_number == 6


def test_closing_many_sockets_never_leaks_a_cancellation(client, app):
    # Closing used to fail about once in a thousand connections with CancelledError.
    for _ in range(1000):
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()

    assert not app.state.manager._connections


def test_restored_backup_gets_new_stream_even_with_the_same_lineage(client, data_path):
    from fastapi.testclient import TestClient

    from backend.app.main import create_app

    first = client.get("/api/state").json()
    backup = data_path.read_bytes()
    login = client.post("/api/login", json={"page": "number", "pin": "1111"})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.post("/api/number/issue", headers=headers).status_code == 200
    later = client.get("/api/state").json()
    assert later["stream_id"] == first["stream_id"]

    data_path.write_bytes(backup)
    with TestClient(create_app(data_path)) as restarted:
        restored = restarted.get("/api/state").json()
        with restarted.websocket_connect("/ws") as ws:
            assert ws.receive_json() == restored

    assert restored["lineage_id"] == later["lineage_id"]
    assert restored["stream_id"] != later["stream_id"]
    assert restored["revision"] == first["revision"] < later["revision"]
