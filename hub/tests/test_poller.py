"""Tests for the background health poller."""

from __future__ import annotations

import asyncio
from typing import Any

from aurafarm_hub.poller import Poller


class _FakeRegistry:
    """Registry stand-in that records calls and signals when a count is reached."""

    def __init__(self, keys: list[str], *, failing: set[str] | None = None) -> None:
        self.instances = {key: object() for key in keys}
        self.calls: list[tuple[str, bool]] = []
        self.sampled: list[str] = []
        self._failing = failing or set()
        self._event = asyncio.Event()
        self._target = 0

    def expect(self, count: int) -> None:
        self._target = count
        self._event.clear()
        if len(self.calls) >= count:
            self._event.set()

    async def wait_until(self) -> None:
        await asyncio.wait_for(self._event.wait(), timeout=1)

    async def health(self, key: str, *, refresh: bool = False) -> Any:
        self.calls.append((key, refresh))
        if len(self.calls) >= self._target:
            self._event.set()
        if key in self._failing:
            raise RuntimeError(f"boom for {key}")
        return None

    async def sample_metrics(self, key: str) -> None:
        self.sampled.append(key)

    async def record_entities(self, key: str) -> None:
        pass

    def redact(self, text: str) -> str:
        return text


async def test_poller_checks_every_instance_each_interval() -> None:
    registry = _FakeRegistry(["demo:a", "demo:b", "demo:c"])
    poller = Poller(registry, interval=0.01)
    poller.start()
    try:
        registry.expect(3)
        await registry.wait_until()

        assert {key for key, _ in registry.calls} == set(registry.instances)
        assert all(refresh for _, refresh in registry.calls)
        assert set(registry.sampled) >= {"demo:a", "demo:b"}

        registry.expect(6)
        await registry.wait_until()
        assert len(registry.calls) >= 6
    finally:
        await poller.stop()


async def test_exception_for_one_instance_does_not_stop_the_loop() -> None:
    registry = _FakeRegistry(["demo:a", "demo:b"], failing={"demo:a"})
    poller = Poller(registry, interval=0.01)
    poller.start()
    try:
        registry.expect(4)
        await registry.wait_until()

        checked = {key for key, _ in registry.calls}
        assert checked == set(registry.instances)
        assert len(registry.calls) >= 4
        assert all(refresh for _, refresh in registry.calls)
    finally:
        await poller.stop()


async def test_stop_ends_the_task() -> None:
    registry = _FakeRegistry(["demo:a"])
    poller = Poller(registry, interval=0.01)
    poller.start()
    assert poller.running
    registry.expect(1)
    await registry.wait_until()

    await poller.stop()

    assert poller.running is False
    calls = len(registry.calls)
    await asyncio.sleep(0.03)
    assert len(registry.calls) == calls


class _HangingRegistry(_FakeRegistry):
    """Registry stand-in whose ``hanging`` instances never answer; counts calls in flight."""

    def __init__(self, keys: list[str], hanging: set[str]) -> None:
        super().__init__(keys)
        self._hanging = hanging
        self.active: list[str] = []
        self.most = 0

    async def health(self, key: str, *, refresh: bool = False) -> Any:
        assert key not in self.active
        self.active.append(key)
        self.most = max(self.most, len(self.active))
        try:
            await super().health(key, refresh=refresh)
            await asyncio.sleep(60 if key in self._hanging else 0)
        finally:
            self.active.remove(key)


async def test_hanging_instance_does_not_hold_up_the_others() -> None:
    registry = _HangingRegistry(["demo:a", "demo:b", "demo:c"], {"demo:a"})
    poller = Poller(registry, interval=0.01)
    registry.expect(3)
    poller.start()
    try:
        await registry.wait_until()
        await asyncio.sleep(0.05)

        assert registry.sampled == ["demo:b", "demo:c"]
        assert [key for key, _ in registry.calls] == ["demo:a", "demo:b", "demo:c"]
    finally:
        await poller.stop()
    assert registry.active == []


async def test_at_most_four_instances_are_polled_at_once() -> None:
    keys = [f"demo:{name}" for name in "abcdefg"]
    registry = _HangingRegistry(keys, set(keys))
    poller = Poller(registry, interval=0.01)
    registry.expect(4)
    poller.start()
    try:
        await registry.wait_until()
        await asyncio.sleep(0.05)

        assert registry.most == len(registry.calls) == 4
    finally:
        await poller.stop()
