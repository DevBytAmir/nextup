from __future__ import annotations

import errno
import json
import os
import time
from pathlib import Path

from pydantic import ValidationError

from .models import AppState


def default_state() -> AppState:
    return AppState()


def load_state(path: Path) -> AppState:
    if not path.exists():
        state = default_state()
        save_state(path, state)
        return state
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return AppState.model_validate(data)
    except (json.JSONDecodeError, ValidationError):
        backup_path = path.with_suffix(f"{path.suffix}.corrupt-{int(time.time())}")
        path.rename(backup_path)
        state = default_state()
        save_state(path, state)
        return state


def save_state(path: Path, state: AppState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    saved = state.model_copy(update={"revision": state.revision + 1})
    with tmp_path.open("w", encoding="utf-8") as tmp_file:
        tmp_file.write(saved.model_dump_json(indent=2))
        tmp_file.flush()
        os.fsync(tmp_file.fileno())
    os.replace(tmp_path, path)
    state.revision = saved.revision
    if os.name == "nt":
        return
    try:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(directory)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(directory)
