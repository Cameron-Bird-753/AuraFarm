# mocklab

A fake Proxmox, Home Assistant and Frigate for testing the hub in live mode without the real lab. It answers from the recorded fixtures in `adapters/<id>/fixtures/http/<instance>/`, listens only on `127.0.0.1` (there is no `--host` option) and can be told to misbehave (slow, down, error, auth). It is read-only like the adapters and never contacts another host.

Run everything from the repo root. The Python code is not installed as a package, so put the source folders on `PYTHONPATH` (the examples use the Windows `;` separator).

## 1. Make a local certificate (once)

Frigate refuses plain http, so its mock server uses https. The hub refuses to start if the certificate file is missing, so make it first (Git for Windows ships OpenSSL; in Git Bash put `MSYS_NO_PATHCONV=1` in front, or `-subj` is mangled). `mocklab/.tls/` is git-ignored.

```
mkdir -p mocklab/.tls
MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout mocklab/.tls/key.pem -out mocklab/.tls/cert.pem -days 30 -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
```

## 2. Start the fake servers

`--tls-cert/--tls-key` make every server of that process https. Proxmox and Home Assistant use plain http in `inventory/mocklab/instances.yaml`, so run two processes:

```
# terminal 1: Proxmox on 8801, Home Assistant on 8802 (http)
$env:PYTHONPATH = "mocklab/src"
python -m aurafarm_mocklab --serve proxmox:sample:8801 --serve homeassistant:sample:8802

# terminal 2: Frigate on 8803 (https)
$env:PYTHONPATH = "mocklab/src"
python -m aurafarm_mocklab --serve frigate:sample:8803 --tls-cert mocklab/.tls/cert.pem --tls-key mocklab/.tls/key.pem
```

Bash equivalent: `PYTHONPATH=mocklab/src python -m aurafarm_mocklab ...`. Ctrl+C stops the servers of that process. Optional: `--fault proxmox=down` starts an adapter's servers in a fault mode.

## 3. Start the hub in live mode

Secrets are read from environment variables `AURAFARM_SECRET_<ADAPTER>__<INSTANCE>__<NAME>`. mocklab ignores their values, but the Proxmox adapter checks that its token has the form `USER@REALM!TOKENID=SECRET`:

| Variable | Value |
|---|---|
| `AURAFARM_SECRET_PROXMOX__SAMPLE__API_TOKEN` | `mocklab@pve!mocklab=mocklab` |
| `AURAFARM_SECRET_HOMEASSISTANT__SAMPLE__TOKEN` | `mocklab` |
| `AURAFARM_SECRET_FRIGATE__SAMPLE__USERNAME` | `mocklab` |
| `AURAFARM_SECRET_FRIGATE__SAMPLE__PASSWORD` | `mocklab` |

PowerShell:

```
$env:PYTHONPATH = "hub/src;sdk/src"
$env:AURAFARM_SECRET_PROXMOX__SAMPLE__API_TOKEN = "mocklab@pve!mocklab=mocklab"
$env:AURAFARM_SECRET_HOMEASSISTANT__SAMPLE__TOKEN = "mocklab"
$env:AURAFARM_SECRET_FRIGATE__SAMPLE__USERNAME = "mocklab"
$env:AURAFARM_SECRET_FRIGATE__SAMPLE__PASSWORD = "mocklab"
$env:AURAFARM_MODE = "live"
$env:AURAFARM_INVENTORY = "inventory/mocklab"
$env:AURAFARM_DATA = "data/mocklab"
$env:AURAFARM_POLL_SECONDS = "5"
python -m aurafarm_hub user add admin --role admin
python -m aurafarm_hub
```

Live mode always needs a login. The `user add` line makes the first admin in mocklab's own database and asks for a password of at least 12 characters; run it once, with the same variables as the hub (`AURAFARM_DATA` decides which database it uses).

Bash: the same with `export NAME=value` and `PYTHONPATH="hub/src;sdk/src"`. `AURAFARM_DATA` gives mocklab its own data folder, so demo and mocklab history do not mix. Run the hub from the repo root: `ca_bundle` in the inventory is a relative path.

Then the UI: `npm --prefix ui run dev` and open http://127.0.0.1:5173 and sign in (the dev server proxies `/api` to the hub on 8470).

## 4. Flip a fault and watch

```
python -m aurafarm_mocklab fault --port 8801 down
python -m aurafarm_mocklab fault --port 8803 auth --ca mocklab/.tls/cert.pem
python -m aurafarm_mocklab fault --port 8801 ok
```

(`PYTHONPATH=mocklab/src` must be set in that terminal.) Use `--ca` for the https server on 8803. Modes: `ok`, `slow` (sleeps 3 s before answering; the instances use `timeout: 2`, so it shows as a timeout), `down` (503), `error` (500), `auth` (401). Within about one poll (5 s) the UI shows, for the Proxmox services (DNS, Web, Media server):

| Mode | Health | Reason |
|---|---|---|
| ok | up | none |
| slow | down | timeout |
| down, error | degraded | degraded |
| auth | down | auth_failed |

Setting a fault on port 8802 affects Home Assistant, on 8803 the Frigate services. `GET http://127.0.0.1:<port>/_mocklab/fault` shows the current mode.

## Backups and changes

The Proxmox sample has one guest in each state: Web is fine, DNS failed last night, Media server is old and its job is turned off, and the template has no backup. Times are moved to now when mocklab starts.

To see what a token without rights looks like, serve the second folder with `--serve proxmox:restricted:8804`, add an instance `restricted` with `base_url: http://127.0.0.1:8804` to a copy of `inventory/mocklab/instances.yaml`, and set `AURAFARM_SECRET_PROXMOX__RESTRICTED__API_TOKEN` like the one for `SAMPLE`. Its guest is "Not known", not "None found".

## Checks and cases

The inventory's addresses and URLs are loopback, so port, HTTP and TLS checks reach only this machine. A DNS lookup of a service without a URL asks the system resolver for the made-up host name (`pve-sample`, `nvr-sample`), and fails. With everything healthy: HTTP and port on Web, Home automation and Frigate pass; TLS on Frigate warns (the certificate is self-signed). TLS on Web and Home automation fails, as expected: those mocks speak plain http. After `fault --port 8801 down`, the HTTP check on Web fails with `HTTP 503`. DNS and Media server list ports that nothing answers, so their checks fail. Front door camera has no port or URL, so only DNS lookup is enabled for it. Cases are stored in `data/mocklab/aurafarm.db`.

## Fixtures

One JSON file per request (`docs/architecture/hub-live-spec.md` section 3). An unmatched request gets 404 `{"error": "no fixture"}`. A `clock` in a fixture is the time it was made: times in its body move with it (`docs/architecture/backups-spec.md` section 8). A `POST /api/login` fixture also sets the cookie `frigate_token=mocklab`.

## Tests

`python -m pytest -q mocklab` (TestClient, no network).
