"""Try one service through its real adapter and say in plain words what is wrong.

The adapter answers only with an error code and a class name. So it gets a transport that
passes everything on and notes the network error, or the status and kind of the answer.
It never keeps a request header, a body or a secret.
"""

from __future__ import annotations

import asyncio
import socket
import ssl
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, ssl_context
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus
from aurafarm_sdk.secrets import SecretReader

#: The hub stops every call after this many seconds (``Registry``), so setup does too.
CALL_SECONDS = 5.0

MakeTransport = Callable[[HttpConfig], httpx.AsyncBaseTransport]


@dataclass(frozen=True)
class Kind:
    """What setup has to know about one adapter to talk about it."""

    adapter: str
    title: str
    instance: str
    example: str
    secrets: tuple[tuple[str, str], ...]
    refused: str
    rights: str


KINDS: tuple[Kind, ...] = (
    Kind(
        adapter="proxmox",
        title="Proxmox VE",
        instance="pve",
        example="https://pve.example.com, or https://192.168.1.10:8006 without a proxy",
        secrets=(("api_token", "API token, whole: user@realm!name=secret"),),
        refused=(
            "Look in Proxmox under Datacenter > Permissions > API Tokens: does the token still "
            "exist, and has it not expired? Then enter it again, whole: user@realm!name=secret."
        ),
        rights=(
            "In Proxmox under Datacenter > Permissions, give the role PVEAuditor on the path / "
            "to the user and also to the token (with Propagate on)."
        ),
    ),
    Kind(
        adapter="homeassistant",
        title="Home Assistant",
        instance="ha",
        example="https://ha.example.com, or http://192.168.1.20:8123 without a proxy",
        secrets=(("token", "long-lived access token"),),
        refused=(
            "Make a new long-lived access token in Home Assistant (your profile > Security) "
            "and enter that one."
        ),
        rights=(
            "Home Assistant may have blocked this computer after wrong tries: look in the file "
            "ip_bans.yaml next to its configuration. Otherwise the proxy refuses it."
        ),
    ),
    Kind(
        adapter="frigate",
        title="Frigate",
        instance="nvr",
        example="https://frigate.example.com",
        secrets=(("username", "user name"), ("password", "password")),
        refused=(
            "Enter the name and password of a Frigate user again. If they are right, check that "
            "the address leads to Frigate's port 8971, the one with the login."
        ),
        rights="Check the role of this user in Frigate (Settings > Users): viewer is enough.",
    ),
)


@dataclass(frozen=True)
class Problem:
    """What is wrong and what to do. ``code`` is for the wizard and the tests."""

    code: str
    text: str
    fix: str


@dataclass
class Result:
    """The outcome of one try. ``connected`` can come with a problem (too few rights)."""

    connected: bool
    detail: str = ""
    problem: Problem | None = None
    entities: list[Entity] = field(default_factory=list)


@dataclass(frozen=True)
class _Answer:
    status: int
    html: bool
    location: str
    login_answer: bool


class _Watch(httpx.AsyncBaseTransport):
    """Pass requests on; note the last answer or error."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self.answer: _Answer | None = None
        self.error: Exception | None = None
        self.waiting = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.answer, self.error, self.waiting = None, None, True
        try:
            response = await self._inner.handle_async_request(request)
        except Exception as exc:
            self.error, self.waiting = exc, False
            raise
        self.waiting = False
        kind = response.headers.get("content-type", "").lower()
        self.answer = _Answer(
            status=response.status_code,
            html=kind.startswith("text/html"),
            location=response.headers.get("location", ""),
            login_answer=request.method == "POST",
        )
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def network_transport(config: HttpConfig) -> httpx.AsyncBaseTransport:
    """The transport a client would make itself: TLS is always checked."""
    return httpx.AsyncHTTPTransport(verify=ssl_context(config))


def plain(text: object, limit: int = 120) -> str:
    """Text from a service, safe for a terminal: one line, no control characters, cut."""
    shown = "".join(char if char.isprintable() else " " for char in str(text))
    shown = " ".join(shown.split())
    return shown if len(shown) <= limit else shown[: limit - 3] + "..."


def _causes(exc: BaseException | None) -> Iterator[BaseException]:
    """``exc`` and everything behind it, groups included."""
    todo, seen = [exc], set()
    while todo:
        item = todo.pop(0)
        if item is None or id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        if isinstance(item, BaseExceptionGroup):
            todo.extend(item.exceptions)
        todo.extend((item.__cause__, item.__context__))


#: Frigate makes itself a certificate without a name, which no address can match.
_FRIGATE_CERTIFICATE = (
    "The certificate that Frigate makes itself names no address, so it can never be checked, "
    "also not as a file. Use the address of your proxy, or give Frigate a certificate with the "
    "right name."
)


def _certificate(kind: Kind, error: ssl.SSLCertVerificationError, host: str) -> Problem:
    """OpenSSL's verify codes: 10 expired, 62 and 64 another name, 18 to 21 unknown issuer."""
    if error.verify_code == 10:
        return Problem(
            "certificate_expired",
            f"The certificate of {host} has expired.",
            "Renew it on the proxy or the service, then try again. Also check this PC's clock.",
        )
    if error.verify_code in (62, 64):
        return Problem(
            "certificate_name",
            f"The certificate is not for the name {urlsplit('//' + host).hostname}.",
            _FRIGATE_CERTIFICATE
            if kind.adapter == "frigate"
            else "Use the exact name the certificate was made for, not the IP address or a short "
            "name.",
        )
    if error.verify_code in (18, 19):
        return Problem(
            "certificate_unknown",
            f"{host} uses a certificate that it made itself, and this PC does not trust it.",
            _FRIGATE_CERTIFICATE + " If it has one from your own CA, choose c for the CA's file."
            if kind.adapter == "frigate"
            else "Use the address of your proxy if it has a public certificate. Or save the "
            "service's certificate (or its CA) as a .pem file and choose c.",
        )
    if error.verify_code in (20, 21):
        return Problem(
            "certificate_unknown",
            f"This PC does not know who signed the certificate of {host}.",
            "If it is from Let's Encrypt, Windows may not have fetched its root yet: run  "
            f"Invoke-WebRequest https://{host} -UseBasicParsing  in PowerShell once, then try "
            "again. Also check that the proxy sends the full chain. If it is from your own CA, "
            "save the CA's certificate as a .pem file and choose c.",
        )
    return Problem(
        "certificate",
        f"The certificate of {host} was not accepted: {plain(error.verify_message)}.",
        "Check the certificate on the proxy or the service.",
    )


