"""The adapter registry: one adapter object per configured instance.

The instances file (``<inventory_dir>/instances.yaml``) names each adapter
folder and its configuration. Every adapter folder is loaded once through
``aurafarm_sdk.loader.load_adapter``; each instance entry then becomes one
adapter object, keyed ``<adapter>:<instance>``.

``health`` is called through this registry so a slow or broken adapter cannot
stall the dashboard: results are cached for ``max_age`` seconds and a single
call is bounded by a hub-side timeout. See
``docs/architecture/hub-foundation-spec.md`` section 5.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import re
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from types import MappingProxyType
from typing import Any, Protocol

import yaml
from aurafarm_sdk.adapter import Adapter
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.ids import SLUG_PATTERN, parse_id
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import Capability, Manifest
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus, Metric
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from aurafarm_hub.config import Settings
from aurafarm_hub.secrets import (
    ChainProvider,
    EnvProvider,
    FileProvider,
    ScopedSecrets,
    SecretMissingError,
    SecretProvider,
    SecretUnreadableError,
    redact,
)
from aurafarm_hub.store import Store

#: Name of the instances file inside the inventory directory.
INSTANCES_FILE = "instances.yaml"

_SLUG_RE = re.compile(SLUG_PATTERN)

_logger = logging.getLogger(__name__)

#: A secret that cannot be read. Not ``LookupError``: that is also an adapter's own bug.
_SECRET_ERRORS = (SecretMissingError, SecretUnreadableError, PermissionError)

#: Seconds a ``metrics()`` result, or failure, is reused.
METRICS_MAX_AGE = 15.0
#: Seconds a ``discover()`` answer is reused: it is the largest question a service gets.
DISCOVERY_MAX_AGE = 300.0
#: The same for a failure, so that a repaired service is not called broken for long.
DISCOVERY_ERROR_MAX_AGE = 30.0
#: Seconds all adapters together get to close their clients at shutdown.
CLOSE_SECONDS = 2.0
#: Seconds the state of one machine or camera counts as known; longer with a slow poller.
ENTITY_MAX_AGE = 180.0
#: Instances one API request asks at the same time.
MAX_ASKED = 4
#: Seconds one API request waits for all its instances; the UI gives up after 30.
ASK_SECONDS = 20.0
#: CPU samples kept per host, in memory only.
CPU_HISTORY = 24


class RegistryError(ValueError):
    """The instances file is missing, malformed or inconsistent."""


class DiscoveryError(RuntimeError):
    """``Registry.discover`` failed for one instance.

    ``reason`` is the contract error code; ``detail`` is the short safe detail of
    an ``AdapterHttpError``, else the exception class name only (never the
    message, which may contain secrets).
    """

    def __init__(self, reason: ErrorCode, detail: str | None = None) -> None:
        super().__init__(reason.value if detail is None else f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail


class MetricsError(RuntimeError):
    """``Registry.metrics`` failed for one instance; only the error code is kept."""

    def __init__(self, reason: ErrorCode) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass
class Discovered:
    """What one instance answered to ``discover()``, and when it was asked."""

    checked_at: datetime
    result: list[Entity] | DiscoveryError
    #: Whether the entities are in the store; the caller that saves them sets it.
    saved: bool = False


class EventSink(Protocol):
    """Hears what changes; it must not raise and must not wait."""

    def health_changed(self, key: str, health: Health) -> None:
        """The status or reason of ``key`` is another one than before."""

    def adapter_result(self, key: str, task: str, reason: ErrorCode | None) -> None:
        """``task`` of ``key`` began to fail, fails differently, or works again (``None``)."""


class Instance(BaseModel):
    """One configured adapter instance from ``instances.yaml``."""

    model_config = ConfigDict(extra="forbid")

    adapter: str
    instance: str
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("adapter", "instance")
    @classmethod
    def _validate_slug(cls, value: str) -> str:
        if not _SLUG_RE.fullmatch(value):
            raise ValueError(f"must match {SLUG_PATTERN}")
        return value


class _TrackingProvider:
    """Wrap a provider and remember every value it returns, for redaction."""

    def __init__(self, provider: SecretProvider) -> None:
        self._provider = provider
        self.values: set[str] = set()

    def get(self, name: str) -> str | None:
        value = self._provider.get(name)
        if value is not None:
            self.values.add(value)
        return value


async def ask_each[T](
    ask: Callable[[str], Awaitable[T]], keys: Iterable[str], late: Callable[[], T]
) -> dict[str, T]:
    """Return ``ask(key)`` for each distinct key, :data:`MAX_ASKED` at the same time.

    A key without an answer after :data:`ASK_SECONDS` is given up and gets ``late()``.
    """
    slots = asyncio.Semaphore(MAX_ASKED)

    async def limited(key: str) -> T:
        async with slots:
            return await ask(key)

    distinct = list(dict.fromkeys(keys))
    if not distinct:
        return {}
    tasks = {key: asyncio.create_task(limited(key)) for key in distinct}
    try:
        done, _ = await asyncio.wait(tasks.values(), timeout=ASK_SECONDS)
        return {
            key: task.result() if task in done and not task.cancelled() else late()
            for key, task in tasks.items()
        }
    finally:
        for task in tasks.values():
            task.cancel()


def timed_out() -> Health:
    """The health of an instance that did not answer in time."""
    return Health(status=HealthStatus.DOWN, reason=ErrorCode.TIMEOUT, checked_at=datetime.now(UTC))


def _list_of[T](kind: type[T], answer: object) -> list[T]:
    """Return an adapter's answer if it is what the contract says, so a bad one fails alone."""
    if not isinstance(answer, list) or not all(isinstance(item, kind) for item in answer):
        raise TypeError(f"the adapter did not return a list of {kind.__name__}")
    return answer


