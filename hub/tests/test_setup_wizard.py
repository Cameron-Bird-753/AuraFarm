"""The guided setup against mocklab's fake services, in memory: no network, no real folder."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import socket
import ssl
import subprocess
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import yaml
from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings, saved_config
from aurafarm_hub.inventory import load_inventory
from aurafarm_hub.registry import load_instances
from aurafarm_hub.secrets import FileProvider
from aurafarm_hub.setup import files, probe, wizard
from aurafarm_mocklab.app import create_app as mocklab

REPO = Path(__file__).resolve().parents[2]
TOKEN = "made@up!token=0123456789"
SECRETS = {
    "proxmox__pve2__api_token": TOKEN,
    "homeassistant__ha__token": "made-up-ha-token",
    "frigate__nvr__username": "made-up-user",
    "frigate__nvr__password": "made-up-password",
}
HOSTS = {"pve.test": "proxmox", "ha.test": "homeassistant", "nvr.test": "frigate"}


class Script(wizard.Terminal):
    """Answers the questions from a list, by the text of the question."""

    def __init__(self, *answers: tuple[str, str]) -> None:
        self.answers = list(answers)
        self.said: list[str] = []

    @property
    def text(self) -> str:
        return "\n".join(self.said)

    def say(self, text: str = "") -> None:
        self.said.append(text)

    def ask(self, question: str) -> str:
        assert self.answers, f"no answer left for {question!r}"
        wanted, answer = self.answers.pop(0)
        assert wanted in question, f"{question!r} came, {wanted!r} was expected"
        self.said.append(question)
        return answer

    hidden = ask


class Lab:
    """Fake services by host name; ``replace`` puts another answer in one's place."""

    def __init__(self) -> None:
        self.apps = {
            host: httpx.ASGITransport(
                app=mocklab(REPO / "adapters" / adapter / "fixtures" / "http" / "sample")
            )
            for host, adapter in HOSTS.items()
        }

    def replace(self, host: str, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.apps[host] = httpx.MockTransport(handler)

    def transport(self, config: object) -> httpx.AsyncBaseTransport:
        async def send(request: httpx.Request) -> httpx.Response:
            return await self.apps[request.url.host].handle_async_request(request)

        return httpx.MockTransport(send)


class Home:
    def __init__(self, folder: Path) -> None:
        self.private = folder / "private"
        self.repo = folder / "clone"
        self.repo.mkdir()
        self.lab = Lab()

    @property
    def inventory(self) -> Path:
        return self.private / "inventory"

    def save_secrets(self) -> None:
        (self.private / "secrets").mkdir(parents=True)
        for name, value in SECRETS.items():
            (self.private / "secrets" / name).write_text(value, encoding="utf-8")

    def setup(self, talk: Script, env: dict[str, str] | None = None) -> int:
        args = argparse.Namespace(private_folder=self.private, if_needed=False)
        return wizard.run(
            args, env or {}, talk=talk, make_transport=self.lab.transport, repo_root=self.repo
        )

    def files(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.private).as_posix(): path.read_bytes()
            for path in self.private.rglob("*")
            if path.is_file()
        }


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Home:
    made = Home(tmp_path)
    original = wizard._settings

    def settings(private: Path, repo_root: Path) -> object:
        # The adapters stay the real ones; everything else belongs to the temporary clone.
        return original(private, repo_root).model_copy(update={"adapters_dir": REPO / "adapters"})

    monkeypatch.setattr(wizard, "_settings", settings)
    return made


