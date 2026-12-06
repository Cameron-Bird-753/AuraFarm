"""Global IDs: ``adapter:instance:native_id``.

The adapter and instance parts are lowercase slugs; the native id is the
service's own identifier and may contain ``:`` and ``/``. Parsing splits on the
first two colons only, so ``proxmox:pve2:vm/105`` and ``demo:pve1:net:eth0``
both work.
"""

from __future__ import annotations

import re

#: Pattern shared by the adapter and instance parts of a GlobalId.
SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{0,62}$"

_SLUG_RE = re.compile(SLUG_PATTERN)

#: A GlobalId is a plain ``str``; the alias documents intent.
GlobalId = str


def _validate_slug(part: str, value: str) -> None:
    """Raise ``ValueError`` naming ``part`` when ``value`` is not a valid slug."""
    if not isinstance(value, str) or not _SLUG_RE.fullmatch(value):
        raise ValueError(f"invalid GlobalId part {part}: {value!r} must match {SLUG_PATTERN}")


def format_id(adapter: str, instance: str, native_id: str) -> str:
    """Format the three parts into a GlobalId.

    ``adapter`` and ``instance`` must be lowercase slugs; ``native_id`` must be
    a non-empty string. Invalid input raises ``ValueError`` naming the bad part.
    """
    _validate_slug("adapter", adapter)
    _validate_slug("instance", instance)
    if not isinstance(native_id, str) or not native_id:
        raise ValueError("invalid GlobalId part native_id: must be a non-empty string")
    return f"{adapter}:{instance}:{native_id}"


def parse_id(value: str) -> tuple[str, str, str]:
    """Split a GlobalId into ``(adapter, instance, native_id)``.

    Splits on the first two colons only, so the native id keeps any further
    colons. Invalid input raises ``ValueError`` naming the bad part.
    """
    if not isinstance(value, str):
        raise ValueError(f"invalid GlobalId: expected a string, got {type(value).__name__}")
    parts = value.split(":", 2)
    if len(parts) != 3:
        raise ValueError(f"invalid GlobalId {value!r}: expected adapter:instance:native_id")
    adapter, instance, native_id = parts
    _validate_slug("adapter", adapter)
    _validate_slug("instance", instance)
    if not native_id:
        raise ValueError(f"invalid GlobalId {value!r}: native_id must not be empty")
    return adapter, instance, native_id
