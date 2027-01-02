"""What is hidden, removed and cut before a log line is stored."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest
from aurafarm_hub.logs.clean import MAX_TEXT, clean_name, clean_text, hide_secrets
from aurafarm_hub.logs.parse import parse_message
from aurafarm_hub.logs.pattern import pattern_key

_NOW = datetime(2027, 1, 1, tzinfo=UTC)


def _keep(text: str) -> str:
    return text


@pytest.mark.parametrize(
    "line",
    [
        "login password=hunter2 from web",
        "login Password: hunter2",
        "login password = 'hunter2 and more'",
        'login password="hunter2 \\" and more" ok',
        "db_password=hunter2",
        "DB_PASS=hunter2",
        "secretKey: hunter2",
        "x-api-key: hunter2",
        "password => hunter2",
        '{"user":"bob","password":"hunter2","ok":true}',
        '{\\"password\\":\\"hunter2\\",\\"ok\\":true}',
        "run --token hunter2 --verbose",
        "GET /cam?token=hunter2&size=3 200",
        "GET http://nas.lan/?a=1&access_token=hunter2 200",
        "Authorization: Bearer hunter2",
        "authorization: Basic hunter2==",
        "Authorization: hunter2",
        '"Authorization": "Digest username=x, response=hunter2"',
        'Authorization: Digest username="x", response="hunter2"',
        "X-Auth-Token: Bearer hunter2",
        "sent Bearer hunter2 to proxy",
        "Cookie: theme=dark; sid=hunter2; lang=en",
        "Set-Cookie: sid=hunter2; Path=/",
        "pulling https://bob:hunter2@registry.lan/v2/",
        "pulling https://bob:x@hunter2@registry.lan/v2/",
        "-----BEGIN RSA PRIVATE KEY----- hunter2 -----END RSA PRIVATE KEY----- done",
        "-----BEGIN PRIVATE KEY----- hunter2",
        "--auth-user-pass --password hunter2 x",
        '{"tokens": ["hunter2"]}',
        '{"password": {"value": "hunter2"}}',
        "{'password': b'hunter2', 'u': 1}",
        "Config(password=SecretStr('hunter2'))",
        '[("x-api-key", "hunter2")]',
        "[('cookie', 'sid=hunter2')]",
        '{\\\\\\"password\\\\\\":\\\\\\"hunter2\\\\\\"}',
        "PASSWORD         =         hunter2",
        "wg: psk=hunter2",
        'charon: PSK "hunter2"',
        "ticket=hunter2",
        "GET /x?vncticket=PVEVNC:hunter2&a=1",
        "rtsp://u:p/hunter2@cam/1",
        "rtsp://u:p#hunter2@cam/1",
        "http://a.lan/?next=http://bob:hunter2@b.lan/",
        "GET /cb?redirect=%2Fx%3Ftoken%3Dhunter2",
        "password=pa&hunter2",
        "password=pa'hunter2",
        "curl -u admin:hunter2 http://x",
        "mysql -uroot -phunter2",
        "<password>hunter2</password>",
        "pass\x00word=hunter2",
        "pass\u200bword=hunter2",
        "\x1b[31mpassword\x1b[0m=hunter2",
    ],
)
def test_secrets_are_hidden(line: str) -> None:
    text, _ = clean_text(line, _keep)

    assert "hunter2" not in text
    assert "[redacted]" in text


def test_basic_credentials_are_hidden_without_the_header_name() -> None:
    assert hide_secrets('"Basic aHVudGVyMjpTRUNS" 200') == '"Basic [redacted]" 200'


@pytest.mark.parametrize(
    "token",
    [
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc-DEF_123",
        "ghp_" + "a1" * 15,
        "github_pat_" + "a1" * 15,
        "glpat-" + "a1" * 10,
        "xoxb-" + "12-ab" * 4,
        "AKIA" + "A1B2" * 4,
    ],
)
def test_well_known_tokens_are_hidden_without_a_name(token: str) -> None:
    assert hide_secrets(f"got {token}, going on") == "got [redacted], going on"


@pytest.mark.parametrize(
    "line",
    [
        "Accepted password for root from 10.0.0.4 port 22",
        "password changed for bob",
        "Bearer authentication is off",
        "compass: north, bypass=1",
        "see https://docs.lan/a?mail=bob@lan",
        "filterlog: 5,,,igb0,match,pass,in,4",
        "user=bob id=4 state=ok",
        "GET http://10.0.0.1:8080/a?mail=bob@lan",
        "ssh -p22 nas and systemctl -u nginx",
    ],
)
def test_ordinary_lines_stay(line: str) -> None:
    assert clean_text(line, _keep) == (line, False)


def test_a_value_the_hub_knows_is_hidden_anywhere() -> None:
    text, _ = clean_text("the value is s3same!", lambda line: line.replace("s3same!", "[redacted]"))

    assert text == "the value is [redacted]"


def test_control_and_direction_characters_are_removed() -> None:
    text, _ = clean_text("a\tb\r\nc\x07\x1b[1;31mred\x1b[0m \u202egnp.exe\ud800", _keep)

    assert text == "a b  cred gnp.exe"


def test_long_text_is_cut_and_says_so() -> None:
    text, cut = clean_text("x " * MAX_TEXT, _keep)

    assert cut
    assert len(text) <= MAX_TEXT + len(" [cut]")
    assert text.endswith(" [cut]")


def test_a_secret_that_the_cut_went_through_is_not_stored() -> None:
    assert clean_text("get https://bob:hunt", _keep, cut=True) == ("get [cut]", True)
    assert clean_text("https://bob:hunt", _keep, cut=True) == ("[cut]", True)
    assert "my" not in clean_text('password="my long phra', _keep, cut=True)[0]


def test_names_are_cleaned_too() -> None:
    assert clean_name("a\x00b", _keep) == "ab"
    assert clean_name("\x00", _keep) is None
    assert clean_name(None, _keep) is None
    assert len(clean_name("x" * 500, _keep) or "") == 100


@pytest.mark.parametrize(
    "hostile",
    [
        "password" * 600,
        "a-" * 2400,
        "eyJ-" * 1200,
        "eyJ" + "a." * 2400,
        "://" * 1600,
        "://a@" * 900,
        'password="' + "\\" * 4700,
        "password=" * 530,
        "[a=" + '"' * 4700,
        "bearer " * 680,
        "-----BEGIN PRIVATE KEY-----" * 170,
        "1:" * 2400,
        "abcdef" * 800,
        "1." * 2400,
        " " * 4800,
        "--token " * 600,
        "token>" * 800,
        "://a:b" * 800 + "@",
        "://1:1/@" * 600,
        "-u " * 1600,
        "mysql " + "-p " * 1600,
        "basic aaaaaaaa" * 340,
        "password" + " " * 4700,
        "a" + "\\" * 4700,
        "\x1b[" * 2400,
    ],
)
def test_no_line_takes_long(hostile: str) -> None:
    line = f"<13>1 - h a - - {hostile}".encode()
    began = time.perf_counter()
    for _ in range(10):
        message = parse_message(line, _NOW)
        text, _ = clean_text(message.text, _keep)
        pattern_key(message.app, text)
    # About 1 ms each here; a quadratic pattern would need far more.
    assert (time.perf_counter() - began) / 10 < 0.05
