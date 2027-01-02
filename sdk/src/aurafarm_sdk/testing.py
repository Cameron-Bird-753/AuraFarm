"""Contract checks every adapter's test suite can run against its manifest."""

from __future__ import annotations

from .activity import Activity
from .adapter import Adapter
from .ids import parse_id
from .manifest import Capability, Manifest
from .models import Entity, Health, State

#: Capabilities that map to a method on the adapter object in contract v1.
#: ``logs``, ``actions`` and ``widgets`` have no required method (write actions,
#: backup and restore are not part of v1).
_CAPABILITY_METHODS: dict[Capability, str] = {
    Capability.HEALTH: "health",
    Capability.DISCOVER: "discover",
    Capability.STATE: "state",
    Capability.METRICS: "metrics",
    Capability.CHECKS: "checks",
    Capability.ACTIVITY: "activity",
}


async def contract_problems(adapter: object, manifest: Manifest) -> list[str]:
    """Check ``adapter`` against the contract and its manifest.

    Returns a list of human-readable problems; an empty list means the adapter
    conforms. Every problem names the cause so a test failure is actionable.
    """
    if not isinstance(adapter, Adapter):
        return [f"{type(adapter).__name__} does not satisfy the Adapter protocol"]

    problems: list[str] = []

    try:
        health = await adapter.health()
    except Exception as exc:
        problems.append(f"health() raised {type(exc).__name__}: {exc}")
    else:
        if not isinstance(health, Health):
            problems.append(f"health() returned {type(health).__name__}, expected Health")

    for capability, method_name in _CAPABILITY_METHODS.items():
        if capability not in manifest.capabilities:
            continue
        if not callable(getattr(adapter, method_name, None)):
            problems.append(
                f"manifest declares capability {capability.value!r} but the adapter "
                f"has no {method_name}() method"
            )

    entities: dict[str, Entity] = {}
    if Capability.DISCOVER in manifest.capabilities and callable(
        getattr(adapter, "discover", None)
    ):
        try:
            discovered = await adapter.discover()
        except Exception as exc:
            problems.append(f"discover() raised {type(exc).__name__}: {exc}")
        else:
            if not isinstance(discovered, list):
                problems.append(
                    f"discover() returned {type(discovered).__name__}, expected list[Entity]"
                )
            else:
                for entity in discovered:
                    if not isinstance(entity, Entity):
                        problems.append(
                            f"discover() returned {type(entity).__name__}, expected Entity"
                        )
                        continue
                    try:
                        adapter_part, instance_part, _ = parse_id(entity.id)
                    except ValueError as exc:
                        problems.append(f"entity id {entity.id!r} is not a valid GlobalId: {exc}")
                        continue
                    if adapter_part != adapter.adapter_id:
                        problems.append(
                            f"entity id {entity.id!r}: adapter {adapter_part!r} does not "
                            f"match adapter {adapter.adapter_id!r}"
                        )
                    if instance_part != adapter.instance:
                        problems.append(
                            f"entity id {entity.id!r}: instance {instance_part!r} does not "
                            f"match adapter instance {adapter.instance!r}"
                        )
                    if entity.id in entities:
                        problems.append(f"duplicate entity id {entity.id!r}")
                        continue
                    entities[entity.id] = entity

    if (
        entities
        and Capability.STATE in manifest.capabilities
        and callable(getattr(adapter, "state", None))
    ):
        for entity_id in entities:
            try:
                state = await adapter.state(entity_id)
            except Exception as exc:
                problems.append(f"state({entity_id!r}) raised {type(exc).__name__}: {exc}")
                continue
            if not isinstance(state, State):
                problems.append(
                    f"state({entity_id!r}) returned {type(state).__name__}, expected State"
                )
            elif state.entity_id != entity_id:
                problems.append(f"state({entity_id!r}) returned state for {state.entity_id!r}")

    if Capability.ACTIVITY in manifest.capabilities and callable(
        getattr(adapter, "activity", None)
    ):
        try:
            activity = await adapter.activity()
        except Exception as exc:
            problems.append(f"activity() raised {type(exc).__name__}: {exc}")
        else:
            if not isinstance(activity, Activity):
                problems.append(f"activity() returned {type(activity).__name__}, expected Activity")

    return problems
