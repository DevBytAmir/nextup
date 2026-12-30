import json
import os
import stat

import pytest

from backend.app import models, store
from backend.app.models import AppState, Ticket
from backend.app.store import default_state, load_state, save_state


def test_default_state_has_no_tickets_and_next_number_one():
    state = default_state()
    assert state.tickets == []
    assert state.next_number == 1


def test_load_state_creates_default_file_when_missing(tmp_path):
    path = tmp_path / "state.json"
    assert not path.exists()

    state = load_state(path)

    assert path.exists()
    assert state.tickets == []
    assert state.next_number == 1


def test_load_state_defaults_legacy_revision_to_zero(tmp_path):
    path = tmp_path / "state.json"
    legacy = AppState(next_number=5).model_dump_json(exclude={"revision"})
    path.write_text(legacy, encoding="utf-8")

    state = load_state(path)

    assert state.next_number == 5
    assert state.revision == 0


def test_save_state_increments_and_persists_revision(tmp_path):
    path = tmp_path / "state.json"
    state = AppState()

    for revision in (1, 2):
        save_state(path, state)
        assert state.revision == load_state(path).revision == revision


def test_save_then_load_roundtrips_data(tmp_path):
    path = tmp_path / "nested" / "state.json"
    state = AppState(tickets=[Ticket(number=7, order=7)], next_number=8)

    save_state(path, state)
    loaded = load_state(path)

    assert loaded.next_number == 8
    assert loaded.tickets[0].number == 7


def test_save_state_writes_readable_json(tmp_path):
    path = tmp_path / "state.json"
    save_state(path, AppState(next_number=5))

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["next_number"] == 5


