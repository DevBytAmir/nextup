import httpx
import pytest

from backend.app import auth


def test_login_with_correct_pin_returns_token(client):
    res = client.post("/api/login", json={"page": "admin", "pin": "9999"})
    assert res.status_code == 200
    assert "token" in res.json()


def test_login_with_wrong_pin_returns_401(client):
    res = client.post("/api/login", json={"page": "admin", "pin": "0000"})
    assert res.status_code == 401


@pytest.mark.parametrize("pin", ["", "123456789", "１２３４", "12a4"])
def test_login_rejects_invalid_pin_even_if_it_matches(client, app, pin):
    app.state.queue_state.settings.counter_pins[0] = pin
    res = client.post("/api/login", json={"page": "counter", "counter": 1, "pin": pin})
    assert res.status_code == 401
    assert res.json() == {"detail": "invalid pin"}


def test_login_rejects_valid_pin_when_stored_pin_is_non_ascii(client, app):
    app.state.queue_state.settings.counter_pins[0] = "１２３４"
    res = client.post("/api/login", json={"page": "counter", "counter": 1, "pin": "1234"})
    assert res.status_code == 401


def test_login_validation_error_does_not_echo_pin(client):
    res = client.post("/api/login", json={"pin": "1234"})
    assert res.status_code == 422
    assert res.json() == {
        "detail": [{"type": "missing", "loc": ["body", "page"], "msg": "Field required"}]
    }


def test_login_with_unknown_page_returns_400(client):
    res = client.post("/api/login", json={"page": "tv", "pin": "0000"})
    assert res.status_code == 400


def test_login_accepts_a_counter_pin_for_its_own_counter(client):
    res1 = client.post("/api/login", json={"page": "counter", "pin": "2222", "counter": 1})
    res2 = client.post("/api/login", json={"page": "counter", "pin": "3333", "counter": 2})
    assert res1.status_code == 200
    assert res1.json()["counter"] == 1
    assert res2.status_code == 200
    assert res2.json()["counter"] == 2


def test_login_rejects_a_counter_pin_used_for_a_different_counter(client):
    res = client.post("/api/login", json={"page": "counter", "pin": "3333", "counter": 1})
    assert res.status_code == 401


def test_login_for_counter_page_without_counter_returns_400(client):
    res = client.post("/api/login", json={"page": "counter", "pin": "2222"})
    assert res.status_code == 400


def test_logout_revokes_the_token(client):
    login_res = client.post("/api/login", json={"page": "admin", "pin": "9999"})
    token = login_res.json()["token"]

    logout_res = client.post("/api/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout_res.status_code == 200

    res = client.post(
        "/api/admin/skip",
        json={"number": 1, "day": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 401


def test_logout_without_a_token_does_not_error(client):
    res = client.post("/api/logout")
    assert res.status_code == 200


def test_pin_cooldown_expires_even_with_attempts_during_the_pause(client, monkeypatch):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    wrong = {"page": "admin", "pin": "0000"}
    correct = {"page": "admin", "pin": "9999"}

    for _ in range(5):
        assert client.post("/api/login", json=wrong).status_code == 401
    blocked = client.post("/api/login", json=correct)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "30"
    assert blocked.json() == {"detail": "Too many PIN attempts. Try again in 30 seconds."}

    now += 29
    retry = client.post("/api/login", json=wrong)
    assert retry.status_code == 429
    assert retry.headers["Retry-After"] == "1"

    now += 1
    assert client.post("/api/login", json=correct).status_code == 200


async def test_pin_cooldown_is_scoped_to_the_client_address_and_page(app):
    first = httpx.ASGITransport(app=app, client=("192.0.2.1", 1234))
    second = httpx.ASGITransport(app=app, client=("192.0.2.2", 1234))
    async with (
        httpx.AsyncClient(transport=first, base_url="http://test") as first_client,
        httpx.AsyncClient(transport=second, base_url="http://test") as second_client,
    ):
        wrong = {"page": "admin", "pin": "0000"}
        for _ in range(5):
            assert (await first_client.post("/api/login", json=wrong)).status_code == 401
        assert (await first_client.post("/api/login", json=wrong)).status_code == 429

        correct = {"page": "admin", "pin": "9999"}
        assert (await second_client.post("/api/login", json=correct)).status_code == 200
        numbering = {"page": "number", "pin": "1111"}
        assert (await first_client.post("/api/login", json=numbering)).status_code == 200


def test_login_success_and_failure_window_reset_the_pin_failure_count(client, monkeypatch):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    wrong = {"page": "admin", "pin": "0000"}
    correct = {"page": "admin", "pin": "9999"}

    for _ in range(4):
        assert client.post("/api/login", json=wrong).status_code == 401
    assert client.post("/api/login", json=correct).status_code == 200
    for _ in range(4):
        assert client.post("/api/login", json=wrong).status_code == 401

    now += 60
    assert client.post("/api/login", json=wrong).status_code == 401
    assert client.post("/api/login", json=correct).status_code == 200


@pytest.mark.parametrize(
    ("page", "payload", "path", "body"),
    [
        ("admin", {"pin": "9999"}, "/api/admin/sound-mode", {"sound_mode": "beep"}),
        ("number", {"pin": "1111"}, "/api/number/issue", {}),
        ("counter", {"pin": "2222", "counter": 1}, "/api/counter/call-next", {}),
    ],
)
def test_staff_status_checks_do_not_extend_idle_sessions(
    client, app, monkeypatch, page, payload, path, body
):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    result = client.post("/api/login", json={"page": page, **payload})
    token = result.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    now += 1799
    assert client.get(f"/api/session/{page}", headers=headers).status_code == 200
    now += 1
    assert client.get(f"/api/session/{page}", headers=headers).status_code == 401
    assert client.post(path, headers=headers, json=body).status_code == 401
    assert token not in app.state.sessions._tokens
