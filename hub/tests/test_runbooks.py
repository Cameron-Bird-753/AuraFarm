"""Tests for the runbook files, their targets, the walk and ``/api/runbooks``."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.checks import MAX_CHECKS, Target
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.inventory import Inventory
from aurafarm_hub.runbooks import MAX_RUNS, Library, Runbook, load_runbooks, run, runner
from aurafarm_hub.runbooks.targets import Gap, HostProbe, Probe, dependency_chain, find_targets
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN = "cant-reach-service"

GOOD = """
title: A title
summary: A summary
finish: The end
steps:
  - id: one
    title: One
    about: About one
    check: port
    target: service
    pass: {text: fine}
    fail: {text: broken}
  - id: two
    title: Two
    about: About two
    manual: Look at it
    pass: {text: fine}
    fail: {text: broken}
"""


# --- the files ---------------------------------------------------------------


def _load(folder: Path, **files: str) -> Library:
    for name, text in files.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
    return load_runbooks(folder)


def test_the_runbooks_of_the_repo_load_with_the_main_one_first() -> None:
    library = load_runbooks(REPO_ROOT / "runbooks")

    assert library.errors == ()
    assert len(library.runbooks) >= 4
    assert next(iter(library.runbooks)) == MAIN
    targets = [step.target for step in library.runbooks[MAIN].steps]
    assert targets == [None, "dns", "service", "proxy", "host", "service", "service"] + [
        "dependencies"
    ]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("title: A title", "title: [", "not valid YAML in line"),
        ("title: A title", "title: 2027-13-45", "not valid YAML"),
        ("title: A title", "title: !!timestamp x", "not valid YAML"),
        (GOOD, "- a list", "expected a mapping"),
        (GOOD, "", "expected a mapping"),
        ("finish: The end", "", "finish: Field required"),
        ("finish: The end", "finish: The end\nid: x", "the file name is the id"),
        ("title: A title", "title: 5", "title: Input should be a valid string"),
        ("    target: service", "    target: 10.0.0.1", "step 1.target: Input should be"),
        ("check: port", "check: ping", "step 1.check: Input should be"),
        ("    target: service", "", "either 'manual', or both"),
        ("target: service", "target: host\n    shell: rm", "step 1.shell: unknown field"),
        ("target: service", "target: service\n    port: 22", "step 1.port: unknown field"),
        (
            "check: port\n    target: service",
            "check: http\n    target: host",
            "only have the check",
        ),
        ("manual: Look", "check: dns\n    manual: Look", "a manual step has no check"),
        ("id: two", "id: one", "step 'one' is there twice"),
        ("title: One", "title: One\n    title: Other", "line 8: the field 'title' is there twice"),
        ("{text: broken}", "{text: broken, answer: Fine}", "only a manual step has an answer"),
        ("id: two", "id: stop", "'stop' ends a runbook"),
        ("{text: broken}", "{text: broken, next: three}", "no step 'three'"),
        ("{text: broken}", "{text: broken, next: one}", "'one' is not"),
        ("finish: The end", "finish: The end\n1: x", "field names must be plain text"),
    ],
)
def test_a_bad_file_is_explained_and_hides_no_other(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    assert old in GOOD

    library = _load(tmp_path, good=GOOD, bad=GOOD.replace(old, new))

    assert list(library.runbooks) == ["good"]
    assert [error.file for error in library.errors] == ["bad.yaml"]
    assert message in library.errors[0].message


def test_files_that_cannot_be_read_as_a_runbook(tmp_path: Path) -> None:
    (tmp_path / "Bad Name.yaml").write_text(GOOD, encoding="utf-8")
    (tmp_path / "old.yml").write_text(GOOD, encoding="utf-8")
    (tmp_path / "latin.yaml").write_bytes(b"title: \xff\xfe")
    (tmp_path / "large.yaml").write_text("#" * 70_000, encoding="utf-8")
    (tmp_path / "deep.yaml").write_text("[" * 20_000, encoding="utf-8")
    (tmp_path / "folder.yaml").mkdir()
    (tmp_path / "README.md").write_text("not a runbook", encoding="utf-8")

    library = _load(tmp_path, good=GOOD)

    assert list(library.runbooks) == ["good"]
    assert {error.file for error in library.errors} == {
        "Bad Name.yaml",
        "old.yml",
        "latin.yaml",
        "large.yaml",
        "deep.yaml",
        "folder.yaml",
    }


def test_a_missing_folder_is_an_error_entry(tmp_path: Path) -> None:
    library = load_runbooks(tmp_path / "nowhere")

    assert library.runbooks == {}
    assert library.errors[0].message == "the runbooks folder cannot be read"


# --- the targets -------------------------------------------------------------


def _service(name: str, *needs: str, host: str = "box", **more: object) -> dict[str, object]:
    return {
        "id": name,
        "name": name.title(),
        "host": host,
        "category": "c",
        "ports": [8000 + sum(name.encode())],
        "depends_on": list(needs),
        **more,
    }


def _inventory(*services: dict[str, object]) -> Inventory:
    hosts = [
        {"id": "box", "name": "box", "kind": "vm", "addresses": [{"ip": "10.0.0.5"}]},
        {"id": "bare", "name": "bare", "kind": "vm"},
    ]
    return Inventory.model_validate({"hosts": hosts, "services": services})


@pytest.fixture
def main() -> Runbook:
    return load_runbooks(REPO_ROOT / "runbooks").runbooks[MAIN]


def test_the_chain_is_deepest_first_and_survives_loops_and_gaps() -> None:
    inventory = _inventory(
        _service("app", "share", "gone"),
        _service("share", "disk", "app"),
        _service("disk", "share", "disk"),
    )

    chain = dependency_chain(inventory, inventory.service("app"))

    assert [item if isinstance(item, str) else item.id for item in chain] == [
        "disk",
        "share",
        "gone",
    ]


def test_roles_come_from_the_dependencies_only(main: Runbook) -> None:
    inventory = _inventory(
        _service("app", "pi-hole", "proxmox", "nginx-proxy"),
        _service("pi-hole"),
        _service("proxmox"),
        _service("nginx-proxy"),
        _service("traefik"),
    )
    app = inventory.service("app")

    def names(target: str) -> list[str]:
        return [item.name for item in find_targets(inventory, main, app, "port", target)]

    assert names("dns") == ["Pi-Hole"]
    assert names("proxy") == ["Nginx-Proxy"]
    assert names("dependencies") == ["Proxmox"]
    assert isinstance(
        find_targets(inventory, main, inventory.service("traefik"), "port", "proxy")[0], Gap
    )


@pytest.mark.parametrize(
    ("kind", "more", "reason"),
    [
        ("port", {"ports": []}, "no port"),
        ("http", {}, "no web address"),
        ("http", {"url": "ftp://x"}, "no web address"),
        ("tls", {"url": "http://app.lab"}, "no https address"),
        ("dns", {"url": "http://10.0.0.5:80"}, "is a number"),
        ("port", {"host": "nowhere"}, "does not describe its machine"),
        ("port", {"host": "bare"}, "no address"),
    ],
)
def test_what_cannot_be_checked_has_a_reason(
    main: Runbook, kind: str, more: dict, reason: str
) -> None:
    inventory = _inventory(_service("app", **more))

    (item,) = find_targets(inventory, main, inventory.services[0], kind, "service")

    assert isinstance(item, Gap)
    assert reason in item.reason


def test_a_machine_is_asked_on_its_own_port_first_and_only_by_its_address(main: Runbook) -> None:
    inventory = _inventory(
        *(_service(name) for name in ("a", "b", "app", "c", "d", "e")),
        _service("far", host="bare", url="http://proxy.lab"),
    )

    (item,) = find_targets(inventory, main, inventory.service("app"), "port", "host")
    (far,) = find_targets(inventory, main, inventory.service("far"), "port", "host")

    assert isinstance(item, HostProbe)
    assert [probe.service.id for probe in item.probes] == ["app", "a", "b", "c"]
    assert isinstance(far, Gap)


def test_dependents_are_found_through_others(main: Runbook) -> None:
    inventory = _inventory(
        _service("disk", "app"), _service("share", "disk"), _service("app", "share")
    )

    items = find_targets(inventory, main, inventory.service("disk"), "port", "dependents")

    assert [item.service.id for item in items if isinstance(item, Probe)] == ["share", "app"]


# --- the walk ----------------------------------------------------------------


def _hub(answers: dict[tuple[str, str], tuple[str, str]], asked: list[tuple[str, str]]):
    """A check function that answers from ``answers`` and passes everything else."""

    async def perform(service_id: str, target: Target) -> SimpleNamespace:
        asked.append((service_id, target.kind))
        outcome, detail = answers.get((service_id, target.kind), ("pass", "ok"))
        return SimpleNamespace(outcome=outcome, detail=detail, duration_ms=1)

    return perform


LAB = _inventory(
    _service("web", "proxy", "dns", "store", url="http://web.lab"),
    _service("proxy", ports=[81, 443]),
    _service("dns", ports=[3000, 53]),
    _service("store", "disk"),
    _service("disk"),
)


async def _walk(main: Runbook, answers: dict, **more: object):
    asked: list[tuple[str, str]] = []
    result = await run(main, LAB.service("web"), LAB, _hub(answers, asked), **more)
    return result, asked


async def test_everything_passes_but_the_manual_step_stays_open(main: Runbook) -> None:
    result, _ = await _walk(main, {})

    assert [step.state for step in result.steps] == ["manual"] + ["pass"] * 7
    assert result.steps[-1].next is None
    assert [link.name for link in result.steps[-1].links] == ["Disk", "Store"]


@pytest.mark.parametrize(
    ("broken", "stopped"),
    [
        (("dns", "port"), "dns-server"),
        (("web", "dns"), "name"),
        (("proxy", "port"), "proxy"),
        (("disk", "port"), "needs"),
    ],
)
async def test_the_walk_stops_at_the_first_broken_link(
    main: Runbook, broken: tuple[str, str], stopped: str
) -> None:
    result, asked = await _walk(main, {broken: ("fail", "Timed out")})

    last = result.steps[-1]
    assert (last.id, last.state, last.next) == (stopped, "fail", None)
    assert all(step.state in {"pass", "manual"} for step in result.steps[:-1])
    assert asked.count(("web", "http")) == (1 if stopped in {"web", "needs"} else 0)


@pytest.mark.parametrize("kind", ["port", "http"])
async def test_a_broken_service_leads_to_what_it_depends_on(main: Runbook, kind: str) -> None:
    result, asked = await _walk(main, {("web", kind): ("fail", "Connection refused")})

    assert [step.id for step in result.steps if step.state == "fail"] == [
        "service" if kind == "port" else "web"
    ]
    assert result.steps[-1].id == "needs"
    # The page of a stopped service says nothing new.
    assert (("web", "http") in asked) == (kind == "http")


async def test_what_the_dependencies_step_leaves_out_is_named(main: Runbook) -> None:
    dead = {("dns", "port"): ("fail", "Timed out")}
    result, _ = await _walk(main, dead, start="needs")

    assert result.steps[0].note == "Left out, as they have their own step: Proxy, Dns"
    assert main.steps[-1].passed.text == "Everything in this list accepts connections."


async def test_dns_and_proxy_are_asked_on_the_port_of_their_work(main: Runbook) -> None:
    result, _ = await _walk(main, {})

    ports = {step.id: [link.port for link in step.links] for step in result.steps}
    assert ports["dns-server"] == [53]
    assert ports["proxy"] == [443]


@pytest.mark.parametrize(
    ("role", "ports", "port"),
    [
        ("dns", [80], None),
        ("proxy", [81, 9000], None),
        ("proxy", [8443], 8443),
        ("proxy", [81, 8000], 8000),
    ],
)
def test_an_admin_port_does_not_stand_for_the_role(
    main: Runbook, role: str, ports: list[int], port: int | None
) -> None:
    lab = _inventory(_service("app", role, url="http://app.lab:8000"), _service(role, ports=ports))

    (item,) = find_targets(lab, main, lab.service("app"), "port", role)

    assert (item.target.port if isinstance(item, Probe) else None) == port


@pytest.mark.parametrize(
    ("one", "two", "state"),
    [("pass", "fail", "warn"), ("fail", "fail", "fail"), ("pass", "pass", "pass")],
)
async def test_one_dns_server_is_enough(main: Runbook, one: str, two: str, state: str) -> None:
    lab = _inventory(
        _service("app", "dns-a", "dns-b"),
        _service("dns-a", ports=[53]),
        _service("dns-b", ports=[53]),
    )
    answers = {("dns-a", "port"): (one, "x"), ("dns-b", "port"): (two, "x")}

    result = await run(
        main, lab.service("app"), lab, _hub(answers, []), start="dns-server", only=True
    )

    assert result.steps[0].state == state


async def test_a_stopped_service_is_not_called_a_bad_certificate() -> None:
    book = load_runbooks(REPO_ROOT / "runbooks").runbooks["certificate-warning"]
    lab = _inventory(_service("app", url="https://app.lab:8443"))
    asked: list[Target] = []

    async def perform(service_id: str, target: Target) -> SimpleNamespace:
        asked.append(target)
        outcome = "pass" if target.kind == "dns" else "fail"
        return SimpleNamespace(outcome=outcome, detail="Connection refused", duration_ms=1)

    result = await run(book, lab.service("app"), lab, perform)

    assert [step.id for step in result.steps] == ["name", "connection"]
    assert (asked[-1].kind, asked[-1].address, asked[-1].port) == ("port", "app.lab", 8443)


async def test_a_silent_machine_is_down_and_a_refusing_one_is_up(main: Runbook) -> None:
    silent = {(item.id, "port"): ("fail", "Timed out") for item in LAB.services}
    refused = {**silent, ("store", "port"): ("fail", "Connection refused")}

    down, _ = await _walk(main, silent, start="host", only=True)
    up, _ = await _walk(main, refused, start="host", only=True)

    assert down.steps[0].state == "fail"
    assert up.steps[0].state == "pass"
    assert "refused" in up.steps[0].links[0].detail


async def test_start_goes_on_and_only_stays(main: Runbook) -> None:
    onward, _ = await _walk(main, {}, start="web")
    single, _ = await _walk(main, {}, start="web", only=True)

    assert [step.id for step in onward.steps] == ["web", "needs"]
    assert [(step.id, step.next) for step in single.steps] == [("web", "needs")]


async def test_not_checked_is_never_passed(main: Runbook) -> None:
    lab = _inventory(
        _service("app", "store", "gone", "quiet"), _service("store"), _service("quiet", ports=[])
    )

    result = await run(main, lab.service("app"), lab, _hub({}, []))

    states = {step.id: step.state for step in result.steps}
    assert states["proxy"] == states["web"] == "not_checked"
    assert states["needs"] == "partial"
    assert [(link.name, link.state) for link in result.steps[-1].links] == [
        ("Store", "pass"),
        ("gone", "not_checked"),
        ("Quiet", "not_checked"),
    ]
    for step in result.steps:
        if step.state in {"not_checked", "partial", "manual"}:
            assert step.text is None


async def test_a_run_has_a_time_limit_and_keeps_what_it_has(main: Runbook, monkeypatch) -> None:
    monkeypatch.setattr(runner, "RUN_SECONDS", 0.05)
    cancelled: list[str] = []

    async def perform(service_id: str, target: Target) -> SimpleNamespace:
        if service_id == "disk":
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.append(service_id)
                raise
        return SimpleNamespace(outcome="pass", detail="ok", duration_ms=1)

    result = await run(main, LAB.service("web"), LAB, perform, start="needs")

    assert result.timed_out
    assert result.steps[0].late
    assert result.steps[0].state == "partial"
    assert [link.state for link in result.steps[0].links] == ["not_checked", "pass"]
    assert cancelled == ["disk"]


async def test_a_check_that_is_cancelled_does_not_end_the_run(main: Runbook) -> None:
    async def perform(service_id: str, target: Target) -> SimpleNamespace:
        raise asyncio.CancelledError

    result = await run(main, LAB.service("web"), LAB, perform, start="service")

    assert result.steps[0].state == "not_checked"


async def test_a_check_that_breaks_is_not_checked(main: Runbook, caplog) -> None:
    async def perform(service_id: str, target: Target) -> SimpleNamespace:
        raise RuntimeError("secret detail")

    result = await run(main, LAB.service("web"), LAB, perform, start="service")

    assert result.steps[0].state == "not_checked"
    assert "secret detail" not in result.steps[0].links[0].detail
    assert "secret detail" in caplog.text


async def test_branches_lead_to_their_own_step() -> None:
    book = load_runbooks(REPO_ROOT / "runbooks").runbooks["page-shows-error"]
    web = LAB.service("web")

    fine = await run(book, web, LAB, _hub({}, []))
    error = await run(book, web, LAB, _hub({("web", "http"): ("fail", "HTTP 502")}, []))

    assert [step.id for step in fine.steps] == ["page", "browser"]
    assert [step.id for step in error.steps] == ["page", "program", "needs", "log"]


# --- the API -----------------------------------------------------------------


@pytest.fixture
def demo() -> TestClient:
    app = create_app(load_settings(env={"AURAFARM_AUTH": "off"}))
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


def test_list_and_detail(demo: TestClient) -> None:
    listed = demo.get("/api/runbooks").json()
    detail = demo.get(f"/api/runbooks/{MAIN}").json()

    assert listed["errors"] == []
    assert listed["runbooks"][0] == {
        "id": MAIN,
        "title": detail["title"],
        "summary": detail["summary"],
        "steps": len(detail["steps"]),
    }
    client, server, name = detail["steps"][:3]
    assert (client["manual"] is None, client["check"]) == (False, None)
    assert (client["pass"]["next"], client["fail"]["next"]) == ("dns-server", None)
    assert client["unknown_next"] == "dns-server"
    assert (server["check"], server["target"]) == ("port", "dns")
    assert (client["pass"]["answer"], client["fail"]["finding"]) == ("Something opens", "cause")
    assert (server["pass"]["answer"], server["pass"]["finding"]) == (None, "fine")
    assert name["warn"]["next"] == "proxy"
    assert detail["steps"][-1]["pass"]["next"] is None
    assert demo.get("/api/runbooks/nope").status_code == 404


def test_every_runbook_runs_for_every_demo_service_without_a_probe(
    demo: TestClient, monkeypatch
) -> None:
    async def forbidden(*args: object) -> None:
        raise AssertionError("demo mode must not probe")

    monkeypatch.setattr("aurafarm_hub.api.checks.probe", forbidden)
    states = set()
    for book in demo.get("/api/runbooks").json()["runbooks"]:
        for service in demo.get("/api/services").json():
            url, body = f"/api/runbooks/{book['id']}/run", {"service": service["id"]}
            first, second = (demo.post(url, json=body).json()["steps"] for _ in range(2))
            assert [step["state"] for step in first] == [step["state"] for step in second]
            assert "the check itself" not in str(first)
            states |= {step["state"] for step in first}

    assert states >= {"pass", "warn", "fail", "not_checked", "manual"}


@pytest.mark.parametrize(
    ("runbook", "body", "status"),
    [
        ("nope", {"service": "media"}, 404),
        (MAIN, {"service": "nope"}, 404),
        (MAIN, {}, 422),
        (MAIN, {"service": "media", "step": "nope"}, 422),
        (MAIN, {"service": "media", "start": "nope"}, 422),
        (MAIN, {"service": "media", "step": "name", "start": "name"}, 422),
        (MAIN, {"service": "media", "host": "8.8.8.8"}, 422),
        (MAIN, {"service": "media", "port": 22}, 422),
    ],
)
def test_bad_runs_are_refused(demo: TestClient, runbook: str, body: dict, status: int) -> None:
    assert demo.post(f"/api/runbooks/{runbook}/run", json=body).status_code == status


def test_a_viewer_reads_but_does_not_run(sign_in) -> None:
    client = TestClient(
        create_app(Settings()), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    )
    url = f"/api/runbooks/{MAIN}"
    sign_in(client, "viewer")

    assert client.get("/api/runbooks").status_code == 200
    assert client.get(url).status_code == 200
    refused = client.post(f"{url}/run", json={"service": "media"})
    assert (refused.status_code, refused.json()) == (403, {"detail": "admin only"})


@pytest.fixture
def slow_checks(monkeypatch) -> Iterator[list[int]]:
    running = [0, 0]

    async def slow(target: Target, now: float) -> tuple[str, str]:
        running[0] += 1
        running[1] = max(running)
        await asyncio.sleep(0.02)
        running[0] -= 1
        return "pass", "ok"

    monkeypatch.setattr("aurafarm_hub.api.checks.probe", slow)
    yield running


async def test_runs_share_the_check_limit_and_a_third_run_is_refused(
    slow_checks: list[int], sign_in
) -> None:
    app = create_app(Settings(mode="live", inventory_dir=REPO_ROOT / "inventory" / "demo"))
    services = [_service("hub"), *(_service(f"need{place}", "hub") for place in range(12))]
    app.state.inventory = _inventory(*services)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        sign_in(client, app=app)
        url, body = "/api/runbooks/after-restart/run", {"service": "hub", "step": "dependents"}
        answers = await asyncio.gather(
            *(client.post(url, json=body) for _ in range(MAX_RUNS + 1)),
            *(client.post("/api/checks", json={"kind": "port", "service": "hub"}) for _ in "ab"),
        )
        again = await client.post(url, json=body)

    codes = sorted(answer.status_code for answer in answers[: MAX_RUNS + 1])
    assert codes == [200] * MAX_RUNS + [429]
    assert slow_checks[1] == MAX_CHECKS
    assert again.status_code == 200


def test_the_folder_is_a_setting(tmp_path: Path) -> None:
    assert load_settings(env={}).runbooks_dir == REPO_ROOT / "runbooks"
    settings = load_settings(env={"AURAFARM_RUNBOOKS": str(tmp_path), "AURAFARM_AUTH": "off"})
    _load(tmp_path, mine=GOOD, bad="title: [")

    client = TestClient(create_app(settings), base_url="http://127.0.0.1")
    answer = client.get("/api/runbooks").json()

    assert [item["id"] for item in answer["runbooks"]] == ["mine"]
    assert [item["file"] for item in answer["errors"]] == ["bad.yaml"]


async def test_a_run_nobody_waits_for_frees_its_slots(monkeypatch, sign_in) -> None:
    started = asyncio.Event()

    async def hang(target: Target, now: float) -> tuple[str, str]:
        started.set()
        await asyncio.sleep(60)
        return "pass", "late"

    monkeypatch.setattr("aurafarm_hub.api.checks.probe", hang)
    app = create_app(Settings(mode="live", inventory_dir=REPO_ROOT / "inventory" / "demo"))
    client = sign_in(TestClient(app))
    cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    messages = [{"type": "http.request", "body": b'{"service": "media"}', "more_body": False}]

    async def receive() -> dict[str, object]:
        if messages:
            return messages.pop()
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: object) -> None:
        pass

    path = "/api/runbooks/after-restart/run"
    headers = {"host": "127.0.0.1", "content-type": "application/json", "cookie": cookie}
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 80),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=5)

    assert started.is_set()
    assert app.state.run_slots._value == MAX_RUNS
    assert app.state.check_slots._value == MAX_CHECKS


def test_the_runbooks_in_the_ui_tests_are_the_shipped_ones(demo: TestClient) -> None:
    """The UI tests judge the verdicts of these texts and branches, so they must not age."""
    path = REPO_ROOT / "ui" / "src" / "test" / "fixtures" / "runbooks.json"
    recorded = json.loads(path.read_text(encoding="utf-8"))

    assert recorded["list"] == demo.get("/api/runbooks").json()
    for name, detail in recorded["details"].items():
        assert detail == demo.get(f"/api/runbooks/{name}").json()
    assert set(recorded["details"]) == {item["id"] for item in recorded["list"]["runbooks"]}
