from backend.app.models import AppState, Settings, Ticket, TicketStatus, public_view


def test_default_app_state_is_empty_with_numbering_starting_at_one():
    state = AppState()
    assert state.tickets == []
    assert state.next_number == 1
    assert isinstance(state.settings, Settings)


def test_default_settings_generate_eight_digit_pins():
    settings = Settings()
    assert len(settings.counter_pins) == 2
    for pin in [settings.admin_pin, settings.numbering_pin, *settings.counter_pins]:
        assert len(pin) == 8
        assert pin.isascii() and pin.isdigit()


def test_ticket_defaults_to_waiting_with_no_counter():
    ticket = Ticket(number=1, order=1)
    assert ticket.status == TicketStatus.WAITING
    assert ticket.counter is None


def test_public_view_excludes_settings_and_pins():
    state = AppState(tickets=[Ticket(number=1, order=1)], next_number=2)
    view = public_view(state, "test-stream")
    assert view == {
        "tickets": [
            {"number": 1, "status": "waiting", "counter": None, "order": 1, "touched_at": 0}
        ],
        "next_number": 2,
        "counter_count": 2,
        "revision": 0,
        "lineage_id": state.lineage_id,
        "stream_id": "test-stream",
        "day": 0,
        "call_sequences": {},
        "waiting_count": 1,
        "staffed_counter_count": 0,
        "typical_service_seconds": None,
        "estimated_wait_seconds": None,
        "sound_mode": "off",
    }
    assert "settings" not in view
    serialized = str(view)
    assert "1111" not in serialized
    assert "9999" not in serialized


def test_wait_estimate_uses_median_of_latest_twenty_samples_and_counter_count():
    tickets = [
        Ticket(
            number=i,
            order=i,
            status=TicketStatus.SERVED,
            touched_at=i,
            called_at=10,
            served_at=10 + (500 if i <= 21 else 60),
        )
        for i in range(1, 42)
    ]
    tickets.extend(Ticket(number=i, order=i) for i in range(42, 45))
    state = AppState(tickets=tickets)

    view = public_view(state, "test-stream", {1})
    assert view["staffed_counter_count"] == 1
    assert view["typical_service_seconds"] == 60
    assert view["waiting_count"] == 3
    assert view["estimated_wait_seconds"] == 180
    assert "called_at" not in view["tickets"][0]
    assert "served_at" not in view["tickets"][0]


def test_legacy_tickets_load_without_timestamps_and_do_not_produce_an_estimate(tmp_path):
    from backend.app.store import load_state

    path = tmp_path / "state.json"
    path.write_text(
        '{"next_number": 5, "tickets": ['
        '{"number": 1, "order": 1, "status": "served"},'
        '{"number": 2, "order": 2, "status": "served"},'
        '{"number": 3, "order": 3, "status": "served"},'
        '{"number": 4, "order": 4}]}',
        encoding="utf-8",
    )
    state = load_state(path)

    assert state.next_number == 5
    assert len(state.tickets) == 4
    assert state.tickets[0].called_at is None
    assert state.tickets[0].served_at is None
    assert public_view(state, "test-stream")["waiting_count"] == 1
    assert public_view(state, "test-stream")["estimated_wait_seconds"] is None
