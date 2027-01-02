"""The list of extra syslog senders, as text from the settings."""

from __future__ import annotations

from ipaddress import IPv4Network, IPv6Network, ip_network

Network = IPv4Network | IPv6Network

#: Most entries of ``AURAFARM_SYSLOG_ALLOW``.
MAX_ALLOWED = 64


def parse_allowed(text: str) -> list[Network]:
    """Read ``10.0.0.9, 10.0.20.0/24``; anything else is a ``ValueError``."""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if len(parts) > MAX_ALLOWED:
        raise ValueError(f"at most {MAX_ALLOWED} addresses or networks")
    networks: list[Network] = []
    for part in parts:
        try:
            network = ip_network(part)
        except ValueError:
            raise ValueError(f"{part!r} is not an address or a network") from None
        mapped = network.network_address.ipv4_mapped if isinstance(network, IPv6Network) else None
        if mapped is not None and network.prefixlen >= 96:
            # Senders are compared as IPv4, so the list has to be IPv4 too.
            network = IPv4Network((mapped, network.prefixlen - 96))
        if network.prefixlen == 0:
            raise ValueError(f"{part!r} would let everybody send")
        networks.append(network)
    return networks
