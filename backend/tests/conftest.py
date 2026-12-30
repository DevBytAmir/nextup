from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app


@pytest.fixture
def data_path(tmp_path: Path) -> Path:
    return tmp_path / "state.json"


@pytest.fixture
def app(data_path: Path, monkeypatch):
    monkeypatch.setenv("NEXTUP_ADMIN_PIN", "9999")
    monkeypatch.setenv("NEXTUP_NUMBER_PIN", "1111")
    monkeypatch.setenv("NEXTUP_COUNTER_PINS", "2222,3333")
    return create_app(data_path)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
