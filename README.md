# AuraFarm

## Run the hub

Install the pinned dependencies, then start the hub from the repo root:

```bash
python -m pip install -r requirements.txt
PYTHONPATH=hub/src:sdk/src python -m aurafarm_hub
```

The hub binds `127.0.0.1:8470` in demo mode. It refuses any other host unless
`AURAFARM_ALLOW_REMOTE=1` is set.

The hub has no login yet. Cases and diagnostic checks can only be written from
this machine, to a hub bound to a loopback address
(`docs/decisions/local-writes.md`). Demo mode probes nothing. Live mode runs
DNS, port, HTTP and TLS checks against targets from the inventory only.

To try live mode without a lab, see `mocklab/README.md`.

Run the tests from the repo root:

```bash
python -m pytest
```

## Run the UI

Start the hub (above) in one terminal, then from the repo root in a second one:

```bash
cd ui
npm ci    # only needed on a fresh clone
npm run dev
```

Vite serves the UI on `http://127.0.0.1:5173` and proxies `/api` to the hub on
`http://127.0.0.1:8470`. Run the UI checks (ESLint, TypeScript, vitest) with:

```bash
cd ui
npm test
```
