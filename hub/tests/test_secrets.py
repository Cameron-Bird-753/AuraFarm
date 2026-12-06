"""Tests for the hub secret providers and scoped adapter access."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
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
from aurafarm_sdk.secrets import SecretReader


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
    scoped = ScopedSecrets(_StubProvider({"api_key": "hunter2"}), {"api_key"}, "demo")

    assert isinstance(scoped, SecretReader)
    assert scoped.get("api_key") == "hunter2"


def test_scoped_secrets_refuses_a_name_outside_the_manifest() -> None:
    provider = _StubProvider({"api_key": "hunter2", "db_password": "swordfish"})
    scoped = ScopedSecrets(provider, {"api_key"}, "demo")

    with pytest.raises(SecretAccessError) as error:
        scoped.get("db_password")

    message = str(error.value)
    assert "demo" in message
    assert "db_password" in message
    assert "swordfish" not in message


def test_scoped_secrets_reports_a_missing_allowed_secret() -> None:
    scoped = ScopedSecrets(_StubProvider({"api_key": "hunter2"}), {"api_key", "token"}, "demo")

    with pytest.raises(SecretMissingError) as error:
        scoped.get("token")

    message = str(error.value)
    assert "demo" in message
    assert "token" in message
    assert "hunter2" not in message


def test_redact_replaces_long_values_and_leaves_short_ones() -> None:
    text = "token=hunter2 key=abc code=xy; again hunter2"

    assert redact(text, ["hunter2", "abc", "xy"]) == (
        "token=[redacted] key=abc code=xy; again [redacted]"
    )


def test_redact_ignores_duplicates_and_empty_values() -> None:
    assert redact("value=abcd", ["abcd", "abcd", ""]) == "value=[redacted]"
