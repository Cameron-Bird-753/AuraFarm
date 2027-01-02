"""One number for all lines that differ only in numbers, addresses and ids."""

from __future__ import annotations

import re
from hashlib import blake2b

_VARIABLE_RE = re.compile(
    r"(?<![\w:.-])(?:"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"  # UUID
    r"|(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}"  # IPv6 or MAC address, time of day
    r"|(?:0x)?(?=[a-f]{0,64}\d)[0-9a-f]{6,64}"  # hexadecimal id
    r")(?![\w:-])"
)
_NUMBER_RE = re.compile(r"\d++(?:[.,]\d++)*+")


def pattern_key(app: str | None, text: str) -> int:
    """The same for similar lines of one program, on every run and machine."""
    shape = _NUMBER_RE.sub("#", _VARIABLE_RE.sub("#", text.lower()))
    digest = blake2b(f"{app or ''}\0{shape}".lower().encode("utf-8", "replace"), digest_size=8)
    return int.from_bytes(digest.digest(), "big", signed=True)
