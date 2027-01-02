"""From a step's target to the services it looks at, taken from the inventory only.

See ``docs/architecture/runbooks-spec.md`` section 3. Nothing here assumes that the
inventory is complete or free of loops: a gap becomes a :class:`Gap`, never a pass.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import urlsplit

from aurafarm_hub.checks import Kind, Target, TargetError, resolve_target
from aurafarm_hub.inventory import Inventory, Service

from .models import Runbook, TargetName

#: Ports of other services on a machine that are tried besides the service's own.
MAX_NEIGHBOURS = 3

_ROLES: dict[str, re.Pattern[str]] = {
    "dns": re.compile(
        r"(?<![a-z0-9])(dns|unbound|pi[- ]?hole|adguard|technitium|coredns|dnsmasq|bind9)"
    ),
    "proxy": re.compile(r"(?<![a-z0-9])(proxy|traefik|nginx|caddy|haproxy)"),
}
_ROLE_NAMES = {"dns": "DNS server", "proxy": "reverse proxy"}


@dataclass(frozen=True)
class Gap:
    """Something the hub cannot check, and why."""

    name: str
    reason: str
    service: str | None = None


@dataclass(frozen=True)
class Probe:
    """One check to run."""

    service: Service
    name: str
    target: Target


@dataclass(frozen=True)
class HostProbe:
    """Ports on one machine; a single answer shows that the machine is up."""

    name: str
    probes: tuple[Probe, ...]


Item = Gap | Probe | HostProbe


def _find(inventory: Inventory, service_id: str) -> Service | None:
    try:
        return inventory.service(service_id)
    except KeyError:
        return None


def dependency_chain(inventory: Inventory, service: Service) -> list[Service | str]:
    """Everything ``service`` needs, each after what it needs itself.

    An id that the inventory does not describe is returned as text. A loop ends where
    it meets a service that was seen before; ``service`` itself is never in the result.
    """
    ordered: list[Service | str] = []
    seen = {service.id}
    stack = [(service, iter(service.depends_on))]
    while stack:
        current, remaining = stack[-1]
        for dependency in remaining:
            if dependency in seen:
                continue
            seen.add(dependency)
            found = _find(inventory, dependency)
            if found is None:
                ordered.append(dependency)
                continue
            stack.append((found, iter(found.depends_on)))
            break
        else:
            stack.pop()
            if stack:
                ordered.append(current)
    return ordered


def dependents(inventory: Inventory, service: Service) -> list[Service]:
    """Everything that needs ``service``, nearest first."""
    ordered: list[Service] = []
    seen = {service.id}
    queue = [service.id]
    for current in queue:
        for item in inventory.services:
            if item.id not in seen and current in item.depends_on:
                seen.add(item.id)
                queue.append(item.id)
                ordered.append(item)
    return ordered


def _has_role(service: Service, role: str) -> bool:
    return _ROLES[role].search(f"{service.id} {service.name}".lower()) is not None


def _number_in_url(service: Service) -> bool:
    try:
        name = urlsplit(service.url or "").hostname
        ip_address(name or "")
    except ValueError:
        return False
    return True


def _probe(inventory: Inventory, service: Service, kind: Kind) -> Gap | Probe:
    """One check on one service, or why there is none."""
    url = (service.url or "").lower()
    reason = None
    if kind == "dns" and _number_in_url(service):
        reason = "the web address in the inventory is a number, so no name is looked up"
    elif kind == "http" and not url.startswith(("http://", "https://")):
        reason = "the inventory has no web address for it"
    elif kind == "tls" and not url.startswith("https://"):
        reason = "the inventory has no https address for it"
    elif kind == "port" and not service.ports:
        reason = "the inventory lists no port for it"
    if reason is None:
        try:
            return Probe(service, service.name, resolve_target(inventory, service, kind, None))
        except TargetError as exc:
            reason = str(exc)
        except KeyError:
            reason = "the inventory does not describe its machine"
    return Gap(service.name, reason, service.id)


def _machine(inventory: Inventory, service: Service) -> Gap | HostProbe:
    try:
        host = inventory.host(service.host)
    except KeyError:
        return Gap(service.host, "the inventory does not describe this machine")
    if not host.addresses:
        # A check would use the name in the web address, which may be the reverse proxy.
        return Gap(host.name, "the inventory has no address for this machine")
    neighbours = [
        item for item in inventory.services if item.host == service.host and item.id != service.id
    ]
    probes: list[Probe] = []
    for item in (service, *neighbours):
        probe = _probe(inventory, item, "port")
        # Two services can share a port; asking twice tells nothing new.
        if isinstance(probe, Probe) and all(
            probe.target.port != other.target.port for other in probes
        ):
            probes.append(probe)
    if not probes:
        return Gap(host.name, "the inventory lists no port on this machine")
    return HostProbe(host.name, tuple(probes[: MAX_NEIGHBOURS + 1]))


def find_targets(
    inventory: Inventory, runbook: Runbook, service: Service, kind: Kind, target: TargetName
) -> list[Item]:
    """What a step looks at for ``service``; never empty."""
    if target == "service":
        return [_probe(inventory, service, kind)]
    if target == "host":
        return [_machine(inventory, service)]
    if target == "dependents":
        needing = dependents(inventory, service)
        if not needing:
            return [Gap(service.name, "the inventory lists nothing that depends on it")]
        return [_probe(inventory, item, kind) for item in needing]

    chain = dependency_chain(inventory, service)
    if target in _ROLES:
        found = [item for item in chain if isinstance(item, Service) and _has_role(item, target)]
        if not found:
            reason = f"the inventory lists no {_ROLE_NAMES[target]} that it depends on"
            return [Gap(service.name, reason)]
        return [_probe(inventory, item, kind) for item in found]

    if not chain:
        return [Gap(service.name, "the inventory lists nothing that it depends on")]
    covered = [step.target for step in runbook.steps if step.target in _ROLES]
    items: list[Item] = []
    for item in chain:
        if isinstance(item, str):
            items.append(Gap(item, "the inventory names it but does not describe it"))
        elif not any(_has_role(item, str(role)) for role in covered):
            items.append(_probe(inventory, item, kind))
    if not items:
        reason = "it depends only on the DNS server or reverse proxy, which have their own step"
        return [Gap(service.name, reason)]
    return items
