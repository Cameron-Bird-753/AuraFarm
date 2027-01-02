"""Background health poller: keep checks coming when nobody has the page open.

The lifespan starts one :class:`Poller` when ``poll_seconds`` is greater than
zero. Every interval it asks the registry to refresh each adapter instance (health,
then the CPU history from ``metrics()``), up to :data:`MAX_POLLS` at the same time,
so a hanging service does not hold up the others. A round ends when every instance
is done, so no instance is polled twice at once. A failing instance is logged
(redacted) and never stops the loop.
See ``docs/architecture/hub-store-spec.md`` section 2.
"""

from __future__ import annotations

import asyncio
import logging

from aurafarm_hub.registry import Registry

logger = logging.getLogger(__name__)

#: Instances polled at the same time.
MAX_POLLS = 4


class Poller:
    """Call ``registry.health(key, refresh=True)`` for every instance every interval."""

    def __init__(self, registry: Registry, interval: float) -> None:
        self._registry = registry
        self._interval = interval
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        """Whether the background task is active."""
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Start the background task; starting an active poller does nothing."""
        if self.running:
            return
        self._task = asyncio.create_task(self._run(), name="aurafarm-health-poller")

    async def stop(self) -> None:
        """Cancel the background task and wait for it to finish."""
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        """Check every instance each interval until the task is cancelled."""
        slots = asyncio.Semaphore(MAX_POLLS)
        while True:
            # At once after a start: the states of machines are known from here only.
            await asyncio.gather(*(self._poll(key, slots) for key in self._registry.instances))
            await asyncio.sleep(self._interval)

    async def _poll(self, key: str, slots: asyncio.Semaphore) -> None:
        """Check one instance, then sample its metrics; failures are only logged."""
        async with slots:
            try:
                await self._registry.health(key, refresh=True)
            except Exception as exc:  # one broken instance must not stop the loop
                logger.warning(
                    "health poll failed for %s: %s",
                    key,
                    self._registry.redact(str(exc)),
                )
            try:
                await self._registry.sample_metrics(key)
            except Exception as exc:
                logger.warning(
                    "metrics poll failed for %s: %s",
                    key,
                    self._registry.redact(str(exc)),
                )
            try:
                await self._registry.record_entities(key)
            except Exception as exc:
                logger.warning(
                    "history of the entities of %s failed: %s",
                    key,
                    self._registry.redact(str(exc)),
                )
