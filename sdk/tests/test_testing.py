"""Tests for the contract checks adapters run against their manifest."""

from __future__ import annotations

from datetime import UTC, datetime

from aurafarm_sdk.ids import format_id
from aurafarm_sdk.manifest import Capability, Manifest
from aurafarm_sdk.models import Entity, Health, HealthStatus, State
from aurafarm_sdk.testing import contract_problems

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def make_manifest(*capabilities: Capability) -> Manifest:
    return Manifest(
        id="demo",
        name="Demo",
        version="0.1.0",
        contract=1,
        entrypoint="adapter:DemoAdapter",
        capabilities=list(capabilities),
    )


class ConformingAdapter:
    """In-test adapter that follows contract v1."""

    adapter_id = "demo"
    instance = "one"

    async def health(self) -> Health:
        return Health(status=HealthStatus.UP, checked_at=NOW)

    async def discover(self) -> list[Entity]:
        return [
            Entity(id=format_id("demo", "one", "vm/1"), kind="vm", name="web-1"),
            Entity(id=format_id("demo", "one", "vm/2"), kind="vm", name="web-2"),
        ]

    async def state(self, entity_id: str) -> State:
        return State(entity_id=entity_id, data={"status": "running"}, observed_at=NOW)


class WrongInstanceAdapter(ConformingAdapter):
    async def discover(self) -> list[Entity]:
        return [Entity(id=format_id("demo", "two", "vm/1"), kind="vm", name="web-1")]


class DuplicateIdsAdapter(ConformingAdapter):
    async def discover(self) -> list[Entity]:
        entity_id = format_id("demo", "one", "vm/1")
        return [
            Entity(id=entity_id, kind="vm", name="web-1"),
            Entity(id=entity_id, kind="vm", name="web-1"),
        ]


class DeclaresDiscoverWithoutMethod:
    adapter_id = "demo"
    instance = "one"

    async def health(self) -> Health:
        return Health(status=HealthStatus.UP, checked_at=NOW)


async def test_conforming_adapter_has_no_problems() -> None:
    manifest = make_manifest(Capability.HEALTH, Capability.DISCOVER, Capability.STATE)

    problems = await contract_problems(ConformingAdapter(), manifest)

    assert problems == []


async def test_wrong_instance_in_entity_ids_is_reported() -> None:
    manifest = make_manifest(Capability.HEALTH, Capability.DISCOVER)

    problems = await contract_problems(WrongInstanceAdapter(), manifest)

    assert len(problems) == 1
    assert "instance" in problems[0]
    assert "two" in problems[0]


async def test_duplicate_entity_ids_are_reported() -> None:
    manifest = make_manifest(Capability.HEALTH, Capability.DISCOVER)

    problems = await contract_problems(DuplicateIdsAdapter(), manifest)

    assert any("duplicate entity id" in problem for problem in problems)


async def test_declared_capability_without_method_is_reported() -> None:
    manifest = make_manifest(Capability.HEALTH, Capability.DISCOVER)

    problems = await contract_problems(DeclaresDiscoverWithoutMethod(), manifest)

    assert len(problems) == 1
    assert "discover" in problems[0]
    assert "manifest declares capability" in problems[0]


async def test_object_that_is_not_an_adapter_is_reported() -> None:
    manifest = make_manifest(Capability.HEALTH)

    problems = await contract_problems(object(), manifest)  # type: ignore[arg-type]

    assert len(problems) == 1
    assert "Adapter protocol" in problems[0]
