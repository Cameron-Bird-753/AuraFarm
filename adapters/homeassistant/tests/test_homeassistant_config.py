"""Manifest, config and `_get` tests of the Home Assistant adapter."""

from __future__ import annotations

import httpx
import pytest
from aurafarm_sdk.manifest import Capability


def test_load_adapter_returns_manifest_and_class(loaded) -> None:
    manifest, adapter_class = loaded

    assert manifest.id == "homeassistant"
    assert manifest.entrypoint == "adapter:HomeAssistantAdapter"
    assert manifest.multi_instance is True
    assert manifest.secrets == ["token"]
    assert Capability.HEALTH in manifest.capabilities
    assert adapter_class.__name__ == "HomeAssistantAdapter"
    assert adapter_class.adapter_id == "homeassistant"


def test_missing_http_block_is_refused(make_adapter) -> None:
    with pytest.raises(ValueError, match="http"):
        make_adapter(config={"domains": ["light"]})


def test_unknown_top_level_key_is_refused_and_named(make_adapter) -> None:
    config = {"http": {"base_url": "https://ha.example.invalid"}, "verify": False}

    with pytest.raises(ValueError, match="verify"):
        make_adapter(config=config)


def test_empty_domains_are_refused(make_adapter) -> None:
    config = {"http": {"base_url": "https://ha.example.invalid"}, "domains": []}

    with pytest.raises(ValueError, match="domains must not be empty"):
        make_adapter(config=config)


@pytest.mark.parametrize("domain", ["Light", "light.kitchen", "", "a b", "sensor/x"])
def test_bad_domain_name_is_refused(make_adapter, domain) -> None:
    config = {"http": {"base_url": "https://ha.example.invalid"}, "domains": ["light", domain]}

    with pytest.raises(ValueError):
        make_adapter(config=config)


def test_good_domains_are_accepted(make_adapter) -> None:
    config = {"http": {"base_url": "https://ha.example.invalid"}, "domains": ["light", "my_x1"]}

    assert make_adapter(config=config).instance == "sample"


def test_constructor_does_not_read_the_secret(make_adapter, make_secrets, fake_token) -> None:
    secrets = make_secrets(fake_token)

    adapter = make_adapter(secrets=secrets)

    assert secrets.calls == 0
    assert fake_token not in repr(vars(adapter))


@pytest.mark.parametrize(
    "path",
    [
        "/api/services/light/turn_on",
        "/api/template",
        "/api/states/../services",
        "/api/states/Light.Kitchen",
        "/api/states/",
        "/api/events",
        "/api/config/core/check_config",
        "/api",
    ],
)
async def test_get_refuses_other_paths_without_a_request(adapter_module, path) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"request sent: {request.url}")

    async with httpx.AsyncClient(
        base_url="https://ha.example.invalid", transport=httpx.MockTransport(fail)
    ) as client:
        with pytest.raises(ValueError):
            await adapter_module._get(client, path)


@pytest.mark.parametrize(
    "path", ["/api/", "/api/config", "/api/states", "/api/states/light.kitchen"]
)
async def test_get_allows_the_spec_paths(adapter_module, path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(
        base_url="https://ha.example.invalid", transport=httpx.MockTransport(handler)
    ) as client:
        await adapter_module._get(client, path)

    assert seen == [path]
