import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PROJECT = Path(__file__).resolve().parents[2]


def _browser_unavailable(reason: str) -> None:
    if os.getenv("NEXTUP_REQUIRE_BROWSER_TEST"):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture
def browser_url(tmp_path):
    try:
        with socket.socket() as port_probe:
            port_probe.bind(("127.0.0.1", 0))
            port = port_probe.getsockname()[1]
    except PermissionError:
        _browser_unavailable("local sockets are unavailable")

    base_url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, (str(PROJECT), os.getenv("PYTHONPATH")))),
        "NEXTUP_DATA_DIR": str(tmp_path / "data"),
        "NEXTUP_ADMIN_PIN": "9999",
        "NEXTUP_NUMBER_PIN": "1111",
        "NEXTUP_COUNTER_PINS": "2222",
    }
    with (tmp_path / "server.log").open("w+", encoding="utf-8") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "1",
            ],
            cwd=tmp_path,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(trust_env=False, timeout=0.5) as http:
                for _ in range(100):
                    if server.poll() is not None:
                        break
                    try:
                        if http.get(f"{base_url}/api/health").is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("app did not become healthy")
            if server.poll() is not None:
                log.seek(0)
                pytest.fail(f"app stopped during startup: {log.read()}")
            yield base_url
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def _enter_pin(page, pin: str) -> None:
    page.get_by_label("Enter PIN").fill(pin)
    page.get_by_role("button", name="Enter", exact=True).click()


def test_queue_controls_on_chromium(request):
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError:
        _browser_unavailable("Playwright is not installed")

    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            _browser_unavailable("Playwright Chromium is not installed")
        base = request.getfixturevalue("browser_url")
        with playwright.chromium.launch() as browser:
            admin = browser.new_page()
            admin.goto(f"{base}/admin")
            _enter_pin(admin, "9999")
            admin.get_by_role("button", name="Issue Numbers", exact=True).click()
            ticket = admin.locator("#ticket-table .ticket-number")
            expect(ticket).to_have_text("#1")

            admin.once("dialog", lambda dialog: dialog.dismiss())
            admin.get_by_role("button", name="Start a new day").click()
            expect(ticket).to_have_text("#1")
            admin.once("dialog", lambda dialog: dialog.accept())
            admin.get_by_role("button", name="Start a new day").click()
            expect(ticket).to_have_count(0)

            admin.get_by_label("Voice announce").check()
            admin.get_by_role("button", name="Save Sound").click()
            expect(admin.locator("#sound-message")).to_have_text("Saved")

            number = browser.new_page()
            number.goto(f"{base}/number")
            _enter_pin(number, "1111")
            number.get_by_role("button", name="Take a Number").click()
            expect(number.locator("#last-issued .led-number")).to_have_text("#1")
            expect(number.locator("#wait-info")).to_be_visible()
            expect(number.locator("#estimated-wait")).to_be_hidden()

            tv = browser.new_page()
            tv.add_init_script("""
                window.announcements = [];
                window.SpeechSynthesisUtterance = class {
                  constructor(text) { this.text = text; }
                };
                Object.defineProperty(window, "speechSynthesis", { value: {
                  speak(utterance) {
                    if (utterance.text) window.announcements.push(utterance.text);
                  }
                }});
            """)
            tv.goto(f"{base}/tv")
            tv.get_by_role("heading", name="Now Serving").click()
            expect(tv.locator("#waiting-value")).to_have_text("1")
            expect(tv.locator("#estimated-wait")).to_have_count(1)
            expect(tv.locator("#estimated-wait")).to_be_hidden()

            counter = browser.new_page()
            counter.goto(f"{base}/counter")
            counter.get_by_role("button", name="Counter 1").click()
            _enter_pin(counter, "2222")
            counter.get_by_role("button", name="Call Next").click()
            expect(tv.locator("#counter-1-number")).to_have_text("#1")
            tv.wait_for_function("window.announcements.length === 1")
            counter.get_by_role("button", name="Call again").click()
            tv.wait_for_function("window.announcements.length === 2")
            expect(tv.locator("#counter-1-number")).to_have_text("#1")
            assert tv.evaluate("window.announcements") == ["Number 1, please go to counter 1"] * 2
