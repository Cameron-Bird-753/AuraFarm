"""Serve the built web UI (``ui/dist``) from the hub, so one process is enough.

See ``docs/architecture/first-run-spec.md`` section 5. A request path is looked up among the
names of the files that exist; it is never turned into a file path, so ``..``, drive letters
and network shares lead nowhere.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from starlette.datastructures import URLPath
from starlette.responses import FileResponse, PlainTextResponse, Response
from starlette.routing import BaseRoute, Match, NoMatchFound
from starlette.types import Receive, Scope, Send

#: The only files served. Python's own table follows the Windows registry, which may call a
#: script plain text, and browsers then refuse to run it.
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}

INDEX = "index.html"

#: The page loads its own files only, and no other site can show it in a frame.
CONTENT_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

NOT_BUILT = (
    "The AuraFarm hub is running, but its web pages are not built yet.\n"
    "Run start-aurafarm.ps1, or in the ui folder: npm ci, then npm run build.\n"
)


def ui_files(directory: Path) -> dict[str, Path]:
    """Every servable file below ``directory`` by its URL path; links and hidden files are out."""
    files: dict[str, Path] = {}
    for parent, folders, names in os.walk(directory):
        here = Path(parent)
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".")
            and not (here / name).is_symlink()
            and not (here / name).is_junction()
        ]
        for name in names:
            path = here / name
            if name.startswith(".") or path.suffix not in TYPES or path.is_symlink():
                continue
            files["/" + path.relative_to(directory).as_posix()] = path
    return files


def _response(url: str, path: Path) -> Response:
    headers = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
    # The build puts a hash of the content in the names below assets/, and only there.
    hashed = url.startswith("/assets/")
    headers["Cache-Control"] = "public, max-age=31536000, immutable" if hashed else "no-cache"
    if path.suffix == ".html":
        headers["Content-Security-Policy"] = CONTENT_POLICY
    return FileResponse(path, media_type=TYPES[path.suffix], headers=headers)


class UiRoute(BaseRoute):
    """Matches only GET and HEAD of a file that exists, so every other answer stays as it was."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            return Match.NONE, {}
        url = scope["path"]
        if url == "/api" or url.startswith("/api/"):
            return Match.NONE, {}
        url = f"/{INDEX}" if url == "/" else url
        path = ui_files(self._directory).get(url)
        if path is not None:
            return Match.FULL, {"ui_response": _response(url, path)}
        if scope["path"] == "/":
            return Match.FULL, {"ui_response": PlainTextResponse(NOT_BUILT, status_code=503)}
        return Match.NONE, {}

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        await scope["ui_response"](scope, receive, send)

    def url_path_for(self, name: str, /, **path_params: Any) -> URLPath:
        raise NoMatchFound(name, path_params)
