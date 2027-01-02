"""Cached reading of the adapters' ``activity()`` (``docs/architecture/backups-spec.md``).

One reading costs a service several requests, so it is shared: callers that overlap wait
for the same answer, and an answer, a failure included, is reused for :data:`MAX_AGE`.
Nothing is read while no page asks.
"""

from __future__ import annotations

import asyncio
from time import monotonic

from aurafarm_sdk.activity import Activity
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.manifest import Capability
from aurafarm_sdk.models import ErrorCode

from aurafarm_hub.registry import Registry, ask_each
from aurafarm_hub.secrets import SecretMissingError, SecretUnreadableError

#: Seconds an answer, or a failure, is reused.
MAX_AGE = 60.0
#: Seconds one reading may take. Longer than a health check: it reads logs too.
#: Below ``registry.ASK_SECONDS``, so that the failure is kept like every other answer.
TIMEOUT = 18.0


class ActivityReader:
    """Reads and caches ``activity()`` of every instance that declares it."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry
        self._cache: dict[str, tuple[float, Activity | ErrorCode]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def read_all(self) -> dict[str, Activity | ErrorCode]:
        """Return the activity, or the error code, of each such instance, by key."""
        registry = self._registry
        return await ask_each(
            self._read,
            sorted(k for k in registry.instances if registry.supports(k, Capability.ACTIVITY)),
            lambda: ErrorCode.TIMEOUT,
        )

    async def _read(self, key: str) -> Activity | ErrorCode:
        async with self._locks.setdefault(key, asyncio.Lock()):
            cached = self._cache.get(key)
            if cached is None or monotonic() - cached[0] >= MAX_AGE:
                answer = await self._ask(key)
                cached = (monotonic(), answer)
                self._cache[key] = cached
            return cached[1]

    async def _ask(self, key: str) -> Activity | ErrorCode:
        try:
            adapter = self._registry.instances[key]
            return await asyncio.wait_for(adapter.activity(), timeout=TIMEOUT)  # type: ignore[attr-defined]
        except TimeoutError:
            return ErrorCode.TIMEOUT
        except AdapterHttpError as exc:
            return exc.code
        except (SecretMissingError, SecretUnreadableError, PermissionError):
            return ErrorCode.AUTH_FAILED
        except Exception:
            return ErrorCode.UNREACHABLE
