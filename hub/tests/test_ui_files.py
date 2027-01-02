"""The hub serves the built UI: only files that exist, and nothing of it below /api."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_hub.ui import ui_files
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path, login_client) -> TestClient:
    dist = tmp_path / "ui" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "api").mkdir()
    (dist / "index.html").write_text("<title>AuraFarm</title>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("run()", encoding="utf-8")
    (dist / "assets" / "index-abc123.css").write_text("a{}", encoding="utf-8")
    (dist / "api" / "services").write_text("x", encoding="utf-8")
    (dist / "api" / "nothing.json").write_text("{}", encoding="utf-8")
    (dist / ".hidden.json").write_text("{}", encoding="utf-8")
    (dist / "notes.py").write_text("x", encoding="utf-8")
    (tmp_path / "ui" / "secret.txt").write_text("made-up secret", encoding="utf-8")
    return login_client(ui_dir=dist)


def test_the_page_needs_no_login_and_is_never_cached(client: TestClient) -> None:
    for path in ("/", "/index.html"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "AuraFarm" in response.text
    assert client.head("/").status_code == 200


def test_assets_are_cached_and_have_their_type(client: TestClient) -> None:
    script = client.get("/assets/index-abc123.js")
    assert script.headers["content-type"] == "text/javascript; charset=utf-8"
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert client.get("/assets/index-abc123.css").headers["content-type"].startswith("text/css")


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/..%5csecret.txt",
        "/assets/..%2f..%2fsecret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/C:/Windows/win.ini",
        "/%5c%5cserver%5cshare%5cx.txt",
        "//server/share/x.txt",
        "/index.html::$DATA",
        "/index.html%00.js",
        "/INDEX.HTML",
        "/.hidden.json",
        "/notes.py",
        "/assets",
        "/nothing",
    ],
)
def test_nothing_else_is_served(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    assert "made-up secret" not in response.text


def test_the_api_stays_as_it_was(client: TestClient) -> None:
    missing = client.get("/api/nothing.json")
    assert (missing.status_code, missing.json()) == (404, {"detail": "Not Found"})
    assert client.get("/api").status_code == 404
    assert client.get("/api/services").status_code == 401
    assert client.get("/api/auth/login").status_code == 405
    assert client.post("/", json={}).status_code == 404


def test_a_link_out_of_the_folder_is_not_followed(client: TestClient, tmp_path: Path) -> None:
    dist = tmp_path / "ui" / "dist"
    try:
        (dist / "link.txt").symlink_to(tmp_path / "ui" / "secret.txt")
        (dist / "folder").symlink_to(tmp_path / "ui", target_is_directory=True)
    except OSError:
        pytest.skip("this account cannot make links")
    assert "/link.txt" not in ui_files(dist)
    assert not any(name.startswith("/folder") for name in ui_files(dist))


def test_without_a_build_the_page_says_so(tmp_path: Path, login_client) -> None:
    client = login_client(ui_dir=tmp_path / "none")
    response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.text
    assert client.get("/api/health").status_code == 200
