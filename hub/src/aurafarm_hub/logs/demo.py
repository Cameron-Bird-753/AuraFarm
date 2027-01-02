"""Made-up lines for demo mode, with the hosts and services of ``inventory/demo``."""

from __future__ import annotations

from datetime import datetime, timedelta

from aurafarm_hub.logs.collector import HubEvent

#: The ``source`` of every made-up line.
SOURCE = "demo"
#: How many lines, and the time between two.
LINES = 78
EVERY = timedelta(minutes=7)

#: (service, host, program, severity, text with the line's number as ``{n}``)
_TEMPLATES = (
    ("dns", "pve1", "unbound", "info", "Resolver cache flushed ({n}12 entries)"),
    ("dns", "pve1", "unbound", "warning", "Upstream 9.9.9.9 answered slowly (4{n} ms)"),
    ("media", "pve2", "mediaserver", "info", "Library scan finished: {n} new items"),
    ("media", "pve2", "mediaserver", "error", "Transcode failed: no free hardware slot"),
    ("media-share", "truenas", "smbd", "info", "SMB session {n} opened by a Users VLAN client"),
    ("storage", "truenas", "zed", "warning", "Pool scratch is DEGRADED: disk sdc has {n} errors"),
    ("storage", "truenas", "zed", "info", "Scrub of pool tank finished with 0 errors"),
    ("docs", "pve2", "wiki", "debug", "GET /health 200 {n} ms"),
    ("docs", "pve2", "wiki", "error", "Database connection reset by peer"),
    ("docs", "pve2", "wiki", "warning", "Sign-in failed: user=robin password=example-{n}"),
    ("home", "homeassistant", "core", "warning", "light.kitchen unavailable for {n} minutes"),
    ("home", "homeassistant", "core", "info", 'Automation "evening lights" ran'),
    ("firewall", "opnsense", "filterlog", "info", "Blocked {n} inbound packets on WAN"),
    ("firewall", "opnsense", "dpinger", "critical", "Gateway WAN_DHCP lost for {n} seconds"),
)


def demo_events(now: datetime) -> list[HubEvent]:
    """The same lines on every start, the newest one minute before ``now``; oldest first."""
    events = []
    for index in range(LINES - 1, -1, -1):
        service, host, app, severity, text = _TEMPLATES[index * 5 % len(_TEMPLATES)]
        events.append(
            HubEvent(
                at=now - timedelta(minutes=1) - index * EVERY,
                severity=severity,
                text=text.replace("{n}", str(index % 23 + 2)),
                host=host,
                service=service,
                source=SOURCE,
                app=app,
            )
        )
    return events
