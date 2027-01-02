# AuraFarm

## Start with your own lab

You need Windows, [Python 3.13](https://www.python.org/downloads/) and [Node.js 24](https://nodejs.org/). In PowerShell, in this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\start-aurafarm.ps1
```

The first time it installs what it needs, asks for the addresses and logins of Proxmox, Home Assistant and Frigate, tests them,
lists your machines, makes the first admin and opens the browser. Later it just starts. Add `-Setup` to connect more or to
correct something: what you wrote in your files stays. AuraFarm only reads from your services. Settings, secrets and the
inventory are in a private folder that you choose, outside this one
([details](docs/architecture/first-run-spec.md)). If you saved secret files before, choose the folder that contains `secrets`.

## Run the hub by hand

Install the pinned dependencies, then start the hub from the repo root:

```bash
python -m pip install -r requirements.txt
PYTHONPATH=hub/src:sdk/src python -m aurafarm_hub
```

The hub binds `127.0.0.1:8470` in demo mode, or in live mode with your lab once setup has run (`AURAFARM_MODE=demo`
brings the demo back). It refuses any other host unless
`AURAFARM_ALLOW_REMOTE=1` is set.

### Sign in

Every page needs a login, and only an admin can write
(`docs/decisions/local-login.md`). Make the first admin on the hub's machine,
with the same `AURAFARM_*` variables as the hub:

```bash
PYTHONPATH=hub/src:sdk/src python -m aurafarm_hub user add <name> --role admin
```

Run it as the same account as the hub: on Linux and macOS only the owner of the
database file can read it.

It asks for a password of at least 12 characters and prints the database it
used. `user passwd <name>` resets a forgotten password and `user list` shows the
users; an admin does the rest on the Users page. In a script, `--password-stdin`
reads the password as one line; it is never an argument. Windows PowerShell 5.1
pipes letters such as `ä` as `?`, which would store another password: prefer the
prompt, or run `$OutputEncoding = [Text.UTF8Encoding]::new()` first.

To try demo mode without a login, start the hub with `AURAFARM_MODE=demo`
and `AURAFARM_AUTH=off`. It
accepts that only in demo mode on a loopback address.

### Choose what the public status page shows

The page `#/status` is open to people without a login. It shows nothing until you
add a file `status.yaml` to the inventory folder and start the hub again:

```yaml
- service: dns          # an id from services.yaml
  name: Name lookups    # the only text that visitors see, with up or down
```

A service that is degraded shows as up there: it answers, and its problem is not public.
Live mode ignores the `status.yaml` of `inventory/demo` and says so at start.

### Use it from another machine

Without more settings you can sign in and write only on the hub's machine. From
elsewhere it works through one https address, behind a reverse proxy:

- Set `AURAFARM_PUBLIC_ORIGIN=https://farm.example` (your address, exactly as the
  browser shows it, without a trailing slash).
- The proxy ends TLS and sends everything to the hub, which serves the built UI
  (`ui/dist`) too. Or it serves the UI itself and sends only `/api` straight to the hub. Do not send `/api` through the Vite dev server: it rewrites `Host`, and
  signing in then answers 403.
- The proxy must answer for that one name only and send it as `Host`. If it passed
  on any `Host`, somebody on the network could send `localhost` and count as a
  program on the hub's machine.
- The proxy must set `X-Forwarded-For` to the client's address, or append it.
  Without the header the hub refuses to sign anyone in, because all users would
  share one address and a stranger's 20 wrong tries would lock everybody out.
- A proxy on the hub's machine needs no more settings. A proxy in a container
  usually counts as another machine. For those, also set `AURAFARM_HOST` to the
  address to listen on, `AURAFARM_ALLOW_REMOTE=1`, and `FORWARDED_ALLOW_IPS` to the
  proxy's address (never `*`: anyone could then claim any client address); without
  it signing in answers 403 and says so. That hop
  is plain http, so let the firewall open the hub's port to the proxy only.

Two samples for a proxy on the hub's machine, not tested with a real proxy. nginx:

```nginx
server {
    listen 443 ssl default_server;
    ssl_reject_handshake on;   # any other name; needs nginx 1.19.4
}
server {
    listen 443 ssl;
    server_name farm.example;
    ssl_certificate     /etc/ssl/farm.example.pem;
    ssl_certificate_key /etc/ssl/farm.example.key;
    root /srv/aurafarm/ui;
    location /api/ {
        proxy_pass http://127.0.0.1:8470;
        proxy_set_header Host farm.example;   # with :port if it is not 443
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

Caddy, which sets `X-Forwarded-For` itself:

```
farm.example {
    handle /api/* {
        reverse_proxy 127.0.0.1:8470 {
            header_up Host farm.example
        }
    }
    handle {
        root * /srv/aurafarm/ui
        file_server
    }
}
```

### Modes

Demo mode probes nothing. Live mode runs
DNS, port, HTTP and TLS checks against targets from the inventory only.

The Backups page calls a backup old after 8 days. Set
`AURAFARM_BACKUP_MAX_AGE_DAYS` to change that, for example to `2` with daily
backups (`docs/architecture/backups-spec.md`).

To try live mode without a lab, see `mocklab/README.md`.

### Logs

The Logs page shows the hub's own events, and the log lines that your devices
send to the hub by syslog. The receiver is off until you give it an address:

```bash
AURAFARM_SYSLOG=10.0.0.5:5514                  # the hub's own address, UDP and TCP
AURAFARM_SYSLOG_ALLOW=10.0.0.9,10.0.20.0/24    # senders besides the inventory's hosts
AURAFARM_LOG_DAYS=14                           # how long lines are kept
AURAFARM_LOG_ROWS=200000                       # how many lines are kept (about 50 MB)
```

Restart the hub, then set remote syslog on each device to that address and port.
Syslog is neither encrypted nor signed, and **anyone who can reach the port can
forge the sender of a UDP line**: let the firewall open it to your devices only,
and do not take a line for proof. The hub hides obvious passwords and tokens
before it stores a line, but not every secret, so only admins can read logs.
Limits and details: `docs/architecture/logs-spec.md`.

Run the tests from the repo root:

```bash
python -m pytest
```

## Work on the UI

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
