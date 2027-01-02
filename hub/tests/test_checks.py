"""Tests for ``POST /api/checks``. Probes only reach servers on 127.0.0.1."""

from __future__ import annotations

import asyncio
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from aurafarm_hub import checks
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.inventory import Inventory
from fastapi.testclient import TestClient

CERT = Path(__file__).parent / "data" / "test-cert.pem"


def _client(settings: Settings) -> TestClient:
    return TestClient(
        create_app(settings), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    )


def _run(client: TestClient, kind: str, service: str, **extra: object) -> dict:
    response = client.post("/api/checks", json={"kind": kind, "service": service, **extra})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def demo() -> TestClient:
    return _client(load_settings(env={"AURAFARM_AUTH": "off"}))


def test_demo_results_are_fixed_and_nothing_is_probed(demo: TestClient, monkeypatch) -> None:
    async def forbidden(*args: object) -> None:
        raise AssertionError("demo mode must not probe")

    monkeypatch.setattr("aurafarm_hub.api.checks.probe", forbidden)

    first = _run(demo, "port", "media")
    second = _run(demo, "port", "media", port=8096)

    assert first["port"] == 8096
    assert (first["outcome"], first["detail"]) == (second["outcome"], second["detail"])
    # Media is plain http, so it has no certificate to check; Docs has one.
    for kind, service in (("dns", "media"), ("http", "media"), ("tls", "docs")):
        assert _run(demo, kind, service)["outcome"] in {"pass", "warn", "fail"}


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"kind": "port", "service": "nope"}, 404),
        ({"kind": "port", "service": "media", "port": 22}, 422),
        ({"kind": "port", "service": "firewall"}, 422),
        ({"kind": "ping", "service": "media"}, 422),
        ({"kind": "port", "service": "media", "host": "8.8.8.8"}, 422),
        ({"kind": "http", "service": "media", "url": "http://evil.example"}, 422),
        ({"kind": "port"}, 422),
    ],
)
def test_bad_requests_are_refused(demo: TestClient, body: dict, status: int) -> None:
    assert demo.post("/api/checks", json=body).status_code == status


def test_a_cross_site_request_is_refused(demo: TestClient) -> None:
    response = demo.post(
        "/api/checks",
        json={"kind": "dns", "service": "media"},
        headers={"Origin": "http://evil.example"},
    )

    assert response.status_code == 403


class _Handler(BaseHTTPRequestHandler):
    hits: list[str] = []
    authorizations: list[str | None] = []

    def do_GET(self) -> None:
        self.hits.append(self.path)
        self.authorizations.append(self.headers.get("Authorization"))
        status = {"/moved": 302, "/broken": 502}.get(self.path, 200)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/")
        self.end_headers()
        self.wfile.write(b"secret body")

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[int]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    _Handler.hits.clear()
    _Handler.authorizations.clear()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


def _live(tmp_path: Path, port: int, path: str = "/") -> TestClient:
    (tmp_path / "vlans.yaml").write_text("[]\n", encoding="utf-8")
    (tmp_path / "instances.yaml").write_text("[]\n", encoding="utf-8")
    (tmp_path / "hosts.yaml").write_text(
        "- {id: box, name: localhost, kind: vm, addresses: [{ip: 127.0.0.1}]}\n",
        encoding="utf-8",
    )
    (tmp_path / "services.yaml").write_text(
        f"- {{id: web, name: Web, host: box, category: web, ports: [{port}],\n"
        f"    url: 'http://user:hunter2@127.0.0.1:{port}{path}'}}\n",
        encoding="utf-8",
    )
    return _client(Settings(mode="live", inventory_dir=tmp_path))


def test_live_port_dns_and_http(tmp_path: Path, server: int, caplog, sign_in) -> None:
    caplog.set_level("DEBUG")
    client = sign_in(_live(tmp_path, server))

    assert _run(client, "port", "web")["outcome"] == "pass"
    assert _run(client, "dns", "web")["outcome"] in {"pass", "warn"}
    answer = client.post("/api/checks", json={"kind": "http", "service": "web"})

    assert answer.json()["detail"] == "HTTP 200"
    assert "secret body" not in answer.text
    assert "hunter2" not in answer.text
    assert "hunter2" not in caplog.text
    assert _Handler.authorizations == [None]


@pytest.mark.parametrize(
    ("path", "outcome", "detail"),
    [("/moved", "warn", "HTTP 302"), ("/broken", "fail", "HTTP 502")],
)
def test_live_http_status_without_following_redirects(
    tmp_path: Path, server: int, path: str, outcome: str, detail: str, sign_in
) -> None:
    result = _run(sign_in(_live(tmp_path, server, path)), "http", "web")

    assert (result["outcome"], result["detail"]) == (outcome, detail)
    assert _Handler.hits == [path]


