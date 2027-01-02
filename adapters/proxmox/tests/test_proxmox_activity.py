"""Backups and recent tasks: what is read, and what an empty answer may mean."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.http import AdapterHttpError

NODE = "pve"
START = 1_767_225_600  # 2026-01-01 00:00 UTC
AUDITOR = ["Datastore.Audit", "Pool.Audit", "Sys.Audit", "VM.Audit"]
TASKS = f"/nodes/{NODE}/tasks"


class Pve(httpx.AsyncBaseTransport):
    """A small Proxmox: one node, one guest, one storage; a test changes what it needs."""

    def __init__(self, **answers: Any) -> None:
        self.calls: Counter[str] = Counter()
        self.rights: dict[str, Any] = {"/": dict.fromkeys(AUDITOR, 1)}
        self.node: dict[str, Any] = {"maxcpu": 4}
        self.guest: dict[str, Any] = {}
        self.tasks: list[dict[str, Any]] = [task("qmstart", "100", at=-90 * 86400)]
        self.logs: dict[str, list[str]] = {}
        self.answers: dict[str, Any] = {
            "/cluster/backup": [],
            "/cluster/backup-info/not-backed-up": [],
            f"/nodes/{NODE}/storage/nas/content": [],
            **answers,
        }

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api2/json")
        self.calls[path] += 1
        if path in self.answers and isinstance(self.answers[path], int):
            return httpx.Response(self.answers[path], request=request)
        return httpx.Response(200, json={"data": self.data(path, request)}, request=request)

    def data(self, path: str, request: httpx.Request) -> Any:
        if path in self.answers:
            return self.answers[path]
        if path == "/access/permissions":
            passed_on = {name: 1 for name, flag in self.rights["/"].items() if flag}
            usual = dict.fromkeys(("/access", "/nodes", "/pool", "/storage", "/vms"), passed_on)
            return {**usual, **self.rights}
        if path == "/cluster/resources":
            node = {"type": "node", "node": NODE, "status": "online", **self.node}
            guest = {"type": "qemu", "node": NODE, "vmid": 100, "name": "web", **self.guest}
            nas = {"type": "storage", "node": NODE, "storage": "nas", "content": "iso,backup"}
            return [node, guest, nas]
        if path == TASKS:
            wanted = request.url.params.get("typefilter")
            return [t for t in self.tasks if wanted is None or (t and t.get("type") == wanted)]
        upid = path.split("/")[4]
        return [{"n": n, "t": line} for n, line in enumerate(self.logs.get(upid, []), 1)]


def task(kind: str, of: str, at: int = 0, status: str | None = "OK", long: int = 600) -> dict:
    start = START + at
    raw: dict[str, Any] = {
        "upid": f"UPID:{NODE}:1:2:{start:X}:{kind}:{of}:root@pam:",
        "type": kind,
        "id": of,
        "starttime": start,
    }
    return raw if status is None else {**raw, "endtime": start + long, "status": status}


async def read(make_adapter, pve: Pve):
    return await make_adapter(pve).activity()


def at(seconds: int) -> datetime:
    return datetime.fromtimestamp(START + seconds, UTC)


async def test_sample_states(make_adapter, sample_dir) -> None:
    activity = await make_adapter(ReplayTransport(sample_dir)).activity()
    guests = {guest.name: guest for guest in activity.guests}

    assert guests["web-1"].last_good.size_bytes == int(4.21 * 1024**3)
    assert guests["web-1"].last_failed is None
    dns = guests["dns-1"]
    assert dns.last_failed.reason == "unable to create archive: No space left on device"
    assert dns.last_good.started_at < dns.last_failed.started_at
    assert {name: guest.job for name, guest in guests.items()} == {
        "web-1": "yes",
        "dns-1": "yes",
        "media-1": "disabled",
        "tmpl-debian": "none",
    }
    assert guests["tmpl-debian"].complete
    assert guests["tmpl-debian"].last_good is None
    assert [(gap.area, gap.where, gap.reason) for gap in activity.gaps] == [
        ("files", "local", "not_allowed")
    ]
    assert "vncproxy" not in {change.task for change in activity.changes}


async def test_a_closed_token_makes_nothing_look_empty(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir.parent / "restricted")
    activity = await make_adapter(transport, instance="restricted").activity()

    (guest,) = activity.guests
    assert (guest.complete, guest.job, guest.history_from) == (False, "unknown", None)
    assert {(gap.area, gap.reason) for gap in activity.gaps} == {
        ("jobs", "not_allowed"),
        ("tasks", "not_allowed"),
        ("files", "not_allowed"),
    }


@pytest.mark.parametrize(
    "change",
    [
        {"rights": {"/": {"VM.Audit": 1}}},
        {"rights": {"/": {**dict.fromkeys(AUDITOR, 1), "Sys.Audit": 0}}},
        {"rights": {"/": dict.fromkeys(AUDITOR, 1), "/nodes": {"Sys.Modify": 1}}},
        {"node": {}},  # the numbers of the node are missing
    ],
)
async def test_an_empty_task_list_without_sys_audit_is_not_complete(make_adapter, change) -> None:
    pve = Pve()
    vars(pve).update(change)

    activity = await read(make_adapter, pve)

    assert activity.guests[0].complete is False
    assert ("tasks", "not_allowed") in {(gap.area, gap.reason) for gap in activity.gaps}


async def test_unreadable_rights_or_tasks_are_not_complete(make_adapter) -> None:
    for path, area in (("/access/permissions", "rights"), (TASKS, "tasks")):
        activity = await read(make_adapter, Pve(**{path: 500}))

        assert activity.guests[0].complete is False
        assert (area, "degraded") in {(gap.area, gap.reason) for gap in activity.gaps}


async def test_only_resources_may_fail_the_whole_reading(make_adapter) -> None:
    with pytest.raises(AdapterHttpError):
        await read(make_adapter, Pve(**{"/cluster/resources": 500}))


async def test_files_are_not_asked_for_without_the_right(make_adapter) -> None:
    pve = Pve()

    await read(make_adapter, pve)

    assert pve.calls[f"/nodes/{NODE}/storage/nas/content"] == 0


FILE_RIGHTS = {"/": dict.fromkeys([*AUDITOR, "Datastore.AllocateSpace", "VM.Backup"], 1)}


async def test_a_listed_file_gives_the_size_and_a_missing_one_counts(make_adapter) -> None:
    content = f"/nodes/{NODE}/storage/nas/content"
    file = {"vmid": 100, "ctime": START + 3, "size": 777}
    pve = Pve(**{content: [file]})
    pve.rights = FILE_RIGHTS
    job = task("vzdump", "100")
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [NAS, *good(100), "TASK OK"]

    guest = (await read(make_adapter, pve)).guests[0]
    assert guest.files_listed
    assert (guest.last_good.size_bytes, guest.last_good.ended_at) == (777, at(60))

    pve.answers[content] = []
    guest = (await read(make_adapter, pve)).guests[0]
    assert guest.last_good is None


async def test_without_vm_backup_an_empty_file_list_proves_nothing(make_adapter) -> None:
    pve = Pve()
    pve.rights = {"/": dict.fromkeys([*AUDITOR, "Datastore.AllocateSpace"], 1)}
    pve.tasks.append(task("vzdump", "100"))

    activity = await read(make_adapter, pve)

    assert activity.guests[0].last_good is not None
    assert activity.guests[0].files_listed is False
    assert ("files", None) in {(gap.area, gap.where) for gap in activity.gaps}


async def test_log_times_need_no_time_zone(make_adapter) -> None:
    job = task("vzdump", "", status="job errors", long=1000)
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [
        "INFO: Starting Backup of VM 7 (lxc)",
        "INFO: Backup started at 2026-01-01 05:30:02",
        "INFO: Finished Backup of VM 7 (00:01:00)",
        "INFO: Starting Backup of VM 100 (qemu)",
        "INFO: Backup started at 2026-01-01 05:31:04",
        "INFO: archive file size: 300MB",
        "INFO: Finished Backup of VM 100 (00:02:00)",
    ]

    run = (await read(make_adapter, pve)).guests[0].last_good

    assert (run.started_at, run.ended_at) == (at(62), at(182))
    assert run.size_bytes == 300 * 1024**2


HEAD = "INFO: starting new backup job: vzdump 7 100 --storage nas --mode snapshot"
HEAD_ALL = "INFO: starting new backup job: vzdump --all 1 --storage nas"


def good(vmid: int) -> list[str]:
    return [
        f"INFO: Starting Backup of VM {vmid} (qemu)",
        "INFO: Backup started at 2026-01-01 05:30:02",
        f"INFO: Finished Backup of VM {vmid} (00:01:00)",
    ]


@pytest.mark.parametrize("head", [HEAD, HEAD_ALL])
@pytest.mark.parametrize(
    "lines",
    [
        ["INFO: Saving guest 7", "INFO: Saving guest 100", "TASK OK"],  # unknown wording
        [*good(7), "INFO: Saved VM 100 in 60 s", "TASK OK"],  # partly recognised
        good(7),  # cut off
        None,  # empty
    ],
)
async def test_an_unclear_log_is_a_gap_and_proves_nothing(make_adapter, head, lines) -> None:
    job = task("vzdump", "")
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [] if lines is None else [head, *lines]

    activity = await read(make_adapter, pve)

    assert activity.guests[0].last_good is None
    assert activity.guests[0].complete is False
    assert ("logs", NODE, "unexpected_format") in {
        (gap.area, gap.where, gap.reason) for gap in activity.gaps
    }


async def test_a_job_line_without_guests_leaves_everyone_open(make_adapter) -> None:
    job = task("vzdump", "")
    pve = Pve()
    pve.tasks.append(job)
    head = "INFO: starting new backup job: vzdump --storage nas 7 100"
    pve.logs[job["upid"]] = [head, *good(7), "TASK OK"]

    assert (await read(make_adapter, pve)).guests[0].complete is False


async def test_a_clear_log_without_the_guest_does_prove_it(make_adapter) -> None:
    job = task("vzdump", "")
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [HEAD_ALL, *good(7), "TASK OK"]

    activity = await read(make_adapter, pve)

    assert activity.guests[0].complete is True
    assert "logs" not in {gap.area for gap in activity.gaps}


async def test_a_single_guest_counts_by_its_task_when_the_log_is_unclear(make_adapter) -> None:
    job = task("vzdump", "100")
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = ["INFO: something new"]

    activity = await read(make_adapter, pve)

    assert activity.guests[0].last_good.ended_at == at(600)
    assert activity.guests[0].complete is True
    assert "unexpected_format" in {gap.reason for gap in activity.gaps}


async def test_job_errors_do_not_blame_a_guest_without_an_end(make_adapter) -> None:
    job = task("vzdump", "", status="job errors")
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [HEAD, *good(7), "INFO: Starting Backup of VM 100 (qemu)"]

    guest = (await read(make_adapter, pve)).guests[0]

    assert (guest.last_good, guest.last_failed, guest.complete) == (None, None, False)


async def test_an_interrupted_backup_failed(make_adapter) -> None:
    job = task("vzdump", "", status="interrupted by signal")
    pve = Pve()
    pve.tasks.append(job)
    pve.logs[job["upid"]] = ["INFO: Starting Backup of VM 100 (qemu)"]

    guest = (await read(make_adapter, pve)).guests[0]

    assert guest.last_good is None
    assert guest.last_failed.reason == "interrupted by signal"


async def test_a_running_backup_is_neither_good_nor_failed(make_adapter) -> None:
    pve = Pve()
    pve.tasks.append(task("vzdump", "100", status=None))

    activity = await read(make_adapter, pve)

    assert activity.guests[0].last_good is None
    assert activity.guests[0].last_failed is None
    assert activity.changes[0].result == "running"


async def test_a_log_is_read_once_and_an_unread_one_is_a_gap(make_adapter) -> None:
    job = task("vzdump", "")
    log = f"{TASKS}/{job['upid']}/log"
    pve = Pve(**{log: 500})
    pve.tasks.append(job)
    adapter = make_adapter(pve)

    activity = await adapter.activity()
    assert activity.guests[0].complete is False
    assert "logs" in {gap.area for gap in activity.gaps}

    del pve.answers[log]
    pve.logs[job["upid"]] = [HEAD_ALL, *good(7), "TASK OK"]
    pve.calls.clear()
    for _ in range(3):
        assert (await adapter.activity()).guests[0].complete is True
    assert pve.calls[log] == 1


@pytest.mark.parametrize(
    ("job", "cover"),
    [
        ({"vmid": "99,100"}, "yes"),
        ({"vmid": "99"}, "none"),
        ({"vmid": "100", "enabled": 0}, "disabled"),
        ({"all": 1}, "yes"),
        ({"all": 1, "exclude": "100"}, "none"),
        ({"all": 1, "node": "other"}, "none"),
        ({"pool": "prod"}, "yes"),
        ({"pool": "test"}, "none"),
    ],
)
async def test_job_cover(make_adapter, job, cover) -> None:
    uncovered = [{"vmid": 100}] if cover == "none" else []
    pve = Pve(
        **{"/cluster/backup": [job], "/cluster/backup-info/not-backed-up": uncovered},
    )
    pve.guest = {"pool": "prod"}

    assert (await read(make_adapter, pve)).guests[0].job == cover


async def test_names_from_proxmox_cannot_lead_to_another_path(make_adapter) -> None:
    pve = Pve()
    bad = {**task("vzdump", ""), "upid": "UPID:pve/../../../access/users?x="}
    pve.tasks.append(bad)

    activity = await read(make_adapter, pve)

    assert all("access/users" not in path for path in pve.calls)
    assert "logs" in {gap.area for gap in activity.gaps}


async def test_odd_items_are_skipped(make_adapter) -> None:
    pve = Pve()
    pve.tasks += [None, {"upid": 5}, {**task("qmstop", "100"), "starttime": "soon"}]  # type: ignore[list-item]
    pve.answers["/cluster/backup"] = [None, {"id": 3}]

    activity = await read(make_adapter, pve)

    assert len(activity.changes) == 1
    assert [job.covers for job in activity.jobs] == ["all guests"]


NAS = "INFO: starting new backup job: vzdump 100 --storage nas"
CONTENT = f"/nodes/{NODE}/storage/nas/content"
DAY = 86400


def states(activity) -> tuple[bool, bool, set[tuple[str, str | None, str]]]:
    guest = activity.guests[0]
    gaps = {(gap.area, gap.where, gap.reason) for gap in activity.gaps}
    return guest.last_good is not None, guest.complete, gaps


@pytest.mark.parametrize("new", ["qmdestroy", "qmcreate", "qmrestore"])
async def test_a_reused_number_does_not_inherit_backups(make_adapter, new) -> None:
    file = {"vmid": 100, "subtype": "qemu", "ctime": START - 2 * DAY}
    pve = Pve(**{CONTENT: [file]})
    pve.rights = FILE_RIGHTS
    pve.tasks += [task("vzdump", "100", at=-2 * DAY), task(new, "100", at=-DAY)]

    assert states(await read(make_adapter, pve))[:2] == (False, True)


async def test_a_failed_destroy_and_a_clone_change_nothing(make_adapter) -> None:
    pve = Pve()
    pve.tasks += [
        task("vzdump", "100", at=-2 * DAY),
        task("qmdestroy", "100", at=-DAY, status="VM is running"),
        task("qmclone", "100", at=-DAY),
    ]

    assert states(await read(make_adapter, pve))[0] is True


async def test_a_file_without_a_task_here_is_not_known(make_adapter) -> None:
    pve = Pve(**{CONTENT: [{"vmid": 100, "subtype": "qemu", "ctime": START - DAY}]})
    pve.rights = FILE_RIGHTS

    has_good, complete, gaps = states(await read(make_adapter, pve))

    assert (has_good, complete) == (False, False)
    assert ("files", "nas", "no_task") in gaps


@pytest.mark.parametrize(
    "raw",
    [
        {"subtype": "lxc"},
        {"volid": "nas:backup/vzdump-lxc-100-x.tar"},
        {"volid": "b:backup/ct/100/x"},
    ],
)
async def test_a_file_of_the_other_type_is_ignored(make_adapter, raw) -> None:
    pve = Pve(**{CONTENT: [{"vmid": 100, "ctime": START - DAY, **raw}]})
    pve.rights = FILE_RIGHTS

    assert states(await read(make_adapter, pve)) == (False, True, set())


async def test_a_backup_on_a_storage_that_is_not_listed_counts_with_a_gap(make_adapter) -> None:
    job = task("vzdump", "100")
    pve = Pve()
    pve.rights = FILE_RIGHTS
    pve.tasks.append(job)
    pve.logs[job["upid"]] = [NAS.replace("nas", "usb"), *good(100), "TASK OK"]

    assert states(await read(make_adapter, pve)) == (True, True, {("files", "usb", "not_listed")})


@pytest.mark.parametrize(("state", "is_good"), [("ok", True), ("failed", False)])
async def test_a_backup_that_failed_verification_is_not_good(make_adapter, state, is_good) -> None:
    file = {"vmid": 100, "subtype": "qemu", "ctime": START, "verification": {"state": state}}
    pve = Pve(**{CONTENT: [file]})
    pve.rights = FILE_RIGHTS
    pve.tasks.append(task("vzdump", "100"))

    guest = (await read(make_adapter, pve)).guests[0]

    assert (guest.last_good is not None) is is_good
    assert (guest.last_failed is None) is is_good


@pytest.mark.parametrize("of", ["100", ""])
async def test_a_first_backup_that_runs_leaves_the_guest_open(make_adapter, of) -> None:
    pve = Pve()
    pve.tasks.append(task("vzdump", of, status=None))

    assert states(await read(make_adapter, pve))[:2] == (False, False)


@pytest.mark.parametrize("template", [0, 1])
async def test_a_stopped_template_has_no_health(make_adapter, template) -> None:
    pve = Pve()
    pve.guest = {"status": "stopped", "template": template}
    adapter = make_adapter(pve)
    await adapter.discover()

    health = adapter.entity_health("proxmox:sample:vm/100")

    assert (health is None) is bool(template)
