"""Checking and hashing passwords for the routes, within the limits of ``auth/throttle.py``."""

from __future__ import annotations

from ipaddress import IPv6Address, ip_address, ip_network

from fastapi import HTTPException, Request

from aurafarm_hub.auth.passwords import hash_password, verify_password
from aurafarm_hub.auth.throttle import Busy, HashSlots, Refused, Throttle, TooManyTries


def client_address(request: Request) -> str:
    """The client's address, in one form per address; ``unknown`` when it is not one."""
    try:
        address = ip_address(request.client.host if request.client is not None else "")
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


def _throttle_key(address: str) -> str:
    """What the limits count by: an IPv6 client usually owns its whole /64 network."""
    if ":" not in address:
        return address
    return str(ip_network((int(ip_address(address)), 64), strict=False))


def _refusal(error: Refused) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="too many failed tries" if isinstance(error, TooManyTries) else "the hub is busy",
        headers={"Retry-After": str(error.retry_after)},
    )


def check_password(request: Request, name: str, password: str, stored: str) -> bool:
    """Whether ``password`` matches ``stored``; 429 after too many wrong ones."""
    throttle: Throttle = request.app.state.throttle
    slots: HashSlots = request.app.state.hash_slots
    try:
        attempt = throttle.begin(name.lower(), _throttle_key(client_address(request)))
    except Refused as error:
        raise _refusal(error) from None
    correct = False
    try:
        with slots.take():
            correct = verify_password(password, stored)
    except Busy as error:
        throttle.take_back(attempt)
        raise _refusal(error) from None
    finally:
        if correct:
            throttle.take_back(attempt)
        else:
            throttle.failed(attempt)
    return correct


def hash_new_password(request: Request, password: str) -> str:
    """Hash a new password; 429 when no slot gets free."""
    slots: HashSlots = request.app.state.hash_slots
    try:
        with slots.take():
            return hash_password(password)
    except Busy as error:
        raise _refusal(error) from None
