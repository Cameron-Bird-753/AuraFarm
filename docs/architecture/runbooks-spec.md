# Guided runbooks

A runbook is a short list of steps that finds out what is wrong. The hub runs the steps it has a check for; the person does the others by hand. Roadmap: Phase 2, "Guided runbooks". Checks: `hub-api-spec.md` section 5. Login: `auth-spec.md`.

## 1. Rules
- A runbook is text. It names a check the hub already has, or tells the person what to look at. It never holds a command, an address or a port, and the hub never runs anything from it.
- Targets come from the inventory only. A request names an inventory service and nothing else.
- **Not checked is never shown as passed.** What the hub could not look at says so, with the reason, and the summary counts it.
- A runbook changes nothing on a service.

## 2. The files
One file per runbook: `runbooks/<id>.yaml` (`AURAFARM_RUNBOOKS` names another folder). The file name is the id: small letters, digits and `-`. At most 64 KiB and 30 steps. They are read when the hub starts.

```yaml
title: I can't reach a service
summary: One or two sentences for the list.
finish: What to think of when nothing broken was found.
steps:
  - id: name
    title: Name lookup
    about: What this step looks at, in plain words.
    check: dns            # dns, port, http or tls
    target: service       # see section 3
    pass: {text: The name leads to an address.}
    warn: {text: "..."}   # optional; without it a warning follows `pass`
    fail: {text: "...", next: host}
  - id: browser
    title: Another browser
    about: Why this is worth a try.
    manual: Open the page in another browser.   # instead of check and target
    pass: {text: "...", next: stop}
    fail: {text: "..."}
```

- A step has either `check` and `target`, or `manual`. `title`, `about`, `pass` and `fail` are required. `warn` is for checks only.
- `finish` has to stay true when some steps were not checked.
- `finding` says what a result means for the summary: `fine`, `symptom` (the problem shows here, its cause is further on) or `cause`. Without it, `fail` is a `cause` and the others are `fine`.
- `answer` names the button of a manual step. Without it: "This is fine" and "There is a problem".
- `next` is the id of a **later** step, or `stop`. So a runbook always ends. Without it, `pass` and `warn` go to the following step and `fail` stops.
- Unknown fields, a field written twice, unknown or earlier steps, double step ids and a check that does not fit its target are errors.
- A bad file is left out and listed in `errors` with its name and the reason. The other runbooks still work. A missing folder is one such error; the hub starts anyway.

## 3. Targets
| `target` | What is checked | Checks |
|---|---|---|
| `service` | The chosen service | `dns`, `port`, `http`, `tls` |
| `address` | Where its web address leads to, for example a reverse proxy | `port` |
| `host` | Its machine: does any listed port on it answer? | `port` |
| `dns`, `proxy` | The DNS servers and reverse proxies it depends on | `port` |
| `dependencies` | Everything else it depends on, also indirectly | `port` |
| `dependents` | Everything that depends on it, also indirectly | `port` |

- **Ports:** a service is asked on the port of its web address when it lists that one, a DNS server on 53, a reverse proxy on 443 or 80, all others on the first listed port. The line names the port. In the `dns` step a server without port 53 is "not checked", and in the `proxy` step one that lists several ports without a usual one: an admin page that answers proves nothing.
- **host:** the service's own port and up to three ports of other services on the machine. One that accepts, or that refuses (a machine has to be up to refuse), is a pass. All silent is a fail.
- **dns, proxy:** the inventory has no field for this, so the hub goes by the id and name of the service's dependencies (`dns`, `unbound`, `pihole`, `adguard`, `technitium`, `coredns`, `dnsmasq`, `bind9`; `proxy`, `traefik`, `nginx`, `caddy`, `haproxy`). The result names the service it used.
- **dependencies:** the deepest one first, so the first broken one is the one the others rest on. Services that the runbook's `dns` and `proxy` steps cover are left out, and the step's `note` names them.
- A loop in the inventory ends where it meets itself. A dependency the inventory names but does not describe is a "not checked" line.

"Not checked", with a reason, is the result when: the inventory names nothing for the target; the service has no port; the machine has no address; `http` and no web address; `tls` and no https address; `dns` and the web address is a number; the time is up; the check itself broke.

## 4. Results
A step has one state, from its lines: `fail` (any failed), `partial` (some checked, some not), `not_checked` (none checked), `warn`, `pass`. In the `dns` step one server is enough: when one answers and another does not, the step is `warn`. A manual step has the state `manual`: only the person knows.

After `pass` and `warn` the walk goes to that branch's `next`, after `fail` to the `next` of `fail`. After `partial` and `not_checked` it goes to the following step, as nothing is known. At a manual step without an answer it goes to the earliest step one of the two answers leads to; the step counts as not checked until the person answers.

Limits: 30 s for a run, 5 s for a check, 4 checks at once in the whole hub (shared with the Console), 2 runs at once (a third is a 429). A run that is out of time keeps what it has; the step it was in is marked `late`. A run stops when the client hangs up.

## 5. API
Behind the login like every route. Reading needs a session. **Running needs an admin**, because `POST /api/checks` does and a run is the same checks. A viewer can read a runbook and follow its manual steps.

- `GET /api/runbooks`: `{"runbooks": [{"id", "title", "summary", "steps": 7}], "errors": [{"file", "message"}]}`, by title; `cant-reach-service` is first.
- `GET /api/runbooks/{id}`: `id`, `title`, `summary`, `finish` and `steps`, each with `id`, `title`, `about`, `manual`, `check`, `target`, `pass`, `warn`, `fail`. Every `next` is filled in: a step id, or null for the end. `finding` and `answer` are filled in too. `unknown_next` is where the walk goes when the step has no clear result. 404 when unknown.
- `POST /api/runbooks/{id}/run` with `{"service": "media"}` walks from the first step. `"start": "<step>"` walks from there; `"step": "<step>"` runs that one only. Not both. 404 for an unknown runbook or service, 422 for an unknown step.

```json
{"runbook": "cant-reach-service", "service": "media", "checked_at": "2027-01-01T10:00:00Z",
 "duration_ms": 12, "timed_out": false,
 "steps": [{"id": "name", "state": "fail", "text": "...", "next": null, "note": null, "late": false,
   "links": [{"service": "media", "name": "Media server", "check": "dns", "port": null,
              "state": "fail", "detail": "No answer", "duration_ms": 3}]}]}
```
`steps` holds the steps walked, in order. `text` is the runbook's text for the state; null when there is none. Demo mode answers with the fixed results of the demo checks; nothing leaves the machine.

## 6. Page `#/runbooks`
- Choose a runbook and a service. Every step is shown from the start, with what it looks at.
- **Run the checks** walks the chain. Each step shows its state in words, each line with its target, and the runbook's explanation. **Run again** repeats one step.
- A manual step has a button for each answer.
- When the walk stopped at a broken link, **Go on past this** carries on with the next step: the finding may not matter to this person (for example a name nobody uses).
- The summary on top names the first step whose result is a cause, then the others. Without one it says where the problem shows, or says that none was found, how many steps were not checked and where there is a remark.
- **Save to a case** opens a new case, or adds the lines to an open case of the same service. It uses the cases API and saves what is on the screen, "not checked" included.
- Files that could not be read are listed under the runbooks.

## 7. Not built
Ping and traceroute (raw sockets), a look from the person's own device, logs next to a step, and turning a case into a runbook.
