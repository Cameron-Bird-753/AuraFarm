"""Manifest, config and auth tests of the Proxmox adapter."""

from __future__ import annotations

import pytest
from aurafarm_sdk.manifest import Capability


def test_load_adapter_returns_manifest_and_class(loaded) -> None:
    manifest, adapter_class = loaded

    assert manifest.id == "proxmox"
    assert manifest.entrypoint == "adapter:ProxmoxAdapter"
    assert manifest.multi_instance is True
    assert manifest.secrets == ["api_token"]
    assert manifest.supported_versions == ">=8.0"
    assert Capability.HEALTH in manifest.capabilities
    assert adapter_class.__name__ == "ProxmoxAdapter"
    assert adapter_class.adapter_id == "proxmox"


def test_unknown_top_level_key_is_refused_and_named(make_adapter) -> None:
    config = {"http": {"base_url": "https://pve.example.invalid"}, "verify": False}

    with pytest.raises(ValueError, match="verify"):
        make_adapter(config=config)


def test_missing_http_block_is_refused(make_adapter) -> None:
    with pytest.raises(ValueError, match="http"):
        make_adapter(config={})


def test_plain_http_base_url_is_refused(make_adapter) -> None:
    with pytest.raises(ValueError, match="https"):
        make_adapter(config={"http": {"base_url": "http://pve.example.invalid"}})


def test_init_does_not_read_the_secret(make_adapter, make_secrets, fake_token) -> None:
    secrets = make_secrets(fake_token)

    make_adapter(secrets=secrets)

    assert secrets.calls == 0


def test_auth_headers_carry_the_token(make_adapter, fake_token) -> None:
    adapter = make_adapter()

    assert adapter.auth_headers() == {"Authorization": f"PVEAPIToken={fake_token}"}


@pytest.mark.parametrize(
    "bad",
    ["not-a-token", "user@pve!id", "user@pve!id=", "user pve!id=secret", ""],
)
def test_malformed_token_raises_without_the_value(make_adapter, make_secrets, bad) -> None:
    adapter = make_adapter(secrets=make_secrets(bad))

    with pytest.raises(ValueError) as info:
        adapter.auth_headers()

    assert "USER@REALM!TOKENID=SECRET" in str(info.value)
    if bad:
        assert bad not in str(info.value)
