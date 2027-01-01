"""Command-line recorder for adapter HTTP fixtures.

The owner runs this on the PC against the real lab::

    PYTHONPATH=sdk/src python -m aurafarm_sdk.record \\
        --base-url https://lab.example --out adapters/<id>/fixtures/http/<instance> \\
        --paths-file paths.txt --header-env Authorization=PROXMOX_TOKEN

Header values are read only from environment variables, never from the
command line, and are redacted from every written body.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx

from .fixtures import is_sensitive_key, record, redact_text
from .http import AdapterHttpError, HttpConfig, make_client


def _read_headers(pairs: Sequence[str]) -> dict[str, str]:
    """Read header values from the environment variables named by ``pairs``."""
    headers: dict[str, str] = {}
    for pair in pairs:
        name, separator, env_name = pair.partition("=")
        if not separator or not name or not env_name:
            raise ValueError(f"--header-env must be NAME=ENVVAR, got {pair!r}")
        value = os.environ.get(env_name)
        if value is None:
            raise ValueError(f"environment variable {env_name} is not set for header {name!r}")
        headers[name] = value
    return headers


def _read_paths(paths_file: Path, keys: Sequence[str]) -> list[tuple[str, dict[str, str]]]:
    """Parse the paths file into ``(path, params)`` pairs.

    Blank lines and ``#`` comments are skipped. Every query key is checked
    before anything is requested, because a fixture stores its query.
    """
    entries: list[tuple[str, dict[str, str]]] = []
    for line_number, raw in enumerate(paths_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = urlsplit(line)
        path = parts.path or "/"
        if not path.startswith("/"):
            path = f"/{path}"
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        for name, value in params.items():
            pair = f"{name}={value}"
            if is_sensitive_key(name, keys) or redact_text(pair) != pair:
                raise ValueError(
                    f"line {line_number}: query key {name!r} or its value is sensitive; "
                    "fixtures must not store query secrets"
                )
        entries.append((path, params))
    return entries


async def _run(
    cfg: HttpConfig,
    *,
    headers: Mapping[str, str],
    entries: Sequence[tuple[str, dict[str, str]]],
    out_dir: Path,
    keys: Sequence[str],
    transport: httpx.AsyncBaseTransport | None,
) -> int:
    written = 0
    failed = 0
    async with make_client(cfg, headers=headers, transport=transport) as client:
        for path, params in entries:
            try:
                targets = await record(
                    client,
                    [(path, params)],
                    out_dir,
                    keys=keys,
                    values=list(headers.values()),
                )
            except AdapterHttpError as exc:
                failed += 1
                print(f"FAILED {path}: {exc.code.value}: {exc.detail}", file=sys.stderr)
                continue
            for target in targets:
                written += 1
                print(f"wrote {target}")
    print(f"recorded {written} of {written + failed} request(s)")
    return 1 if failed else 0


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Record fixtures for the paths file; return the process exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m aurafarm_sdk.record",
        description="Record read-only HTTP responses as redacted fixtures.",
    )
    parser.add_argument("--base-url", required=True, help="service base URL (https://...)")
    parser.add_argument("--out", required=True, type=Path, help="fixture output directory")
    parser.add_argument("--paths-file", required=True, type=Path, help="one path per line")
    parser.add_argument("--ca-bundle", type=Path, help="PEM CA bundle for a private certificate")
    parser.add_argument(
        "--header-env",
        action="append",
        default=[],
        metavar="NAME=ENVVAR",
        help="header NAME whose value is read from environment variable ENVVAR",
    )
    parser.add_argument(
        "--redact-key",
        action="append",
        default=[],
        metavar="KEY",
        help="extra JSON key whose value is replaced with '<redacted>'",
    )
    args = parser.parse_args(argv)

    try:
        headers = _read_headers(args.header_env)
        entries = _read_paths(args.paths_file, args.redact_key)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    try:
        cfg = HttpConfig(base_url=args.base_url, ca_bundle=args.ca_bundle)
    except ValueError as exc:
        print(f"error: invalid HTTP settings: {exc}", file=sys.stderr)
        return 1

    return asyncio.run(
        _run(
            cfg,
            headers=headers,
            entries=entries,
            out_dir=args.out,
            keys=args.redact_key,
            transport=transport,
        )
    )
