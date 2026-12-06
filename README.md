# AuraFarm

## Run the hub

Install the pinned dependencies, then start the hub from the repo root:

```bash
python -m pip install -r requirements.txt
PYTHONPATH=hub/src:sdk/src python -m aurafarm_hub
```

The hub binds `127.0.0.1:8470` in demo mode. It refuses any other host unless
`AURAFARM_ALLOW_REMOTE=1` is set.

Run the tests from the repo root:

```bash
python -m pytest
```
