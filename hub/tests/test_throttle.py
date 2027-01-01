"""Tests for the limits on guessing passwords (auth-spec section 5). The clock is passed in."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from aurafarm_hub.auth import passwords
from aurafarm_hub.auth.passwords import hash_password
from aurafarm_hub.auth.throttle import (
    MAX_KEPT,
    WINDOW,
    Busy,
    HashSlots,
    Throttle,
    TooManyTries,
)
from fastapi.testclient import TestClient

PASSWORD = "made-up password 1"
WRONG = "made-up password 2"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def throttle(clock: Clock) -> Throttle:
    return Throttle(clock)


def _refused(throttle: Throttle, name: str, address: str) -> int:
    """Seconds to wait, or 0 when the try was let through (and failed)."""
    try:
        throttle.failed(throttle.begin(name, address))
    except TooManyTries as error:
        return error.retry_after
    return 0


def test_five_failures_for_a_pair(throttle: Throttle, clock: Clock) -> None:
    for _ in range(5):
        assert _refused(throttle, "ada", "10.0.0.1") == 0
        clock.now += 10

    assert _refused(throttle, "ada", "10.0.0.1") == WINDOW - 50
    assert _refused(throttle, "eve", "10.0.0.1") == 0
    assert _refused(throttle, "ada", "10.0.0.2") == 0
    clock.now += WINDOW - 50 - 0.5
    assert _refused(throttle, "ada", "10.0.0.1") == 1
    clock.now += 0.5
    # The oldest failure left the window, so there is room for exactly one more.
    assert _refused(throttle, "ada", "10.0.0.1") == 0
    assert _refused(throttle, "ada", "10.0.0.1") == 10


def test_twenty_failures_from_an_address(throttle: Throttle, clock: Clock) -> None:
    for number in range(20):
        assert _refused(throttle, f"name-{number}", "10.0.0.1") == 0

    assert _refused(throttle, "fresh", "10.0.0.1") == WINDOW
    assert _refused(throttle, "fresh", "10.0.0.2") == 0
    clock.now += WINDOW
    assert _refused(throttle, "fresh", "10.0.0.1") == 0


def test_a_try_taken_back_does_not_count(throttle: Throttle) -> None:
    for _ in range(30):
        throttle.take_back(throttle.begin("ada", "10.0.0.1"))
    for _ in range(5):
        assert _refused(throttle, "ada", "10.0.0.1") == 0
    assert _refused(throttle, "ada", "10.0.0.1") > 0


def test_tries_in_flight_are_no_reason_to_wait_for_the_window(throttle: Throttle) -> None:
    for _ in range(4):
        throttle.failed(throttle.begin("ada", "10.0.0.1"))
    pending = throttle.begin("ada", "10.0.0.1")
    with pytest.raises(Busy) as busy:
        throttle.begin("ada", "10.0.0.1")
    assert busy.value.retry_after == 2

    throttle.take_back(pending)
    last = throttle.begin("ada", "10.0.0.1")
    throttle.failed(last)
    with pytest.raises(TooManyTries) as limit:
        throttle.begin("ada", "10.0.0.1")
    assert limit.value.retry_after == WINDOW


def test_the_memory_is_bounded(throttle: Throttle) -> None:
    first = throttle.begin("name", "address-0")
    for number in range(1, MAX_KEPT + 50):
        throttle.begin("name", f"address-{number}")

    assert len(throttle._pairs) == len(throttle._addresses) == MAX_KEPT
    throttle.take_back(first)  # Already dropped: nothing happens.


def test_parallel_tries_cannot_pass_the_limit(throttle: Throttle) -> None:
    with ThreadPoolExecutor(16) as pool:
        waits = list(pool.map(lambda _: _refused(throttle, "ada", "10.0.0.1"), range(64)))

    assert waits.count(0) == 5
    assert len(throttle._addresses._tries["10.0.0.1"]) == 5


def test_at_most_two_slots() -> None:
    slots = HashSlots(wait=0.01)
    with slots.take():
        with slots.take():
            with pytest.raises(Busy), slots.take():
                pass
        with slots.take():
            pass


def test_only_a_few_may_wait_for_a_slot() -> None:
    slots = HashSlots(wait=30, waiters=2)
    waiting = []
    with slots.take(), slots.take():
        for _ in range(2):
            thread = threading.Thread(target=lambda: slots.take().__enter__())
            thread.start()
            waiting.append(thread)
        while slots._waiting._value:
            time.sleep(0.001)
        start = time.monotonic()
        with pytest.raises(Busy), slots.take():
            pass
        assert time.monotonic() - start < 5
    for thread in waiting:
        thread.join()


def test_the_defaults_are_those_of_the_spec() -> None:
    slots = HashSlots()

    assert (slots._slots._value, slots._waiting._value, slots._wait) == (2, 8, 2.0)
    assert WINDOW == 900


# --- through the API ------------------------------------------------------


@pytest.fixture
def client(login_client, clock: Clock) -> TestClient:
    client = login_client()
    now = datetime.now(UTC)
    client.app.state.store.create_user("ada", "admin", hash_password(PASSWORD), now)
    client.app.state.throttle = Throttle(clock)
    return client


def _login(client: TestClient, password: str, name: str = "ada"):
    return client.post("/api/auth/login", json={"username": name, "password": password})


def _count_hashes(monkeypatch: pytest.MonkeyPatch, seconds: float = 0) -> list[int]:
    """Replace scrypt; the list holds [runs, running now, most at once]."""
    counts, lock, real = [0, 0, 0], threading.Lock(), passwords._derive

    def derive(password: str, salt: bytes) -> bytes:
        with lock:
            counts[0] += 1
            counts[1] += 1
            counts[2] = max(counts[1:])
        time.sleep(seconds)
        try:
            return real(password, salt)
        finally:
            with lock:
                counts[1] -= 1

    monkeypatch.setattr(passwords, "_derive", derive)
    return counts


def test_login_answers_429_without_a_hash_check(
    client: TestClient, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("ada", "ADA", "Ada", "ada", "ada"):
        assert _login(client, WRONG, name).status_code == 401
    counts = _count_hashes(monkeypatch)

    response = _login(client, PASSWORD)

    assert response.status_code == 429
    assert response.json() == {"detail": "too many failed tries"}
    assert response.headers["retry-after"] == "900"
    assert counts[0] == 0
    clock.now += WINDOW
    assert _login(client, PASSWORD).status_code == 200


def test_an_unknown_name_is_limited_the_same_way(client: TestClient) -> None:
    codes = [_login(client, WRONG, "nobody").status_code for _ in range(6)]

    assert codes == [401] * 5 + [429]


def test_wrong_current_passwords_count_too(client: TestClient) -> None:
    assert _login(client, PASSWORD).status_code == 200
    body = {"current": WRONG, "new": "made-up password 3"}

    codes = [client.post("/api/auth/password", json=body).status_code for _ in range(6)]

    assert codes == [403] * 5 + [429]
    assert client.get("/api/services").status_code == 200
    assert _login(client, PASSWORD).status_code == 429


def test_parallel_logins(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    client.app.state.hash_slots = HashSlots(wait=30)
    counts = _count_hashes(monkeypatch, seconds=0.05)

    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _: _login(client, WRONG).status_code, range(12)))

    assert sorted(codes) == [401] * 5 + [429] * 7
    assert counts[0] == 5
    assert counts[2] == 2


def test_parallel_correct_logins_are_never_told_to_wait_long(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.app.state.hash_slots = HashSlots(wait=30)
    _count_hashes(monkeypatch, seconds=0.05)

    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: _login(client, PASSWORD), range(8)))

    refused = [answer for answer in answers if answer.status_code != 200]
    assert refused
    for answer in refused:
        assert (answer.status_code, answer.json()) == (429, {"detail": "the hub is busy"})
        assert answer.headers["retry-after"] == "2"


@pytest.mark.parametrize(
    ("addresses", "codes"),
    [
        ([f"2001:db8:1:2::{number:x}" for number in range(1, 22)], [401] * 20 + [429]),
        ([f"2001:db8:1:{number:x}::1" for number in range(1, 22)], [401] * 21),
        ([f"::ffff:10.0.0.{number}" for number in range(1, 22)], [401] * 21),
    ],
)
def test_an_ipv6_network_counts_as_one_client(
    login_client, monkeypatch: pytest.MonkeyPatch, addresses: list[str], codes: list[int]
) -> None:
    monkeypatch.setattr("aurafarm_hub.api.password_work.verify_password", lambda *_: False)
    origin = "https://farm.example"
    client = login_client(public_origin=origin)

    def answer(number: int, address: str) -> int:
        client._transport.client = (address, 50000)
        return client.post(
            "/api/auth/login",
            json={"username": f"name-{number}", "password": WRONG},
            headers={"Host": "farm.example", "Origin": origin, "X-Forwarded-For": address},
        ).status_code

    assert [answer(*item) for item in enumerate(addresses)] == codes


def test_a_busy_hub_answers_429_and_does_not_count_the_try(client: TestClient) -> None:
    slots = client.app.state.hash_slots = HashSlots(wait=0.01)
    with slots.take(), slots.take():
        for _ in range(7):
            response = _login(client, WRONG)
            assert response.status_code == 429
            assert response.json() == {"detail": "the hub is busy"}
            assert int(response.headers["retry-after"]) >= 1

    assert _login(client, PASSWORD).status_code == 200
