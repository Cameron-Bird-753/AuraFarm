"""Command line: serve fixture folders on 127.0.0.1, or flip a running server's fault mode."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn

from aurafarm_mocklab.app import FAULT_MODES, create_app

#: The only interface mocklab ever binds. There is no option to change it.
BIND_HOST = "127.0.0.1"

_NAME_RE = re.compile(r"^[a-z0-9_-]+$")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ServeSpec:
    """One server: an adapter instance's fixture folder on a port."""

    adapter: str
    instance: str
    port: int
    fixture_dir: Path


def parse_serve(text: str, adapters_dir: Path | None = None) -> ServeSpec:
    """Parse ``ADAPTER:INSTANCE:PORT``; raise ``ValueError`` with a clear message."""
    parts = text.split(":")
    if len(parts) != 3:
        raise ValueError(f"--serve needs ADAPTER:INSTANCE:PORT, got {text!r}")
    adapter, instance, port_text = parts
    for label, value in (("adapter", adapter), ("instance", instance)):
        if not _NAME_RE.match(value):
            raise ValueError(f"bad {label} name {value!r} (use a-z, 0-9, _ and -)")
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise ValueError(f"port must be 1-65535, got {port_text!r}")
    root = adapters_dir if adapters_dir is not None else _repo_root() / "adapters"
    fixture_dir = root / adapter / "fixtures" / "http" / instance
    if not fixture_dir.is_dir():
        raise ValueError(f"no fixtures at {fixture_dir}")
    return ServeSpec(adapter, instance, int(port_text), fixture_dir)


def parse_fault(text: str) -> tuple[str, str]:
    """Parse ``ADAPTER=MODE``."""
    adapter, sep, mode = text.partition("=")
    if not sep or not adapter:
        raise ValueError(f"--fault needs ADAPTER=MODE, got {text!r}")
    if mode not in FAULT_MODES:
        raise ValueError(f"unknown fault mode {mode!r} (one of {', '.join(FAULT_MODES)})")
    return adapter, mode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aurafarm_mocklab",
        description="Fake lab servers on 127.0.0.1 from recorded fixtures. "
        "Flip a fault with: python -m aurafarm_mocklab fault --port PORT MODE [--ca PEM]",
    )
    parser.add_argument(
        "--serve",
        action="append",
        default=[],
        metavar="ADAPTER:INSTANCE:PORT",
        help="serve adapters/ADAPTER/fixtures/http/INSTANCE on 127.0.0.1:PORT (repeatable)",
    )
    parser.add_argument("--tls-cert", type=Path, help="PEM certificate: serve https")
    parser.add_argument("--tls-key", type=Path, help="PEM private key for --tls-cert")
    parser.add_argument(
        "--fault",
        action="append",
        default=[],
        metavar="ADAPTER=MODE",
        help=f"start the adapter's servers in a fault mode ({', '.join(FAULT_MODES)})",
    )
    return parser


def build_fault_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aurafarm_mocklab fault",
        description="Set the fault mode of a running mocklab server on 127.0.0.1.",
    )
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--ca", type=Path, help="PEM certificate: talk https, trusting it")
    parser.add_argument("mode", choices=FAULT_MODES)
    return parser


def build_configs(
    specs: Sequence[ServeSpec],
    faults: dict[str, str],
    *,
    tls_cert: Path | None = None,
    tls_key: Path | None = None,
) -> list[uvicorn.Config]:
    """One uvicorn config per spec, always bound to ``BIND_HOST``."""
    configs: list[uvicorn.Config] = []
    for spec in specs:
        app = create_app(spec.fixture_dir, now=time.time())
        app.state.fault = faults.get(spec.adapter, "ok")
        configs.append(
            uvicorn.Config(
                app,
                host=BIND_HOST,
                port=spec.port,
                log_level="warning",
                ssl_certfile=str(tls_cert) if tls_cert else None,
                ssl_keyfile=str(tls_key) if tls_key else None,
            )
        )
    return configs


class _Server(uvicorn.Server):
    """A server that leaves signal handling to ``asyncio.run`` (several share one process)."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


async def _serve_all(configs: Sequence[uvicorn.Config]) -> None:
    servers = [_Server(config) for config in configs]
    try:
        await asyncio.gather(*(server.serve() for server in servers))
    finally:
        for server in servers:
            server.should_exit = True


def _fault_command(argv: Sequence[str], transport: httpx.BaseTransport | None) -> int:
    args = build_fault_parser().parse_args(argv)
    if not 1 <= args.port <= 65535:
        print(f"error: port must be 1-65535, got {args.port}", file=sys.stderr)
        return 2
    scheme = "https" if args.ca else "http"
    url = f"{scheme}://{BIND_HOST}:{args.port}/_mocklab/fault"
    verify = str(args.ca) if args.ca else True
    try:
        with httpx.Client(transport=transport, verify=verify, timeout=5.0) as client:
            response = client.put(url, json={"mode": args.mode})
    except httpx.HTTPError as exc:
        print(f"error: could not reach {url}: {exc}", file=sys.stderr)
        return 1
    if response.status_code != 200:
        print(f"error: {url} answered {response.status_code}", file=sys.stderr)
        return 1
    print(f"port {args.port}: fault mode is now {args.mode}")
    return 0


def main(argv: Sequence[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    """Entry point. Returns the exit code."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list[:1] == ["fault"]:
        return _fault_command(args_list[1:], transport)
    parser = build_parser()
    args = parser.parse_args(args_list)
    try:
        if not args.serve:
            raise ValueError("nothing to do: give at least one --serve ADAPTER:INSTANCE:PORT")
        if bool(args.tls_cert) != bool(args.tls_key):
            raise ValueError("--tls-cert and --tls-key go together")
        for path in (args.tls_cert, args.tls_key):
            if path is not None and not path.is_file():
                raise ValueError(f"file not found: {path}")
        specs = [parse_serve(text) for text in args.serve]
        ports = [spec.port for spec in specs]
        if len(set(ports)) != len(ports):
            raise ValueError("two --serve entries use the same port")
        faults = dict(parse_fault(text) for text in args.fault)
        unknown = set(faults) - {spec.adapter for spec in specs}
        if unknown:
            raise ValueError(f"--fault names an adapter that is not served: {sorted(unknown)}")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    configs = build_configs(specs, faults, tls_cert=args.tls_cert, tls_key=args.tls_key)
    scheme = "https" if args.tls_cert else "http"
    for spec in specs:
        print(f"{spec.adapter}:{spec.instance} on {scheme}://{BIND_HOST}:{spec.port}")
    try:
        asyncio.run(_serve_all(configs))
    except KeyboardInterrupt:
        print("stopped")
    return 0
