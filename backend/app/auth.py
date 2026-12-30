from __future__ import annotations

import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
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


def _session_seconds(name: str, default: int) -> int:
    value = os.getenv(name, str(default))
    if not value.isascii() or not value.isdigit() or int(value) < 1:
        raise ValueError(f"{name} must be a positive number of seconds")
    return int(value)


@dataclass
class Session:
    page: str
    counter: int | None
    created: float
    last_used: float


class SessionStore:
    def __init__(self) -> None:
        self._idle = _session_seconds("NEXTUP_SESSION_IDLE_SECONDS", 30 * 60)
        self._max_age = _session_seconds("NEXTUP_SESSION_MAX_AGE_SECONDS", 12 * 60 * 60)
        self._tokens: dict[str, Session] = {}
        self._next_cleanup = 0.0

    def _expired(self, entry: Session, now: float) -> bool:
        return now - entry.last_used >= self._idle or now - entry.created >= self._max_age

    def _prune(self, now: float) -> None:
        if now >= self._next_cleanup:
            self._tokens = {
                token: entry
                for token, entry in self._tokens.items()
                if not self._expired(entry, now)
            }
            self._next_cleanup = now + min(60, self._idle, self._max_age)

    def _get(self, token: str, now: float) -> Session | None:
        self._prune(now)
        entry = self._tokens.get(token)
        if entry and self._expired(entry, now):
            del self._tokens[token]
            return None
        return entry

    def create(self, page: str, counter: int | None = None) -> str:
        now = monotonic()
        self._prune(now)
        token = secrets.token_urlsafe(24)
        self._tokens[token] = Session(page, counter, now, now)
        return token

    def page_for(self, token: str) -> str | None:
        entry = self._get(token, monotonic())
        return entry.page if entry else None

    def is_valid(self, token: str, page: str, *, touch: bool = True) -> bool:
        now = monotonic()
        entry = self._get(token, now)
        if entry is None or entry.page != page:
            return False
        if touch:
            entry.last_used = now
        return True

    def counter_for(self, token: str) -> int | None:
        entry = self._get(token, monotonic())
        return entry.counter if entry else None

    def staffed_counters(self) -> set[int]:
        now = monotonic()
        self._prune(now)
        return {
            entry.counter
            for entry in self._tokens.values()
            if entry.page == "counter"
            and entry.counter is not None
            and not self._expired(entry, now)
        }

    def invalidate_counter(self, counter: int) -> None:
        """Drop every counter session bound to this counter number."""
        for token, entry in list(self._tokens.items()):
            if entry.page == "counter" and entry.counter == counter:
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
