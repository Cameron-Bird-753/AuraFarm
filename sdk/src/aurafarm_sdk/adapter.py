"""The adapter contract every integration implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .models import Health


@runtime_checkable
class Adapter(Protocol):
    """Contract v1 adapter.

    Constructor signature every adapter class follows::

        __init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader)

    ``adapter_id`` and ``instance`` identify the GlobalId namespace this object
    owns. ``health`` is required; the optional async methods ``discover()``,
    ``state(entity_id)``, ``metrics()``, ``checks()`` and ``activity()`` are discovered with
    ``hasattr`` when the manifest declares the matching capability. An
    adapter that keeps a client open has an async ``aclose()``; the hub calls it
    at shutdown. Write actions, backup and restore are not part of v1.
    """

    adapter_id: str
    instance: str

    async def health(self) -> Health:
        """Return the current health of this instance."""
        ...
