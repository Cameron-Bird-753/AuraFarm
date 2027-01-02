"""The login log: who did what, from where. Never a password, hash, token or cookie."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger("aurafarm_hub.auth")


def log_event(event: str, user: str | None, address: str, **details: object) -> None:
    """Write one line. ``user`` is ``None`` for a name nobody has: it may be a password."""
    extra = "".join(f" {name}={value}" for name, value in details.items())
    logger.info("%s user=%s from=%s%s", event, user or "(unknown)", address, extra)


@contextmanager
def shown_on_stderr() -> Iterator[None]:
    """Show the log while the hub runs: uvicorn sets up only its own loggers."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
