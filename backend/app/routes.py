from __future__ import annotations

import asyncio
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from .auth import (
    PinAttempts,
    bearer_token,
    check_counter_pin,
    check_pin,
    is_valid_pin,
    require_counter,
    require_page,
)
from .models import AppState, SoundMode, TicketStatus, public_view, ticket_view
from .queue_logic import (
    call_again,
    call_next,
    delete_ticket,
    has_active_ticket,
    issue_number,
    issue_numbers,
    mark_done,
    recall_previous,
    reorder_ticket,
    requeue_ticket,
    skip_ticket,
    start_new_day,
)
from .store import save_state

router = APIRouter(prefix="/api")

_VALID_PAGES = ("number", "counter", "admin")


_require_admin_session = require_page("admin")
_require_number_session = require_page("number")


class LoginRequest(BaseModel):
    page: str
    pin: str
    counter: int | None = None


class LoginResponse(BaseModel):
    token: str
    counter: int | None = None


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request) -> LoginResponse:
    if payload.page not in _VALID_PAGES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="unknown page")
    counter = payload.counter
    if payload.page == "counter" and counter is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="counter required")

    attempts: PinAttempts = request.app.state.pin_attempts
    key = (request.client.host if request.client else "", payload.page)
    retry_after = attempts.retry_after(key)
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many PIN attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    settings = request.app.state.queue_state.settings
    if payload.page == "counter" and counter is not None:
        valid = check_counter_pin(counter, payload.pin, settings)
    else:
        valid = check_pin(payload.page, payload.pin, settings)
    if not valid:
        attempts.record_failure(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid pin")
    attempts.clear(key)
    token = request.app.state.sessions.create(payload.page, payload.counter)
    return LoginResponse(token=token, counter=payload.counter)


@router.get("/session/{page}")
async def session_status(page: str, request: Request) -> dict:
    token = bearer_token(request)
    if not request.app.state.sessions.is_valid(token, page, touch=False):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or missing session"
        )
    return {"active": True}


@router.post("/logout")
async def logout(request: Request) -> dict:
    token = bearer_token(request)
    if token:
        request.app.state.sessions.revoke(token)
    return {"loggedOut": True}


async def _persist_and_broadcast(
    request: Request, state: AppState, invalidate_counters: tuple[int, ...] = ()
) -> None:
    app_state = request.app.state
    save = asyncio.create_task(asyncio.to_thread(save_state, app_state.data_path, state))
    cancellation = None
    while not save.done():
        try:
            await asyncio.shield(save)
        except asyncio.CancelledError as exc:
            cancellation = exc
    save.result()

    app_state.queue_state = state
    for counter in invalidate_counters:
        app_state.sessions.invalidate_counter(counter)
    app_state.manager.broadcast(
        public_view(state, app_state.stream_id, app_state.sessions.staffed_counters())
    )
    if cancellation is not None:
        raise cancellation


@router.get("/state")
async def get_state(request: Request) -> dict:
    app_state = request.app.state
    return public_view(
        app_state.queue_state, app_state.stream_id, app_state.sessions.staffed_counters()
    )


class IssueRequest(BaseModel):
    request_id: UUID
    day: int
    stream_id: str


class LegacyIssueRequest(BaseModel):
    request_id: None = None


@router.post("/number/issue", dependencies=[Depends(_require_number_session)])
async def issue(request: Request, payload: IssueRequest | LegacyIssueRequest | None = None) -> dict:
    app_state = request.app.state
    async with app_state.lock:
        await _require_number_session(request)
        current = app_state.queue_state
        stream_id = app_state.stream_id
        request_id = None
        if isinstance(payload, IssueRequest):
            _check_ticket_day(current, payload.day)
            request_id = str(payload.request_id)
            previous = current.issue_requests.get(request_id)
            if previous is not None:
                return {**ticket_view(previous), "day": current.day, "stream_id": stream_id}
            if payload.stream_id != stream_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The queue restarted. Check the queue before taking another number.",
                )

        state = current.model_copy(deep=True)
        ticket = issue_number(state)
        if request_id is not None:
            state.issue_requests[request_id] = ticket.model_copy()
        await _persist_and_broadcast(request, state)
    return {**ticket_view(ticket), "day": state.day, "stream_id": stream_id}


class TicketNumberRequest(BaseModel):
    number: int
    day: int


class ReorderRequest(TicketNumberRequest):
    direction: str


class CounterPinsRequest(BaseModel):
    counter_pins: list[str] = Field(min_length=1, max_length=20)
    counter_count: int | None = None


def _check_ticket_day(state: AppState, day: int) -> None:
    if day != state.day:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The queue day changed. Refresh and try again.",
        )


@router.post("/admin/new-day", dependencies=[Depends(_require_admin_session)])
async def new_day_route(request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        start_new_day(state)
        await _persist_and_broadcast(request, state)
    return {"day": state.day}


@router.post("/admin/skip", dependencies=[Depends(_require_admin_session)])
async def skip_route(payload: TicketNumberRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        _check_ticket_day(state, payload.day)
        ticket = skip_ticket(state, payload.number)
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="cannot skip ticket")
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)


@router.post("/admin/requeue", dependencies=[Depends(_require_admin_session)])
async def requeue_route(payload: TicketNumberRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        _check_ticket_day(state, payload.day)
        ticket = requeue_ticket(state, payload.number)
        if ticket is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="cannot requeue ticket"
            )
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)


