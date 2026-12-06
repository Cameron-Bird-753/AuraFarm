# Stack: Python hub with FastAPI, React UI with Vite

- Status: accepted (owner, 2026-12-06)
- Date: 2026-12-06

## Context
The hub must talk to many service APIs, expose REST now and MCP later, and accept community adapters. The owner's PC is Windows; CT 200 (dev) and GitHub CI are Linux.

## Decision
- Hub, SDK and adapters: Python 3.12, FastAPI served by uvicorn, pydantic models, httpx for service calls, PyYAML for manifests and inventory.
- UI: React 19 + TypeScript + Vite (React chosen over Angular, owner 2026-12-06).
- Tests: pytest (+ pytest-asyncio for async adapter code) and ruff; vitest + Testing Library for the UI.
- MCP SDK, TanStack Query, react-grid-layout and React Flow come later, each approved when a phase needs it.
- Standard, mainstream packages only. Every new dependency is named in the task and approved by the owner. Exact pins: `requirements.txt` with `==` (from the CT 200 shared venv's `pip freeze`), `ui/package-lock.json`. CI installs from the pins.
- Agents never install anything. On CT 200, tests run with the shared venv `/opt/dev/venvs/AuraFarm` and the shared read-only `ui/node_modules` (`/opt/dev/node/AuraFarm`).
- Code uses `pathlib` and runs on Windows and Linux.

## Consequences
- Two toolchains to keep green in one CI job (`test`).
- A new package means an owner approval, an admin install on CT 200 and a pin update before the task that uses it.
