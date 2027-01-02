"""The hub's YAML inventory: models, validating loader and lookups.

The files (``vlans.yaml``, ``hosts.yaml``, ``services.yaml``, and ``status.yaml`` for
what is public) are the single
source of truth for what exists in the lab. See
``docs/architecture/hub-foundation-spec.md`` section 4.
"""

from __future__ import annotations

from .dependencies import dependencies
from .loader import InventoryError, load_inventory
from .models import Address, Host, Inventory, PublicService, Service, Vlan

__all__ = [
    "Address",
    "Host",
    "Inventory",
    "InventoryError",
    "PublicService",
    "Service",
    "Vlan",
    "dependencies",
    "load_inventory",
]
