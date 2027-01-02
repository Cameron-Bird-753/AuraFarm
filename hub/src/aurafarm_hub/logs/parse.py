"""Read one syslog message: RFC 5424, RFC 3164, or plain text.

See ``docs/architecture/logs-spec.md`` sections 3 and 4. Nothing here fails: what cannot be
understood is kept as text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from aurafarm_hub.logs.clean import is_secret_name

#: Severities, worst first; the number that is stored is the index.
SEVERITIES = ("critical", "error", "warning", "info", "debug")
#: The stored number for each of syslog's eight levels.
_LEVELS = (0, 0, 0, 1, 2, 3, 3, 4)
INFO = SEVERITIES.index("info")

_PRIORITY_RE = re.compile(r"<(\d{1,3})>")
_ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)?"
_ISO_RE = re.compile(_ISO)
_BSD = r"[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d(?:\.\d{1,9})?"
_OLD_HEAD_RE = re.compile(rf"({_ISO}|{_BSD})\s+")
#: ``sshd[12]: ``, the program name of RFC 3164.
_TAG_RE = re.compile(r"([^\s:\[\]]{1,100})(?:\[[^\]\s]{0,64}\])?:(?:\s+|$)")
_HOST_RE = re.compile(r"(\S{1,255})\s+")
_STRUCTURED_RE = re.compile(r'(?:\[(?:[^"\]]|"(?:[^"\\]|\\.)*+")*+\])++')
_MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"


@dataclass(frozen=True, slots=True)
class Message:
    """What a syslog message says about itself; only ``text`` is always there."""

    severity: int
    text: str
    claimed_at: str | None = None
    claimed_host: str | None = None
    app: str | None = None


def _iso_time(text: str) -> str | None:
    """``text`` as ISO time: in UTC when it has an offset, else as it is."""
    if _ISO_RE.fullmatch(text) is None:
        return None
    try:
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is not None:
            moment = moment.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return moment.replace(microsecond=0).isoformat()


def _bsd_time(text: str, now: datetime) -> str | None:
    """``Jan  1 12:00:00`` as ISO time without offset, in the year that is nearest to ``now``."""
    position = _MONTHS.find(text[:3])
    if position % 3 != 0:
        return None
    month = position // 3 + 1
    day, hour, minute, second = (int(text[at : at + 2]) for at in (4, 7, 10, 13))
    here = now.replace(tzinfo=None)
    moments: list[datetime] = []
    for year in (now.year - 1, now.year, now.year + 1):
        try:
            moments.append(datetime(year, month, day, hour, minute, second))
        except ValueError:
            continue  # 29 February, or no time at all.
    if not moments:
        return None
    return min(moments, key=lambda moment: abs(moment - here)).isoformat()


def _none_if_nil(text: str) -> str | None:
    return None if text in {"-", ""} else text


def _new_format(severity: int, body: str) -> Message | None:
    """RFC 5424 after the priority, or ``None`` when it is not that."""
    parts = body.split(" ", 6)
    if len(parts) < 7 or parts[0] != "1":
        return None
    _, time, host, app, _, _, rest = parts
    claimed_at = _iso_time(time)
    if claimed_at is None and time != "-":
        return None
    data, text = "", rest
    if rest == "-" or rest.startswith("- "):
        text = rest[2:]
    elif (match := _STRUCTURED_RE.match(rest)) is not None:
        data, text = match[0], rest[match.end() :]
    text = text.strip().removeprefix("\ufeff").strip()
    return Message(severity, text or data, claimed_at, _none_if_nil(host), _none_if_nil(app))


def _old_format(severity: int, body: str, now: datetime) -> Message | None:
    """RFC 3164 after the priority, or ``None`` when it does not begin with a time."""
    head = _OLD_HEAD_RE.match(body)
    if head is None:
        return None
    claimed_at = _iso_time(head[1]) if head[1][0].isdigit() else _bsd_time(head[1], now)
    if claimed_at is None:
        return None
    rest = body[head.end() :]
    host: str | None = None
    tag = _TAG_RE.match(rest)
    if tag is None and (first := _HOST_RE.match(rest)) is not None:
        # Some devices leave the host out, so it is only one when a program name follows.
        tag = _TAG_RE.match(rest, first.end())
        host = None if tag is None else first[1]
    if tag is None:
        return Message(severity, rest, claimed_at)
    if is_secret_name(tag[1]):
        return Message(severity, rest[tag.start() :], claimed_at, host)
    return Message(severity, rest[tag.end() :], claimed_at, host, tag[1])


def parse_message(data: bytes, now: datetime) -> Message:
    """Read one message that arrived at ``now``."""
    text = data.decode("utf-8", "replace").strip("\r\n\x00 ")
    severity = INFO
    match = _PRIORITY_RE.match(text)
    if match is not None and int(match[1]) <= 191:
        severity = _LEVELS[int(match[1]) % 8]
        text = text[match.end() :]
    return (
        _new_format(severity, text) or _old_format(severity, text, now) or Message(severity, text)
    )
