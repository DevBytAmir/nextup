import asyncio

import httpx
import pytest


def _login(client, page, pin, counter=None):
    res = client.post("/api/login", json={"page": page, "pin": pin, "counter": counter})
    return res.json()["token"]


def _auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_login_binds_a_counter_session_to_the_matching_counter_number(client):
    res = client.post("/api/login", json={"page": "counter", "pin": "2222", "counter": 1})
    assert res.status_code == 200
    assert res.json()["counter"] == 1

    res = client.post("/api/login", json={"page": "counter", "pin": "3333", "counter": 2})
    assert res.status_code == 200
    assert res.json()["counter"] == 2


def test_whoami_reports_the_counter_bound_to_the_session(client):
    token = _login(client, "counter", "3333", counter=2)
    res = client.get("/api/counter/whoami", headers=_auth_headers(token))
    assert res.status_code == 200
    assert res.json() == {"counter": 2}


def test_whoami_without_token_returns_401(client):
    res = client.get("/api/counter/whoami")
    assert res.status_code == 401


def test_call_next_without_token_returns_401(client):
    res = client.post("/api/counter/call-next")
    assert res.status_code == 401


def test_call_next_with_empty_queue_returns_409(client):
    token = _login(client, "counter", "2222", counter=1)
    res = client.post("/api/counter/call-next", headers=_auth_headers(token))
    assert res.status_code == 409


def test_call_next_claims_and_done_serves(client):
    number_token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers=_auth_headers(number_token))

    counter_token = _login(client, "counter", "2222", counter=1)
    called = client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    assert called.status_code == 200
    assert called.json()["status"] == "called"
    assert called.json()["counter"] == 1

    done = client.post("/api/counter/done", headers=_auth_headers(counter_token))
    assert done.status_code == 200
    assert done.json()["status"] == "served"


def test_a_counters_pin_cannot_be_used_to_act_as_another_counter(client):
    number_token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers=_auth_headers(number_token))

    counter1_token = _login(client, "counter", "2222", counter=1)
    counter2_token = _login(client, "counter", "3333", counter=2)

    called = client.post("/api/counter/call-next", headers=_auth_headers(counter1_token))
    assert called.json()["counter"] == 1

    # counter 2's session can't claim the ticket counter 1 is already holding,
    # and calling next itself always operates as counter 2, never counter 1.
    res = client.post("/api/counter/call-next", headers=_auth_headers(counter2_token))
    assert res.status_code == 409
    assert res.json()["detail"] == "no one waiting"


def test_call_next_while_already_active_returns_distinct_409(client):
    number_token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers=_auth_headers(number_token))
    client.post("/api/number/issue", headers=_auth_headers(number_token))

    counter_token = _login(client, "counter", "2222", counter=1)
    first = client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    assert first.status_code == 200

    second = client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    assert second.status_code == 409
    assert second.json()["detail"] == "this counter already has an active ticket"


def test_done_without_active_ticket_returns_404(client):
    token = _login(client, "counter", "2222", counter=1)
    res = client.post("/api/counter/done", headers=_auth_headers(token))
    assert res.status_code == 404


def test_done_with_stale_number_leaves_the_current_ticket_active(client):
    admin_headers = _auth_headers(_login(client, "admin", "9999"))
    counter_headers = _auth_headers(_login(client, "counter", "2222", counter=1))
    issued = client.post("/api/admin/issue-bulk", headers=admin_headers, json={"count": 2})
    assert issued.status_code == 200

    first = client.post("/api/counter/call-next", headers=counter_headers).json()
    skipped = client.post(
        "/api/admin/skip", headers=admin_headers, json={"number": first["number"], "day": 0}
    )
    assert skipped.status_code == 200
    second = client.post("/api/counter/call-next", headers=counter_headers).json()

    stale = client.post(
        "/api/counter/done", headers=counter_headers, json={"number": first["number"], "day": 0}
    )
    assert stale.status_code == 409
    assert client.get("/api/state").json()["tickets"] == [skipped.json(), second]

    done = client.post(
        "/api/counter/done", headers=counter_headers, json={"number": second["number"], "day": 0}
    )
    assert done.status_code == 200
    assert done.json()["number"] == second["number"]
    assert done.json()["status"] == "served"

    assert (
        client.post(
            "/api/counter/done", headers=counter_headers, json={"number": 2, "day": 0}
        ).status_code
        == 409
    )
    assert client.post("/api/counter/done", headers=counter_headers, json={}).status_code == 404


def test_recall_previous_without_token_returns_401(client):
    res = client.post("/api/counter/recall-previous")
    assert res.status_code == 401


def test_recall_previous_with_no_history_returns_404(client):
    token = _login(client, "counter", "2222", counter=1)
    res = client.post("/api/counter/recall-previous", headers=_auth_headers(token))
    assert res.status_code == 404


def test_recall_previous_undoes_a_misclicked_done(client):
    number_token = _login(client, "number", "1111")
    client.post("/api/number/issue", headers=_auth_headers(number_token))

    counter_token = _login(client, "counter", "2222", counter=1)
    client.post("/api/counter/call-next", headers=_auth_headers(counter_token))
    client.post("/api/counter/done", headers=_auth_headers(counter_token))

    res = client.post("/api/counter/recall-previous", headers=_auth_headers(counter_token))
    assert res.status_code == 200
    body = res.json()
    assert body["number"] == 1
    assert body["status"] == "called"
    assert body["counter"] == 1


