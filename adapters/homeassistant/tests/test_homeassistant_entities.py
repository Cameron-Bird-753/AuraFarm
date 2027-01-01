"""Safe attributes, discover, state and metrics tests of the Home Assistant adapter."""

from __future__ import annotations

import json

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.http import AdapterHttpError


def test_safe_attributes_drops_sensitive_and_dropped_keys(adapter_module) -> None:
    attrs = {
        "friendly_name": "Driveway",
        "access_token": "<redacted>",
        "entity_picture": "/api/camera_proxy/camera.driveway?x=1",
        "entity_picture_local": "/api/media_player_proxy/media_player.den?token=fake&cache=1",
        "latitude": 1.0,
        "longitude": 2.0,
        "gps_accuracy": 10,
        "elevation": 3,
        "brightness": 180,
    }

    assert adapter_module.safe_attributes(attrs) == {"friendly_name": "Driveway", "brightness": 180}


def test_safe_attributes_keeps_only_scalars(adapter_module) -> None:
    attrs = {
        "s": "x",
        "i": 1,
        "f": 1.5,
        "b": True,
        "n": None,
        "list": [1, 2],
        "dict": {"a": 1},
        "tuple": (1,),
    }

    assert adapter_module.safe_attributes(attrs) == {
        "s": "x",
        "i": 1,
        "f": 1.5,
        "b": True,
        "n": None,
    }


def test_safe_attributes_cuts_strings_to_256(adapter_module) -> None:
    result = adapter_module.safe_attributes({"long": "a" * 300, "exact": "b" * 256})

    assert result == {"long": "a" * 256, "exact": "b" * 256}


def test_safe_attributes_handles_non_mappings(adapter_module) -> None:
    assert adapter_module.safe_attributes(None) == {}
    assert adapter_module.safe_attributes([1]) == {}


def test_dropped_attributes_constant(adapter_module) -> None:
    assert adapter_module.DROPPED_ATTRIBUTES == {
        "entity_picture",
        "entity_picture_local",
        "latitude",
        "longitude",
        "gps_accuracy",
        "elevation",
    }


# --- discover ----------------------------------------------------------------


G = "homeassistant:sample:"

DEFAULT_IDS = [
    G + "binary_sensor.front_door",
    G + "core",
    G + "light.hall",
    G + "light.kitchen",
    G + "sensor.house_mode",
    G + "sensor.living_room_temperature",
    G + "switch.coffee_maker",
]

FORBIDDEN_VALUES = ("access_token", "entity_picture", "latitude", "longitude", "32.87", "-117.22")


