"""Diagnostic probes against targets taken from the inventory.

See ``docs/architecture/hub-api-spec.md`` section 5. Standard library and httpx
only. No probe takes an address from the caller: :func:`resolve_target` builds it
from the inventory. Results carry fixed text, never an exception message or URL.
"""

from __future__ import annotations

import asyncio
import os
import socket
import ssl
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from ipaddress import ip_address
from time import monotonic
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from aurafarm_hub.inventory import Inventory, Service

Kind = Literal["dns", "port", "http", "tls"]
Outcome = Literal["pass", "warn", "fail"]

#: Seconds one check may take in total.
CHECK_SECONDS = 5.0
#: Checks that may run at once.
MAX_CHECKS = 4
#: A port check slower than this many seconds is a warning.
SLOW_SECONDS = 1.0
#: A certificate with fewer days left is a warning.
EXPIRY_WARN_DAYS = 14
_HTTPS_PORTS = frozenset({443, 8006, 8443, 8971})
#: The port of plain http: never a guess for a certificate.
_HTTP_PORT = 80
#: Lookups cannot be cancelled, so a hung resolver may only ever hold these threads.
_LOOKUPS = ThreadPoolExecutor(max_workers=MAX_CHECKS, thread_name_prefix="aurafarm-dns")


class TargetError(ValueError):
    """The inventory has no target for this check; the message is safe to show."""


@dataclass(frozen=True)
class Target:
    """What one check looks at, taken from the inventory."""

    kind: Kind
    port: int | None = None
    #: Host name or address to connect to or resolve.
    address: str = ""
    #: Inventory addresses of the service's host.
    addresses: tuple[str, ...] = ()
    url: str = ""
    server_name: str = ""
    #: Whether clients really use ``server_name``, so that a certificate has to name it.
    must_name: bool = False


def _url_parts(service: Service) -> tuple[str, str, int | None] | None:
    """Return ``(scheme, host name, port)`` of an http(s) ``service.url``."""
    if service.url is None:
        return None
    try:
        parts = urlsplit(service.url)
        name, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not name:
        return None
    return parts.scheme, name, port


def _is_address(text: str) -> bool:
    try:
        ip_address(text)
    except ValueError:
        return False
    return True


