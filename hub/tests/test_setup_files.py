"""Edits of the person's YAML files keep everything else, and the draft's rules."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from aurafarm_hub.inventory import Host, Inventory
from aurafarm_hub.setup import files
from aurafarm_hub.setup.draft import Found, draft, guests, slug, without_cluster_copies
from aurafarm_hub.setup.wizard import parse_choice
from aurafarm_sdk.models import Entity

NEW = [{"id": "on", "name": "Küche: #1", "host": "pve", "category": "container"}]


@pytest.mark.parametrize(
    "old",
    [
        "",
        "# only a comment\n",
        "# note\n[]\n",
        "- id: a   # mine\n  name: A\n",
        "- id: a\n  name: A",
        "  - id: a\n    ports: [1, 2]\n\n  # last words\n",
        "- id: a\r\n  name: A\r\n",
    ],
)
def test_items_are_added_below_what_is_there(old: str) -> None:
    new = files.append_items("services.yaml", old, NEW)

    assert yaml.safe_load(new) == [*(yaml.safe_load(old) or []), *NEW]
    for line in old.splitlines():
        if line.strip() not in ("", "[]"):
            assert line in new.splitlines()
    if "\r\n" in old:
        assert "\n" not in new.replace("\r\n", "")


@pytest.mark.parametrize("old", ["[{id: a, name: A}]\n", "id: a\n"])
def test_a_list_that_cannot_be_extended_is_refused(old: str) -> None:
    with pytest.raises(files.FileError, match="services.yaml"):
        files.append_items("services.yaml", old, NEW)


INSTANCES = """\
# mine
- adapter: homeassistant
  instance: ha
  config:
    domains: [light]
    http:
      base_url: "http://old.test:8123"  # in the hall
      allow_http: true
- adapter: proxmox
  instance: pve
  config: {http: {base_url: https://pve.test}}
"""


def test_changing_an_address_and_a_certificate() -> None:
    http = {"base_url": "https://new.test", "allow_http": None, "ca_bundle": "C:\\my ca.pem"}
    new = files.change_http(INSTANCES, "homeassistant", "ha", http)

    lines = new.splitlines()
    assert "      base_url: https://new.test  # in the hall" in lines
    assert "allow_http" not in new
    data = yaml.safe_load(new)
    assert data[0]["config"] == {
        "domains": ["light"],
        "http": {"base_url": "https://new.test", "ca_bundle": "C:\\my ca.pem"},
    }
    assert data[1] == yaml.safe_load(INSTANCES)[1]


def test_an_edit_that_would_go_wrong_is_refused() -> None:
    http = {"base_url": "https://pve.test", "ca_bundle": "C:\\x.pem"}
    with pytest.raises(files.FileError):
        files.change_http(INSTANCES, "proxmox", "pve", http)


def test_backups_never_replace_each_other(tmp_path: Path) -> None:
    from datetime import datetime

    (tmp_path / "inventory").mkdir()
    (tmp_path / "inventory" / "hosts.yaml").write_text("one", encoding="utf-8")
    now = datetime(2027, 1, 2, 3, 4, 5)
    made = [files.back_up(tmp_path / "inventory", tmp_path, now) for _ in range(3)]
    assert len(set(made)) == 3
    assert all((folder / "hosts.yaml").read_text(encoding="utf-8") == "one" for folder in made)


def test_slugs() -> None:
    assert slug("Küche & Flur (2)", (), "x") == "kuche-flur-2"
    assert slug("web", {"web", "web-2"}, "x") == "web-3"
    assert slug("客厅", (), "vm-105") == "vm-105"
    assert len(slug("a" * 300, {"a" * 56}, "x")) <= 63


def _proxmox(instance: str, *nodes: str, vm: int = 100, **attributes: object) -> Found:
    entities = [
        Entity(id=f"proxmox:{instance}:node/{node}", kind="node", name=node) for node in nodes
    ]
    values = {"node": nodes[0], "status": "running", "template": None, **attributes}
    entities.append(
        Entity(id=f"proxmox:{instance}:vm/{vm}", kind="vm", name="web", attributes=values)
    )
    return Found("proxmox", instance, "https://x", entities)


def test_a_cluster_is_listed_once_but_two_servers_named_pve_are_two() -> None:
    kept, copies = without_cluster_copies([_proxmox("a", "n1", "n2"), _proxmox("b", "n2", "n1")])
    assert ([item.instance for item in kept], copies) == (["a"], ["b"])

    both = [_proxmox("a", "pve"), _proxmox("b", "pve")]
    kept, copies = without_cluster_copies(both)
    assert copies == []
    added = draft(kept, Inventory(), {"proxmox:a:vm/100", "proxmox:b:vm/100"})
    assert [item["id"] for item in added.hosts] == ["pve", "pve-2"]
    assert [(item["id"], item["host"]) for item in added.services] == [
        ("web", "pve"),
        ("web-2", "pve-2"),
    ]


def test_a_removed_host_comes_back_only_for_a_chosen_machine() -> None:
    found = [_proxmox("a", "pve")]
    node = "proxmox:a:node/pve"
    assert draft(found, Inventory(), (), {node}).hosts == []
    assert [
        item["entity"] for item in draft(found, Inventory(), ["proxmox:a:vm/100"], {node}).hosts
    ] == [node]
    mine = Inventory(hosts=[Host(id="big", name="Big one", kind="server", entity=node)])
    added = draft(found, mine, ["proxmox:a:vm/100"])
    assert added.hosts == []
    assert added.services[0]["host"] == "big"


def test_templates_and_known_machines_are_not_offered() -> None:
    assert guests([_proxmox("a", "pve", template=True)], Inventory()) == []
    assert len(guests([_proxmox("a", "pve")], Inventory())) == 1


def test_choices() -> None:
    assert parse_choice("1, 3,5-7", 7) == {0, 2, 4, 5, 6}
    for bad in ("0", "8", "3-1", "x", "1;2", "-1"):
        with pytest.raises(ValueError):
            parse_choice(bad, 7)
