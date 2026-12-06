"""Secret access handed to adapters by the hub.

The hub implements this protocol (``aurafarm_hub.secrets``); adapters only read
secrets through it and never touch the provider or the environment directly.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class SecretReader(Protocol):
    """Read a named secret, raising if the adapter is not allowed or it is missing."""

    def get(self, name: str) -> str:
        """Return the secret value for ``name``."""
        ...
