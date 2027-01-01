"""Client addresses, in one form per address."""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, ip_address

from fastapi import Request

Address = IPv4Address | IPv6Address


def parse_address(text: str) -> Address | None:
    """An address, with or without brackets and a port; an IPv4 one mapped to IPv6 is IPv4."""
    text = text.strip()
    if text.startswith("["):
        text = text[1:].partition("]")[0]
    elif text.count(":") == 1:
        text = text.partition(":")[0]
    try:
        address = ip_address(text)
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def client_address(request: Request) -> Address | None:
    """Who sent the request: behind a proxy that uvicorn trusts, the proxy's client."""
    return None if request.client is None else parse_address(request.client.host)


def forwarded_addresses(request: Request) -> list[Address | None]:
    """Every entry of ``X-Forwarded-For``; empty without the header."""
    text = ",".join(request.headers.getlist("x-forwarded-for"))
    return [parse_address(part) for part in text.split(",")] if text.strip() else []
