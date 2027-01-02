"""Run the AuraFarm hub: ``python -m aurafarm_hub``; ``setup``, ``start`` and ``user`` beside it."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence

import uvicorn

from aurafarm_hub import start
from aurafarm_hub.app import create_app
from aurafarm_hub.auth import cli
from aurafarm_hub.auth.log import shown_on_stderr
from aurafarm_hub.config import LOOPBACK_NAMES, load_settings, problem_text, with_saved_config
from aurafarm_hub.setup import wizard


def _allow_remote(env: Mapping[str, str] | None) -> bool:
    source = os.environ if env is None else env
    return source.get("AURAFARM_ALLOW_REMOTE") == "1"


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """Run uvicorn for the hub, or another command, and return the process exit code.

    ``argv`` holds the arguments after the program name; ``None`` means none. Only the real
    environment (``env=None``) is completed with the settings file that setup remembered.
    """
    args = cli.parse(argv or [])
    if args.command == "setup":
        return wizard.run(args, env)
    try:
        if env is None:
            env = with_saved_config(os.environ)
        if args.command == "user":
            return cli.run(args, env)
        settings = load_settings(env)
    except ValueError as exc:
        print(f"error: {problem_text(exc)}", file=sys.stderr)
        return 2
    if settings.host not in LOOPBACK_NAMES and not _allow_remote(env):
        print(
            f"refusing to bind to non-local host {settings.host!r}; "
            "set AURAFARM_ALLOW_REMOTE=1 to allow it",
            file=sys.stderr,
        )
        return 2
    if args.command == "start":
        answer = start.before(settings, open_browser=not args.no_browser)
        if answer is not None:
            return answer
    try:
        app = create_app(settings)
    except ValueError as exc:  # the inventory, an adapter's settings or its manifest
        print(f"error: {problem_text(exc)}", file=sys.stderr)
        return 2
    if args.command == "start":
        start.announce(settings, open_browser=not args.no_browser)
    with shown_on_stderr():
        uvicorn.run(app, host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
