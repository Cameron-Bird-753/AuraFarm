"""Run the AuraFarm hub: ``python -m aurafarm_hub``, or manage its users: ``... user``."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence

import uvicorn

from aurafarm_hub.app import create_app
from aurafarm_hub.auth import cli
from aurafarm_hub.config import load_settings

#: Hosts that bind to this machine only and need no extra opt-in.
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _allow_remote(env: Mapping[str, str] | None) -> bool:
    source = os.environ if env is None else env
    return source.get("AURAFARM_ALLOW_REMOTE") == "1"


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """Run uvicorn for the hub, or a ``user`` command, and return the process exit code.

    ``argv`` holds the arguments after the program name; ``None`` means none.
    """
    args = cli.parse(argv or [])
    if args.command == "user":
        return cli.run(args, env)
    settings = load_settings(env)
    if settings.host not in LOCAL_HOSTS and not _allow_remote(env):
        print(
            f"refusing to bind to non-local host {settings.host!r}; "
            "set AURAFARM_ALLOW_REMOTE=1 to allow it",
            file=sys.stderr,
        )
        return 2
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
