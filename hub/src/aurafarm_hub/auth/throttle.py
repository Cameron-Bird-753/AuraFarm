"""Limits on guessing passwords, kept in memory.

See ``docs/architecture/auth-spec.md`` section 5.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from typing import NamedTuple

#: Failures are forgotten after this many seconds.
WINDOW = 15 * 60.0
PAIR_LIMIT = 5
ADDRESS_LIMIT = 20
#: Most (name, address) pairs, and most addresses, remembered at once.
MAX_KEPT = 1000

#: Each hash check needs 32 MB and a processor core.
HASH_SLOTS = 2
HASH_WAIT = 2.0


class TooManyTries(Exception):
    """No password check now; ``retry_after`` is in whole seconds."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("too many tries")
        self.retry_after = retry_after


class Try(NamedTuple):
    """One counted try, to take back when it succeeds."""

    pair: tuple[str, str]
    at: float


class _Counter:
    """Times of the counted tries per key; the key used longest ago is dropped first."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._times: OrderedDict[Hashable, deque[float]] = OrderedDict()

    def wait(self, key: Hashable, now: float) -> float:
        """Seconds until ``key`` may try again; 0 when it may now."""
        times = self._times.get(key)
        if times is None:
            return 0.0
        while times and times[0] <= now - WINDOW:
            times.popleft()
        if not times:
            del self._times[key]
            return 0.0
        return times[0] + WINDOW - now if len(times) >= self._limit else 0.0

    def add(self, key: Hashable, now: float) -> None:
        self._times.setdefault(key, deque()).append(now)
        self._times.move_to_end(key)
        if len(self._times) > MAX_KEPT:
            self._times.popitem(last=False)

    def take_back(self, key: Hashable, at: float) -> None:
        times = self._times.get(key)
        if times is not None and at in times:
            times.remove(at)
            if not times:
                del self._times[key]

    def __len__(self) -> int:
        return len(self._times)


class Throttle:
    """Counts failed tries per (name, client address) and per client address.

    A try is counted before its password check and taken back when it succeeds, so tries
    sent in parallel cannot pass the limit.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._pairs = _Counter(PAIR_LIMIT)
        self._addresses = _Counter(ADDRESS_LIMIT)

    def begin(self, name: str, address: str) -> Try:
        """Count a try, or raise :class:`TooManyTries` without counting it."""
        pair = (name, address)
        with self._lock:
            now = self._clock()
            wait = max(self._pairs.wait(pair, now), self._addresses.wait(address, now))
            if wait > 0:
                raise TooManyTries(math.ceil(wait))
            self._pairs.add(pair, now)
            self._addresses.add(address, now)
        return Try(pair, now)

    def take_back(self, done: Try) -> None:
        """Forget a try that succeeded or never got to its password check."""
        with self._lock:
            self._pairs.take_back(done.pair, done.at)
            self._addresses.take_back(done.pair[1], done.at)


class HashSlots:
    """Lets only a few scrypt runs happen at once."""

    def __init__(self, slots: int = HASH_SLOTS, wait: float = HASH_WAIT) -> None:
        self._slots = threading.BoundedSemaphore(slots)
        self._wait = wait

    @contextmanager
    def take(self) -> Iterator[None]:
        """Hold a slot; :class:`TooManyTries` when none gets free in time."""
        if not self._slots.acquire(timeout=self._wait):
            raise TooManyTries(max(1, math.ceil(self._wait)))
        try:
            yield
        finally:
            self._slots.release()
