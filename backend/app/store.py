from __future__ import annotations

import errno
import json
import logging
import os
import time
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import ValidationError

from .auth import is_valid_pin
from .models import AppState, Settings

logger = logging.getLogger("uvicorn.error")
_PIN_FIELDS = {"numbering_pin", "admin_pin", "counter_pins"}


def default_state() -> AppState:
    pins = {}
    for field, name in (("admin_pin", "NEXTUP_ADMIN_PIN"), ("numbering_pin", "NEXTUP_NUMBER_PIN")):
        value = os.getenv(name)
        if value is not None:
            if not is_valid_pin(value):
                raise ValueError(f"{name} must be 1 to 8 ASCII digits")
            pins[field] = value

    value = os.getenv("NEXTUP_COUNTER_PINS")
    if value is not None:
        counter_pins = [pin.strip() for pin in value.split(",")]
        if not 1 <= len(counter_pins) <= 20 or not all(map(is_valid_pin, counter_pins)):
            raise ValueError("NEXTUP_COUNTER_PINS must list 1 to 20 PINs of 1 to 8 ASCII digits")
        pins["counter_pins"] = counter_pins

    return AppState(settings=Settings(**pins))


def _save_initialized_state(path: Path, state: AppState) -> AppState:
    save_state(path, state)
    settings = state.settings
    generated = _PIN_FIELDS - settings.model_fields_set
    if "admin_pin" in generated:
        logger.warning("Generated admin PIN: %s", settings.admin_pin)
    if "numbering_pin" in generated:
        logger.warning("Generated numbering PIN: %s", settings.numbering_pin)
    if "counter_pins" in generated:
        for counter, pin in enumerate(settings.counter_pins, start=1):
            logger.warning("Generated PIN for counter %s: %s", counter, pin)
    return state


def load_state(path: Path) -> AppState:
    if not path.exists():
        return _save_initialized_state(path, default_state())
    if os.name == "posix":
        path.parent.chmod(0o700)
        path.chmod(0o600)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        state = AppState.model_validate(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        state = default_state()
        backup_path = path.with_suffix(f"{path.suffix}.corrupt-{time.time_ns()}")
        if isinstance(exc, json.JSONDecodeError):
            reason = f"invalid JSON at line {exc.lineno}, column {exc.colno}"
        elif isinstance(exc, UnicodeDecodeError):
            reason = "invalid UTF-8"
        else:
            reason = "invalid state schema"
        path.rename(backup_path)
        logger.warning("Archived corrupt state at %s (%s)", backup_path, reason)
        return _save_initialized_state(path, state)
    if "lineage_id" not in state.model_fields_set or _PIN_FIELDS - state.settings.model_fields_set:
        return _save_initialized_state(path, state)
    return state


def save_state(path: Path, state: AppState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix":
        path.parent.chmod(0o700)
    saved = state.model_copy(update={"revision": state.revision + 1})
    tmp_file = NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    )
    tmp_path = Path(tmp_file.name)
    try:
        with tmp_file:
            if os.name == "posix":
                os.fchmod(tmp_file.fileno(), 0o600)
            tmp_file.write(saved.model_dump_json(indent=2))
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise
    state.revision = saved.revision
    if os.name == "nt":
        return
    try:
        _sync_directory(path.parent)
    except OSError as exc:
        logger.warning("Replaced state at %s, but could not sync its directory: %s", path, exc)


def _sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(directory)
