"""Reading syslog messages and finding similar ones."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from aurafarm_hub.logs.parse import SEVERITIES, Message, parse_message
from aurafarm_hub.logs.pattern import pattern_key

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)


def _parse(line: str | bytes) -> Message:
    return parse_message(line.encode() if isinstance(line, str) else line, NOW)


def test_rfc_5424() -> None:
    line = (
        "<165>1 2027-01-01T13:00:00.52+01:00 fw.lan dhcpd 42 ID47 "
        '[ex@1 a="b \\" ] c"][two x="y"] \ufeffLease given'
    )

    assert _parse(line) == Message(3, "Lease given", "2027-01-01T12:00:00+00:00", "fw.lan", "dhcpd")


def test_rfc_5424_without_values() -> None:
    assert _parse("<11>1 - - - - - -") == Message(1, "")
    assert _parse("<11>1 - - - - - - hello") == Message(1, "hello")
    assert _parse('<11>1 - - - - - [a b="c"]').text == '[a b="c"]'


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "<34>Jan  1 11:59:58 pve1 sshd[812]: Accepted key",
            Message(0, "Accepted key", "2027-01-01T11:59:58", "pve1", "sshd"),
        ),
        (
            "<134>Dec 31 23:59:59 filterlog[9]: 5,,,igb0",
            Message(3, "5,,,igb0", "2026-12-31T23:59:59", None, "filterlog"),
        ),
        (
            "<12>2027-01-01T12:00:00.1Z nas smbd: a: b",
            Message(2, "a: b", "2027-01-01T12:00:00+00:00", "nas", "smbd"),
        ),
        (
            "<12>Jan  1 12:00:00 2001:db8::1 app: hi",
            Message(2, "hi", "2027-01-01T12:00:00", "2001:db8::1", "app"),
        ),
        (
            "<12>Jan  1 12:00:00 link is up again",
            Message(2, "link is up again", "2027-01-01T12:00:00"),
        ),
    ],
)
def test_rfc_3164(line: str, expected: Message) -> None:
    assert _parse(line) == expected


def test_a_secret_name_is_not_taken_for_a_program() -> None:
    message = _parse("<12>Jan  1 12:00:00 nas password: hunter2")

    assert (message.app, message.text) == (None, "password: hunter2")
    assert _parse("<12>Jan  1 12:00:00 nas token-service: ready").app == "token-service"


@pytest.mark.parametrize(
    "line",
    [
        "",
        "<",
        "<13>",
        "<999>x",
        "<13>1 yesterday h a p m - x",
        "<13>Foo  1 12:00:00 h a: x",
        "<13>Feb 30 12:00:00 h a: x",
        "<13>1 2027-13-45T99:00:00Z h a p m - x",
        "<13>2 - - - - - - x",
        "plain words",
    ],
)
def test_odd_lines_are_kept_as_text(line: str) -> None:
    message = _parse(line)

    assert SEVERITIES[message.severity] == "info"
    assert message.claimed_at is None
    assert message.text or line in {"", "<13>"}


def test_broken_bytes_do_not_fail() -> None:
    assert _parse(b"<13>caf\xe9 \xff\x00\n").text == "caf\ufffd \ufffd"


def test_similar_lines_share_a_pattern() -> None:
    def same(first: str, second: str) -> bool:
        return pattern_key("a", first) == pattern_key("a", second)

    assert same("took 12 ms from 10.0.0.1:53", "took 7 ms from 192.168.1.20:5353")
    assert same("Took 1.5 s", "took 20 s")
    assert same("mac 00:1a:2b:3c:4d:5e up", "mac aa:bb:cc:dd:ee:ff up")
    assert same("container 3f2a9c1b77de died", "container 99ab01cd23ef died")
    assert same("from fe80::1 ok", "from 2001:db8::42 ok")
    assert not same("disk sda failed", "disk sdb failed")
    assert pattern_key("a", "x") != pattern_key("b", "x")
    # Stored, so it must never change by itself.
    assert pattern_key("sshd", "Accepted 1") == PINNED


PINNED = -4976004175751672984