def _network(kind: Kind, error: Exception, url: str) -> Problem:
    """Why no answer came."""
    parts = urlsplit(url)
    host, where = parts.hostname or url, parts.netloc
    causes = list(_causes(error))
    for cause in causes:
        if isinstance(cause, ssl.SSLCertVerificationError):
            return _certificate(kind, cause, where)
    if any(isinstance(cause, socket.gaierror) for cause in causes):
        return Problem(
            "name_not_found",
            f"The name {host} was not found.",
            "Check the spelling. If it is a name of your own network, this PC must use your "
            f"network's DNS server: try  Resolve-DnsName {host}  in PowerShell.",
        )
    if any(isinstance(cause, ssl.SSLError) for cause in causes):
        return Problem(
            "not_https",
            f"{where} answers, but a secure (https) connection cannot be made.",
            "Check the port. A service without https on this port needs an address with http://, "
            "or go through your proxy.",
        )
    if any(isinstance(cause, ConnectionRefusedError) for cause in causes):
        return Problem(
            "nothing_there",
            f"Nothing answers at {where}.",
            "The machine is on, but this port is closed. Check the port and that the service runs.",
        )
    if any(isinstance(cause, httpx.TimeoutException) for cause in causes):
        return _slow(url)
    return Problem(
        "unreachable",
        f"{where} cannot be reached ({type(error).__name__}).",
        "Check the address, the port and the firewall.",
    )


def _slow(url: str) -> Problem:
    return Problem(
        "timeout",
        f"{urlsplit(url).netloc} did not answer in {CALL_SECONDS:g} seconds.",
        "Is the machine on, is the address right, and does the firewall let this PC through? "
        "Open the address in a browser on this PC to compare.",
    )


_SIGN_IN_FIX = (
    "A proxy login (Authelia, Authentik, Cloudflare Access and the like) stands before {title}. "
    "AuraFarm cannot fill in that page: let this name, or its paths that start with /api, "
    "through without it. "
    "{title} still checks the token or password itself."
)


