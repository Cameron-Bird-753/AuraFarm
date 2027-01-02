"""The syslog receiver on loopback sockets with ports that the system picks."""

from __future__ import annotations

import errno
import socket
import time
from collections.abc import Callable, Iterator
from ipaddress import ip_address

import pytest
from aurafarm_hub.inventory import Address, Host, Inventory, Service
from aurafarm_hub.logs.networks import parse_allowed
from aurafarm_hub.logs.receiver import (
    MAX_CONNECTIONS,
    MAX_LINE,
    Framer,
    SyslogReceiver,
    bind_problem,
)
from aurafarm_hub.logs.senders import Senders

HERE = "127.0.0.1"


def _inventory() -> Inventory:
    def host(name: str, *addresses: str) -> Host:
        listed = [Address(ip=ip_address(address)) for address in addresses]
        return Host(id=name, name=name.upper(), kind="x", addresses=listed)

    def service(name: str, on: str, *log_names: str) -> Service:
        return Service(
            id=name, name=f"{name} app", host=on, category="x", log_names=list(log_names)
        )

    return Inventory(
        hosts=[host("fw", "10.0.0.1", "2001:db8::1"), host("a", "10.0.0.2"), host("b", "10.0.0.2")],
        services=[
            service("firewall", "fw", "filterlog", "shared"),
            service("vpn", "fw", "shared"),
            service("dns", "a"),
        ],
    )


# --- who may send ----------------------------------------------------------


def test_only_the_inventory_and_the_list_may_send() -> None:
    senders = Senders(_inventory(), parse_allowed("10.0.9.9, 10.1.0.0/16,fd00::/64"))

    for peer in ("10.0.0.1", "::ffff:10.0.0.1", "2001:db8::1", "10.0.9.9", "10.1.2.3", "fd00::5%3"):
        assert senders.may_send(peer), peer
    for peer in ("10.0.0.3", "127.0.0.1", "10.2.0.1", "2001:db8::2", "nonsense", ""):
        assert not senders.may_send(peer), peer


def test_an_ipv4_sender_written_as_ipv6_is_allowed() -> None:
    senders = Senders(Inventory(), parse_allowed("::ffff:10.0.0.9, ::ffff:10.1.0.0/112"))

    assert senders.may_send("10.0.0.9")
    assert senders.may_send("::ffff:10.1.2.3")
    assert not senders.may_send("10.0.0.8")
    with pytest.raises(ValueError, match="everybody"):
        parse_allowed("::ffff:0:0/96")


def test_many_strange_senders_are_not_all_remembered() -> None:
    senders = Senders(_inventory())

    for number in range(5000):
        senders.may_send(f"10.9.{number // 250}.{number % 250}")

    assert len(senders._answers) <= 1024
    assert senders.may_send("10.0.0.1")


@pytest.mark.parametrize("text", ["fw.lan", "10.0.0.1/8", "0.0.0.0/0", "::/0", "1.2.3.4;" * 2])
def test_a_bad_list_is_an_error(text: str) -> None:
    with pytest.raises(ValueError):
        parse_allowed(text)


def test_too_long_a_list_is_an_error() -> None:
    with pytest.raises(ValueError, match="at most 64"):
        parse_allowed(",".join(f"10.0.0.{n}" for n in range(65)))


@pytest.mark.parametrize(
    ("sender", "claimed", "host"),
    [
        ("10.0.0.1", None, "fw"),
        ("10.0.0.1", "b", "fw"),  # the address counts, not what the line says
        ("10.0.0.2", "B", "b"),
        ("10.0.0.2", "a.lan", "a"),
        ("10.0.0.2", "fw", None),
        ("10.0.0.2", None, None),
        ("10.9.9.9", "fw.lan", "fw"),  # a relay
        ("10.9.9.9", "other", None),
    ],
)
def test_the_host_of_a_line(sender: str, claimed: str | None, host: str | None) -> None:
    assert Senders(_inventory()).host_of(ip_address(sender), claimed) == host


@pytest.mark.parametrize(
    ("host", "app", "service"),
    [
        ("fw", "FilterLog", "firewall"),
        ("fw", "vpn", "vpn"),
        ("fw", "vpn app", "vpn"),
        ("fw", "shared", None),
        ("fw", "dns", None),
        ("fw", None, None),
        (None, "dns", None),
        ("a", "dns", "dns"),
    ],
)
def test_the_service_of_a_line(host: str | None, app: str | None, service: str | None) -> None:
    assert Senders(_inventory()).service_of(host, app) == service


