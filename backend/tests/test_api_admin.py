import pytest
from fastapi.testclient import TestClient

from backend.app import routes
from backend.app.store import load_state


def _login(client, page, pin, counter=None):
    res = client.post("/api/login", json={"page": page, "pin": pin, "counter": counter})
    return res.json()["token"]


def _auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def _issue_ticket(client):
    token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers=_auth_headers(token))


def test_admin_routes_require_admin_token(client):
    for path, body in [
        ("/api/admin/skip", {"number": 1, "day": 0}),
        ("/api/admin/requeue", {"number": 1, "day": 0}),
        ("/api/admin/delete", {"number": 1, "day": 0}),
        ("/api/admin/reorder", {"number": 1, "day": 0, "direction": "up"}),
        ("/api/admin/counters", {"counter_pins": ["5555"], "counter_count": 2}),
        ("/api/admin/sound-mode", {"sound_mode": "beep"}),
        ("/api/admin/issue-bulk", {"count": 5}),
    ]:
        res = client.post(path, json=body)
        assert res.status_code == 401, path


def test_skip_then_requeue_ticket(client):
    _issue_ticket(client)
    admin_token = _login(client, "admin", "9999")

    skip_res = client.post(
        "/api/admin/skip", json={"number": 1, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["status"] == "skipped"

    requeue_res = client.post(
        "/api/admin/requeue", json={"number": 1, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert requeue_res.status_code == 200
    assert requeue_res.json()["status"] == "waiting"


def test_skip_unknown_ticket_returns_404(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/skip", json={"number": 999, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 404


def test_delete_ticket(client):
    _issue_ticket(client)
    admin_token = _login(client, "admin", "9999")

    res = client.post(
        "/api/admin/delete", json={"number": 1, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 200
    assert res.json() == {"deleted": True}

    state = client.get("/api/state").json()
    assert state["tickets"] == []


def test_delete_unknown_ticket_returns_404(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/delete", json={"number": 999, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 404


def test_reorder_ticket(client):
    _issue_ticket(client)
    _issue_ticket(client)
    admin_token = _login(client, "admin", "9999")

    res = client.post(
        "/api/admin/reorder",
        json={"number": 2, "day": 0, "direction": "up"},
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200
    assert res.json() == {"reordered": True}

    state = client.get("/api/state").json()
    ordered = sorted(state["tickets"], key=lambda t: t["order"])
    assert [t["number"] for t in ordered] == [2, 1]


def test_reorder_invalid_move_returns_404(client):
    _issue_ticket(client)
    admin_token = _login(client, "admin", "9999")

    res = client.post(
        "/api/admin/reorder",
        json={"number": 1, "day": 0, "direction": "up"},
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 404


def test_update_counters_changes_pins_and_count(client):
    admin_token = _login(client, "admin", "9999")

    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5", "6666", "07777777"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200
    assert res.json() == {"counter_count": 3}

    for counter, pin in [(1, "5"), (3, "07777777")]:
        login_res = client.post(
            "/api/login", json={"page": "counter", "pin": pin, "counter": counter}
        )
        assert login_res.status_code == 200

    state = client.get("/api/state").json()
    assert state["counter_count"] == 3


def test_update_counters_rejects_a_form_with_a_stale_counter_count(client, data_path):
    first_admin = _auth_headers(_login(client, "admin", "9999"))
    second_admin = _auth_headers(_login(client, "admin", "9999"))
    count = client.get("/api/state").json()["counter_count"]

    added = client.post(
        "/api/admin/counters",
        headers=first_admin,
        json={"counter_pins": ["", "", "4444"], "counter_count": count},
    )
    assert added.status_code == 200
    latest = client.get("/api/state").json()

    stale = client.post(
        "/api/admin/counters",
        headers=second_admin,
        json={"counter_pins": ["", ""], "counter_count": count},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"] == "The counters changed since the form was loaded"
    assert client.get("/api/state").json() == latest
    persisted = load_state(data_path)
    assert persisted.settings.counter_pins == ["2222", "3333", "4444"]


def test_update_counters_is_not_blocked_by_new_tickets(client):
    admin = _auth_headers(_login(client, "admin", "9999"))
    number = _auth_headers(_login(client, "number", "1111"))
    count = client.get("/api/state").json()["counter_count"]
    assert client.post("/api/number/issue", headers=number).status_code == 200

    res = client.post(
        "/api/admin/counters",
        headers=admin,
        json={"counter_pins": ["", "", "4444"], "counter_count": count},
    )
    assert res.status_code == 200


@pytest.mark.parametrize("count", [0, 21])
def test_update_counters_rejects_out_of_range_count(client, count):
    admin_token = _login(client, "admin", "9999")
    state = client.get("/api/state").json()
    res = client.post(
        "/api/admin/counters",
        json={"counter_pins": ["5555"] * count, "counter_count": state["counter_count"]},
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 422
    assert client.get("/api/state").json() == state


@pytest.mark.parametrize("count", [1, 20])
def test_update_counters_accepts_count_limits(client, count):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5555"] * count,
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200
    assert res.json() == {"counter_count": count}


def test_update_counters_blank_pin_keeps_existing_pin(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["1234", "  "],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200

    changed_login = client.post("/api/login", json={"page": "counter", "pin": "1234", "counter": 1})
    assert changed_login.status_code == 200

    unchanged_login = client.post(
        "/api/login", json={"page": "counter", "pin": "3333", "counter": 2}
    )
    assert unchanged_login.status_code == 200


def test_update_counters_rejects_blank_pin_for_new_counter(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["2222", "3333", ""],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 422


@pytest.mark.parametrize("pin", ["123456789", "１２３４", "12a4"])
def test_update_counters_rejects_invalid_pin(client, pin):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": [pin],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 422
    assert res.json() == {"detail": "Counter PINs must be 1 to 8 ASCII digits"}


def test_update_counters_rejects_retaining_invalid_pin(client, app):
    app.state.queue_state.settings.counter_pins[0] = "１２３４"
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": [""],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 422


def test_update_counters_blocks_shrink_below_active_counter(client):
    _issue_ticket(client)
    counter_token = _login(client, "counter", "3333", counter=2)
    call_res = client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    assert call_res.status_code == 200

    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5555"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 409


def test_update_counters_blocks_shrink_below_skipped_counter(client):
    _issue_ticket(client)
    counter_token = _login(client, "counter", "3333", counter=2)
    client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    skip_admin_token = _login(client, "admin", "9999")
    skip_res = client.post(
        "/api/admin/skip", json={"number": 1, "day": 0}, headers=_auth_headers(skip_admin_token)
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["counter"] == 2

    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5555"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(skip_admin_token),
    )
    assert res.status_code == 409


def test_update_counters_clears_stale_counter_on_served_tickets(client):
    _issue_ticket(client)
    counter_token = _login(client, "counter", "3333", counter=2)
    client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    client.post("/api/counter/done", headers=_auth_headers(counter_token))

    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5555"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200

    state = client.get("/api/state").json()
    assert state["tickets"][0]["status"] == "served"
    assert state["tickets"][0]["counter"] is None


def test_update_counters_invalidates_existing_counter_sessions(client):
    counter_token = _login(client, "counter", "2222", counter=1)
    who_before = client.get("/api/counter/whoami", headers=_auth_headers(counter_token))
    assert who_before.status_code == 200

    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["5555", "6666"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200

    who_after = client.get("/api/counter/whoami", headers=_auth_headers(counter_token))
    assert who_after.status_code == 401


def test_failed_save_keeps_live_queue_and_counter_sessions(app, data_path, monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    _issue_ticket(client)
    counter_token = _login(client, "counter", "3333", counter=2)
    counter_headers = _auth_headers(counter_token)
    for action in ("call-next", "done"):
        assert client.post(f"/api/counter/{action}", headers=counter_headers).status_code == 200
    admin_headers = _auth_headers(_login(client, "admin", "9999"))
    before = client.get("/api/state").json()

    def fail_save(path, state):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(routes, "save_state", fail_save)
        response = client.post(
            "/api/admin/counters",
            json={"counter_pins": ["5555"], "counter_count": before["counter_count"]},
            headers=admin_headers,
        )
        assert response.status_code == 500
        assert client.get("/api/state").json() == before
        assert client.get("/api/counter/whoami", headers=counter_headers).status_code == 200

    _issue_ticket(client)
    persisted = load_state(data_path)
    assert persisted.settings.counter_pins == ["2222", "3333"]
    assert persisted.tickets[0].counter == 2
    assert persisted.next_number == 3
    assert persisted.revision == before["revision"] + 1


def test_update_counters_keeps_unaffected_counter_sessions_valid(client):
    counter1_token = _login(client, "counter", "2222", counter=1)

    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/counters",
        json={
            "counter_pins": ["", "", "7777"],
            "counter_count": client.get("/api/state").json()["counter_count"],
        },
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200

    who = client.get("/api/counter/whoami", headers=_auth_headers(counter1_token))
    assert who.status_code == 200
    assert who.json() == {"counter": 1}


def test_update_sound_mode_changes_public_state(client):
    admin_token = _login(client, "admin", "9999")

    state = client.get("/api/state").json()
    assert state["sound_mode"] == "off"

    res = client.post(
        "/api/admin/sound-mode",
        json={"sound_mode": "beep"},
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 200
    assert res.json() == {"sound_mode": "beep"}

    state = client.get("/api/state").json()
    assert state["sound_mode"] == "beep"


def test_update_sound_mode_rejects_unknown_value(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/sound-mode",
        json={"sound_mode": "loud"},
        headers=_auth_headers(admin_token),
    )
    assert res.status_code == 422


def test_issue_bulk_creates_the_requested_count_of_tickets(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/issue-bulk", json={"count": 3}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 200
    tickets = res.json()["tickets"]
    assert [t["number"] for t in tickets] == [1, 2, 3]
    assert all(t["status"] == "waiting" for t in tickets)

    state = client.get("/api/state").json()
    assert len(state["tickets"]) == 3


def test_issue_bulk_rejects_zero_or_negative_count(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/issue-bulk", json={"count": 0}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 422


def test_issue_bulk_rejects_count_above_the_cap(client):
    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/issue-bulk", json={"count": 201}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 422


def test_requeue_ticket_from_served_status(client):
    _issue_ticket(client)
    counter_token = _login(client, "counter", "2222", counter=1)
    client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    client.post("/api/counter/done", headers=_auth_headers(counter_token))

    admin_token = _login(client, "admin", "9999")
    res = client.post(
        "/api/admin/requeue", json={"number": 1, "day": 0}, headers=_auth_headers(admin_token)
    )
    assert res.status_code == 200
    assert res.json()["status"] == "waiting"


def test_update_counters_without_a_count_skips_the_stale_check(client):
    admin = _auth_headers(_login(client, "admin", "9999"))
    res = client.post("/api/admin/counters", headers=admin, json={"counter_pins": ["", "", "4444"]})
    assert res.status_code == 200


def test_new_day_persists_and_broadcasts_without_revoking_sessions(client, data_path):
    admin = _auth_headers(_login(client, "admin", "9999"))
    number = _auth_headers(_login(client, "number", "1111"))
    counter = _auth_headers(_login(client, "counter", "2222", counter=1))
    client.post("/api/admin/sound-mode", json={"sound_mode": "beep"}, headers=admin)
    client.post("/api/number/issue", headers=number)
    client.post("/api/counter/call-next", headers=counter)
    before = load_state(data_path)

    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["tickets"][0]["status"] == "called"
        response = client.post("/api/admin/new-day", headers=admin)
        assert response.status_code == 200
        assert response.json() == {"day": 1}
        update = ws.receive_json()

    saved = load_state(data_path)
    assert saved.settings == before.settings
    assert saved.tickets == update["tickets"] == []
    assert saved.next_number == update["next_number"] == 1
    assert saved.day == update["day"] == 1
    assert update["sound_mode"] == "beep"
    assert update["revision"] == before.revision + 1
    assert client.get("/api/state").json() == update

    assert client.get("/api/counter/whoami", headers=counter).status_code == 200
    assert client.post("/api/number/issue", headers=number).json()["number"] == 1
    assert client.post("/api/admin/new-day", headers=admin).status_code == 200


def test_new_day_rejects_missing_and_non_admin_sessions(client):
    _issue_ticket(client)
    before = client.get("/api/state").json()
    number = _auth_headers(_login(client, "number", "1111"))
    counter = _auth_headers(_login(client, "counter", "2222", counter=1))

    for headers in ({}, number, counter):
        assert client.post("/api/admin/new-day", headers=headers).status_code == 401

    assert client.get("/api/state").json() == before


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("skip", {"number": 1}),
        ("requeue", {"number": 1}),
        ("delete", {"number": 1}),
        ("reorder", {"number": 1, "direction": "down"}),
    ],
)
def test_admin_ticket_action_rejects_missing_and_prior_day(client, data_path, action, body):
    admin = _auth_headers(_login(client, "admin", "9999"))
    bulk = {"count": 2}
    assert client.post("/api/admin/issue-bulk", headers=admin, json=bulk).status_code == 200
    previous = client.get("/api/state").json()
    assert client.post("/api/admin/new-day", headers=admin).status_code == 200
    assert client.post("/api/admin/issue-bulk", headers=admin, json=bulk).status_code == 200
    current = client.get("/api/state").json()
    path = f"/api/admin/{action}"

    if action == "requeue":
        skip = {**body, "day": current["day"]}
        assert client.post("/api/admin/skip", headers=admin, json=skip).status_code == 200
        current = client.get("/api/state").json()

    saved = data_path.read_bytes()
    assert client.post(path, headers=admin, json=body).status_code == 422
    stale = client.post(path, headers=admin, json={**body, "day": previous["day"]})

    assert stale.status_code == 409
    assert stale.json() == {"detail": "The queue day changed. Refresh and try again."}
    assert client.get("/api/state").json() == current
    assert data_path.read_bytes() == saved
    assert client.post(path, headers=admin, json={**body, "day": current["day"]}).status_code == 200