def states_transport(items, config=None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/config":
            return httpx.Response(200, json=config or {"version": "2025.12.1"})
        if request.url.path == "/api/states":
            return httpx.Response(200, json=items)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


async def test_discover_default_domains_exact_ids(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    entities = await make_adapter(transport).discover()

    assert transport.unmatched == []
    assert [e.id for e in entities] == DEFAULT_IDS


async def test_discover_names_kinds_and_attributes(make_adapter, sample_dir) -> None:
    entities = {e.id: e for e in await make_adapter(ReplayTransport(sample_dir)).discover()}

    core = entities[G + "core"]
    assert (core.kind, core.name, core.attributes) == (
        "homeassistant",
        "Home Assistant",
        {"version": "2025.12.1"},
    )
    temp = entities[G + "sensor.living_room_temperature"]
    assert temp.kind == "sensor"
    assert temp.name == "Living Room Temperature"
    assert temp.attributes == {"domain": "sensor", "device_class": "temperature", "unit": "°C"}
    assert entities[G + "light.hall"].name == "light.hall"
    assert entities[G + "light.kitchen"].attributes == {"domain": "light"}


async def test_other_domains_are_absent_by_default(make_adapter, sample_dir) -> None:
    ids = [e.id for e in await make_adapter(ReplayTransport(sample_dir)).discover()]

    for prefix in ("automation.", "camera.", "person."):
        assert not any(i.startswith(G + prefix) for i in ids)


async def test_domains_override_adds_camera_and_person(make_adapter, sample_dir) -> None:
    config = {"http": {"base_url": "https://ha.example.invalid"}, "domains": ["camera", "person"]}
    transport = ReplayTransport(sample_dir)
    adapter = make_adapter(transport, config=config)

    entities = await adapter.discover()

    assert [e.id for e in entities] == [G + "camera.driveway", G + "core", G + "person.alex"]
    dumped = json.dumps([e.model_dump() for e in entities])
    for entity in entities:
        dumped += json.dumps((await adapter.state(entity.id)).model_dump(mode="json"))
    assert transport.unmatched == []
    for value in FORBIDDEN_VALUES:
        assert value not in dumped


async def test_discover_skips_invalid_ids_and_dedups(make_adapter) -> None:
    items = [
        {"entity_id": "Light.Bad", "state": "on", "attributes": {}},
        {"entity_id": "light", "state": "on", "attributes": {}},
        {"entity_id": 5},
        "junk",
        {"entity_id": "light.ok", "state": "on", "attributes": {"friendly_name": "First"}},
        {"entity_id": "light.ok", "state": "on", "attributes": {"friendly_name": "Second"}},
        {"entity_id": "light.plain", "state": "on", "attributes": "not-a-dict"},
    ]

    entities = await make_adapter(states_transport(items)).discover()

    assert [(e.id, e.name) for e in entities] == [
        (G + "core", "Home Assistant"),
        (G + "light.ok", "First"),
        (G + "light.plain", "light.plain"),
    ]


async def test_discover_cuts_long_names_to_128(make_adapter) -> None:
    items = [
        {"entity_id": "light.long", "attributes": {"friendly_name": "n" * 200}},
    ]

    entities = await make_adapter(states_transport(items)).discover()

    assert entities[1].name == "n" * 128


async def test_discover_wrong_states_body_is_degraded(make_adapter) -> None:
    with pytest.raises(AdapterHttpError) as info:
        await make_adapter(states_transport({"nope": 1})).discover()

    assert info.value.code.value == "degraded"
    assert info.value.detail == "unexpected response"


async def test_discover_without_secret_raises_auth_failed(make_adapter, make_secrets) -> None:
    with pytest.raises(AdapterHttpError) as info:
        await make_adapter(states_transport([]), secrets=make_secrets(None)).discover()

    assert info.value.code.value == "auth_failed"
    assert info.value.detail == "secret 'token' not available"


# --- state -------------------------------------------------------------------


async def test_state_of_core(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(G + "core")

    assert state.entity_id == G + "core"
    assert state.observed_at.utcoffset().total_seconds() == 0
    assert state.data == {
        "version": "2025.12.1",
        "state": "RUNNING",
        "recovery_mode": False,
        "safe_mode": False,
        "time_zone": "Etc/UTC",
        "components": 7,
    }


async def test_state_of_a_light(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(G + "light.kitchen")

    assert state.data == {
        "state": "on",
        "last_changed": "2025-12-01T10:00:00+00:00",
        "last_updated": "2025-12-01T10:00:00+00:00",
        "attributes": {
            "friendly_name": "Kitchen Light",
            "brightness": 180,
            "supported_features": 0,
        },
    }


@pytest.mark.parametrize(
    "entity_id",
    [
        "homeassistant:other:light.kitchen",
        "demo:sample:light.kitchen",
        G + "../services",
        G + "Light.Kitchen",
        "not-an-id",
    ],
)
async def test_state_of_foreign_or_bad_id_raises_key_error_without_request(
    make_adapter, entity_id
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"request sent: {request.url}")

    with pytest.raises(KeyError):
        await make_adapter(httpx.MockTransport(fail)).state(entity_id)


async def test_state_404_raises_key_error(make_adapter) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(404, json={"message": "x"}))

    with pytest.raises(KeyError):
        await make_adapter(transport).state(G + "light.missing")


async def test_state_other_errors_propagate(make_adapter) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(500, json={}))

    with pytest.raises(AdapterHttpError):
        await make_adapter(transport).state(G + "light.kitchen")


# --- metrics -----------------------------------------------------------------


async def test_metrics_on_sample(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    metrics = await make_adapter(transport).metrics()

    assert transport.unmatched == []
    assert [(m.name, m.value, m.unit, m.entity_id) for m in metrics] == [
        ("entities_total", 6.0, "count", None),
        ("entities_unavailable", 1.0, "count", None),
        (
            "sensor.living_room_temperature",
            21.5,
            "\u00b0C",
            G + "sensor.living_room_temperature",
        ),
    ]


async def test_metrics_skip_non_finite_and_unitless_sensors(make_adapter) -> None:
    def sensor(name, state, unit="W"):
        attrs = {"unit_of_measurement": unit} if unit else {}
        return {"entity_id": f"sensor.{name}", "state": state, "attributes": attrs}

    items = [
        sensor("a", "12"),
        sensor("nan", "nan"),
        sensor("inf", "inf"),
        sensor("word", "idle"),
        sensor("nounit", "5", None),
        sensor("unknown", "unknown"),
        {"entity_id": "light.x", "state": "5", "attributes": {"unit_of_measurement": "W"}},
    ]

    metrics = await make_adapter(states_transport(items)).metrics()

    assert [(m.name, m.value) for m in metrics] == [
        ("entities_total", 7.0),
        ("entities_unavailable", 1.0),
        ("sensor.a", 12.0),
    ]


# --- contract ----------------------------------------------------------------


async def test_contract_on_sample(make_adapter, loaded, sample_dir) -> None:
    from aurafarm_sdk.testing import contract_problems

    manifest, _ = loaded
    transport = ReplayTransport(sample_dir)

    problems = await contract_problems(make_adapter(transport), manifest)

    assert problems == []
    assert transport.unmatched == []
    assert [c.value for c in manifest.capabilities] == ["health", "discover", "state", "metrics"]


async def test_no_sensitive_value_in_any_result_with_all_domains(make_adapter, sample_dir) -> None:
    domains = ["binary_sensor", "camera", "light", "person", "sensor", "switch"]
    config = {"http": {"base_url": "https://ha.example.invalid"}, "domains": domains}
    transport = ReplayTransport(sample_dir)
    adapter = make_adapter(transport, config=config)

    entities = await adapter.discover()
    dumped = json.dumps([e.model_dump() for e in entities])
    for entity in entities:
        dumped += json.dumps((await adapter.state(entity.id)).model_dump(mode="json"))
    dumped += json.dumps([m.model_dump() for m in await adapter.metrics()])

    assert transport.unmatched == []
    for value in FORBIDDEN_VALUES:
        assert value not in dumped