def test_live_closed_port_and_plain_server_tls(tmp_path: Path, server: int, sign_in) -> None:
    client = sign_in(_live(tmp_path, server))

    assert _run(client, "tls", "web", port=server)["detail"] == "TLS handshake failed"

    free = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = free.server_address[1]
    free.server_close()
    closed = _run(sign_in(_live(tmp_path, port)), "port", "web")
    assert closed["outcome"] == "fail"


def _inventory(url: str | None, ports: list[int]) -> Inventory:
    return Inventory.model_validate(
        {
            "hosts": [
                {
                    "id": "box",
                    "name": "box",
                    "kind": "vm",
                    "addresses": [{"ip": "2001:db8::1"}, {"ip": "10.0.0.5"}],
                }
            ],
            "services": [
                {"id": "s", "name": "S", "host": "box", "category": "c", "url": url, "ports": ports}
            ],
        }
    )


@pytest.mark.parametrize(
    ("kind", "url", "ports", "port", "expected"),
    [
        ("port", None, [22, 80], None, ("10.0.0.5", 22, "")),
        ("http", None, [8443], None, ("", 8443, "https://10.0.0.5:8443/")),
        ("http", None, [8006], None, ("", 8006, "https://10.0.0.5:8006/")),
        ("http", "https://s.lab/x", [80], None, ("", 443, "https://s.lab/x")),
        ("http", "https://s.lab/x", [80], 80, ("", 80, "http://10.0.0.5:80/")),
        ("tls", "https://s.lab:9000", [443], None, ("s.lab", 9000, "")),
        ("tls", None, [443], None, ("10.0.0.5", 443, "")),
        ("tls", None, [80, 8443], None, ("10.0.0.5", 8443, "")),
        ("tls", None, [80, 9443], None, ("10.0.0.5", 9443, "")),
        ("tls", "http://s.lab", [80, 443], 443, ("10.0.0.5", 443, "")),
        ("dns", "http://10.0.0.5", [], None, ("box", None, "")),
        ("dns", "http://s.lab", [], None, ("s.lab", None, "")),
    ],
)
def test_targets_come_from_the_inventory(kind, url, ports, port, expected) -> None:
    inventory = _inventory(url, ports)

    target = checks.resolve_target(inventory, inventory.services[0], kind, port)

    assert (target.address, target.port, target.url) == expected


def test_a_plain_http_service_has_no_certificate_to_check() -> None:
    inventory = _inventory("http://s.lab:3000", [3000])

    with pytest.raises(checks.TargetError, match="plain http"):
        checks.resolve_target(inventory, inventory.services[0], "tls", None)


def test_decodes_and_judges_a_certificate() -> None:
    der = ssl.PEM_cert_to_DER_cert(CERT.read_text(encoding="ascii"))
    cert = checks.decode_certificate(der)
    expires = ssl.cert_time_to_seconds(cert["notAfter"])
    day = 86400

    good = checks.evaluate_certificate(cert, True, expires - 100 * day)

    assert good[0] == "pass"
    assert "AuraFarm test" in good[1]
    assert checks.evaluate_certificate(cert, False, expires - 100 * day)[0] == "warn"
    assert checks.evaluate_certificate(cert, True, expires - 3 * day)[0] == "warn"
    assert checks.evaluate_certificate(cert, True, expires + day)[0] == "fail"
    assert checks.evaluate_certificate({}, True, 0)[0] == "fail"


async def test_at_most_four_checks_run_at_once(monkeypatch, sign_in) -> None:
    running = [0, 0]

    async def slow(target: checks.Target, now: float) -> tuple[str, str]:
        running[0] += 1
        running[1] = max(running)
        await asyncio.sleep(0.02)
        running[0] -= 1
        return "pass", "ok"

    monkeypatch.setattr("aurafarm_hub.api.checks.probe", slow)
    app = create_app(Settings(mode="live", inventory_dir=load_settings(env={}).inventory_dir))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        sign_in(client, app=app)
        body = {"kind": "port", "service": "media"}
        await asyncio.gather(*(client.post("/api/checks", json=body) for _ in range(10)))

    assert running[1] == checks.MAX_CHECKS


async def test_a_check_that_takes_too_long_times_out(monkeypatch) -> None:
    async def hang(target: checks.Target) -> tuple[str, str]:
        await asyncio.sleep(5)
        return "pass", "late"

    monkeypatch.setattr(checks, "CHECK_SECONDS", 0.02)
    monkeypatch.setattr(checks, "_port", hang)

    assert await checks.probe(checks.Target("port", port=1), 0) == ("fail", "Timed out")


