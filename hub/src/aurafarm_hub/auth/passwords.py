"""Password hashes with the standard library's scrypt.

See ``docs/architecture/auth-spec.md`` section 3.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets

MIN_LENGTH = 12
MAX_LENGTH = 128

_N, _R, _P = 2**15, 8, 3
_SALT_BYTES = 16
_KEY_BYTES = 32
_MAXMEM = 64 * 1024 * 1024
_PREFIX = f"scrypt${_N}${_R}${_P}$"


def _derive(password: str, salt: bytes) -> bytes:
    # surrogatepass: JSON can carry lone surrogates, and any text must cost one hash.
    secret = password.encode("utf-8", "surrogatepass")
    return hashlib.scrypt(secret, salt=salt, n=_N, r=_R, p=_P, maxmem=_MAXMEM, dklen=_KEY_BYTES)


def _encode(salt: bytes, key: bytes) -> str:
    return _PREFIX + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def _decode(stored: str) -> tuple[bytes, bytes] | None:
    """The salt and key of a stored hash, or ``None`` unless it has exactly our form."""
    if not stored.startswith(_PREFIX):
        return None
    parts = stored[len(_PREFIX) :].split("$")
    if len(parts) != 2:
        return None
    try:
        salt, key = (base64.b64decode(part, validate=True) for part in parts)
    except (binascii.Error, ValueError):
        return None
    if len(salt) != _SALT_BYTES or len(key) != _KEY_BYTES:
        return None
    return salt, key


#: Checked for unknown and disabled names, so they cost as much as a real one.
DUMMY_HASH = _encode(bytes(_SALT_BYTES), bytes(_KEY_BYTES))


def check_length(password: str) -> None:
    """Raise ``ValueError`` (without the password) unless the length is allowed."""
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"a password needs {MIN_LENGTH} to {MAX_LENGTH} characters")


def hash_password(password: str) -> str:
    """Hash a new password. The length rule is here, so no way of setting one skips it."""
    check_length(password)
    salt = secrets.token_bytes(_SALT_BYTES)
    return _encode(salt, _derive(password, salt))


def is_hash(stored: str) -> bool:
    """Whether ``stored`` is a hash :func:`verify_password` can check."""
    return _decode(stored) is not None


def verify_password(password: str, stored: str) -> bool:
    """Whether ``password`` matches ``stored``; false for malformed or foreign hashes."""
    decoded = _decode(stored)
    if decoded is None:
        return False
    salt, key = decoded
    return hmac.compare_digest(_derive(password, salt), key)
