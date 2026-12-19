"""Contract run over every recorded fixture folder (no hard-coded folder list)."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.testing import contract_problems

HTTP_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "http"
FOLDERS = sorted(p.name for p in HTTP_DIR.iterdir() if p.is_dir())


def test_there_is_at_least_one_fixture_folder() -> None:
    assert FOLDERS


@pytest.mark.parametrize("folder", FOLDERS)
async def test_every_fixture_folder_conforms(make_adapter, loaded, folder) -> None:
    manifest, _ = loaded
    transport = ReplayTransport(HTTP_DIR / folder)

    problems = await contract_problems(make_adapter(transport, instance=folder), manifest)

    assert problems == []
    assert transport.unmatched == []
