from __future__ import annotations

import secrets
from collections.abc import Callable
from math import ceil
from time import monotonic

from fastapi import HTTPException, Request, status

from .models import Settings


def is_valid_pin(pin: str) -> bool:
    return 1 <= len(pin) <= 8 and pin.isascii() and pin.isdigit()


def _matches_pin(pin: str, stored_pin: str) -> bool:
    return is_valid_pin(pin) and stored_pin.isascii() and secrets.compare_digest(pin, stored_pin)


def check_pin(page: str, pin: str, settings: Settings) -> bool:
    if page == "number":
        return _matches_pin(pin, settings.numbering_pin)
    if page == "admin":
        return _matches_pin(pin, settings.admin_pin)
    return False


def check_counter_pin(counter: int, pin: str, settings: Settings) -> bool:
    """Whether `pin` is specifically counter `counter`'s own PIN (1-based)."""
    if counter < 1 or counter > len(settings.counter_pins):
        return False
    return _matches_pin(pin, settings.counter_pins[counter - 1])


class PinAttempts:
    limit = 5
    window_seconds = 60
    cooldown_seconds = 30

    def __init__(self) -> None:
        self._failures: dict[tuple[str, str], tuple[int, float]] = {}
        self._next_cleanup = 0.0

    def retry_after(self, key: tuple[str, str]) -> int:
        now = monotonic()
        if now >= self._next_cleanup:
            self._failures = {
                key: attempt for key, attempt in self._failures.items() if attempt[1] > now
            }
            self._next_cleanup = now + self.window_seconds
        count, deadline = self._failures.get(key, (0, now))
        return max(0, ceil(deadline - now)) if count >= self.limit else 0

    def record_failure(self, key: tuple[str, str]) -> None:
        now = monotonic()
        count, deadline = self._failures.get(key, (0, now))
        if deadline <= now:
            count, deadline = 0, now + self.window_seconds
        count += 1
        if count == self.limit:
            deadline = now + self.cooldown_seconds
        self._failures[key] = (count, deadline)

    def clear(self, key: tuple[str, str]) -> None:
        self._failures.pop(key, None)


class SessionStore:
    def __init__(self) -> None:
        self._tokens: dict[str, tuple[str, int | None]] = {}

    def create(self, page: str, counter: int | None = None) -> str:
        token = secrets.token_urlsafe(24)
        self._tokens[token] = (page, counter)
        return token

    def page_for(self, token: str) -> str | None:
        entry = self._tokens.get(token)
        return entry[0] if entry else None

    def is_valid(self, token: str, page: str) -> bool:
        entry = self._tokens.get(token)
        return entry is not None and entry[0] == page

    def counter_for(self, token: str) -> int | None:
        entry = self._tokens.get(token)
        return entry[1] if entry else None

    def invalidate_counter(self, counter: int) -> None:
        """Drop every counter session bound to this counter number."""
        for token in [t for t, entry in self._tokens.items() if entry == ("counter", counter)]:
            del self._tokens[token]

    def revoke(self, token: str) -> None:
        self._tokens.pop(token, None)


def bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    return header.removeprefix("Bearer ").strip()


def require_page(page: str) -> Callable:
    async def dependency(request: Request) -> None:
        token = bearer_token(request)
        sessions: SessionStore = request.app.state.sessions
        if not token or not sessions.is_valid(token, page):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid or missing session",
            )

    return dependency


async def require_counter(request: Request) -> int:
    token = bearer_token(request)
    sessions: SessionStore = request.app.state.sessions
    counter = sessions.counter_for(token) if token else None
    if not token or counter is None or not sessions.is_valid(token, "counter"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing session",
        )
    return counter