def connect_all() -> list[tuple[str, str]]:
    """The owner's case: the secrets are saved, only addresses are typed."""
    return [
        ("Connect Proxmox VE (pve2)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "pve.test"),
        ("Add another Proxmox", ""),
        ("Connect Home Assistant (ha)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "https://ha.test/lovelace/0"),
        ("Connect Frigate (nvr)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "https://nvr.test/"),
    ]


def first_run(home: Home) -> Script:
    home.save_secrets()
    talk = Script(*connect_all(), ("Enter = the 2 marked", ""), ("Write this?", ""))
    assert home.setup(talk) == 0, talk.text
    assert talk.answers == []
    return talk


def test_a_first_run_writes_an_inventory_the_hub_starts_with(home: Home) -> None:
    talk = first_run(home)

    inventory = load_inventory(home.inventory)
    assert [(item.id, item.kind, item.entity) for item in inventory.hosts] == [
        ("pve-sample", "hypervisor", "proxmox:pve2:node/pve-sample"),
        ("ha", "automation", "homeassistant:ha:core"),
        ("nvr", "nvr", "frigate:nvr:server"),
    ]
    assert [(item.id, item.host, item.category, item.url) for item in inventory.services] == [
        ("dns-1", "pve-sample", "container", None),
        ("web-1", "pve-sample", "virtual machine", None),
        ("home-assistant", "ha", "automation", "https://ha.test"),
        ("frigate", "nvr", "nvr", "https://nvr.test"),
        ("back-yard", "nvr", "camera", None),
        ("front-door", "nvr", "camera", None),
    ]
    # Nothing is invented: what no adapter reported is not there.
    assert all(not item.addresses for item in inventory.hosts)
    assert all(not item.depends_on and not item.ports for item in inventory.services)
    assert inventory.vlans == []
    # A template is never offered, and a stopped machine is shown but not chosen.
    assert "tmpl-debian" not in talk.text
    assert "media-1  (virtual machine, stopped)" in talk.text

    config = saved_config(home.repo)
    assert config == home.private / "aurafarm.yaml"
    settings = load_settings({"AURAFARM_CONFIG": str(config)})
    assert (settings.mode, settings.port) == ("live", 8470)
    assert settings.inventory_dir == home.inventory
    assert settings.db_path == home.private / "data" / "aurafarm.db"
    app = create_app(settings)
    assert sorted(app.state.registry.instances) == [
        "frigate:nvr",
        "homeassistant:ha",
        "proxmox:pve2",
    ]


def test_no_secret_is_shown_or_written_outside_the_secrets_folder(home: Home) -> None:
    talk = Script(
        ("Connect Proxmox VE?", ""),
        ("Address", "pve.test"),
        ("API token", TOKEN),
        ("Add another", "n"),
        ("Connect Home Assistant?", "n"),
        ("Connect Frigate?", "n"),
        ("Enter = the 2", "none"),
        ("Write this?", "y"),
    )
    assert home.setup(talk) == 0, talk.text

    assert TOKEN not in talk.text
    holding = [name for name, data in home.files().items() if TOKEN.encode() in data]
    assert holding == ["secrets/proxmox__pve__api_token"]
    assert home.files()[holding[0]] == TOKEN.encode()


def test_nothing_is_written_without_a_yes(home: Home) -> None:
    home.save_secrets()
    before = home.files()

    assert home.setup(Script(*connect_all(), ("Enter =", ""), ("Write this?", "n"))) == 1
    assert home.files() == before
    assert saved_config(home.repo) is None


def test_ctrl_c_writes_nothing(home: Home, capsys: pytest.CaptureFixture[str]) -> None:
    class Interrupted(Script):
        def hidden(self, question: str) -> str:
            raise KeyboardInterrupt

    assert home.setup(Interrupted(("Connect", ""), ("Address", "pve.test"))) == 1
    assert not home.private.exists()
    assert "Nothing was written" in capsys.readouterr().err


KEEP = ("Keep this address and secret?", "")


def test_a_second_run_changes_nothing(home: Home) -> None:
    first_run(home)
    before = home.files()

    talk = Script(KEEP, ("Add another", ""), KEEP, KEEP, ("Enter = none", ""))
    assert home.setup(talk) == 0, talk.text
    assert "Nothing new" in talk.text
    assert home.files() == before


def test_a_second_run_keeps_edits_and_only_adds(home: Home) -> None:
    first_run(home)
    services = home.inventory / "services.yaml"
    text = services.read_text(encoding="utf-8")
    text = text.replace("name: web-1\n", "name: My site   # renamed\n  depends_on: [dns-1]\n")
    # The person does not want the back yard, and moves Home Assistant to the Proxmox host.
    start, end = text.index("- id: back-yard"), text.index("- id: front-door")
    text = (text[:start] + text[end:]).replace("host: ha\n", "host: pve-sample\n")
    services.write_text(text, encoding="utf-8")
    hosts = home.inventory / "hosts.yaml"
    hosts_text = hosts.read_text(encoding="utf-8")
    start = hosts_text.index("- id: ha\n")
    hosts.write_text(
        hosts_text[:start] + hosts_text[hosts_text.index("- id: nvr\n") :], encoding="utf-8"
    )
    edited_hosts = hosts.read_bytes()

    talk = Script(KEEP, ("Add another", ""), KEEP, KEEP, ("Enter = none", "1"), ("Write this?", ""))
    assert home.setup(talk) == 0, talk.text

    new = services.read_text(encoding="utf-8")
    assert new.startswith(text.rstrip())
    added = yaml.safe_load(new)[len(yaml.safe_load(text)) :]
    assert [item["id"] for item in added] == ["media-1"]
    assert hosts.read_bytes() == edited_hosts
    (backup,) = (home.private / "inventory-backups").iterdir()
    assert (backup / "services.yaml").read_text(encoding="utf-8") == text
    create_app(load_settings({"AURAFARM_CONFIG": str(home.private / "aurafarm.yaml")}))


def test_one_service_that_fails_does_not_stop_the_others(home: Home) -> None:
    home.save_secrets()
    home.lab.replace("nvr.test", lambda request: httpx.Response(502, html="<h1>Bad</h1>"))
    home.lab.replace("pve.test", lambda request: httpx.Response(401))
    answers = connect_all()
    answers.insert(3, ("Your choice", "l"))
    answers.remove(("Add another Proxmox", ""))
    talk = Script(*answers, ("Your choice", "k"), ("Write this?", ""))

    assert home.setup(talk) == 0, talk.text
    assert "does not accept the token" in talk.text
    assert "cannot reach Frigate (502)" in talk.text
    instances = load_instances(home.inventory / "instances.yaml")
    assert [item.adapter for item in instances] == ["homeassistant", "frigate"]
    assert [item.id for item in load_inventory(home.inventory).services] == ["home-assistant"]

    # Both are solved later: the kept one fills in, the left out one is offered again.
    home.lab = Lab()
    talk = Script(
        ("Connect Proxmox VE (pve2)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "pve.test"),
        ("Add another", ""),
        KEEP,
        KEEP,
        ("Enter = the 2", ""),
        ("Write this?", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert len(load_inventory(home.inventory).services) == 6


def test_a_refused_secret_is_typed_again_and_replaces_the_saved_one(home: Home) -> None:
    home.save_secrets()

    def picky(request: httpx.Request) -> httpx.Response:
        good = request.headers["authorization"] == "Bearer the-good-one"
        if not good:
            return httpx.Response(401, text="401: Unauthorized")
        path = request.url.path
        body = {"/api/": {"message": "API running."}, "/api/states": []}.get(
            path, {"version": "2026.2.1", "state": "RUNNING"}
        )
        return httpx.Response(200, json=body)

    home.lab.replace("ha.test", picky)
    talk = Script(
        ("Connect Proxmox VE (pve2)?", "n"),
        ("Connect Home Assistant (ha)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "ha.test"),
        ("Your choice", "s"),
        ("long-lived access token", "the-good-one"),
        ("Connect Frigate (nvr)?", "n"),
        ("Write this?", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert "the-good-one" not in talk.text
    assert "homeassistant__ha__token (replaced)" in talk.text
    secret = home.private / "secrets" / "homeassistant__ha__token"
    assert secret.read_text(encoding="utf-8") == "the-good-one"


def test_a_changed_address_is_the_only_line_that_changes(home: Home) -> None:
    first_run(home)
    path = home.inventory / "instances.yaml"
    text = path.read_text(encoding="utf-8").replace(
        "base_url: https://pve.test", "base_url: https://old.test   # my note\n      timeout: 4"
    )
    path.write_text(text, encoding="utf-8")
    talk = Script(
        ("Keep this address and secret?", "n"),
        ("Address", "pve.test"),
        ("API token", TOKEN),
        ("Add another", ""),
        KEEP,
        KEEP,
        ("Enter =", ""),
        ("Write this?", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert path.read_text(encoding="utf-8") == text.replace("//old.test", "//pve.test")


@pytest.mark.parametrize(
    ("folder", "message"),
    [("clone/mine", "inside the program's folder"), ("git/mine", "inside the Git repository")],
)
def test_the_private_folder_stays_out_of_repositories(
    home: Home, capsys: pytest.CaptureFixture[str], folder: str, message: str
) -> None:
    (home.repo.parent / "git" / ".git").mkdir(parents=True)
    home.private = home.repo.parent / folder

    assert home.setup(Script()) == 1
    assert message in capsys.readouterr().err
    assert not home.private.exists()


def test_a_broken_inventory_is_named_and_left_alone(
    home: Home, capsys: pytest.CaptureFixture[str]
) -> None:
    first_run(home)
    (home.inventory / "services.yaml").write_text("- id: [\n", encoding="utf-8")
    before = home.files()

    assert home.setup(Script()) == 1
    assert "services.yaml" in capsys.readouterr().err
    assert home.files() == before


def test_another_private_folder_runs_setup_again(home: Home) -> None:
    first_run(home)
    other = home.private.parent / "other"
    args = argparse.Namespace(private_folder=other, if_needed=True)
    talk = Script(
        *((f"Connect {name}?", "n") for name in ("Proxmox VE", "Home Assistant", "Frigate")),
        ("Write this?", ""),
    )
    assert wizard.run(args, {}, talk=talk, repo_root=home.repo) == 0
    assert "starts empty" in talk.text
    assert saved_config(home.repo) == other / "aurafarm.yaml"
    assert load_inventory(other / "inventory").services == []


def test_if_needed(home: Home, capsys: pytest.CaptureFixture[str]) -> None:
    def needed(env: dict[str, str]) -> int:
        args = argparse.Namespace(private_folder=home.private, if_needed=True)
        return wizard.run(args, env, talk=Script(), repo_root=home.repo)

    assert needed({"AURAFARM_MODE": "demo"}) == 0
    first_run(home)
    assert needed({}) == 0
    (home.private / "aurafarm.yaml").unlink()
    assert needed({}) == 1
    assert "is not there" in capsys.readouterr().err


# --- what is wrong, in words ------------------------------------------------


def _failed(cause: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-free text") from cause

    return fail


def _certificate(code: int) -> ssl.SSLCertVerificationError:
    error = ssl.SSLCertVerificationError(1, "certificate verify failed")
    error.verify_code, error.verify_message = code, "made-up"
    return error


def _nodes_only(request: httpx.Request) -> httpx.Response:
    data = {"/api2/json/version": {"version": "8.4.1"}}.get(
        request.url.path, [{"type": "node", "node": "pve", "status": "online"}]
    )
    return httpx.Response(200, json={"data": data})


@pytest.mark.parametrize(
    ("handler", "words"),
    [
        (_failed(socket.gaierror(11001, "getaddrinfo failed")), "pve.test was not found"),
        (_failed(ConnectionRefusedError()), "Nothing answers at pve.test"),
        (_failed(ExceptionGroup("x", [ConnectionRefusedError()])), "Nothing answers"),
        (_failed(_certificate(10)), "has expired"),
        (_failed(_certificate(62)), "not for the name pve.test"),
        (_failed(_certificate(18)), "certificate that it made itself"),
        (_failed(_certificate(20)), "Let's Encrypt"),
        (_failed(ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER]")), "secure (https) connection"),
        (lambda request: httpx.Response(401, text="no"), "does not accept the token"),
        (lambda request: httpx.Response(403, text="no"), "give the role PVEAuditor"),
        (_nodes_only, "too few rights"),
        (
            lambda request: httpx.Response(302, headers={"location": "https://auth.test/?rd=x"}),
            "on to auth.test instead",
        ),
        (lambda request: httpx.Response(200, html="<form>"), "most likely a sign-in page"),
        (lambda request: httpx.Response(401, html="<form>"), "most likely a sign-in page"),
        (lambda request: httpx.Response(404, text="x"), "is not there (404)"),
        (lambda request: httpx.Response(504), "cannot reach Proxmox VE (504)"),
        (lambda request: httpx.Response(200, json={"x": 1}), "not as Proxmox VE does"),
        (
            lambda request: httpx.Response(200, json={"data": {"version": "7.4"}}),
            "This version of Proxmox VE does not fit",
        ),
    ],
)
def test_problems_in_plain_words(
    home: Home, handler: Callable[[httpx.Request], httpx.Response], words: str
) -> None:
    home.save_secrets()
    home.lab.replace("pve.test", handler)
    talk = Script(
        *connect_all()[:3],
        ("Your choice", "l"),
        ("Connect Home Assistant (ha)?", "n"),
        ("Connect Frigate (nvr)?", "n"),
        ("Write this?", "n"),
    )
    assert home.setup(talk) == 1
    assert words in talk.text
    assert not any(value in talk.text for value in SECRETS.values())


def test_no_answer_in_time(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError

    monkeypatch.setattr(probe, "CALL_SECONDS", 0.05)
    home.save_secrets()
    home.lab.replace("pve.test", hang)
    talk = Script(
        *connect_all()[:3],
        ("Your choice", "l"),
        ("Connect Home Assistant (ha)?", "n"),
        ("Connect Frigate (nvr)?", "n"),
        ("Write this?", "n"),
    )
    assert home.setup(talk) == 1
    assert "did not answer" in talk.text


@pytest.mark.parametrize(
    ("typed", "clean"),
    [
        ("pve.test", "https://pve.test"),
        (' "https://PVE.test:8006/#v1:0:18" ', "https://pve.test:8006"),
        ("http://192.168.1.20:8123/lovelace", "http://192.168.1.20:8123"),
        ("https://[fd00::1]:8971/", "https://[fd00::1]:8971"),
    ],
)
def test_addresses_from_a_browser(typed: str, clean: str) -> None:
    assert wizard.clean_address(typed) == clean


@pytest.mark.parametrize(
    "typed", ["", "ftp://x", "https://", "https://a b", "https://x:99999", "https://me:pw@x"]
)
def test_bad_addresses(typed: str) -> None:
    with pytest.raises(ValueError) as error:
        wizard.clean_address(typed)
    assert "pw" not in str(error.value)


# --- when things go wrong half way ------------------------------------------

HA = "homeassistant__ha__token"


def _refuse(request: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={})


def _secret(home: Home) -> Path:
    return home.private / "secrets" / HA


def test_leave_it_as_it_was_keeps_the_saved_secret_and_address(home: Home) -> None:
    first_run(home)
    before = home.files()
    home.lab.replace("bad.test", _refuse)
    talk = Script(
        KEEP,
        ("Add another", ""),
        ("Keep this address", "n"),
        ("Address", "https://bad.test"),
        ("long-lived", "TYPO"),
        ("Your choice", "l"),
        KEEP,
        ("Enter =", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert home.files() == before


def test_leave_it_out_keeps_the_secret_that_was_found(home: Home) -> None:
    home.save_secrets()
    home.lab.replace("ha.test", _refuse)
    answers = connect_all()
    answers[5:7] = [
        ("Use the saved secret?", "n"),
        ("Address", "ha.test"),
        ("long-lived", "TYPO"),
        ("Your choice", "l"),
    ]
    talk = Script(*answers, ("Enter =", ""), ("Write this?", ""))
    assert home.setup(talk) == 0, talk.text
    assert _secret(home).read_text(encoding="utf-8") == "made-up-ha-token"


def test_a_replaced_secret_stays_beside_the_new_one_and_is_never_read(home: Home) -> None:
    first_run(home)
    home.lab.replace("ha.test", _refuse)
    talk = Script(
        KEEP,
        ("Add another", ""),
        KEEP,
        ("Your choice", "s"),
        ("long-lived", "new-one"),
        ("Your choice", "k"),
        KEEP,
        ("Enter =", ""),
        ("Write this?", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert _secret(home).read_text(encoding="utf-8") == "new-one"
    (old,) = _secret(home).parent.glob(HA + ".old-*")
    assert old.read_text(encoding="utf-8") == "made-up-ha-token"
    assert old.name in talk.text
    with pytest.raises(ValueError):
        FileProvider(old.parent).get(old.name)


@pytest.mark.skipif(os.name == "nt", reason="file modes")
def test_old_and_new_secret_keep_the_mode(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("old", encoding="utf-8")
    path.chmod(0o640)
    old = files.replace_secret(path, "new")
    assert old is not None
    assert (path.stat().st_mode & 0o777, old.stat().st_mode & 0o777) == (0o640, 0o640)


def _rights(path: Path) -> list[str]:
    done = subprocess.run(["icacls", str(path)], check=True, capture_output=True)
    text = done.stdout.decode(errors="replace").replace(str(path), "")
    return text.split("\r\n\r\n")[0].split()


@pytest.mark.skipif(os.name != "nt", reason="Windows permissions")
def test_old_and_new_secret_keep_the_permissions(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("old", encoding="utf-8")
    only_me = ["/inheritance:r", "/grant:r", f"{getpass.getuser()}:F"]
    subprocess.run(["icacls", str(path), *only_me], check=True, capture_output=True)
    wanted = _rights(path)
    assert "(I)" not in " ".join(wanted)

    old = files.replace_secret(path, "new")

    assert old is not None
    assert path.read_text(encoding="utf-8") == "new"
    assert [_rights(path), _rights(old)] == [wanted, wanted]


@pytest.mark.parametrize("error", [KeyboardInterrupt(), PermissionError(13, "denied", "x.yaml")])
@pytest.mark.parametrize("at", ["services.yaml", "setup-memory.yaml"])
def test_a_stop_while_writing_says_so_and_setup_can_go_on(
    home: Home,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: BaseException,
    at: str,
) -> None:
    home.save_secrets()
    before = home.files()
    write = files.write_private

    def broken(path: Path, text: str) -> None:
        if path.name == at:
            raise error
        write(path, text)

    monkeypatch.setattr(files, "write_private", broken)
    end = [("Enter =", ""), ("Write this?", "")]
    assert home.setup(Script(*connect_all(), *end)) == 1
    said = capsys.readouterr().err
    if at == "services.yaml":  # the inventory is written whole or not at all
        assert "Nothing was written" in said
        assert home.files() == before
        answers = [*connect_all(), *end]
    else:
        assert "Nothing was written" not in said
        assert "partly written" in said
        answers = [KEEP, ("Add another", ""), KEEP, KEEP, ("Enter =", "")]

    monkeypatch.setattr(files, "write_private", write)
    talk = Script(*answers)
    assert home.setup(talk) == 0, talk.text
    assert len(load_inventory(home.inventory).services) == 6
    assert saved_config(home.repo) is not None


def test_a_file_error_before_writing_says_that_nothing_was_written(
    home: Home, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def full(*args: object) -> None:
        raise OSError(28, "No space left", "x")

    monkeypatch.setattr(wizard.Wizard, "check", full)
    home.save_secrets()
    assert home.setup(Script(*connect_all(), ("Enter =", ""))) == 1
    assert "Nothing was written" in capsys.readouterr().err


def test_a_new_secret_never_meets_an_old_address(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_run(home)
    order: list[str] = []
    write, replace = files.write_private, files.replace_secret

    def note_write(path: Path, text: str) -> None:
        order.append(path.name)
        write(path, text)

    def note_replace(path: Path, text: str) -> Path | None:
        order.append(path.name)
        return replace(path, text)

    monkeypatch.setattr(files, "write_private", note_write)
    monkeypatch.setattr(files, "replace_secret", note_replace)
    running = [True, True, False]
    monkeypatch.setattr(wizard, "hub_runs", lambda settings: running.pop(0))
    home.lab.apps["new.test"] = home.lab.apps["ha.test"]
    talk = Script(
        KEEP,
        ("Add another", ""),
        ("Keep this address", "n"),
        ("Address", "new.test"),
        ("long-lived", "new-one"),
        KEEP,
        ("Enter =", ""),
        ("Write this?", ""),
        ("Stop it", ""),
        ("Stop it", ""),
    )
    assert home.setup(talk) == 0, talk.text
    assert running == []
    assert "old address" in talk.text
    assert order.index("instances.yaml") < order.index(HA)


NOTHING = [(f"Connect {name}?", "n") for name in ("Proxmox VE", "Home Assistant", "Frigate")]


def test_a_folder_without_saved_secrets_is_named(home: Home) -> None:
    talk = Script(*NOTHING, ("Write this?", "n"))
    home.setup(talk)
    assert f"No saved secrets found in {home.private / 'secrets'}" in talk.text


def test_secret_files_in_the_wrong_place_are_named_without_their_text(home: Home) -> None:
    (home.private / "secrets").mkdir(parents=True)
    (home.private / HA).write_text(TOKEN, encoding="utf-8")
    (home.private / "secrets" / (HA + ".txt")).write_text(TOKEN, encoding="utf-8")
    talk = Script(*NOTHING, ("Write this?", "n"))
    home.setup(talk)
    assert "No saved secrets found in" in talk.text
    assert f"{home.private / HA}: move it into" in talk.text
    assert f"{HA}.txt: take .txt off its name" in talk.text
    assert TOKEN not in talk.text


def test_saved_secrets_need_no_such_line(home: Home) -> None:
    assert "No saved secrets" not in first_run(home).text


def test_variables_that_win_over_what_setup_wrote_are_named(home: Home) -> None:
    home.save_secrets()
    env = {"AURAFARM_DATA": "x", "AURAFARM_PORT": "9000", "AURAFARM_SECRET_TOKEN": TOKEN}
    talk = Script(*connect_all(), ("Enter =", ""), ("Write this?", ""))
    assert home.setup(talk, env) == 0, talk.text
    assert "AURAFARM_DATA, AURAFARM_PORT, AURAFARM_SECRET_TOKEN" in talk.text
    assert "win over what setup wrote" in talk.text
    assert TOKEN not in talk.text


def _untrusted(code: int) -> Callable[[httpx.Request], httpx.Response]:
    error = ssl.SSLCertVerificationError(1, "x")
    error.verify_code, error.verify_message = code, "x"

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("x") from error

    return fail


@pytest.mark.parametrize("code", [18, 62])
def test_frigates_own_certificate_gets_an_answer_that_works(home: Home, code: int) -> None:
    home.save_secrets()
    home.lab.replace("nvr.test", _untrusted(code))
    talk = Script(
        ("Connect Proxmox VE (pve2)?", "n"),
        ("Connect Home Assistant (ha)?", "n"),
        *connect_all()[7:],
        ("Your choice", "l"),
        ("Write this?", "n"),
    )
    home.setup(talk)
    assert "address of your proxy" in talk.text
    assert "certificate with the right name" in talk.text
    assert "192.168" not in talk.text


def test_a_saved_secret_that_is_not_text_is_kept_beside_the_new_one(home: Home) -> None:
    path = home.private / "secrets" / "proxmox__pve2__api_token"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"caf\xe9")
    talk = Script(
        ("Connect Proxmox VE (pve2)?", ""),
        ("Use the saved secret?", ""),
        ("Address", "pve.test"),
        ("API token", TOKEN),
        ("Add another", ""),
        ("Connect Home", "n"),
        ("Connect Frigate", "n"),
        ("Enter =", ""),
        ("Write this?", ""),
    )

    assert home.setup(talk) == 0, talk.text

    assert path.read_text(encoding="utf-8") == TOKEN
    (old,) = path.parent.glob(path.name + ".old-*")
    assert old.read_bytes() == b"caf\xe9"


@pytest.mark.skipif(os.name != "nt", reason="ReplaceFileW")
def test_a_replace_that_stops_half_way_gives_the_old_file_its_name_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "token"
    path.write_text("old", encoding="utf-8")

    class Kernel:
        def ReplaceFileW(self, name: str, new: str, old: str, *_: object) -> int:  # noqa: N802
            os.rename(name, old)
            return 0

    monkeypatch.setattr(files.ctypes, "WinDLL", lambda *_, **__: Kernel())

    with pytest.raises(OSError):
        files.replace_secret(path, "new")

    assert [(item.name, item.read_bytes()) for item in tmp_path.iterdir()] == [("token", b"old")]
