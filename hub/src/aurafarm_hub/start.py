"""The ``start`` command: check the port, say the address and open the browser."""

from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser

import httpx

from aurafarm_hub.config import Settings

#: Seconds to wait for the hub to answer before the browser is opened.
WAIT_SECONDS = 30.0


def _local_host(settings: Settings) -> str:
    """Where this machine reaches the hub, also when it listens on every address."""
    return {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(settings.host, settings.host)


def address(settings: Settings) -> str:
    """The hub's own address, as a browser on this machine writes it."""
    host = _local_host(settings)
    return f"http://{f'[{host}]' if ':' in host else host}:{settings.port}/"


def _answers(settings: Settings) -> bool:
    try:
        with socket.create_connection((_local_host(settings), settings.port), timeout=0.5):
            return True
    except OSError:
        return False


def _hub_mode(settings: Settings) -> str | None:
    """The mode of the AuraFarm hub that already has the port, or ``None`` for anything else."""
    try:
        with httpx.Client(trust_env=False, timeout=3.0) as client:
            body = client.get(address(settings) + "api/health").json()
    except (httpx.HTTPError, ValueError):
        return None
    if isinstance(body, dict) and "contract" in body and body.get("mode") in ("demo", "live"):
        return body["mode"]
    return None


def _may_bind(settings: Settings) -> bool:
    family = socket.AF_INET6 if ":" in settings.host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        if sys.platform != "win32":
            # As the server does: a port that only waits for old connections to end is free.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((settings.host, settings.port))
        except OSError:
            return False
    return True


def before(settings: Settings, *, open_browser: bool) -> int | None:
    """Return an exit code when the hub cannot or need not start, else ``None``."""
    if _answers(settings):
        mode = _hub_mode(settings)
        if mode is not None:
            print(f"AuraFarm already runs ({mode} mode): {address(settings)}")
            if open_browser:
                webbrowser.open(address(settings))
            return 0
    elif _may_bind(settings):
        return None
    print(
        f"error: port {settings.port} is used by another program, or Windows keeps it.\n"
        "Stop that program, or choose another port: .\\start-aurafarm.ps1 -Port 8471 "
        "(or set AURAFARM_PORT).",
        file=sys.stderr,
    )
    return 3


def announce(settings: Settings, *, open_browser: bool) -> None:
    """Print the address; open the browser from a thread as soon as the hub answers."""
    print(f"AuraFarm ({settings.mode} mode): {address(settings)}   Ctrl+C stops it.", flush=True)
    if open_browser:
        threading.Thread(target=_open_when_up, args=(settings,), daemon=True).start()


def _open_when_up(settings: Settings) -> None:
    end = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < end:
        if _answers(settings):
            webbrowser.open(address(settings))
            return
        time.sleep(0.2)
