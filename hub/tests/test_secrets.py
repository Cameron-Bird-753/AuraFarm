"""Tests for the hub secret providers and scoped adapter access."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from aurafarm_hub.registry import instance_key
from aurafarm_hub.secrets import (
    ChainProvider,
    EnvProvider,
    FileProvider,
    ScopedSecrets,
    SecretAccessError,
    SecretMissingError,
    SecretProvider,
    redact,
)
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus
from aurafarm_sdk.secrets import SecretReader
from fastapi.testclient import TestClient


class _StubProvider:
    """Provider backed by an in-memory mapping."""

    def __init__(self, values: Mapping[str, str]) -> None:
        self.values = values

    def get(self, name: str) -> str | None:
        return self.values.get(name)


# --- environment provider -------------------------------------------------


def test_env_provider_maps_dashed_name_to_prefixed_variable() -> None:
    provider = EnvProvider({"AURAFARM_SECRET_API_KEY": "s3cr3t"})

    assert provider.get("api-key") == "s3cr3t"
    assert provider.get("api_key") == "s3cr3t"
    assert provider.get("missing") is None


def test_env_provider_defaults_to_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AURAFARM_SECRET_TOKEN", "value")

    assert EnvProvider().get("token") == "value"


# --- file provider --------------------------------------------------------


def test_file_provider_strips_one_trailing_newline(tmp_path: Path) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "api_key").write_text("value\n", encoding="utf-8")
    (secrets_dir / "two_newlines").write_text("value\n\n", encoding="utf-8")
    provider = FileProvider(secrets_dir)

    assert provider.get("api_key") == "value"
    assert provider.get("two_newlines") == "value\n"
    assert provider.get("missing") is None


def test_file_provider_rejects_names_outside_its_directory(tmp_path: Path) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (tmp_path / "outside").write_text("leak", encoding="utf-8")
    provider = FileProvider(secrets_dir)

    for name in ("../outside", "a/b", "API_KEY", "..", "with.dot", ""):
        with pytest.raises(ValueError):
            provider.get(name)


# --- chain ----------------------------------------------------------------


def test_chain_provider_returns_the_first_hit() -> None:
    chain = ChainProvider(
        [
            _StubProvider({}),
            _StubProvider({"api_key": "first", "token": "second"}),
            _StubProvider({"token": "third"}),
        ]
    )

    assert chain.get("api_key") == "first"
    assert chain.get("token") == "second"
    assert chain.get("missing") is None


def test_providers_satisfy_the_protocol(tmp_path: Path) -> None:
    for provider in (
        EnvProvider({}),
        FileProvider(tmp_path),
        ChainProvider([EnvProvider({})]),
    ):
        assert isinstance(provider, SecretProvider)


# --- scoped access and redaction -----------------------------------------


def test_scoped_secrets_returns_an_allowed_value() -> None:
    scoped = ScopedSecrets(_StubProvider({"api_key": "hunter2"}), {"api_key"}, "demo", "pve1")

    assert isinstance(scoped, SecretReader)
    assert scoped.get("api_key") == "hunter2"


def test_scoped_name_wins_over_the_plain_name() -> None:
    provider = _StubProvider({"demo__pve1__api_key": "scoped", "api_key": "plain"})
    scoped = ScopedSecrets(provider, {"api_key"}, "demo", "pve1")

    assert scoped.get("api_key") == "scoped"


def test_plain_name_is_the_fallback() -> None:
    provider = _StubProvider({"api_key": "plain"})
    scoped = ScopedSecrets(provider, {"api_key"}, "demo", "pve1")

    assert scoped.get("api_key") == "plain"


def test_two_instances_of_one_adapter_get_different_values() -> None:
    provider = _StubProvider(
        {
            "demo__pve1__api_key": "first-token",
            "demo__pve2__api_key": "second-token",
        }
    )
    first = ScopedSecrets(provider, {"api_key"}, "demo", "pve1")
    second = ScopedSecrets(provider, {"api_key"}, "demo", "pve2")

    assert first.get("api_key") == "first-token"
    assert second.get("api_key") == "second-token"


def test_scoped_secrets_reads_the_instance_env_variable() -> None:
    provider = EnvProvider({"AURAFARM_SECRET_DEMO__PVE1__API_KEY": "from-env"})
    scoped = ScopedSecrets(provider, {"api_key"}, "demo", "pve1")

    assert scoped.get("api_key") == "from-env"


def test_scoped_secrets_reads_the_instance_file(tmp_path: Path) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "demo__pve1__api_key").write_text("from-file\n", encoding="utf-8")
    scoped = ScopedSecrets(FileProvider(secrets_dir), {"api_key"}, "demo", "pve1")

    assert scoped.get("api_key") == "from-file"


def test_scoped_secrets_refuses_a_name_outside_the_manifest() -> None:
    provider = _StubProvider({"demo__pve1__db_password": "swordfish", "db_password": "hunter2"})
    scoped = ScopedSecrets(provider, {"api_key"}, "demo", "pve1")

    with pytest.raises(SecretAccessError) as error:
        scoped.get("db_password")

    message = str(error.value)
    assert "demo" in message
    assert "pve1" in message
    assert "db_password" in message
    assert "swordfish" not in message
    assert "hunter2" not in message


def test_scoped_secrets_reports_a_missing_allowed_secret() -> None:
    scoped = ScopedSecrets(
        _StubProvider({"api_key": "hunter2"}), {"api_key", "token"}, "demo", "pve1"
    )

    with pytest.raises(SecretMissingError) as error:
        scoped.get("token")

    message = str(error.value)
    assert "demo" in message
    assert "pve1" in message
    assert "token" in message
    assert "hunter2" not in message


def test_redact_replaces_long_values_and_leaves_short_ones() -> None:
    text = "token=hunter2 key=abc code=xy; again hunter2"

    assert redact(text, ["hunter2", "abc", "xy"]) == (
        "token=[redacted] key=abc code=xy; again [redacted]"
    )


def test_redact_ignores_duplicates_and_empty_values() -> None:
    assert redact("value=abcd", ["abcd", "abcd", ""]) == "value=[redacted]"


# --- API redaction --------------------------------------------------------


def test_secret_marker_never_appears_in_api_responses(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    marker = "s3cr3t-marker-value"
    monkeypatch.setenv("AURAFARM_SECRET_API_KEY", marker)
    app = create_app(
        load_settings(env={"AURAFARM_DATA": str(tmp_path / "data"), "AURAFARM_AUTH": "off"})
    )
    registry = app.state.registry
    adapter = registry.instances[instance_key("demo", "truenas")]
    # The adapter reads its secret, so the hub now knows the value to hide.
    assert adapter._secrets.get("api_key") == marker

    async def leaking_health() -> Health:
        return Health(
            status=HealthStatus.DOWN,
            reason=ErrorCode.DEGRADED,
            detail=f"pool tank: authentication failed with token {marker}",
            checked_at=datetime.now(UTC),
        )

    monkeypatch.setattr(adapter, "health", leaking_health)

    with TestClient(app) as client:
        responses = {
            "/api/services": client.get("/api/services"),
            "/api/services/media-share": client.get("/api/services/media-share"),
            "/api/topology": client.get("/api/topology"),
        }

    for path, response in responses.items():
        assert response.status_code == 200, path
        assert marker not in response.text, path
    assert "[redacted]" in responses["/api/services"].text


# --- files written by Windows tools ---------------------------------------


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_file_provider_reads_files_with_a_byte_order_mark(tmp_path: Path, encoding: str) -> None:
    (tmp_path / "token").write_bytes("fake-value\r\n".encode(encoding))

    assert FileProvider(tmp_path).get("token") == "fake-value"


def test_undecodable_secret_file_is_a_lookup_error_without_content(tmp_path: Path) -> None:
    (tmp_path / "token").write_bytes(b"fake-value\xff")

    with pytest.raises(LookupError) as error:
        FileProvider(tmp_path).get("token")

    assert "token" in str(error.value)
    assert "fake-value" not in str(error.value)
