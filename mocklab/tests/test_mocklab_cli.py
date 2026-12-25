"""mocklab command line: parsing, bind host, fault command."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from aurafarm_mocklab import cli
from aurafarm_mocklab.cli import (
    BIND_HOST,
    build_configs,
    build_parser,
    main,
    parse_fault,
    parse_serve,
)

ADAPTERS = Path(__file__).resolve().parents[2] / "adapters"


def test_parse_serve_ok() -> None:
    spec = parse_serve("proxmox:sample:8801")
    assert (spec.adapter, spec.instance, spec.port) == ("proxmox", "sample", 8801)
    assert spec.fixture_dir == ADAPTERS / "proxmox" / "fixtures" / "http" / "sample"


@pytest.mark.parametrize(
    "text",
    [
        "proxmox",
        "proxmox:sample",
        "proxmox:sample:80:1",
        "proxmox:sample:abc",
        "proxmox:sample:0",
        "proxmox:sample:65536",
        "proxmox:sample:-1",
        "../x:sample:8801",
        "proxmox:..:8801",
        "nosuchadapter:sample:8801",
        "proxmox:nosuchinstance:8801",
    ],
)
def test_parse_serve_rejects_bad_input(text: str) -> None:
    with pytest.raises(ValueError):
        parse_serve(text)


def test_parse_fault() -> None:
    assert parse_fault("proxmox=down") == ("proxmox", "down")
    for bad in ("proxmox", "=down", "proxmox=melt"):
        with pytest.raises(ValueError):
            parse_fault(bad)


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--serve", "proxmox:sample:99999"],
        ["--serve", "bad"],
        ["--serve", "proxmox:sample:8801", "--serve", "frigate:sample:8801"],
        ["--serve", "proxmox:sample:8801", "--fault", "proxmox=melt"],
        ["--serve", "proxmox:sample:8801", "--fault", "frigate=down"],
        ["--serve", "proxmox:sample:8801", "--tls-cert", "cert.pem"],
        ["--serve", "proxmox:sample:8801", "--tls-cert", "no.pem", "--tls-key", "no.key"],
    ],
)
def test_main_refuses_bad_arguments(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(argv) == 2
    assert "error:" in capsys.readouterr().err


def test_there_is_no_host_option() -> None:
    parser = build_parser()
    options = {opt for action in parser._actions for opt in action.option_strings}
    assert "--host" not in options
    with pytest.raises(SystemExit):
        parser.parse_args(["--serve", "proxmox:sample:8801", "--host", "0.0.0.0"])


def test_every_server_binds_to_loopback() -> None:
    specs = [
        parse_serve("proxmox:sample:8801"),
        parse_serve("homeassistant:sample:8802"),
        parse_serve("frigate:sample:8803"),
    ]
    configs = build_configs(specs, {"frigate": "down"})
    assert BIND_HOST == "127.0.0.1"
    assert [config.host for config in configs] == ["127.0.0.1"] * 3
    assert [config.port for config in configs] == [8801, 8802, 8803]
    assert [config.app.state.fault for config in configs] == ["ok", "ok", "down"]


def test_tls_files_reach_every_config(tmp_path: Path) -> None:
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    configs = build_configs([parse_serve("proxmox:sample:8801")], {}, tls_cert=cert, tls_key=key)
    assert configs[0].ssl_certfile == str(cert)
    assert configs[0].ssl_keyfile == str(key)


def test_main_starts_every_server_with_one_run(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def fake_run(coro: object) -> None:
        coro.close()  # type: ignore[attr-defined]
        seen.append(1)

    monkeypatch.setattr(cli.asyncio, "run", fake_run)
    code = main(["--serve", "proxmox:sample:8801", "--serve", "frigate:sample:8803"])
    assert code == 0
    assert seen == [1]


def test_fault_command_sends_a_put_to_loopback(capsys: pytest.CaptureFixture[str]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"mode": "down"})

    code = main(["fault", "--port", "8801", "down"], transport=httpx.MockTransport(handler))
    assert code == 0
    assert requests[0].method == "PUT"
    assert str(requests[0].url) == "http://127.0.0.1:8801/_mocklab/fault"
    assert requests[0].content == b'{"mode":"down"}'
    assert "down" in capsys.readouterr().out


def test_fault_command_reports_a_dead_port(capsys: pytest.CaptureFixture[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    code = main(["fault", "--port", "8801", "ok"], transport=httpx.MockTransport(handler))
    assert code == 1
    assert "error:" in capsys.readouterr().err


def test_fault_command_rejects_unknown_mode_and_bad_port() -> None:
    with pytest.raises(SystemExit):
        main(["fault", "--port", "8801", "melt"])
    assert main(["fault", "--port", "70000", "ok"]) == 2
