"""Tests for the request checks on writes and the cookie names (auth-spec section 4)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aurafarm_hub.api.guard import check_write
from aurafarm_hub.auth.cookies import clear_token, is_public, read_token, set_token
from aurafarm_hub.config import Settings
from fastapi import HTTPException, Request, Response
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

ORIGIN = "https://farm.example:8443"
HOST = "farm.example:8443"
PROXY = "192.168.1.9"


def _request(
    settings: Settings, *, peer: str = PROXY, content_type: str = "application/json", **headers: str
) -> Request:
    if headers.get("host") == HOST:
        headers.setdefault("x-forwarded-for", peer)
    app = SimpleNamespace(state=SimpleNamespace(settings=settings))
    headers["content-type"] = content_type
    raw = [(name.encode(), value.encode()) for name, value in headers.items()]
    return Request(
        {"type": "http", "method": "POST", "headers": raw, "client": (peer, 5), "app": app}
    )


def _passes(request: Request) -> bool:
    try:
        check_write(request)
    except HTTPException as refused:
        assert refused.status_code == 403
        return False
    return True


@pytest.mark.parametrize("bind", ["127.0.0.1", "0.0.0.0"])
def test_a_public_write_passes_with_the_exact_host_and_origin(bind: str) -> None:
    settings = Settings(host=bind, public_origin=ORIGIN)

    assert _passes(_request(settings, host=HOST, origin=ORIGIN))
    assert not _passes(_request(settings, host=HOST, origin=ORIGIN, content_type="text/plain"))


@pytest.mark.parametrize(
    "headers",
    [
        {"host": HOST},
        {"host": HOST, "origin": ""},
        {"host": HOST, "origin": "null"},
        {"host": HOST, "origin": "https://farm.example"},
        {"host": HOST, "origin": "http://farm.example:8443"},
        {"host": HOST, "origin": ORIGIN + "/"},
        {"host": HOST, "origin": "https://evil.example"},
        {"host": HOST, "origin": "http://127.0.0.1:5173"},
        {"host": "farm.example", "origin": ORIGIN},
        {"host": "evil.example", "origin": ORIGIN},
        {"host": "FARM.example:8443", "origin": ORIGIN},
        {"origin": ORIGIN},
    ],
)
@pytest.mark.parametrize("peer", [PROXY, "127.0.0.1"])
def test_a_public_write_with_anything_else_is_refused(headers: dict, peer: str) -> None:
    assert not _passes(_request(Settings(public_origin=ORIGIN), peer=peer, **headers))


def test_a_proxy_that_hides_its_clients_is_refused() -> None:
    settings = Settings(public_origin=ORIGIN)
    public = {"host": HOST, "origin": ORIGIN}

    request = _request(settings, peer="127.0.0.1", **public, **{"x-forwarded-for": ""})

    with pytest.raises(HTTPException) as refused:
        check_write(request)
    assert refused.value.status_code == 403
    assert refused.value.detail == "the proxy must send X-Forwarded-For"


UNTRUSTED = "the hub does not trust this proxy: set FORWARDED_ALLOW_IPS to its address"


@pytest.mark.parametrize(
    ("peer", "forwarded", "passes"),
    [
        (PROXY, PROXY, True),
        ("2001:db8::7", "[2001:DB8:0::7]:4711", True),
        ("203.0.113.7", "::ffff:203.0.113.7", True),
        ("::ffff:203.0.113.7", "10.0.0.1, 203.0.113.7:4711", True),
        (PROXY, "203.0.113.7", False),
        (PROXY, "unknown", False),
        ("testclient", "testclient", False),
    ],
)
def test_the_client_must_be_one_the_proxy_named(peer: str, forwarded: str, passes: bool) -> None:
    public = {"host": HOST, "origin": ORIGIN, "x-forwarded-for": forwarded}
    request = _request(Settings(public_origin=ORIGIN), peer=peer, **public)

    if passes:
        check_write(request)
    else:
        with pytest.raises(HTTPException) as refused:
            check_write(request)
        assert refused.value.detail == UNTRUSTED


@pytest.mark.parametrize("client", ["203.0.113.7", "2001:db8::7"])
@pytest.mark.parametrize(
    ("proxy", "trusted", "passes"),
    [
        ("127.0.0.1", "127.0.0.1", True),
        (PROXY, PROXY, True),
        (PROXY, "127.0.0.1", False),
    ],
)
async def test_what_uvicorn_makes_of_the_readme_samples(
    client: str, proxy: str, trusted: str, passes: bool
) -> None:
    """nginx ($remote_addr) and Caddy both send the bare client address."""
    public = {"host": HOST, "origin": ORIGIN, "x-forwarded-for": client}
    request = _request(Settings(public_origin=ORIGIN), peer=proxy, **public)

    async def app(scope, receive, send) -> None:
        assert _passes(Request(scope)) is passes
        assert scope["client"][0] == (client if passes else proxy)

    await ProxyHeadersMiddleware(app, trusted)(request.scope, None, None)


def test_local_writes_still_pass_beside_a_public_address() -> None:
    local = {"host": "127.0.0.1:8470", "origin": "http://127.0.0.1:5173"}
    settings = Settings(public_origin=ORIGIN)

    assert _passes(_request(settings, peer="127.0.0.1", **local))
    assert not _passes(_request(settings, peer=PROXY, **local))
    # Bound to the network, only the public address can write.
    exposed = Settings(host="0.0.0.0", public_origin=ORIGIN)
    assert not _passes(_request(exposed, peer="127.0.0.1", **local))


def test_without_a_public_address_another_machine_cannot_write() -> None:
    for bind in ("127.0.0.1", "0.0.0.0"):
        for host in (HOST, "127.0.0.1:8470"):
            assert not _passes(_request(Settings(host=bind), host=host, origin=ORIGIN))


BOTH = "aurafarm_session=local-token; __Host-aurafarm_session=public-token"


def test_each_kind_of_request_reads_only_its_own_cookie() -> None:
    settings = Settings(public_origin=ORIGIN)
    public = _request(settings, host=HOST, cookie=BOTH)
    local = _request(settings, host="127.0.0.1:8470", cookie=BOTH)

    assert (is_public(public), read_token(public)) == (True, "public-token")
    assert (is_public(local), read_token(local)) == (False, "local-token")
    assert read_token(_request(settings, host=HOST, cookie="aurafarm_session=x")) is None
    only_public = "__Host-aurafarm_session=x"
    assert read_token(_request(settings, host="localhost", cookie=only_public)) is None
    assert read_token(_request(Settings(), host=HOST, cookie=only_public)) is None
    assert read_token(_request(settings, host=HOST)) is None


@pytest.mark.parametrize("host", [HOST, "127.0.0.1:8470"])
def test_the_cookie_attributes(host: str) -> None:
    request = _request(Settings(public_origin=ORIGIN), host=host)
    response, cleared = Response(), Response()

    set_token(request, response, "made-up")
    clear_token(request, cleared)

    def attributes(answer: Response) -> tuple[str, set[str]]:
        first, *rest = answer.headers["set-cookie"].split("; ")
        return first, {part.lower() for part in rest}

    name = "__Host-aurafarm_session" if host == HOST else "aurafarm_session"
    secure = {"secure"} if host == HOST else set()
    common = {"httponly", "samesite=strict", "path=/"} | secure
    assert attributes(response) == (f"{name}=made-up", common | {"max-age=2592000"})
    first, rest = attributes(cleared)
    assert first == f'{name}=""'
    assert common | {"max-age=0"} <= rest
    assert not any(part.startswith("domain") for part in rest)