# --- TCP framing -----------------------------------------------------------


@pytest.mark.parametrize("step", [1, 3, 10_000])
def test_lines_by_newline_and_by_length(step: int) -> None:
    stream = b"<13>one\n<13>two\r\n9 <13>three8 <13>f\nur12 monkeys\n<13>last\n"
    framer = Framer()

    lines = []
    for start in range(0, len(stream), step):
        lines += framer.feed(stream[start : start + step])

    expected = [b"<13>one", b"<13>two", b"<13>three", b"<13>f\nur", b"12 monkeys", b"<13>last"]
    assert [line.rstrip(b"\r") for line, _ in lines] == expected
    assert not any(cut for _, cut in lines)


@pytest.mark.parametrize("step", [1000, 1 << 20])
def test_long_lines_are_cut_and_the_next_one_is_whole(step: int) -> None:
    long = b"<13>" + b"x" * 20_000
    stream = long + b"\n" + b"%d " % len(long) + long + b"<13>after\n"
    framer = Framer()

    lines = []
    for start in range(0, len(stream), step):
        lines += framer.feed(stream[start : start + step])
        assert len(framer._buffer) <= MAX_LINE + step

    assert lines == [(long[:MAX_LINE], True), (long[:MAX_LINE], True), (b"<13>after", False)]


def test_digits_without_end_are_not_kept_for_ever() -> None:
    framer = Framer()

    lines = framer.feed(b"9" * 50_000)

    assert lines == [(b"9" * MAX_LINE, True)]
    assert len(framer._buffer) == 0


# --- sockets ---------------------------------------------------------------


class _Heard:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, bytes, bool]] = []
        self.refused: list[str] = []

    def deliver(self, source: str, peer: str, data: bytes, cut: bool) -> None:
        self.lines.append((source, peer, data, cut))

    def wait(self, done: Callable[[], bool]) -> None:
        limit = time.monotonic() + 5
        while not done():
            assert time.monotonic() < limit, (self.lines[-3:], self.refused[-3:])
            time.sleep(0.005)


@pytest.fixture
def heard() -> _Heard:
    return _Heard()


def _receiver(heard: _Heard, allowed: str) -> SyslogReceiver:
    senders = Senders(Inventory(), parse_allowed(allowed))
    return SyslogReceiver(HERE, 0, senders, heard.deliver, heard.refused.append)


@pytest.fixture
def receiver(heard: _Heard) -> Iterator[SyslogReceiver]:
    receiver = _receiver(heard, HERE)
    receiver.start()
    yield receiver
    receiver.stop()


