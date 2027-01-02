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
from dataclasses import dataclass

#: Failures are forgotten after this many seconds.
WINDOW = 15 * 60.0
PAIR_LIMIT = 5
ADDRESS_LIMIT = 20
#: Most (name, address) pairs, and most addresses, remembered at once.
MAX_KEPT = 1000

#: Each hash check needs 32 MB and a processor core.
HASH_SLOTS = 2
HASH_WAIT = 2.0
HASH_WAITERS = 8
#: The lane of known clients: one more check at once, so a flood cannot keep them out.
KNOWN_SLOTS = 1
KNOWN_WAITERS = 2
#: A client is known for this many seconds after its last correct password.
KNOWN_AGE = 30 * 24 * 3600.0


class Refused(Exception):
    """No password check now; ``retry_after`` is in whole seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("no password check now")
        self.retry_after = max(1, math.ceil(retry_after))


class TooManyTries(Refused):
    """Too many failures in the window."""


class Busy(Refused):
    """Nothing is wrong with the caller: other checks have to finish first."""


@dataclass(eq=False)
class Try:
    """One counted try: ``pending`` until its check ends, then a failure or taken back."""

    name: str
    address: str
    at: float
    pending: bool = True


class _Counter:
    """The counted tries per key; the key used longest ago is dropped first."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._tries: OrderedDict[Hashable, deque[Try]] = OrderedDict()

    def check(self, key: Hashable, now: float) -> None:
        """Raise when ``key`` has no try left."""
        tries = self._tries.get(key)
        if tries is None:
            return
        while tries and tries[0].at <= now - WINDOW:
            tries.popleft()
        if not tries:
            del self._tries[key]
        elif len(tries) >= self._limit:
            if any(item.pending for item in tries):
                # Those may still turn out right, so this is no reason to wait for the window.
                raise Busy(HASH_WAIT)
            raise TooManyTries(tries[0].at + WINDOW - now)

    def add(self, key: Hashable, item: Try) -> None:
        self._tries.setdefault(key, deque()).append(item)
        self._tries.move_to_end(key)
        if len(self._tries) > MAX_KEPT:
            self._tries.popitem(last=False)

    def take_back(self, key: Hashable, item: Try) -> None:
        tries = self._tries.get(key)
        if tries is not None and item in tries:
            tries.remove(item)
            if not tries:
                del self._tries[key]

    def __len__(self) -> int:
        return len(self._tries)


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
        self._known: OrderedDict[str, float] = OrderedDict()
        self.known_slots = HashSlots(KNOWN_SLOTS, waiters=KNOWN_WAITERS)

    def begin(self, name: str, address: str) -> Try:
        """Count a try, or raise :class:`Refused` without counting it."""
        with self._lock:
            now = self._clock()
            refusals: list[Refused] = []
            for counter, key in ((self._pairs, (name, address)), (self._addresses, address)):
                try:
                    counter.check(key, now)
                except Refused as refusal:
                    refusals.append(refusal)
            if refusals:
                raise max(refusals, key=lambda refusal: refusal.retry_after)
            item = Try(name, address, now)
            self._pairs.add((name, address), item)
            self._addresses.add(address, item)
        return item

    def remember(self, address: str) -> None:
        """Make an address known, after a correct password and for no other reason."""
        with self._lock:
            self._known[address] = self._clock()
            self._known.move_to_end(address)
            if len(self._known) > MAX_KEPT:
                self._known.popitem(last=False)

    def knows(self, address: str) -> bool:
        """Whether a correct password came from ``address`` within :data:`KNOWN_AGE`."""
        with self._lock:
            since = self._known.get(address)
            if since is not None and self._clock() - since >= KNOWN_AGE:
                del self._known[address]
                return False
            return since is not None

    def failed(self, item: Try) -> None:
        """Keep a try as a failure."""
        with self._lock:
            item.pending = False

    def take_back(self, item: Try) -> None:
        """Forget a try that succeeded or never got to its password check."""
        with self._lock:
            self._pairs.take_back((item.name, item.address), item)
            self._addresses.take_back(item.address, item)


class HashSlots:
    """Lets only a few scrypt runs happen at once, and only a few callers wait for one.

    A waiting caller holds one of the threads every route runs in, so a flood of logins
    must be turned away at once instead of queueing.
    """

    def __init__(
        self, slots: int = HASH_SLOTS, wait: float = HASH_WAIT, waiters: int = HASH_WAITERS
    ) -> None:
        self._slots = threading.BoundedSemaphore(slots)
        self._waiting = threading.BoundedSemaphore(waiters)
        self._wait = wait

    @contextmanager
    def take(self) -> Iterator[None]:
        """Hold a slot; :class:`Busy` when none gets free in time or too many wait."""
        if not self._slots.acquire(blocking=False):
            if not self._waiting.acquire(blocking=False):
                raise Busy(HASH_WAIT)
            try:
                if not self._slots.acquire(timeout=self._wait):
                    raise Busy(HASH_WAIT)
            finally:
                self._waiting.release()
        try:
            yield
        finally:
            self._slots.release()