def _netloc(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _without_credentials(url: str) -> str:
    """Drop ``user:password@``: a reachability check never needs to send it."""
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl()


def resolve_target(inventory: Inventory, service: Service, kind: Kind, port: int | None) -> Target:
    """Build the target of a ``kind`` check on ``service`` from the inventory."""
    if port is not None and port not in service.ports:
        raise TargetError("the port is not listed for this service")
    host = inventory.host(service.host)
    addresses = tuple(
        str(item.ip) for item in sorted(host.addresses, key=lambda item: item.ip.version)
    )
    url = _url_parts(service)
    address = addresses[0] if addresses else (url[1] if url else "")
    first = service.ports[0] if service.ports else None

    if kind == "dns":
        name = url[1] if url and not _is_address(url[1]) else host.name
        return Target(kind, address=name, addresses=addresses)

    if kind == "port":
        chosen = port if port is not None else first
        if chosen is None or not address:
            raise TargetError("the inventory has no address and port for this service")
        return Target(kind, port=chosen, address=address)

    if kind == "http":
        if url is not None and port is None:
            scheme, _, url_port = url
            default = 443 if scheme == "https" else 80
            return Target(
                kind, port=url_port or default, url=_without_credentials(service.url or "")
            )
        chosen = port if port is not None else first
        if chosen is None or not address:
            raise TargetError("the inventory has no URL or port for this service")
        scheme = "https" if chosen in _HTTPS_PORTS else "http"
        return Target(kind, port=chosen, url=f"{scheme}://{_netloc(address, chosen)}/")

    server_name = url[1] if url else ""
    if url is not None and url[0] == "https" and port is None:
        return Target(
            kind, port=url[2] or 443, address=url[1], server_name=server_name, must_name=True
        )
    if url is not None and port is None:
        raise TargetError("this service uses plain http, so there is no certificate to check")
    chosen = port
    if chosen is None:
        likely = [item for item in service.ports if item != _HTTP_PORT]
        chosen = next((item for item in likely if item in _HTTPS_PORTS), next(iter(likely), first))
    if chosen is None or not address:
        raise TargetError("the inventory has no HTTPS URL or port for this service")
    return Target(kind, port=chosen, address=address, server_name=server_name or address)


async def _resolve(name: str) -> list[str]:
    loop = asyncio.get_running_loop()
    found = await loop.run_in_executor(
        _LOOKUPS, socket.getaddrinfo, name, None, 0, socket.SOCK_STREAM
    )
    return [str(item[4][0]) for item in found]


async def _dns(target: Target) -> tuple[Outcome, str]:
    try:
        answers = set(await _resolve(target.address))
    except (OSError, UnicodeError):
        return "fail", f"No answer for {target.address}"
    if target.addresses and not answers & set(target.addresses):
        return "warn", f"{target.address} resolves, but not to an inventory address"
    return "pass", f"{target.address} resolves ({len(answers)} address(es))"


async def _close(writer: asyncio.StreamWriter) -> None:
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass


async def _port(target: Target) -> tuple[Outcome, str]:
    started = monotonic()
    try:
        _, writer = await asyncio.open_connection(target.address, target.port)
    except ConnectionRefusedError:
        return "fail", "Connection refused"
    except (OSError, UnicodeError):
        return "fail", "Connection failed"
    seconds = monotonic() - started
    await _close(writer)
    if seconds > SLOW_SECONDS:
        return "warn", f"Connected after {seconds:.1f} s"
    return "pass", "Port accepts connections"


async def _http(target: Target) -> tuple[Outcome, str]:
    # Reachability only: the certificate is the tls check's job, so it is not verified here.
    try:
        async with httpx.AsyncClient(
            verify=False, trust_env=False, follow_redirects=False, timeout=CHECK_SECONDS
        ) as client:
            async with client.stream("GET", target.url) as response:
                status = response.status_code
    except httpx.TimeoutException:
        return "fail", "Timed out"
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        return "fail", "Request failed"
    outcome: Outcome = "pass" if 200 <= status < 300 else "fail" if status >= 500 else "warn"
    return outcome, f"HTTP {status}"


def decode_certificate(der: bytes) -> dict[str, Any]:
    """Decode a DER certificate that did not verify, with the standard library."""
    handle, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(handle, "w", encoding="ascii") as file:
            file.write(ssl.DER_cert_to_PEM_cert(der))
        # The only stdlib decoder for an unverified certificate.
        return ssl._ssl._test_decode_cert(path)  # type: ignore[attr-defined]
    finally:
        os.unlink(path)


async def _certificate(target: Target, context: ssl.SSLContext) -> tuple[dict[str, Any], bytes]:
    _, writer = await asyncio.open_connection(
        target.address, target.port, ssl=context, server_hostname=target.server_name
    )
    try:
        tls = writer.get_extra_info("ssl_object")
        return tls.getpeercert() or {}, tls.getpeercert(binary_form=True) or b""
    finally:
        # No graceful close: a server that never answers it must not turn a result into a timeout.
        writer.transport.abort()


async def fetch_certificate(target: Target) -> tuple[dict[str, Any], bool]:
    """Return the server's certificate and whether it verifies."""
    try:
        cert, _ = await _certificate(target, ssl.create_default_context())
        return cert, True
    except ssl.SSLCertVerificationError:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        _, der = await _certificate(target, context)
        return decode_certificate(der), False


def _issuer(cert: dict[str, Any]) -> str:
    names = {key: value for part in cert.get("issuer", ()) for key, value in part}
    text = str(names.get("organizationName") or names.get("commonName") or "unknown")
    # Category C covers control, bidi and zero-width characters that could disguise the text.
    return "".join(c for c in text if unicodedata.category(c)[0] != "C")[:100] or "unknown"


def evaluate_certificate(cert: dict[str, Any], verified: bool, now: float) -> tuple[Outcome, str]:
    """Judge a decoded certificate at ``now`` (seconds since the epoch)."""
    try:
        expires = ssl.cert_time_to_seconds(cert["notAfter"])
    except (KeyError, TypeError, ValueError):
        return "fail", "The certificate could not be read"
    days = int((expires - now) // 86400)
    state = "verifies" if verified else "does not verify"
    when = "Expired" if expires <= now else f"Expires in {days} days"
    detail = f"{when} ({cert['notAfter']}), {state}, issuer {_issuer(cert)}"
    if expires <= now:
        return "fail", detail
    if not verified or days < EXPIRY_WARN_DAYS:
        return "warn", detail
    return "pass", detail


def certificate_names(cert: dict[str, Any], name: str) -> bool:
    """Whether the certificate is for ``name``, by the rules of a browser."""
    wanted = name.lower().rstrip(".")
    for kind, value in cert.get("subjectAltName", ()):
        entry = str(value).lower()
        if kind == "IP Address":
            if (
                _is_address(entry)
                and _is_address(wanted)
                and ip_address(entry) == ip_address(wanted)
            ):
                return True
        elif kind == "DNS" and not _is_address(wanted):
            if entry == wanted:
                return True
            # A star stands for exactly one part of the name.
            if entry.startswith("*.") and wanted.partition(".")[2] == entry[2:]:
                return True
    return False


async def _tls(target: Target, now: float) -> tuple[Outcome, str]:
    try:
        cert, verified = await fetch_certificate(target)
    except ConnectionRefusedError:
        return "fail", "Connection refused"
    except (OSError, UnicodeError, ValueError):
        return "fail", "TLS handshake failed"
    outcome, detail = evaluate_certificate(cert, verified, now)
    if target.must_name and not verified and not certificate_names(cert, target.server_name):
        return "fail", f"It is for another name, not for {target.server_name}. {detail}"
    return outcome, detail


async def probe(target: Target, now: float) -> tuple[Outcome, str]:
    """Run the check, bounded by :data:`CHECK_SECONDS`."""
    try:
        async with asyncio.timeout(CHECK_SECONDS):
            if target.kind == "dns":
                return await _dns(target)
            if target.kind == "port":
                return await _port(target)
            if target.kind == "http":
                return await _http(target)
            return await _tls(target, now)
    except TimeoutError:
        return "fail", "Timed out"


_DEMO_DETAILS: dict[str, dict[str, str]] = {
    "dns": {"pass": "Name resolves", "warn": "Slow resolver", "fail": "No answer"},
    "port": {
        "pass": "Port accepts connections",
        "warn": "Connected after 1.8 s",
        "fail": "Connection refused",
    },
    "http": {"pass": "HTTP 200", "warn": "HTTP 301", "fail": "HTTP 502"},
    "tls": {
        "pass": "Expires in 61 days, verifies",
        "warn": "Expires in 9 days, verifies",
        "fail": "Expired, does not verify",
    },
}


def demo_result(kind: Kind, service_id: str, port: int | None) -> tuple[Outcome, str]:
    """A made-up result that is the same every time; nothing leaves the machine."""
    value = 2166136261
    for byte in f"{kind}:{service_id}:{port}".encode():
        value = ((value ^ byte) * 16777619) % 2**32
    roll = value % 40
    outcome: Outcome = "fail" if roll < 5 else "warn" if roll < 13 else "pass"
    return outcome, _DEMO_DETAILS[kind][outcome]