def _send(port: int, *datagrams: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        for datagram in datagrams:
            sender.sendto(datagram, (HERE, port))


def test_udp(receiver: SyslogReceiver, heard: _Heard) -> None:
    _send(receiver.udp_port, b"<13>one", b"", b"y" * 9000)

    heard.wait(lambda: len(heard.lines) == 3)
    assert heard.lines[0] == ("syslog-udp", HERE, b"<13>one", False)
    assert heard.lines[2] == ("syslog-udp", HERE, b"y" * MAX_LINE, True)


def test_tcp(receiver: SyslogReceiver, heard: _Heard) -> None:
    with socket.create_connection((HERE, receiver.tcp_port), timeout=5) as sender:
        sender.sendall(b"<13>one\n\n<13>tw")
        heard.wait(lambda: len(heard.lines) == 1)
        sender.sendall(b"o\n<13>no newline")
    heard.wait(lambda: len(heard.lines) == 3)

    assert [line[2] for line in heard.lines] == [b"<13>one", b"<13>two", b"<13>no newline"]
    assert heard.lines[0][:2] == ("syslog-tcp", HERE)
    heard.wait(lambda: not receiver._connections)


def test_senders_outside_the_list_are_refused(heard: _Heard) -> None:
    receiver = _receiver(heard, "10.0.0.1")
    receiver.start()
    try:
        _send(receiver.udp_port, b"<13>one")
        heard.wait(lambda: len(heard.refused) == 1)
        with socket.create_connection((HERE, receiver.tcp_port), timeout=5) as sender:
            try:
                assert sender.recv(1) == b""
            except ConnectionError:
                pass
        heard.wait(lambda: len(heard.refused) == 2)
    finally:
        receiver.stop()

    assert heard.lines == []


def test_a_new_connection_replaces_the_most_silent_one(
    receiver: SyslogReceiver, heard: _Heard
) -> None:
    opened = []
    try:
        for number in range(MAX_CONNECTIONS + 1):
            sender = socket.create_connection((HERE, receiver.tcp_port), timeout=5)
            opened.append(sender)
            sender.sendall(b"%d\n" % number)
            heard.wait(lambda count=number + 1: len(heard.lines) == count)
        assert len(receiver._connections) == MAX_CONNECTIONS
        opened[-1].sendall(b"still here\n")
        heard.wait(lambda: heard.lines[-1][2] == b"still here")
        try:
            assert opened[0].recv(1) == b""
        except ConnectionError:
            pass
    finally:
        for sender in opened:
            sender.close()


def test_reading_is_bounded(receiver: SyslogReceiver, heard: _Heard) -> None:
    """Short lines over TCP come thousands at a time, which must cost a longer pause."""
    with socket.create_connection((HERE, receiver.tcp_port), timeout=5) as sender:
        sender.settimeout(0.2)
        began = time.monotonic()
        try:
            while time.monotonic() - began < 0.5:
                sender.sendall(b"a\n" * 4000)
        except TimeoutError:
            pass
        count, seconds = len(heard.lines), time.monotonic() - began

    # 10,000 a second, and one read of 4,096 lines that may come before its pause.
    assert count <= seconds * 10_000 + 3 * 4096


@pytest.mark.parametrize("allowed", [HERE, "10.0.0.1"])
def test_many_small_rounds_are_bounded_too(
    heard: _Heard, monkeypatch: pytest.MonkeyPatch, allowed: str
) -> None:
    """One datagram per round, accepted or refused, and always another one waiting."""
    receiver = _receiver(heard, allowed)
    read = receiver._read_datagrams
    rounds = []

    def one_more(udp: socket.socket) -> int:
        rounds.append(1)
        cost = read(udp)
        _send(receiver.udp_port, b"next")
        return max(cost, 50)

    monkeypatch.setattr(receiver, "_read_datagrams", one_more)
    receiver.start()
    try:
        began = time.monotonic()
        _send(receiver.udp_port, b"first")
        time.sleep(0.5)
        count, seconds = len(rounds), time.monotonic() - began
    finally:
        receiver.stop()

    assert 2 < count <= (seconds * 10_000 + 200) / 50


def test_blank_lines_over_tcp_do_not_hold_up_udp(receiver: SyslogReceiver, heard: _Heard) -> None:
    senders = [socket.create_connection((HERE, receiver.tcp_port), timeout=5) for _ in range(6)]
    try:
        for sender in senders:
            sender.setblocking(False)
            try:
                while True:
                    sender.send(b"\n" * 65536)
            except BlockingIOError:
                pass
        time.sleep(0.1)
        for number in range(3):
            began = time.monotonic()
            _send(receiver.udp_port, b"%d" % number)
            heard.wait(lambda count=number + 1: len(heard.lines) == count)
            assert time.monotonic() - began < 0.5
    finally:
        for sender in senders:
            sender.close()


def test_a_port_that_is_taken_opens_nothing(heard: _Heard) -> None:
    first = _receiver(heard, HERE)
    first.start()
    try:
        second = SyslogReceiver(
            HERE, first.udp_port, Senders(Inventory()), heard.deliver, heard.refused.append
        )
        with pytest.raises(OSError) as caught:
            second.start()
        assert bind_problem(caught.value) in {
            "another program uses this port",
            "no permission for this port; below 1024 it needs extra rights",
        }
        second.stop()
    finally:
        first.stop()


@pytest.mark.parametrize(
    ("code", "words"),
    [(errno.EADDRINUSE, "another program"), (10049, "does not have"), (1, "cannot be used")],
)
def test_bind_problems_in_plain_words(code: int, words: str) -> None:
    assert words in bind_problem(OSError(code, "raw text"))
