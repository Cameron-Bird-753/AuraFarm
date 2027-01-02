"""Pydantic models for the YAML inventory.

Layout and limits come from ``docs/architecture/hub-foundation-spec.md`` section
4: VLAN ids are 1..4094, service ports 1..65535, addresses are dual-stack, and a
record's ``entity`` (when set) must be a valid adapter GlobalId.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from typing import Annotated

from aurafarm_sdk.ids import parse_id
from pydantic import BaseModel, ConfigDict, Field, field_validator

#: A TCP/UDP port number: 1..65535.
Port = Annotated[int, Field(ge=1, le=65535)]


def _validate_global_id(value: str | None) -> str | None:
    """Return ``value`` unchanged, after checking it is a valid GlobalId."""
    if value is not None:
        parse_id(value)
    return value


class _InventoryModel(BaseModel):
    """Base model: reject unknown fields so YAML typos fail loudly."""

    model_config = ConfigDict(extra="forbid")


class Address(_InventoryModel):
    """A host address, IPv4 or IPv6, optionally attached to a VLAN."""

    ip: IPv4Address | IPv6Address
    vlan: str | None = None


class Vlan(_InventoryModel):
    """A layer-2 VLAN with its subnets."""

    id: str
    name: str
    vid: int = Field(ge=1, le=4094)
    subnets: list[IPv4Network | IPv6Network] = Field(default_factory=list)


class Host(_InventoryModel):
    """A physical or virtual machine in the lab."""

    id: str
    name: str
    kind: str
    addresses: list[Address] = Field(default_factory=list)
    entity: str | None = None

    @field_validator("entity")
    @classmethod
    def _check_entity(cls, value: str | None) -> str | None:
        return _validate_global_id(value)


class Service(_InventoryModel):
    """A service offered by a host, with its own dependencies."""

    id: str
    name: str
    host: str
    category: str
    url: str | None = None
    ports: list[Port] = Field(default_factory=list)
    entity: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    #: Program names the service logs under, when they are not its id or name.
    log_names: list[str] = Field(default_factory=list)

    @field_validator("entity")
    @classmethod
    def _check_entity(cls, value: str | None) -> str | None:
        return _validate_global_id(value)


class PublicService(_InventoryModel):
    """A service on the public status page, under a name that everybody may read."""

    service: str
    name: str = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not value.isprintable() or value != value.strip():
            raise ValueError("must be one line of text without spaces around it")
        return value


class Inventory(_InventoryModel):
    """The whole inventory: VLANs, hosts and services, and which of those are public."""

    vlans: list[Vlan] = Field(default_factory=list)
    hosts: list[Host] = Field(default_factory=list)
    services: list[Service] = Field(default_factory=list)
    public: list[PublicService] = Field(default_factory=list)

    def host(self, host_id: str) -> Host:
        """Return the host with ``host_id``; raise ``KeyError`` when absent."""
        for host in self.hosts:
            if host.id == host_id:
                return host
        raise KeyError(host_id)

    def service(self, service_id: str) -> Service:
        """Return the service with ``service_id``; raise ``KeyError`` when absent."""
        for service in self.services:
            if service.id == service_id:
                return service
        raise KeyError(service_id)
