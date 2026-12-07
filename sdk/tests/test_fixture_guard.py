"""Guard: committed HTTP fixtures must not contain unredacted secret values.

CI and agents never record fixtures, so a leaked token would otherwise slip in
with an adapter. The scan is unit-tested on temporary files so the guard is
proven even while no adapter has HTTP fixtures yet.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aurafarm_sdk.fixtures import REDACTED, is_sensitive_key

REPO_ROOT = Path(__file__).resolve().parents[2]
ADAPTERS_DIR = REPO_ROOT / "adapters"


def scan_fixtures(root: Path) -> list[str]:
    """Return one problem per sensitive key whose value is not ``"<redacted>"``."""
    problems: list[str] = []
    for http_dir in sorted(root.glob("*/fixtures/http")):
        for path in sorted(http_dir.rglob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                problems.append(f"{path}: invalid JSON: {exc}")
                continue
            _scan_value(data, path, "", problems)
    return problems


def _scan_value(value: Any, path: Path, where: str, problems: list[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            location = f"{where}.{key}" if where else key
            if is_sensitive_key(key) and item != REDACTED:
                problems.append(f"{path}: sensitive key {location!r} is not {REDACTED!r}")
            _scan_value(item, path, location, problems)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_value(item, path, f"{where}[{index}]", problems)


def write_fixture(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_repository_http_fixtures_are_redacted() -> None:
    assert scan_fixtures(ADAPTERS_DIR) == []


def test_scan_passes_a_clean_file_and_flags_a_leaking_one(tmp_path: Path) -> None:
    clean = tmp_path / "demo" / "fixtures" / "http" / "lab" / "get_clean.json"
    write_fixture(
        clean,
        {
            "method": "GET",
            "path": "/api/status",
            "query": {},
            "status": 200,
            "body": {"ok": "value", "token": REDACTED, "items": [{"name": "keep"}]},
        },
    )
    leaking = tmp_path / "demo" / "fixtures" / "http" / "lab" / "get_leaking.json"
    write_fixture(
        leaking,
        {
            "method": "GET",
            "path": "/api/status",
            "query": {},
            "status": 200,
            "body": {"nested": [{"x_api_key": "leaked-value"}]},
        },
    )

    problems = scan_fixtures(tmp_path)

    assert len(problems) == 1
    assert "get_leaking.json" in problems[0]
    assert "x_api_key" in problems[0]
    assert "get_clean.json" not in problems[0]


def test_scan_flags_a_sensitive_query_key(tmp_path: Path) -> None:
    write_fixture(
        tmp_path / "demo" / "fixtures" / "http" / "lab" / "get_query.json",
        {"method": "GET", "path": "/api/status", "query": {"token": "leak"}, "status": 200},
    )

    problems = scan_fixtures(tmp_path)

    assert len(problems) == 1
    assert "query.token" in problems[0]