def _status(kind: Kind, answer: _Answer, url: str) -> Problem | None:
    """Why the answer is not what the service's own API would send."""
    title, where, status = kind.title, urlsplit(url).netloc, answer.status
    if 300 <= status < 400:
        target = urlsplit(answer.location)
        if url.startswith("http://") and target.scheme == "https":
            return Problem(
                "use_https",
                f"{where} wants a secure connection.",
                f"Change the address so that it starts with https://{target.netloc or where}.",
            )
        to = f" to {plain(target.netloc)}" if target.netloc not in ("", where) else ""
        return Problem(
            "login_page",
            f"{where} sends the program on{to} instead of answering: most likely a sign-in page.",
            _SIGN_IN_FIX.format(title=title),
        )
    if answer.html and status in (200, 401, 403):
        return Problem(
            "login_page",
            f"{where} answers with a web page, not with {title}'s API: most likely a sign-in page.",
            _SIGN_IN_FIX.format(title=title)
            + f" If there is no such login, the address may lead to something other than {title}.",
        )
    if status == 401 or (answer.login_answer and status in (400, 403)):
        what = "user name or password" if kind.adapter == "frigate" else "token"
        if answer.login_answer or kind.adapter != "frigate":
            return Problem("refused", f"{title} does not accept the {what}.", kind.refused)
    if status in (401, 403):
        return Problem(
            "rights", f"{title} accepts the login but refuses to show the data.", kind.rights
        )
    if status == 400 and kind.adapter == "homeassistant":
        return Problem(
            "proxy_not_trusted",
            "Home Assistant refuses requests that come through this proxy (400).",
            "Tell Home Assistant to trust it: Settings > System > Network, or use_x_forwarded_for "
            "and trusted_proxies under http: in configuration.yaml. Then restart it.",
        )
    if status == 404:
        return Problem(
            "not_this_service",
            f"{where} answers, but {title} is not there (404).",
            f"Check the name and the port. Behind a proxy, check that this name leads to {title}.",
        )
    if status == 429:
        return Problem("too_many", f"{title} wants fewer tries.", "Wait a few minutes.")
    if status in (502, 503, 504):
        return Problem(
            "proxy_dead_end",
            f"The proxy answers, but it cannot reach {title} ({status}).",
            f"Check that {title} runs, and the address and port that the proxy sends this name to.",
        )
    if status >= 400:
        return Problem(
            "server_error", f"{title} answers with an error ({status}).", f"Look in {title}'s log."
        )
    return None


def _problem(kind: Kind, url: str, watch: _Watch, code: ErrorCode, detail: str) -> Problem:
    """Turn the adapter's code into words, with what the transport saw."""
    if watch.error is not None:
        return _network(kind, watch.error, url)
    if code is ErrorCode.TIMEOUT or watch.waiting:
        return _slow(url)
    if watch.answer is None:  # the adapter never sent anything
        return Problem("secret", plain(detail) + ".", kind.refused)
    found = _status(kind, watch.answer, url)
    if found is not None:
        return found
    if code is ErrorCode.UNSUPPORTED_VERSION:
        return Problem(
            "version",
            f"This version of {kind.title} does not fit: {plain(detail)}.",
            f"Update {kind.title}, or save it anyway: some of it may work.",
        )
    return Problem(
        "other_answer",
        f"{urlsplit(url).netloc} answers, but not as {kind.title} does ({plain(detail)}).",
        f"Check that the address leads to {kind.title} itself.",
    )


def _few_rights(kind: Kind, entities: list[Entity]) -> Problem | None:
    """Proxmox answers a token without rights with the bare nodes and no error."""
    if kind.adapter != "proxmox" or any(item.kind != "node" for item in entities):
        return None
    return Problem(
        "rights",
        "Proxmox accepts the token, but shows no machines and no storage: too few rights.",
        kind.rights,
    )


async def probe(
    kind: Kind,
    adapter_class: type,
    instance: str,
    config: Mapping[str, Any],
    secrets: SecretReader,
    make_transport: MakeTransport = network_transport,
) -> Result:
    """Ask for health, then for everything there is; never raises for what a service does."""
    try:
        http = HttpConfig.from_config(config)
        watch = _Watch(make_transport(http))
        adapter = adapter_class(instance, config, secrets, transport=watch)
    except (ValueError, OSError) as exc:  # a missing or broken CA file, or an odd address
        fix = "Check the address and the certificate file."
        return Result(False, problem=Problem("settings", _settings_text(exc), fix))
    url = http.base_url
    try:
        try:
            health: Health = await asyncio.wait_for(adapter.health(), CALL_SECONDS)
        except TimeoutError:
            return Result(False, problem=_slow(url))
        except httpx.InvalidURL:
            fix = f"Type it like {kind.example}."
            return Result(False, problem=Problem("settings", "This is not an address.", fix))
        detail = plain(health.detail or "")
        if health.status is not HealthStatus.UP:
            code = health.reason or ErrorCode.DEGRADED
            answered = watch.answer is not None and watch.answer.status == 200
            # The service itself reports trouble: connected, and the hub will show it.
            troubled = answered and code is ErrorCode.DEGRADED and detail not in _NOT_THE_API
            if not troubled:
                problem = _problem(kind, url, watch, code, detail)
                return Result(False, detail, problem)
        try:
            entities = await asyncio.wait_for(adapter.discover(), CALL_SECONDS)
        except TimeoutError:
            return Result(False, detail, _slow(url))
        except AdapterHttpError as exc:
            return Result(False, detail, _problem(kind, url, watch, exc.code, exc.detail))
        return Result(True, detail, _few_rights(kind, entities), entities)
    finally:
        close = getattr(adapter, "aclose", None)
        if close is not None:
            await close()


#: Details with which the adapters say that a 200 was not their service's API.
_NOT_THE_API = frozenset({"invalid JSON", "unexpected response"})


def _settings_text(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    text = errors()[0]["msg"] if callable(errors) else str(exc)
    return plain(text.removeprefix("Value error, "), 300) + "."