async def test_simultaneous_call_next_from_both_counters_never_double_claims(app):
    from backend.app.auth import SessionStore

    app.state.sessions = SessionStore()
    number_token = app.state.sessions.create("number")
    counter1_token = app.state.sessions.create("counter", 1)
    counter2_token = app.state.sessions.create("counter", 2)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        await ac.post("/api/number/issue", headers=_auth_headers(number_token))

        results = await asyncio.gather(
            ac.post("/api/counter/call-next", headers=_auth_headers(counter1_token)),
            ac.post("/api/counter/call-next", headers=_auth_headers(counter2_token)),
        )

    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 409]


@pytest.mark.parametrize(
    ("action", "pins"),
    [
        ("call-next", ["2222"]),
        ("call-next", ["2222", "4444"]),
        ("done", ["2222", "4444"]),
        ("recall-previous", ["2222", "4444"]),
    ],
)
async def test_queued_counter_action_rechecks_session(client, app, monkeypatch, action, pins):
    admin_headers = _auth_headers(_login(client, "admin", "9999"))
    counter_headers = _auth_headers(_login(client, "counter", "3333", counter=2))
    issued = client.post("/api/admin/issue-bulk", headers=admin_headers, json={"count": 1})
    assert issued.status_code == 200
    if action != "call-next":
        assert client.post("/api/counter/call-next", headers=counter_headers).status_code == 200
    if action == "recall-previous":
        assert client.post("/api/counter/done", headers=counter_headers).status_code == 200
    state = client.get("/api/state").json()

    waiting = asyncio.Event()
    lock = app.state.lock
    acquire = lock.acquire

    async def observe_acquire():
        if lock.locked():
            waiting.set()
        return await acquire()

    monkeypatch.setattr(lock, "acquire", observe_acquire)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as ac:
        async with asyncio.TaskGroup() as tasks:
            async with lock:
                settings = tasks.create_task(
                    ac.post(
                        "/api/admin/counters",
                        headers=admin_headers,
                        json={"counter_pins": pins, "counter_count": state["counter_count"]},
                    )
                )
                await asyncio.wait_for(waiting.wait(), timeout=5)
                waiting.clear()
                queued = tasks.create_task(
                    ac.post(f"/api/counter/{action}", headers=counter_headers)
                )
                await asyncio.wait_for(waiting.wait(), timeout=5)

        assert settings.result().status_code == 200
        assert queued.result().status_code == 401
        assert (await ac.get("/api/state")).json()["tickets"] == state["tickets"]


def test_counter_action_rejects_session_for_unconfigured_counter(client, app):
    token = app.state.sessions.create("counter", 3)
    res = client.post("/api/counter/call-next", headers=_auth_headers(token))
    assert res.status_code == 401


def test_numbered_done_rejects_missing_and_prior_day(client, data_path):
    admin = _auth_headers(_login(client, "admin", "9999"))
    counter = _auth_headers(_login(client, "counter", "2222", counter=1))
    bulk = {"count": 1}
    assert client.post("/api/admin/issue-bulk", headers=admin, json=bulk).status_code == 200
    old_ticket = client.post("/api/counter/call-next", headers=counter).json()
    previous = client.get("/api/state").json()

    assert client.post("/api/admin/new-day", headers=admin).status_code == 200
    assert client.post("/api/admin/issue-bulk", headers=admin, json=bulk).status_code == 200
    new_ticket = client.post("/api/counter/call-next", headers=counter).json()
    current = client.get("/api/state").json()
    assert old_ticket["number"] == new_ticket["number"] == 1
    saved = data_path.read_bytes()

    assert client.post("/api/counter/done", headers=counter, json={"number": 1}).status_code == 422
    stale = client.post(
        "/api/counter/done", headers=counter, json={"number": 1, "day": previous["day"]}
    )
    assert stale.status_code == 409
    assert stale.json() == {"detail": "The queue day changed. Refresh and try again."}
    assert client.get("/api/state").json() == current
    assert data_path.read_bytes() == saved

    done = client.post(
        "/api/counter/done", headers=counter, json={"number": 1, "day": current["day"]}
    )
    assert done.status_code == 200
    assert done.json()["status"] == "served"


def test_call_again_broadcasts_each_repeat_without_changing_the_ticket(client):
    number = _auth_headers(_login(client, "number", "1111"))
    counter = _auth_headers(_login(client, "counter", "2222", counter=1))
    admin = _auth_headers(_login(client, "admin", "9999"))
    client.post("/api/admin/sound-mode", json={"sound_mode": "announce"}, headers=admin)
    client.post("/api/number/issue", headers=number)
    ticket = client.post("/api/counter/call-next", headers=counter).json()

    with client.websocket_connect("/ws") as ws:
        initial = ws.receive_json()
        prior_sequence = initial["call_sequences"]["1"]
        for _ in range(2):
            response = client.post("/api/counter/call-again", headers=counter)
            assert response.status_code == 200
            assert response.json() == ticket
            update = ws.receive_json()
            assert update == client.get("/api/state").json()
            assert update["sound_mode"] == "announce"
            assert update["tickets"] == initial["tickets"]
            assert update["call_sequences"]["1"] > prior_sequence
            prior_sequence = update["call_sequences"]["1"]


def test_call_again_requires_an_active_ticket_at_the_authenticated_counter(client):
    number = _auth_headers(_login(client, "number", "1111"))
    first = _auth_headers(_login(client, "counter", "2222", counter=1))
    second = _auth_headers(_login(client, "counter", "3333", counter=2))
    client.post("/api/number/issue", headers=number)
    client.post("/api/counter/call-next", headers=first)
    before = client.get("/api/state").json()

    assert client.post("/api/counter/call-again").status_code == 401
    assert client.post("/api/counter/call-again", headers=number).status_code == 401
    res = client.post("/api/counter/call-again", headers=second, json={"counter": 1})
    assert res.status_code == 404
    assert res.json()["detail"] == "no active ticket for this counter"
    assert client.get("/api/state").json() == before
