"""Safe attributes, discover, state and metrics tests of the Home Assistant adapter."""

from __future__ import annotations


def test_safe_attributes_drops_sensitive_and_dropped_keys(adapter_module) -> None:
    attrs = {
        "friendly_name": "Driveway",
        "access_token": "<redacted>",
        "entity_picture": "/api/camera_proxy/camera.driveway?x=1",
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
        "latitude",
        "longitude",
        "gps_accuracy",
        "elevation",
    }
