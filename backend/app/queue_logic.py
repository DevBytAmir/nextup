from __future__ import annotations

from time import time

from .models import AppState, Ticket, TicketStatus


def start_new_day(state: AppState) -> None:
    state.tickets.clear()
    state.call_sequences.clear()
    state.issue_requests.clear()
    state.next_number = 1
    state.next_order = 1
    state.day += 1


def issue_number(state: AppState) -> Ticket:
    ticket = Ticket(
        number=state.next_number,
        status=TicketStatus.WAITING,
        counter=None,
        order=state.next_order,
    )
    state.tickets.append(ticket)
    state.next_number += 1
    state.next_order += 1
    return ticket


def issue_numbers(state: AppState, count: int) -> list[Ticket]:
    return [issue_number(state) for _ in range(count)]


def _touch(state: AppState, ticket: Ticket) -> None:
    """Stamp a ticket with the current action sequence, for true recency."""
    ticket.touched_at = state.next_sequence
    state.next_sequence += 1


def _active_ticket(state: AppState, counter: int) -> Ticket | None:
    return next(
        (t for t in state.tickets if t.status == TicketStatus.CALLED and t.counter == counter),
        None,
    )


def has_active_ticket(state: AppState, counter: int) -> bool:
    return _active_ticket(state, counter) is not None


def call_again(state: AppState, counter: int) -> Ticket | None:
    ticket = _active_ticket(state, counter)
    if ticket is not None:
        state.call_sequences[counter] = state.next_sequence
        state.next_sequence += 1
    return ticket


def _call_ticket(state: AppState, ticket: Ticket, counter: int) -> Ticket:
    ticket.status = TicketStatus.CALLED
    ticket.counter = counter
    ticket.called_at = time()
    ticket.served_at = None
    _touch(state, ticket)
    state.call_sequences[counter] = ticket.touched_at
    return ticket


def call_next(state: AppState, counter: int) -> Ticket | None:
    if has_active_ticket(state, counter):
        return None
    waiting = [t for t in state.tickets if t.status == TicketStatus.WAITING]
    if not waiting:
        return None
    return _call_ticket(state, min(waiting, key=lambda t: t.order), counter)


def mark_done(state: AppState, counter: int) -> Ticket | None:
    for ticket in state.tickets:
        if ticket.status == TicketStatus.CALLED and ticket.counter == counter:
            ticket.status = TicketStatus.SERVED
            ticket.served_at = time()
            _touch(state, ticket)
            return ticket
    return None


def skip_ticket(state: AppState, number: int) -> Ticket | None:
    """Set a ticket aside. The counter field is kept (not cleared) so a
    later recall_previous can still find which counter skipped it."""
    ticket = _find(state, number)
    if ticket is None or ticket.status not in (TicketStatus.WAITING, TicketStatus.CALLED):
        return None
    ticket.status = TicketStatus.SKIPPED
    _touch(state, ticket)
    return ticket


def requeue_ticket(state: AppState, number: int) -> Ticket | None:
    """Send a ticket back to the waiting line, from any status but waiting itself."""
    ticket = _find(state, number)
    if ticket is None or ticket.status == TicketStatus.WAITING:
        return None
    ticket.status = TicketStatus.WAITING
    ticket.counter = None
    ticket.called_at = None
    ticket.served_at = None
    ticket.order = state.next_order
    state.next_order += 1
    _touch(state, ticket)
    return ticket


def recall_previous(state: AppState, counter: int) -> Ticket | None:
    """Undo this counter's most recent served/skipped ticket, e.g. after a misclick."""
    if has_active_ticket(state, counter):
        return None
    candidates = [
        t
        for t in state.tickets
        if t.counter == counter and t.status in (TicketStatus.SERVED, TicketStatus.SKIPPED)
    ]
    if not candidates:
        return None
    return _call_ticket(state, max(candidates, key=lambda t: t.touched_at), counter)


def delete_ticket(state: AppState, number: int) -> bool:
    ticket = _find(state, number)
    if ticket is None:
        return False
    state.tickets.remove(ticket)
    return True


def reorder_ticket(state: AppState, number: int, direction: str) -> bool:
    if direction not in ("up", "down"):
        return False
    waiting = sorted(
        (t for t in state.tickets if t.status == TicketStatus.WAITING),
        key=lambda t: t.order,
    )
    idx = next((i for i, t in enumerate(waiting) if t.number == number), None)
    if idx is None:
        return False
    swap_idx = idx - 1 if direction == "up" else idx + 1
    if swap_idx < 0 or swap_idx >= len(waiting):
        return False
    waiting[idx].order, waiting[swap_idx].order = waiting[swap_idx].order, waiting[idx].order
    return True


def _find(state: AppState, number: int) -> Ticket | None:
    return next((t for t in state.tickets if t.number == number), None)