def test_load_state_recovers_from_malformed_json(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not valid json", encoding="utf-8")

    state = load_state(path)

    assert state.tickets == []
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8"))["next_number"] == 1
    backups = list(tmp_path.glob("state.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not valid json"


def test_load_state_recovers_from_schema_incompatible_json(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"tickets": "not-a-list"}), encoding="utf-8")

    state = load_state(path)

    assert state.tickets == []
    backups = list(tmp_path.glob("state.json.corrupt-*"))
    assert len(backups) == 1


def test_first_start_generates_and_logs_pins_once(tmp_path, monkeypatch, caplog):
    for name in ("NEXTUP_ADMIN_PIN", "NEXTUP_NUMBER_PIN", "NEXTUP_COUNTER_PINS"):
        monkeypatch.delenv(name, raising=False)
    values = iter((12345678, 23456789, 34567890, 45678901))
    monkeypatch.setattr(models, "randbelow", lambda upper: next(values))
    path = tmp_path / "state.json"

    created = load_state(path)

    assert created.settings.numbering_pin == "12345678"
    assert created.settings.counter_pins == ["23456789", "34567890"]
    assert created.settings.admin_pin == "45678901"
    for pin in ("12345678", "23456789", "34567890", "45678901"):
        assert caplog.text.count(pin) == 1
    caplog.clear()
    assert load_state(path) == created
    assert caplog.text == ""


def test_first_start_uses_environment_and_existing_state_keeps_its_pins(
    tmp_path, monkeypatch, caplog
):
    path = tmp_path / "state.json"
    monkeypatch.setenv("NEXTUP_ADMIN_PIN", "060101")
    monkeypatch.setenv("NEXTUP_NUMBER_PIN", "060102")
    monkeypatch.setenv("NEXTUP_COUNTER_PINS", "060103, 060104,060105")

    created = load_state(path)

    assert created.settings.admin_pin == "060101"
    assert created.settings.numbering_pin == "060102"
    assert created.settings.counter_pins == ["060103", "060104", "060105"]
    assert caplog.text == ""
    monkeypatch.setenv("NEXTUP_ADMIN_PIN", "invalid replacement")
    monkeypatch.setenv("NEXTUP_COUNTER_PINS", "1234")
    assert load_state(path) == created
    assert caplog.text == ""


@pytest.mark.parametrize(
    "name,value",
    [
        ("NEXTUP_ADMIN_PIN", "wrong"),
        ("NEXTUP_NUMBER_PIN", ""),
        ("NEXTUP_COUNTER_PINS", "1234,,5678"),
    ],
)
def test_invalid_bootstrap_pin_is_rejected_without_logging_it(tmp_path, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    path = tmp_path / "state.json"

    with pytest.raises(ValueError, match=name):
        load_state(path)

    assert not path.exists()


def test_recovery_logs_reason_and_archive_and_generates_fresh_pins(tmp_path, monkeypatch, caplog):
    for name in ("NEXTUP_ADMIN_PIN", "NEXTUP_NUMBER_PIN", "NEXTUP_COUNTER_PINS"):
        monkeypatch.delenv(name, raising=False)
    values = iter((87654321, 76543210, 65432109, 54321098))
    monkeypatch.setattr(models, "randbelow", lambda upper: next(values))
    path = tmp_path / "state.json"
    original = {
        "tickets": "not a list",
        "settings": {
            "admin_pin": "420100",
            "numbering_pin": "420101",
            "counter_pins": ["420102"],
        },
    }
    path.write_text(json.dumps(original), encoding="utf-8")

    recovered = load_state(path)

    (backup,) = tmp_path.glob("state.json.corrupt-*")
    assert json.loads(backup.read_text(encoding="utf-8")) == original
    assert str(backup) in caplog.text
    assert "invalid state schema" in caplog.text
    assert "420100" not in caplog.text
    assert recovered.settings.admin_pin == "54321098"
    assert recovered.settings.numbering_pin == "87654321"
    assert recovered.settings.counter_pins == ["76543210", "65432109"]
    for pin in ("54321098", "87654321", "76543210", "65432109"):
        assert pin in caplog.text
    caplog.clear()
    assert load_state(path) == recovered
    assert caplog.text == ""


def test_recovery_uses_configured_pins_for_state_with_invalid_utf8(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("NEXTUP_ADMIN_PIN", "420201")
    monkeypatch.setenv("NEXTUP_NUMBER_PIN", "420202")
    monkeypatch.setenv("NEXTUP_COUNTER_PINS", "420203")
    path = tmp_path / "state.json"
    path.write_bytes(b"\xff")

    recovered = load_state(path)

    (backup,) = tmp_path.glob("state.json.corrupt-*")
    assert backup.read_bytes() == b"\xff"
    assert str(backup) in caplog.text
    assert "invalid UTF-8" in caplog.text
    assert "Generated" not in caplog.text
    assert recovered.settings.admin_pin == "420201"
    assert recovered.settings.numbering_pin == "420202"
    assert recovered.settings.counter_pins == ["420203"]


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX file modes")
def test_state_and_temporary_files_are_owner_only(tmp_path, monkeypatch):
    path = tmp_path / "data" / "state.json"
    real_replace = os.replace
    temporary_modes = []

    def check_temp_mode(source, destination):
        temporary_modes.append(stat.S_IMODE(source.stat().st_mode))
        real_replace(source, destination)

    monkeypatch.setattr(store.os, "replace", check_temp_mode)

    state = load_state(path)
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    path.parent.chmod(0o755)
    path.chmod(0o644)
    save_state(path, state)
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert temporary_modes == [0o600, 0o600]
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX file modes")
def test_existing_state_and_corrupt_archives_are_owner_only(tmp_path):
    path = tmp_path / "data" / "state.json"
    state = load_state(path)
    path.parent.chmod(0o755)
    path.chmod(0o644)

    assert load_state(path) == state
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    path.chmod(0o644)
    path.write_text("malformed", encoding="utf-8")
    load_state(path)

    (backup,) = path.parent.glob("state.json.corrupt-*")
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_legacy_state_without_lineage_gets_one_and_keeps_it(tmp_path):
    path = tmp_path / "state.json"
    state = AppState(next_number=5)
    path.write_text(state.model_dump_json(exclude={"lineage_id"}), encoding="utf-8")

    upgraded = load_state(path)

    assert upgraded.next_number == 5
    assert upgraded.settings == state.settings
    assert upgraded.lineage_id
    assert json.loads(path.read_text(encoding="utf-8"))["lineage_id"] == upgraded.lineage_id
    assert load_state(path) == upgraded


def test_corrupt_state_recovery_creates_a_new_lineage(tmp_path):
    path = tmp_path / "state.json"
    first = load_state(path)
    path.write_text("{broken", encoding="utf-8")

    recovered = load_state(path)

    assert recovered.lineage_id != first.lineage_id
    assert load_state(path).lineage_id == recovered.lineage_id
