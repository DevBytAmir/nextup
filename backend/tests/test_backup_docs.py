import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from backend.app.store import load_state, save_state

README = Path(__file__).resolve().parents[2] / "README.md"


@pytest.mark.skipif(os.name != "posix", reason="the backup instructions use POSIX shell and modes")
@pytest.mark.parametrize("directory", [None, "custom data"])
def test_documented_native_backup_and_restore(tmp_path, directory):
    native = README.read_text(encoding="utf-8").split("### Native backup and restore", 1)[1]
    native = native.split("### Docker backup and restore", 1)[0]
    backup, restore = re.findall(r"```sh\n(.*?)```", native, re.DOTALL)
    env = os.environ.copy()
    env.pop("NEXTUP_DATA_DIR", None)
    if directory is not None:
        env["NEXTUP_DATA_DIR"] = directory
    state_path = tmp_path / (directory or "data") / "state.json"
    initial = load_state(state_path)
    initial.next_number = 42
    save_state(state_path, initial)

    result = subprocess.run(
        ["sh", "-c", backup],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    backup_path = tmp_path / result.stdout.strip().removeprefix("Backup saved to ")
    assert stat.S_IMODE(backup_path.stat().st_mode) == 0o600

    save_state(state_path, initial.model_copy(update={"next_number": 100}))
    subprocess.run(
        ["sh", "-c", restore],
        cwd=tmp_path,
        env={**env, "backup": str(backup_path)},
        check=True,
        timeout=5,
    )

    assert load_state(state_path) == initial
    assert stat.S_IMODE(state_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(state_path.parent.stat().st_mode) == 0o700
