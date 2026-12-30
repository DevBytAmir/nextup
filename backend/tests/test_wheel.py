import os
import shutil
import subprocess
import sys
import sysconfig
import venv
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
SMOKE_TEST = """
import sys
from pathlib import Path

sys.path.append(sys.argv[1])
from fastapi.testclient import TestClient
from backend.app import main

assert main.FRONTEND_DIR.is_relative_to(Path(sys.prefix))
assert main.DEFAULT_DATA_PATH == Path.cwd() / "wheel-state" / "state.json"
with TestClient(main.app) as client:
    page = client.get("/number")
    assert page.status_code == 200
    assert "/frontend/number/number.js" in page.text
    assert "Take a Number" in client.get("/frontend/number/number.js").text
    assert client.get("/api/health").json() == {"status": "ok"}
assert main.DEFAULT_DATA_PATH.is_file()
"""


def test_wheel_runs_away_from_the_checkout(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(
        PROJECT / "backend",
        source / "backend",
        ignore=shutil.ignore_patterns("tests", "__pycache__"),
    )
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(PROJECT / name, source)

    wheels = tmp_path / "wheels"
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    built = subprocess.run(
        [*pip, "wheel", "--no-index", "--no-deps", "--no-build-isolation", "-w", str(wheels), "."],
        cwd=source,
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = built.stdout + built.stderr
    if (
        not os.getenv("NEXTUP_REQUIRE_WHEEL_TEST")
        and built.returncode
        and (
            "Cannot import 'setuptools.build_meta'" in output
            or "No module named pip" in output
            or "invalid command 'bdist_wheel'" in output
        )
    ):
        pytest.skip("the local Python environment cannot build a wheel offline")
    assert built.returncode == 0, output

    installed = tmp_path / "venv"
    venv.EnvBuilder().create(installed)
    python = installed / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    (wheel,) = wheels.glob("*.whl")
    subprocess.run(
        [*pip, "--python", str(python), "install", "--no-index", "--no-deps", str(wheel)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    # Borrow only dependency imports from the dev environment. Import the app from the wheel.
    checked = subprocess.run(
        [str(python), "-c", SMOKE_TEST, sysconfig.get_path("purelib")],
        cwd=tmp_path,
        env={**os.environ, "NEXTUP_DATA_DIR": "wheel-state"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
