# First run with your own lab

Goal: from a fresh clone to a signed-in page that shows the person's own lab, with one script and a few questions. The
adapters (`adapter-*-spec.md`), the login (`auth-spec.md`) and the pages stay as they are; this adds what was missing
around them. No new packages, no database change.

## 1. The private folder
Everything that belongs to one person's lab lives in one folder **outside the repository**:

| Path | What |
|---|---|
| `aurafarm.yaml` | the hub's settings (section 2), no secrets |
| `secrets/` | one file per secret, `<adapter>__<instance>__<name>` (`hub-foundation-spec.md` section 6) |
| `inventory/` | `hosts.yaml`, `vlans.yaml`, `services.yaml`, `instances.yaml` |
| `data/aurafarm.db` | users, health history, cases |
| `inventory-backups/<time>/` | the inventory as it was before each change by setup |
| `setup-memory.yaml` | entity ids that setup has offered before (section 4) |

Setup refuses a folder inside the repository and warns about one inside any other Git repository. It does not change the
folder's Windows permissions; on Linux and macOS secret files get mode 0600.

## 2. Settings file
- Keys: the field names of `Settings` except `repo_root` and `auth`. Relative paths count from the file. An unknown key is an
  error. **An environment variable always wins over the file.**
- `AURAFARM_CONFIG` names the file. Without it `python -m aurafarm_hub` uses the one that setup remembered in
  `data/private-folder.txt` of the clone (git-ignored), except when `AURAFARM_MODE` or `AURAFARM_INVENTORY` is set: whoever
  sets those configures the hub by hand (demo, mocklab). `load_settings` itself never reads the remembered path.

## 3. `python -m aurafarm_hub setup [--private-folder PATH] [--if-needed]`
1. Asks for the private folder. `--if-needed` does nothing when the hub is configured already.
2. For Proxmox VE (any number), Home Assistant and Frigate: connect it or not, the address, and each missing secret. Instances
   that exist, or that have a secret file, keep their name. Secrets are typed hidden, kept in memory until the end, never printed,
   logged or taken as an argument. A saved secret is used unless the person says otherwise.
3. Tests the connection with the real adapter (`health()`, then `discover()`, 5 seconds each like the hub). The adapter gets a
   transport that only notes status, content type and the network error, never headers that carry a secret, so setup can say
   which of these it is and what to do: name not found, nothing answers, no answer in time, certificate (unknown issuer, expired,
   other name), not https, a sign-in page of the proxy, the proxy cannot reach the service, secret refused, too few
   rights, unsupported version, another kind of answer.
4. After a failure: try again, change the address or the secret, give a CA file, save it anyway (the hub keeps trying), or leave
   it out. One failing service never stops the others.
   "Leave it" goes back to the address and the secret from before the first question. A `ca_bundle` is trusted also when its
   form is not strict X.509 (Proxmox makes such a CA); chain, dates and name are always checked. A system proxy is ignored, by setup and hub.
5. Shows what it will write, asks, and writes only then. Ctrl+C before that changes nothing; a stop during the writing says that
   it is partly written, and setup can be run again. Addresses are written before secrets, and when both changed, a running hub
   must be stopped first: it would send the new secret to the old address.
6. A replaced secret stays beside the new one as `<name>.old-<time>`, with the same access rights. Names with a dot are never read as secrets. An old file that is not readable text is kept the same way. If Windows stops half way, the old file gets its name back.
7. Says when the folder has no saved secrets, when a secret file is in the wrong place or ends in `.txt`, and which `AURAFARM_*`
   variables win over what was written.

## 4. Inventory from discovery
Ids are lower-case slugs made from the names, unique, at most 63 characters.
- Proxmox: a host per node; a service per chosen VM or container (category `virtual machine` or `container`), on its node.
  Running ones are chosen unless the person says otherwise; templates are never offered. Two instances that report the same two
  or more nodes are one cluster: its items are listed once.
- Home Assistant and Frigate: a service with the address, and a host of its own, because a service needs a host and neither
  says which machine it runs on. Each Frigate camera is a service on Frigate's host. Home Assistant's devices stay on the
  Discovery page: there can be hundreds.
- Dependencies, VLANs, ports and IP addresses are not known, so they are left out. The files say how to add them.

Running setup again **only adds**. New items are appended as text, so comments, order and edits stay; the one thing it may change is
the `http` block of an instance whose address or CA file the person changes in setup. An item whose entity is in the
inventory is never touched, and one that setup offered before and that is not there now was left out or removed on purpose: it is
not chosen by default. Before writing, the old files are copied to `inventory-backups/`, and the new ones must load (inventory and
adapters). A file in a form that cannot be extended as text (`[{...}]`) is an error, and nothing is written.

The hub reads the inventory at start: restart it after setup.

## 5. One process
- The hub serves `ui/dist` (`AURAFARM_UI`) at `/`. The request path is only compared with the names of the files that are there,
  never turned into a path, so there is nothing to climb out of; links and hidden files are not served. `/api` is never looked up there: unknown
  API paths stay JSON 404s, and the login guard is unchanged. The files hold no lab data, so they need no login (the login page is one of them).
- `index.html` is `no-cache`; files under `assets/` have a hash in their name and are cached for a year. Types come from a fixed
  list, not from the Windows registry. The page has a Content-Security-Policy that allows its own files only.
- Without a build `/` says how to make one.
- `python -m aurafarm_hub start [--no-browser]` is the hub with a check that the port is free (or that this AuraFarm already runs there: same mode, data folder and inventory, known by the random `run` of `/api/health` and `data/running.json`; another one is an error) and
  the browser opened when it answers. `python -m aurafarm_hub user first-admin` asks for the first admin if there is none.

## 6. `start-aurafarm.ps1`
Windows PowerShell 5.1 and 7, from any folder, ASCII only. Makes `.venv` (Python 3.12 or later; 3.13 first) and installs
`requirements.txt` when it changed; runs `npm ci` when `package-lock.json` changed and the build when a source is newer (Node 24);
then `setup --if-needed`, `user first-admin`, `start`. A `.venv` with a Python that is older or broken is an error. `-Setup` runs setup again, `-PrivateFolder` names the folder, `-Port`
another port, `-NoBrowser` opens nothing. A `node_modules` that is a link is never reinstalled. It leaves the caller's
environment as it was.

## 7. UI
In live mode Dashboard and Discovery, and Services and Topology when they are empty, show a "Your lab" note (`ui/src/app/LabSetup.tsx`), read from
`GET /api/instances`: services that are not connected yet, and connected ones that do not answer, with the reason and the next
step. It is not shown when all is well, and the "not connected yet" part can be hidden (kept in the browser). A viewer is told to
ask an admin. Demo mode shows nothing of this.
