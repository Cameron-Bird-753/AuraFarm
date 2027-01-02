"""Secret providers: read named secrets from the environment or files.

The hub builds a provider chain and hands each adapter a scoped reader
(``ScopedSecrets``). See ``docs/architecture/hub-foundation-spec.md`` section 6.
Providers never log values and never create files or directories.
"""

from __future__ import annotations

import codecs
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Protocol, runtime_checkable

#: Prefix for secrets kept in the environment.
ENV_PREFIX = "AURAFARM_SECRET_"

#: Names a ``FileProvider`` accepts; anything else (slashes, dots, upper case) is rejected.
SECRET_NAME_PATTERN = r"^[a-z0-9_-]+$"

_SECRET_NAME_RE = re.compile(SECRET_NAME_PATTERN)


@runtime_checkable
class SecretProvider(Protocol):
    """Return the secret value for ``name``, or ``None`` when it is not set."""

    def get(self, name: str) -> str | None:
        """Return the secret value for ``name``."""
        ...


def env_name(name: str) -> str:
    """Return the environment variable that holds the secret ``name``."""
    return ENV_PREFIX + name.upper().replace("-", "_")


class EnvProvider:
    """Read secrets from environment variables named ``AURAFARM_SECRET_<NAME>``."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self._env = os.environ if env is None else env

    def get(self, name: str) -> str | None:
        """Return the environment value of ``name``, or ``None``."""
        return self._env.get(env_name(name))


class SecretUnreadableError(LookupError):
    """A secret file exists but does not hold UTF-8 or UTF-16 text."""


class FileProvider:
    """Read secrets from files named after the secret inside ``directory``."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def get(self, name: str) -> str | None:
        """Return the content of ``<directory>/<name>`` without one trailing newline.

        A byte order mark selects the encoding and is not part of the value:
        Windows PowerShell 5.1 writes UTF-16 with ``>`` and a marked UTF-8 file
        with ``-Encoding utf8``.
        """
        if not _SECRET_NAME_RE.fullmatch(name):
            raise ValueError(f"invalid secret name {name!r}: must match {SECRET_NAME_PATTERN}")
        try:
            data = (self._directory / name).read_bytes()
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            return None
        utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        try:
            text = data.decode("utf-16" if utf16 else "utf-8-sig")
        except UnicodeDecodeError:
            raise SecretUnreadableError(
                f"secret file {name!r} is not UTF-8 or UTF-16 text"
            ) from None
        return text.replace("\r\n", "\n").removesuffix("\n")


class ChainProvider:
    """Return the first value found by the providers, in order."""

    def __init__(self, providers: Iterable[SecretProvider]) -> None:
        self._providers = tuple(providers)

    def get(self, name: str) -> str | None:
        """Return the first provider hit for ``name``, or ``None``."""
        for provider in self._providers:
            value = provider.get(name)
            if value is not None:
                return value
        return None


class SecretAccessError(PermissionError):
    """An adapter asked for a secret its manifest does not name."""


class SecretMissingError(LookupError):
    """An allowed secret is not configured."""


class ScopedSecrets:
    """Secret reader limited to the names one adapter instance's manifest declares.

    Lookups try the instance-scoped name ``<adapter>__<instance>__<name>``
    first, then the plain ``<name>``, so two instances of one adapter can use
    different tokens while a single shared token still works. ``allowed``
    always checks the plain name.
    """

    def __init__(
        self,
        provider: SecretProvider,
        allowed: set[str],
        adapter_id: str,
        instance: str,
    ) -> None:
        self._provider = provider
        self._allowed = frozenset(allowed)
        self._adapter_id = adapter_id
        self._instance = instance

    def _scoped_name(self, name: str) -> str:
        """Return the instance-scoped storage name for the plain secret ``name``."""
        return f"{self._adapter_id}__{self._instance}__{name}"

    def _error_prefix(self) -> str:
        """Name the adapter and instance in an error, never a secret value."""
        return f"adapter {self._adapter_id!r} instance {self._instance!r}"

    def get(self, name: str) -> str:
        """Return the allowed secret ``name``, or raise without naming a value."""
        if name not in self._allowed:
            raise SecretAccessError(
                f"{self._error_prefix()} is not allowed to read secret {name!r}"
            )
        value = self._provider.get(self._scoped_name(name))
        if value is None:
            value = self._provider.get(name)
        if value is None:
            raise SecretMissingError(f"{self._error_prefix()}: secret {name!r} is not configured")
        return value


def redact(text: str, values: Iterable[str]) -> str:
    """Replace every value of 4 or more characters in ``text`` with ``[redacted]``."""
    for value in sorted({item for item in values if len(item) >= 4}, key=len, reverse=True):
        text = text.replace(value, "[redacted]")
    return text