async def _close(close: Callable[[], Any]) -> None:
    """Call an adapter's ``aclose``, also a plain function, inside the caller's task."""
    result = close()
    if inspect.isawaitable(result):
        await result


def instance_key(adapter: str, instance: str) -> str:
    """Return the registry key of the adapter instance ``adapter``/``instance``."""
    return f"{adapter}:{instance}"


def load_instances(path: Path) -> list[Instance]:
    """Read and validate ``path`` (a top-level list) as adapter instances."""
    path = Path(path)
    if not path.is_file():
        raise RegistryError(f"{path.name}: file not found in {path.parent}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RegistryError(f"{path.name}: cannot read file: {exc}") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RegistryError(f"{path.name}: invalid YAML: {exc}") from None
    if data is None:
        return []
    if not isinstance(data, list):
        raise RegistryError(f"{path.name}: expected a top-level list of instances")
    instances: list[Instance] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise RegistryError(f"{path.name}: instance at index {index}: expected a mapping")
        name = item.get("instance")
        label = f"instance {name!r}" if isinstance(name, str) else f"instance at index {index}"
        try:
            instances.append(Instance.model_validate(item))
        except ValidationError as exc:
            error = exc.errors()[0]
            field = ".".join(str(part) for part in error.get("loc", ())) or "(root)"
            raise RegistryError(f"{path.name}: {label}: {field}: {error['msg']}") from None
    return instances


class Registry:
    """Holds the adapter objects and serves their health with a cache and timeout."""

    def __init__(
        self,
        settings: Settings,
        *,
        max_age: float = 30.0,
        timeout: float = 5.0,
    ) -> None:
        self._settings = settings
        self._max_age = max_age
        self._timeout = timeout
        self._adapters: dict[str, Adapter] = {}
        self._manifests: dict[str, Manifest] = {}
        self._health_cache: dict[str, tuple[float, Health]] = {}
        self._health_locks: dict[str, asyncio.Lock] = {}
        self._health_checks: dict[str, int] = {}
        self._metrics_cache: dict[str, tuple[float, list[Metric] | ErrorCode]] = {}
        self._metrics_locks: dict[str, asyncio.Lock] = {}
        self._discovery_cache: dict[str, tuple[float, Discovered]] = {}
        self._discovery_locks: dict[str, asyncio.Lock] = {}
        self._cpu_history: dict[str, deque[float]] = {}
        self._store: Store | None = None
        self._tracked: set[str] = set()
        self._events: EventSink | None = None
        self._last_results: dict[tuple[str, str], ErrorCode | None] = {}
        self._secret_values = _TrackingProvider(
            ChainProvider([EnvProvider(), FileProvider(settings.secrets_dir)])
        )
        self._load(settings)

    @property
    def instances(self) -> Mapping[str, Adapter]:
        """Read-only view of the adapter objects, keyed ``<adapter>:<instance>``."""
        return MappingProxyType(self._adapters)

    def redact(self, text: str) -> str:
        """Hide every secret value the hub has read from ``text``."""
        # A copy, because the log thread calls this while an adapter may read a new secret.
        return redact(text, tuple(self._secret_values.values))

    def attach_store(self, store: Store, events: EventSink | None = None) -> None:
        """Record every fresh health check in ``store`` and tell ``events`` what changed."""
        self._store = store
        self._events = events

    def detach_store(self) -> None:
        """Stop recording health checks (the lifespan calls this before ``close``)."""
        self._store = None
        self._events = None

    def _note_result(self, key: str, task: str, reason: ErrorCode | None) -> None:
        """Tell the log when ``task`` starts to fail, fails differently, or works again."""
        before = self._last_results.get((key, task))
        self._last_results[key, task] = reason
        if reason != before and self._events is not None:
            self._events.adapter_result(key, task, reason)

    async def aclose(self) -> None:
        """Close every adapter that has ``aclose()``, all within :data:`CLOSE_SECONDS`.

        An adapter that raises or hangs is logged by key and never keeps the
        others open.
        """
        tasks = {
            asyncio.create_task(_close(close)): key
            for key, adapter in self._adapters.items()
            if (close := getattr(adapter, "aclose", None)) is not None
        }
        if not tasks:
            return
        done, hanging = await asyncio.wait(tasks, timeout=CLOSE_SECONDS)
        for task in hanging:
            task.cancel()
            _logger.warning("%s did not close in time", tasks[task])
        for task in done:
            error = None if task.cancelled() else task.exception()
            if error is not None:
                _logger.warning("%s failed to close: %s", tasks[task], type(error).__name__)

    def _load(self, settings: Settings) -> None:
        """Load every adapter folder once, then create one object per instance."""
        instances = load_instances(settings.inventory_dir / INSTANCES_FILE)
        classes: dict[str, tuple[Manifest, type]] = {}
        for item in instances:
            key = instance_key(item.adapter, item.instance)
            if key in self._adapters:
                raise RegistryError(f"{INSTANCES_FILE}: duplicate instance {key!r}")
            if item.adapter not in classes:
                classes[item.adapter] = load_adapter(settings.adapters_dir / item.adapter)
            manifest, adapter_class = classes[item.adapter]
            secrets = ScopedSecrets(
                self._secret_values,
                set(manifest.secrets),
                manifest.id,
                item.instance,
            )
            self._adapters[key] = adapter_class(item.instance, item.config, secrets)
            self._manifests[key] = manifest
            self._warn_about_timeout(key, item.config)

    def _warn_about_timeout(self, key: str, config: Mapping[str, Any]) -> None:
        """Log a configured ``http.timeout`` that the hub's own limit cuts short."""
        block = config.get("http")
        value = block.get("timeout") if isinstance(block, Mapping) else None
        try:
            seconds = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        if seconds > self._timeout:
            _logger.warning(
                "%s: http.timeout of %g s has no effect, the hub stops every call after %g s",
                key,
                seconds,
                self._timeout,
            )

    def _adapter(self, key: str) -> Adapter:
        try:
            return self._adapters[key]
        except KeyError:
            raise KeyError(f"unknown adapter instance {key!r}") from None

    def manifest(self, key: str) -> Manifest:
        """Return the manifest of ``key``; unknown keys raise ``KeyError``."""
        try:
            return self._manifests[key]
        except KeyError:
            raise KeyError(f"unknown adapter instance {key!r}") from None

    def supports(self, key: str, capability: Capability) -> bool:
        """Whether the adapter instance ``key`` declares ``capability``."""
        return capability in self.manifest(key).capabilities

    async def discover(self, key: str) -> list[Entity]:
        """Return the entities ``key`` discovers, within the hub-side timeout.

        Instances whose manifest does not list the ``discover`` capability are
        never asked and yield an empty list. A timeout or any other failure is
        raised as :class:`DiscoveryError` with the same codes as :meth:`metrics`.
        """
        if not self.supports(key, Capability.DISCOVER):
            return []
        adapter = self._adapter(key)
        try:
            entities = await self._discover(adapter)
        except DiscoveryError as exc:
            self._note_result(key, "discovery", exc.reason)
            raise
        self._note_result(key, "discovery", None)
        return entities

    async def _discover(self, adapter: Adapter) -> list[Entity]:
        """Call ``adapter.discover()`` with the hub-side timeout, mapping failures."""
        try:
            found = await asyncio.wait_for(adapter.discover(), timeout=self._timeout)
            return _list_of(Entity, found)
        except TimeoutError as exc:
            raise DiscoveryError(ErrorCode.TIMEOUT) from exc
        except AdapterHttpError as exc:
            raise DiscoveryError(exc.code, exc.detail) from exc
        except _SECRET_ERRORS as exc:
            raise DiscoveryError(ErrorCode.AUTH_FAILED, type(exc).__name__) from exc
        except Exception as exc:
            raise DiscoveryError(ErrorCode.UNREACHABLE, type(exc).__name__) from exc

    async def discovered(self, key: str, *, max_age: float = DISCOVERY_MAX_AGE) -> Discovered:
        """Return what ``key`` discovered, or why it failed, shared by everyone who asks.

        An answer is reused for ``max_age`` seconds, a failure for at most
        :data:`DISCOVERY_ERROR_MAX_AGE`. Calls that overlap share one question.
        """
        async with self._discovery_locks.setdefault(key, asyncio.Lock()):
            cached = self._discovery_cache.get(key)
            if cached is not None:
                failed = isinstance(cached[1].result, DiscoveryError)
                limit = min(max_age, DISCOVERY_ERROR_MAX_AGE) if failed else max_age
                if monotonic() - cached[0] < limit:
                    return cached[1]
            checked_at = datetime.now(UTC)
            result: list[Entity] | DiscoveryError
            try:
                result = await self.discover(key)
            except DiscoveryError as exc:
                result = exc
            found = Discovered(checked_at, result)
            self._discovery_cache[key] = (monotonic(), found)
            return found

    async def metrics(self, key: str, *, refresh: bool = False) -> list[Metric]:
        """Return ``key``'s metrics, cached for :data:`METRICS_MAX_AGE` seconds.

        Instances without the ``metrics`` capability are never asked. A failure
        raises :class:`MetricsError` and is cached like a result, so a page
        refresh does not hammer a broken service. ``refresh=True`` skips the cache.
        """
        if not self.supports(key, Capability.METRICS):
            return []
        adapter = self._adapter(key)
        async with self._metrics_locks.setdefault(key, asyncio.Lock()):
            cached = self._metrics_cache.get(key)
            if refresh or cached is None or monotonic() - cached[0] >= METRICS_MAX_AGE:
                result: list[Metric] | ErrorCode
                try:
                    found = await asyncio.wait_for(adapter.metrics(), timeout=self._timeout)
                    result = _list_of(Metric, found)
                except TimeoutError:
                    result = ErrorCode.TIMEOUT
                except AdapterHttpError as exc:
                    result = exc.code
                except _SECRET_ERRORS:
                    result = ErrorCode.AUTH_FAILED
                except Exception:
                    result = ErrorCode.UNREACHABLE
                cached = (monotonic(), result)
                self._metrics_cache[key] = cached
                self._note_result(key, "metrics", result if isinstance(result, ErrorCode) else None)
        if isinstance(cached[1], ErrorCode):
            raise MetricsError(cached[1])
        return cached[1]

    async def sample_metrics(self, key: str) -> None:
        """Take a fresh reading and add each host's CPU value to its history (the poller)."""
        for metric in await self.metrics(key, refresh=True):
            if (
                metric.name == "cpu_usage"
                and metric.unit == "ratio"
                and metric.entity_id
                and parse_id(metric.entity_id)[2].startswith("node/")
                and math.isfinite(metric.value * 100)
            ):
                history = self._cpu_history.setdefault(metric.entity_id, deque(maxlen=CPU_HISTORY))
                history.append(round(metric.value * 100, 1))

    def cpu_history(self, entity_id: str) -> list[float]:
        """Return the recorded CPU percentages of ``entity_id``, oldest first."""
        return list(self._cpu_history.get(entity_id, ()))

    async def _check(self, adapter: Adapter) -> Health:
        """Call ``adapter.health()`` with the hub-side timeout, mapping failures."""
        try:
            health = await asyncio.wait_for(adapter.health(), timeout=self._timeout)
            if not isinstance(health, Health):
                raise TypeError("the adapter did not return a Health")
            return health
        except TimeoutError:
            return timed_out()
        except Exception as exc:
            return Health(
                status=HealthStatus.DOWN,
                reason=ErrorCode.UNREACHABLE,
                detail=type(exc).__name__,
                checked_at=datetime.now(UTC),
            )

    async def health(self, key: str, *, refresh: bool = False) -> Health:
        """Return the health of ``key``, reusing a cached result within ``max_age``.

        ``refresh=True`` skips the cache, so the poller still checks instances
        even when ``max_age`` is longer than the poll interval. Calls that overlap
        share one check, so a page load never logs in to a service several times
        at once and an older answer never replaces a newer one.
        """
        adapter = self._adapter(key)
        asked = monotonic()
        # The count, not the clock, tells whether a check ended while this call waited.
        seen = self._health_checks.get(key, 0)
        if not refresh:
            cached = self._health_cache.get(key)
            if cached is not None and asked - cached[0] < self._max_age:
                return cached[1]
        async with self._health_locks.setdefault(key, asyncio.Lock()):
            if self._health_checks.get(key, 0) != seen:
                return self._health_cache[key][1]
            health = await self._check(adapter)
            self._health_cache[key] = (monotonic(), health)
            self._health_checks[key] = seen + 1
            self._record_health(key, health)
            return health

    async def entity_healths(self, entities: Iterable[str | None]) -> list[Health | None]:
        """Return the health of the instance owning each entity, in order.

        Each instance is asked once, however many entities it owns. An entity with a
        state of its own (a machine, a camera) gets that one, from what the adapter has
        read already. The answer is ``None`` when that state is not known, for no entity
        and for an instance that is not configured.
        """
        asked = list(entities)
        owners = [
            None if entity is None else instance_key(*parse_id(entity)[:2]) for entity in asked
        ]
        healths = await ask_each(
            self.health, (key for key in owners if key in self._adapters), timed_out
        )
        return [
            None if entity is None or key not in healths else self._own_health(entity, healths[key])
            for entity, key in zip(asked, owners, strict=True)
        ]

    def has_own_health(self, entity: str) -> bool:
        """Whether the adapter can tell this entity's state from the instance's."""
        adapter_id, instance, native = parse_id(entity)
        adapter = self._adapters.get(instance_key(adapter_id, instance))
        return hasattr(adapter, "entity_health") and native != getattr(
            adapter, "instance_entity", None
        )

    def _own_health(self, entity: str, instance: Health) -> Health | None:
        """The entity's state; a broken connection explains more than an old or missing one."""
        if instance.status is HealthStatus.DOWN or not self.has_own_health(entity):
            return instance
        own = self._adapters[instance_key(*parse_id(entity)[:2])].entity_health(entity)
        limit = max(ENTITY_MAX_AGE, 2.5 * self._settings.poll_seconds)
        if own is None or (datetime.now(UTC) - own.checked_at).total_seconds() > limit:
            return None
        return own

    def track(self, entities: Iterable[str | None]) -> None:
        """Name the inventory's entities, so that the poller keeps their history too."""
        self._tracked = {item for item in entities if item is not None}

    def own_state(self) -> frozenset[str]:
        """The tracked entities whose state is told apart from their instance's."""
        return frozenset(item for item in self._tracked if self.has_own_health(item))

    async def record_entities(self, key: str) -> None:
        """Store the state of ``key``'s tracked entities; unknown is no event."""
        mine = [
            item
            for item in sorted(self._tracked)
            if instance_key(*parse_id(item)[:2]) == key and self.has_own_health(item)
        ]
        for entity, health in zip(mine, await self.entity_healths(mine), strict=True):
            if health is not None:
                self._record_health(entity, health)

    def _record_health(self, key: str, health: Health) -> None:
        """Store a fresh check, redacting ``detail`` the same way the API does."""
        store = self._store
        if store is None:
            return
        if health.detail is not None:
            health = health.model_copy(update={"detail": self.redact(health.detail)})
        if store.record_health(key, health) and self._events is not None:
            self._events.health_changed(key, health)
