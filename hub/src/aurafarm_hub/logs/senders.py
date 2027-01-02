"""Who may send lines, and which host and service of the inventory a line belongs to."""

from __future__ import annotations

from collections.abc import Sequence

from aurafarm_hub.auth.addresses import Address, parse_address
from aurafarm_hub.inventory import Host, Inventory, Service
from aurafarm_hub.logs.networks import Network

#: Senders whose answer is remembered.
_REMEMBERED = 1024


def sender_address(text: str) -> Address | None:
    """The address of a socket's peer, without an IPv6 zone such as ``%eth0``."""
    return parse_address(text.partition("%")[0])


class Senders:
    """The inventory's hosts by address, and the extra networks that may send."""

    def __init__(self, inventory: Inventory, allowed: Sequence[Network] = ()) -> None:
        self._allowed = tuple(allowed)
        self._by_address: dict[Address, list[Host]] = {}
        self._by_name: dict[str, Host] = {}
        for host in inventory.hosts:
            for address in host.addresses:
                hosts = self._by_address.setdefault(address.ip, [])
                if host not in hosts:
                    hosts.append(host)
        for host in inventory.hosts:
            self._by_name.setdefault(host.name.lower(), host)
        for host in inventory.hosts:  # An id wins over another host's name.
            self._by_name[host.id.lower()] = host
        self._services: dict[str, list[Service]] = {}
        for service in inventory.services:
            self._services.setdefault(service.host, []).append(service)
        self._answers: dict[str, bool] = {}

    def may_send(self, peer: str) -> bool:
        """Whether lines from the address ``peer`` are accepted (called for every packet)."""
        answer = self._answers.get(peer)
        if answer is None:
            address = sender_address(peer)
            answer = address is not None and (
                address in self._by_address or any(address in net for net in self._allowed)
            )
            if len(self._answers) >= _REMEMBERED:
                self._answers.clear()
            self._answers[peer] = answer
        return answer

    def host_of(self, sender: Address | None, claimed: str | None) -> str | None:
        """The inventory host of a line, or ``None`` when it is not certain which."""
        here = self._by_address.get(sender, []) if sender is not None else []
        if len(here) == 1:
            return here[0].id
        named = None
        if claimed is not None:
            # Devices send ``fw`` or ``fw.lan`` for the same host.
            named = self._by_name.get(claimed.lower()) or self._by_name.get(
                claimed.lower().partition(".")[0]
            )
        # A sender outside the inventory is a relay, trusted to name the host.
        return named.id if named is not None and (not here or named in here) else None

    def service_of(self, host: str | None, app: str | None) -> str | None:
        """The one service on ``host`` that logs as ``app``, or ``None``."""
        if host is None or app is None:
            return None
        name = app.lower()
        matches = [
            service.id
            for service in self._services.get(host, [])
            if name in map(str.lower, (service.id, service.name, *service.log_names))
        ]
        return matches[0] if len(matches) == 1 else None
