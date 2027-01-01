"""Checking and hashing passwords for the routes, within the limits of ``auth/throttle.py``."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from ipaddress import ip_address, ip_network

from fastapi import HTTPException, Request

from aurafarm_hub.auth.addresses import client_address
from aurafarm_hub.auth.passwords import hash_password, verify_password
from aurafarm_hub.auth.throttle import Busy, HashSlots, Refused, Throttle, TooManyTries


def client_name(request: Request) -> str:
    """The client's address as text, for the log; ``unknown`` when it is not one."""
    return str(client_address(request) or "unknown")


def _throttle_key(address: str) -> str:
    """What the limits count by: an IPv6 client usually owns its whole /64 network."""
    if ":" not in address:
        return address
    return str(ip_network((int(ip_address(address)), 64), strict=False))


def _has_shown_a_password(request: Request) -> bool:
    """A signed-in user, a client that signed in before, or a program on this machine."""
    address = client_address(request)
    return (
        request.state.user is not None
        or (address is not None and address.is_loopback)
        or request.app.state.throttle.knows(_throttle_key(client_name(request)))
    )


@contextmanager
def _hash_slot(request: Request) -> Iterator[None]:
    """Hold a place for this request's hash; :class:`Busy` when there is none.

    Who has shown a correct password has a lane of their own, because a flood of strangers
    would keep every place in the normal one taken. When that small lane is full, the normal
    one is tried too, so that one busy user does not keep the others out. The limits on
    guessing are the same in both lanes.
    """
    with ExitStack() as held:
        normal: HashSlots = request.app.state.hash_slots
        if _has_shown_a_password(request):
            try:
                held.enter_context(request.app.state.throttle.known_slots.take())
            except Busy:
                held.enter_context(normal.take())
        else:
            held.enter_context(normal.take())
        yield


def _refusal(error: Refused) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="too many failed tries" if isinstance(error, TooManyTries) else "the hub is busy",
        headers={"Retry-After": str(error.retry_after)},
    )


def check_password(request: Request, name: str, password: str, stored: str) -> bool:
    """Whether ``password`` matches ``stored``; 429 after too many wrong ones."""
    throttle: Throttle = request.app.state.throttle
    address = client_address(request)
    key = _throttle_key(client_name(request))
    try:
        attempt = throttle.begin(name.lower(), key)
    except Refused as error:
        raise _refusal(error) from None
    correct = False
    try:
        with _hash_slot(request):
            correct = verify_password(password, stored)
    except Busy as error:
        throttle.take_back(attempt)
        raise _refusal(error) from None
    finally:
        if correct:
            throttle.take_back(attempt)
            if address is not None:
                throttle.remember(key)
        else:
            throttle.failed(attempt)
    return correct


def hash_new_password(request: Request, password: str) -> str:
    """Hash a new password; 429 when no slot gets free."""
    try:
        with _hash_slot(request):
            return hash_password(password)
    except Busy as error:
        raise _refusal(error) from None
