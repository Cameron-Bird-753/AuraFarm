"""Two Proxmox instances load side by side in the hub registry, each with its own token."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_hub.config import Settings
from aurafarm_hub.registry import Registry

ADAPTERS_DIR = Path(__file__).resolve().parents[2]

TOKENS = {
    "pve1": "aurafarm@pve!hub=11111111-1111-1111-1111-111111111111",
    "pve2": "aurafarm@pve!hub=22222222-2222-2222-2222-222222222222",
}


def test_two_instances_load_with_their_own_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "AURAFARM_SECRET_PROXMOX__PVE1__API_TOKEN",
        "AURAFARM_SECRET_PROXMOX__PVE2__API_TOKEN",
        "AURAFARM_SECRET_API_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)

    inventory = tmp_path / "inventory"
    secrets = tmp_path / "secrets"
    inventory.mkdir()
    secrets.mkdir()
    ca_bundle = tmp_path / "pve1-ca.pem"
    ca_bundle.write_text("not a real certificate\n", encoding="utf-8")
    (inventory / "instances.yaml").write_text(
        "- adapter: proxmox\n"
        "  instance: pve1\n"
        "  config:\n"
        "    http:\n"
        "      base_url: https://pve1.example.invalid:8006\n"
        f"      ca_bundle: {ca_bundle.as_posix()}\n"
        "- adapter: proxmox\n"
        "  instance: pve2\n"
        "  config:\n"
        "    http:\n"
        "      base_url: https://pve2.example.invalid\n",
        encoding="utf-8",
    )
    for instance, token in TOKENS.items():
        (secrets / f"proxmox__{instance}__api_token").write_text(token + "\n", encoding="utf-8")

    settings = Settings(
        inventory_dir=inventory,
        adapters_dir=ADAPTERS_DIR,
        secrets_dir=secrets,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "aurafarm.db",
    )
    registry = Registry(settings)

    assert {"proxmox:pve1", "proxmox:pve2"} <= set(registry.instances)
    for instance, token in TOKENS.items():
        adapter = registry.instances[f"proxmox:{instance}"]
        assert adapter.auth_headers() == {"Authorization": f"PVEAPIToken={token}"}