@router.post("/admin/delete", dependencies=[Depends(_require_admin_session)])
async def delete_route(payload: TicketNumberRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        _check_ticket_day(state, payload.day)
        deleted = delete_ticket(state, payload.number)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ticket not found")
        await _persist_and_broadcast(request, state)
    return {"deleted": True}


@router.post("/admin/reorder", dependencies=[Depends(_require_admin_session)])
async def reorder_route(payload: ReorderRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        _check_ticket_day(state, payload.day)
        moved = reorder_ticket(state, payload.number, payload.direction)
        if not moved:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="cannot reorder ticket"
            )
        await _persist_and_broadcast(request, state)
    return {"reordered": True}


class BulkIssueRequest(BaseModel):
    count: int = Field(ge=1, le=200)


@router.post("/admin/issue-bulk", dependencies=[Depends(_require_admin_session)])
async def issue_bulk_route(payload: BulkIssueRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        tickets = issue_numbers(state, payload.count)
        await _persist_and_broadcast(request, state)
    return {"tickets": [ticket_view(t) for t in tickets]}


@router.post("/admin/counters", dependencies=[Depends(_require_admin_session)])
async def update_counters(payload: CounterPinsRequest, request: Request) -> dict:
    pins = [p.strip() for p in payload.counter_pins]
    async with request.app.state.lock:
        await _require_admin_session(request)
        current = request.app.state.queue_state
        if payload.counter_count not in (None, len(current.settings.counter_pins)):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The counters changed since the form was loaded",
            )
        state = current.model_copy(deep=True)
        existing_pins = state.settings.counter_pins
        # blank entry = keep the current PIN for that counter
        resolved_pins = [
            pin or (existing_pins[i] if i < len(existing_pins) else "")
            for i, pin in enumerate(pins)
        ]
        if any(not p for p in resolved_pins):
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail="new counters need a PIN",
            )
        if any(not is_valid_pin(pin) for pin in resolved_pins):
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail="Counter PINs must be 1 to 8 ASCII digits",
            )
        new_count = len(resolved_pins)
        touches_removed_counter = any(
            t.status in (TicketStatus.CALLED, TicketStatus.SKIPPED)
            and t.counter is not None
            and t.counter > new_count
            for t in state.tickets
        )
        if touches_removed_counter:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="finish, requeue, or delete tickets on the counters being removed first",
            )
        # clear stale counter links so a reused number can't recall_previous a served ticket
        for t in state.tickets:
            if t.status == TicketStatus.SERVED and t.counter is not None and t.counter > new_count:
                t.counter = None
        state.settings.counter_pins = resolved_pins
        changed_counters = tuple(
            i
            for i, old_pin in enumerate(existing_pins, start=1)
            if i > new_count or resolved_pins[i - 1] != old_pin
        )
        await _persist_and_broadcast(request, state, changed_counters)
    return {"counter_count": new_count}


class SoundModeRequest(BaseModel):
    sound_mode: SoundMode


@router.post("/admin/sound-mode", dependencies=[Depends(_require_admin_session)])
async def update_sound_mode(payload: SoundModeRequest, request: Request) -> dict:
    async with request.app.state.lock:
        await _require_admin_session(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        state.settings.sound_mode = payload.sound_mode
        await _persist_and_broadcast(request, state)
    return {"sound_mode": payload.sound_mode.value}


@router.get("/counter/whoami")
async def whoami_route(counter: int = Depends(require_counter)) -> dict:
    return {"counter": counter}


async def _require_configured_counter(request: Request) -> int:
    counter = await require_counter(request)
    if not 1 <= counter <= len(request.app.state.queue_state.settings.counter_pins):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or missing session"
        )
    return counter


@router.post("/counter/call-next", dependencies=[Depends(require_counter)])
async def call_next_route(request: Request) -> dict:
    async with request.app.state.lock:
        counter = await _require_configured_counter(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        if has_active_ticket(state, counter):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="this counter already has an active ticket",
            )
        ticket = call_next(state, counter)
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="no one waiting")
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)


@router.post("/counter/call-again", dependencies=[Depends(require_counter)])
async def call_again_route(request: Request) -> dict:
    async with request.app.state.lock:
        counter = await _require_configured_counter(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        ticket = call_again(state, counter)
        if ticket is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="no active ticket for this counter"
            )
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)


class DoneCurrentRequest(BaseModel):
    number: None = None


@router.post("/counter/done", dependencies=[Depends(require_counter)])
async def done_route(
    request: Request, payload: TicketNumberRequest | DoneCurrentRequest | None = None
) -> dict:
    async with request.app.state.lock:
        counter = await _require_configured_counter(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        if isinstance(payload, TicketNumberRequest):
            _check_ticket_day(state, payload.day)
        ticket = mark_done(state, counter)
        if isinstance(payload, TicketNumberRequest) and (
            ticket is None or ticket.number != payload.number
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="active ticket has changed"
            )
        if ticket is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="no active ticket for this counter"
            )
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)


@router.post("/counter/recall-previous", dependencies=[Depends(require_counter)])
async def recall_previous_route(request: Request) -> dict:
    async with request.app.state.lock:
        counter = await _require_configured_counter(request)
        state = request.app.state.queue_state.model_copy(deep=True)
        ticket = recall_previous(state, counter)
        if ticket is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="nothing to recall")
        await _persist_and_broadcast(request, state)
    return ticket_view(ticket)
