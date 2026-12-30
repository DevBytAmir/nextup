from __future__ import annotations

from collections.abc import Collection
from enum import StrEnum
from math import ceil
from secrets import randbelow
from statistics import median
from uuid import uuid4

from pydantic import BaseModel, Field

WAIT_SAMPLE_LIMIT = 20
MIN_WAIT_SAMPLES = 3


class TicketStatus(StrEnum):
    WAITING = "waiting"
    CALLED = "called"
    SERVED = "served"
    SKIPPED = "skipped"


class SoundMode(StrEnum):
    OFF = "off"
    BEEP = "beep"
    ANNOUNCE = "announce"


class Ticket(BaseModel):
    number: int
    status: TicketStatus = TicketStatus.WAITING
    counter: int | None = None
    order: int
    touched_at: int = 0
    called_at: float | None = None
    served_at: float | None = None


def _random_pin() -> str:
    return f"{randbelow(100_000_000):08d}"


class Settings(BaseModel):
    numbering_pin: str = Field(default_factory=_random_pin)
    counter_pins: list[str] = Field(default_factory=lambda: [_random_pin(), _random_pin()])
    admin_pin: str = Field(default_factory=_random_pin)
    sound_mode: SoundMode = SoundMode.OFF


class AppState(BaseModel):
    lineage_id: str = Field(default_factory=lambda: uuid4().hex)
    revision: int = 0
    day: int = 0
    tickets: list[Ticket] = Field(default_factory=list)
    next_number: int = 1
    next_order: int = 1
    next_sequence: int = 1
    call_sequences: dict[int, int] = Field(default_factory=dict)
    issue_requests: dict[str, Ticket] = Field(default_factory=dict)
    settings: Settings = Field(default_factory=Settings)


def _typical_service_seconds(state: AppState) -> float | None:
    recent = sorted(
        (t for t in state.tickets if t.status == TicketStatus.SERVED),
        key=lambda t: t.touched_at,
        reverse=True,
    )[:WAIT_SAMPLE_LIMIT]
    samples = [
        ticket.served_at - ticket.called_at
        for ticket in recent
        if ticket.called_at is not None
        and ticket.served_at is not None
        and 0 < ticket.served_at - ticket.called_at < float("inf")
    ]
    return median(samples) if len(samples) >= MIN_WAIT_SAMPLES else None


def ticket_view(ticket: Ticket) -> dict:
    return ticket.model_dump(mode="json", exclude={"called_at", "served_at"})


def public_view(state: AppState, stream_id: str, staffed: Collection[int] = ()) -> dict:
    """State as sent to clients, never PINs."""
    waiting_count = sum(t.status == TicketStatus.WAITING for t in state.tickets)
    counter_count = len(state.settings.counter_pins)
    staffed_count = sum(counter in staffed for counter in range(1, counter_count + 1))
    typical_seconds = _typical_service_seconds(state) if staffed_count else None
    queue_wait = None
    if typical_seconds is not None:
        queue_wait = ceil(typical_seconds * (waiting_count / staffed_count))
    return {
        "revision": state.revision,
        "lineage_id": state.lineage_id,
        "stream_id": stream_id,
        "day": state.day,
        "call_sequences": state.call_sequences.copy(),
        "tickets": [ticket_view(t) for t in state.tickets],
        "next_number": state.next_number,
        "counter_count": counter_count,
        "waiting_count": waiting_count,
        "staffed_counter_count": staffed_count,
        "typical_service_seconds": typical_seconds,
        "estimated_wait_seconds": queue_wait,
        "sound_mode": state.settings.sound_mode.value,
    }