@pytest.mark.parametrize(
    ("answers", "outcome"),
    [(["10.0.0.5"], "pass"), (["10.9.9.9"], "warn"), (OSError("boom"), "fail")],
)
async def test_dns_outcomes(monkeypatch, answers, outcome: str) -> None:
    async def resolve(name: str) -> list[str]:
        if isinstance(answers, Exception):
            raise answers
        return answers

    monkeypatch.setattr(checks, "_resolve", resolve)
    target = checks.Target("dns", address="box.lab", addresses=("10.0.0.5",))

    result = await checks.probe(target, 0)

    assert result[0] == outcome
    assert "boom" not in result[1]


async def test_a_slow_port_is_a_warning(monkeypatch, server: int) -> None:
    monkeypatch.setattr(checks, "SLOW_SECONDS", -1.0)

    result = await checks.probe(checks.Target("port", port=server, address="127.0.0.1"), 0)

    assert result[0] == "warn"


async def test_an_unverified_certificate_is_read_on_a_second_connection(monkeypatch) -> None:
    der = ssl.PEM_cert_to_DER_cert(CERT.read_text(encoding="ascii"))
    modes: list[ssl.VerifyMode] = []

    async def certificate(target: checks.Target, context: ssl.SSLContext) -> tuple[dict, bytes]:
        modes.append(context.verify_mode)
        if context.verify_mode is ssl.CERT_REQUIRED:
            raise ssl.SSLCertVerificationError("self-signed")
        return {}, der

    monkeypatch.setattr(checks, "_certificate", certificate)

    outcome, detail = await checks.probe(checks.Target("tls", port=1), 0)

    assert outcome == "warn"
    assert "does not verify" in detail
    assert modes == [ssl.CERT_REQUIRED, ssl.CERT_NONE]


async def test_the_tls_connection_is_dropped_not_closed(monkeypatch) -> None:
    aborted: list[bool] = []

    class _Tls:
        def getpeercert(self, binary_form: bool = False) -> object:
            return b"" if binary_form else {"notAfter": "Jan  1 00:00:00 2030 GMT"}

    class _Writer:
        class transport:
            @staticmethod
            def abort() -> None:
                aborted.append(True)

        def get_extra_info(self, name: str) -> _Tls:
            return _Tls()

        async def wait_closed(self) -> None:
            await asyncio.sleep(60)

    async def open_connection(*args: object, **kwargs: object) -> tuple[None, _Writer]:
        return None, _Writer()

    monkeypatch.setattr(checks.asyncio, "open_connection", open_connection)

    outcome, _ = await checks.probe(checks.Target("tls", port=1), 0)

    assert outcome == "pass"
    assert aborted == [True]


def test_issuer_text_cannot_disguise_the_verdict() -> None:
    cert = {
        "notAfter": "Jan  1 00:00:00 2030 GMT",
        "issuer": ((("organizationName", "Evil\u202e\u200b Co"),),),
    }

    detail = checks.evaluate_certificate(cert, False, 0)[1]

    assert detail.endswith("does not verify, issuer Evil Co")


@pytest.mark.parametrize(
    ("name", "names", "expected"),
    [
        ("media.lab", ["media.lab"], True),
        ("Media.lab", ["*.lab"], True),
        ("a.media.lab", ["*.lab"], False),
        ("media.lab", ["other.lab"], False),
        ("media.lab", [], False),
    ],
)
def test_the_names_of_a_certificate(name: str, names: list[str], expected: bool) -> None:
    cert = {"subjectAltName": tuple(("DNS", item) for item in names)}

    assert checks.certificate_names(cert, name) is expected


async def test_a_certificate_for_another_name_is_reported_as_such(monkeypatch) -> None:
    async def fetch(target: checks.Target) -> tuple[dict, bool]:
        names = (("DNS", "other.lab"), ("IP Address", "10.0.0.5"))
        return {"notAfter": "Jan  1 00:00:00 2030 GMT", "subjectAltName": names}, False

    monkeypatch.setattr(checks, "fetch_certificate", fetch)
    by_url = checks.Target("tls", port=443, server_name="media.lab", must_name=True)
    by_number = checks.Target("tls", port=443, server_name="10.0.0.5", must_name=True)
    guessed = checks.Target("tls", port=443, server_name="10.0.0.9")

    outcome, detail = await checks.probe(by_url, 0)

    assert outcome == "fail"
    assert detail.startswith("It is for another name, not for media.lab.")
    assert (await checks.probe(by_number, 0))[0] == "warn"
    assert (await checks.probe(guessed, 0))[0] == "warn"


async def test_a_refused_tls_connection_is_not_a_failed_handshake(monkeypatch) -> None:
    async def fetch(target: checks.Target) -> tuple[dict, bool]:
        raise ConnectionRefusedError

    monkeypatch.setattr(checks, "fetch_certificate", fetch)

    assert await checks.probe(checks.Target("tls", port=1), 0) == ("fail", "Connection refused")
