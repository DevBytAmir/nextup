from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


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


class Settings(BaseModel):
    numbering_pin: str = "1111"
    counter_pins: list[str] = Field(default_factory=lambda: ["2222", "3333"])
    admin_pin: str = "9999"
    sound_mode: SoundMode = SoundMode.OFF


class AppState(BaseModel):
    revision: int = 0
    day: int = 0
    tickets: list[Ticket] = Field(default_factory=list)
    next_number: int = 1
    next_order: int = 1
    next_sequence: int = 1
    call_sequences: dict[int, int] = Field(default_factory=dict)
    settings: Settings = Field(default_factory=Settings)


def public_view(state: AppState) -> dict:
    """State as sent to clients: tickets + numbering only, never PINs."""
    return {
        "revision": state.revision,
        "day": state.day,
        "call_sequences": state.call_sequences.copy(),
        "tickets": [t.model_dump(mode="json") for t in state.tickets],
        "next_number": state.next_number,
        "counter_count": len(state.settings.counter_pins),
        "sound_mode": state.settings.sound_mode.value,
    }
