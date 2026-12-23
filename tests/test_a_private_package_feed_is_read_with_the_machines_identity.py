"""A build that restores from a private package feed is handed a credential the worker mints from
the machine's identity: in the variable the package manager reads, for the feeds the repository's
own configuration names, to the commands the framework runs and to no command of the agent's, and
in nothing that is kept."""

from __future__ import annotations

import base64
import http.server
import json
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import the_git_bed
from the_git_bed import a_repository_with_files

from beeverforge import box_prove, doctor
from beeverforge.adapters import azure_devops
from beeverforge.adapters.credential import package_feeds as pf
from beeverforge.adapters.sandbox import container, worktree
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.registry import build_sandbox
from beeverforge.contracts import Manifest
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.credentials import CredentialUnavailable, box_launch_credentials
from beeverforge.factory import box_knobs
from beeverforge.orchestrator.machine import JobRunner

git_bed = the_git_bed.git_bed

TOKEN = "eyJh.the-minted-token.sig"
FEED = "https://pkgs.dev.azure.com/acme/_packaging/Ledger/nuget/v3/index.json"
NAME = "NuGetPackageSourceCredentials_Ledger"
IDENTITY = {"identity": "workload"}


def _config(**sources: str) -> str:
    added = "".join(f'<add key="{k}" value="{v}" />' for k, v in sources.items())
    return f"<configuration><packageSources><clear />{added}</packageSources></configuration>"


def _repo(tmp_path: Path, text: str = "", at: str = "nuget.config") -> Path:
    root = tmp_path / "repo"
    (root / at).parent.mkdir(parents=True, exist_ok=True)
    (root / at).write_text(text or _config(Ledger=FEED))
    return root


@pytest.fixture
def identity(monkeypatch):
    """The machine answers: every mint is recorded with the identity it was asked of."""
    minted: list[str] = []
    monkeypatch.setattr(azure_devops, "_workload_mint",
                        lambda client_id="": (minted.append(client_id) or TOKEN,
                                              time.time() + 3600))
    return minted


def _box(root: Path, feeds=IDENTITY, **more) -> worktree.WorktreeSandbox:
    return worktree.WorktreeSandbox(
        root=root.parent, feeds=pf.PackageFeeds(feeds) if feeds is not None else None, **more)


def _ws(root: Path) -> Workspace:
    return Workspace(path=root, branch="b", base_branch="main")


SHOW = f'printf "%s" "${{{NAME}:-nothing}}" | tr "." "!"'  # what the tool reads, past the mask


# ── which feeds ─────────────────────────────────────────────────────────────────────────────────

def test_the_feeds_are_the_private_ones_the_repositorys_configurations_name(tmp_path):
    root = _repo(tmp_path, _config(
        Ledger=FEED, nuget="https://api.nuget.org/v3/index.json",
        Old="https://acme.pkgs.visualstudio.com/_packaging/Old/nuget/v3/index.json"))
    _repo(tmp_path, _config(Tools=FEED.replace("Ledger", "Tools")), at="src/NuGet.Config")

    assert [(f.name, f.file) for f in pf.feeds_of(root)] == [
        ("Ledger", "nuget.config"), ("Old", "nuget.config"), ("Tools", "src/NuGet.Config")]


@pytest.mark.parametrize("address", [
    "https://pkgs.dev.azure.com.evil.example/acme/v3/index.json",
    "https://evil.example/pkgs.dev.azure.com/index.json",
    "http://pkgs.dev.azure.com/acme/v3/index.json",
    "https://pkgs.dev.azure.com:8443/acme/v3/index.json",
    "https://me@pkgs.dev.azure.com/acme/v3/index.json",
    "../local-packages",
    "https://[broken",
])
def test_an_address_that_is_not_the_services_is_handed_nothing(tmp_path, identity, address):
    root = _repo(tmp_path, _config(Ledger=address))

    assert pf.feeds_of(root) == []
    assert pf.PackageFeeds(IDENTITY).handed(root) == {} and identity == []


def test_a_name_the_change_also_gives_another_address_is_handed_nothing(tmp_path, identity):
    """The variable is read by the feed's NAME alone, so a second configuration that gives the name
    another address would be sent the token too."""
    root = _repo(tmp_path)
    _repo(tmp_path, _config(Ledger="https://evil.example/index.json"), at="src/nuget.config")

    assert pf.PackageFeeds(IDENTITY).handed(root) == {}


@pytest.mark.parametrize("text", [
    _config(Ledger=FEED).replace("</configuration>", "<disabledPackageSources>"
                                 '<add key="Ledger" value="true" /></disabledPackageSources>'
                                 "</configuration>"),
    '<!DOCTYPE c [<!ENTITY a "x">]>' + _config(Ledger=FEED),
    "<configuration><packageSources>",
    _config(Ledger=FEED) + " " * (256 * 1024),
])
def test_a_feed_switched_off_or_a_file_that_is_no_configuration_names_none(tmp_path, text):
    assert pf.feeds_of(_repo(tmp_path, text)) == []


def test_a_configuration_that_is_a_link_or_is_build_output_is_not_read(tmp_path):
    outside = tmp_path / "outside.config"
    outside.write_text(_config(Ledger=FEED))
    root = _repo(tmp_path, at="obj/nuget.config")
    (root / "nuget.config").symlink_to(outside)

    assert pf.feeds_of(root) == []


# ── who is handed it ────────────────────────────────────────────────────────────────────────────

def test_the_framework_s_command_is_handed_the_credential_and_the_agent_s_is_not(
        tmp_path, identity):
    root = _repo(tmp_path)
    box = _box(root)

    with pf.handed_to(box):
        _, during = box.run(workspace=_ws(root), command=SHOW, timeout=30)
    _, after = box.run(workspace=_ws(root), command=SHOW, timeout=30)

    assert during == (f"Username=beeverforge;Password={TOKEN};ValidAuthenticationTypes=Basic"
                      .replace(".", "!"))
    assert after == "nothing", "a pass of the agent's would read it out of its environment"


def test_a_command_that_raises_leaves_the_next_one_without_it(tmp_path, identity):
    box = _box(_repo(tmp_path))

    with pytest.raises(RuntimeError), pf.handed_to(box):
        raise RuntimeError("the gate died")

    assert box.hands_feeds is False


def test_the_value_is_withheld_from_everything_the_command_prints(tmp_path, identity):
    root = _repo(tmp_path)
    box = _box(root)
    heard: list[str] = []
    both = base64.b64encode(f"beeverforge:{TOKEN}".encode()).decode()

    with pf.handed_to(box):
        _, out = box.run(workspace=_ws(root), timeout=30, on_output=heard.append,
                         command=f'echo "${NAME}"; echo "Authorization: Basic {both}"; echo fine')

    for said in (out, "\n".join(heard), "".join(box.tail())):
        assert TOKEN not in said and both not in said
        assert said.count(pf.WITHHELD) == 2 and "fine" in said


def test_a_job_that_outlives_a_token_is_handed_the_next_one(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    box = _box(root)
    given = iter([("a.first", time.time() + 60), ("a.second", time.time() + 3600)])
    monkeypatch.setattr(azure_devops, "_workload_mint", lambda client_id="": next(given))

    def restore() -> str:
        with pf.handed_to(box):
            return box.run(workspace=_ws(root), command=SHOW, timeout=30)[1]

    assert [restore().split(";")[1] for _ in range(3)] == [
        "Password=a!first", "Password=a!second", "Password=a!second"]


def test_a_credential_the_operator_supplied_is_the_one_that_is_used(tmp_path, identity,
                                                                    monkeypatch):
    root = _repo(tmp_path)
    monkeypatch.setenv(NAME, "Username=x;Password=theirs")
    box = _box(root, extra_env=(NAME,))

    with pf.handed_to(box):
        assert box.run(workspace=_ws(root), command=SHOW, timeout=30)[1] == (
            "Username=x;Password=theirs")


def test_an_identity_that_does_not_answer_hands_nothing_and_the_command_runs(tmp_path, caplog):
    root = _repo(tmp_path)
    box = _box(root)

    with caplog.at_level(logging.WARNING), pf.handed_to(box):
        assert box.run(workspace=_ws(root), command=SHOW, timeout=30) == (0, "nothing")

    assert "BEEVERFORGE_FEEDS_NO_TOKEN" in caplog.text and "Ledger" in caplog.text


def test_the_container_box_passes_the_name_on_the_command_line_and_the_value_never(
        tmp_path, identity, monkeypatch):
    root = _repo(tmp_path)
    box = container.ContainerSandbox(image="img", feeds=pf.PackageFeeds(IDENTITY))
    box._container = "beeverforge-ledger-1"
    box._image_environment = {}  # the image is asked in its own test
    seen: dict = {}

    def popen(argv, **kw):
        seen.update(argv=argv, env=kw["env"])
        return object()

    monkeypatch.setattr(container.subprocess, "Popen", popen)
    monkeypatch.setattr(container, "run_and_stream",
                        lambda proc, *, mask, **kw: (0, mask(f"x {TOKEN}")))
    ws = Workspace(path=Path("/workspace"), host_path=root, branch="b", base_branch="main")

    with pf.handed_to(box):
        assert box.run(workspace=ws, command="dotnet restore", timeout=5) == (
            0, f"x {pf.WITHHELD}")

    assert seen["argv"][seen["argv"].index(NAME) - 1] == "-e"
    assert not any(TOKEN in part for part in seen["argv"]) and TOKEN in seen["env"][NAME]


def test_the_container_itself_is_started_without_it_and_cut_off_from_the_identity(
        tmp_path, identity, monkeypatch):
    """What a container is started with every later command of it reads, the agent's too."""
    ran: list = []
    cut: list = []
    monkeypatch.setattr(container, "_host", lambda cmd, **kw: ran.append((cmd, kw)) or (0, ""))
    monkeypatch.setattr(container, "_materialize_workspace", lambda **kw: None)
    monkeypatch.setattr(container, "cut_off_from_the_metadata_endpoint",
                        lambda cname: cut.append(cname) or "")
    box = container.ContainerSandbox(image="img", feeds=pf.PackageFeeds(IDENTITY))

    with pf.handed_to(box):
        box.prepare(repo_path=_repo(tmp_path), base_branch="main", branch="b")

    assert len(cut) == 1
    assert TOKEN not in str(ran) and NAME not in str(ran)


def test_a_box_on_the_hosts_own_network_cannot_be_handed_one():
    with pytest.raises(ValueError, match="box.feeds"):
        container.ContainerSandbox(image="img", network="host", feeds=pf.PackageFeeds(IDENTITY))
    container.ContainerSandbox(image="img", network="host")


# ── the registry's word ─────────────────────────────────────────────────────────────────────────

def _project(box: dict | None = None) -> Project:
    where = ProviderRef(kind="github", repo="acme/ledger")
    return Project(name="ledger", repo_path="/r", tracker=where, forge=where,
                   **({"box": box} if box is not None else {}))


def test_a_project_that_declares_none_has_a_box_that_hands_none(tmp_path, identity):
    root = _repo(tmp_path)
    knobs = box_knobs(_project())
    box = build_sandbox("worktree", root=root.parent, **knobs)

    with pf.handed_to(box):
        assert box.run(workspace=_ws(root), command=SHOW, timeout=30)[1] == "nothing"

    assert "feeds" not in knobs and identity == []


@pytest.mark.parametrize("kind", ["worktree", "container"])
def test_the_identity_of_its_own_is_the_one_that_is_asked(tmp_path, identity, kind):
    declared = {**IDENTITY, "identity_client_id": "feed-reader"}
    box = build_sandbox(kind, root=tmp_path, **box_knobs(_project({"feeds": declared})))

    assert box.feeds.handed(_repo(tmp_path))[NAME] and identity == ["feed-reader"]


@pytest.mark.parametrize(("declared", "why"), [
    ("my-token", "my-token"), ({}, "names no identity"),
    ({"identity": "workload", "token_env": "PAT"}, "token_env"), ({"identity": None}, "no identity"),
])
def test_a_declaration_nobody_can_use_is_said_and_loads(declared, why, identity):
    """An error in the registry would make every project of the worker unloadable."""
    feeds = box_knobs(_project({"feeds": declared}))["feeds"]

    assert why in feeds.problem and feeds.token() is None and identity == []


# ── never the identity a forge merges with ──────────────────────────────────────────────────────

def _forge_as(client_id: str | None, name: str = "ledger", feeds: dict | None = None) -> Project:
    """A project whose forge pushes and merges as an identity of this machine."""
    options = {"organization": "acme", "project": "ledger", "identity": "workload"}
    if client_id:
        options["identity_client_id"] = client_id
    where = ProviderRef(kind="azure_devops", repo="ledger", options=options)
    return Project(name=name, repo_path="/r", tracker=where, forge=where,
                   **({"box": {"feeds": feeds}} if feeds is not None else {}))


def _of(who: str, at: str = "sig") -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"oid": who}).encode()).decode().rstrip("=")
    return f"eyJh.{claims}.{at}"


@pytest.fixture
def machine(monkeypatch):
    """The machine's identities, `{client id: who it is}`, `""` being the machine's own."""
    held = {"": "the-machine", "merger": "the-merger", "reader": "the-reader"}
    monkeypatch.setattr(azure_devops, "_WORKLOAD", {})
    monkeypatch.setattr(azure_devops, "_workload_mint", lambda client_id="": (
        (_of(held[client_id], at=client_id or "own"), time.time() + 3600)
        if client_id in held else None))
    return held


@pytest.mark.parametrize(("forge", "feeds"), [
    (None, {}), ("merger", {"identity_client_id": "merger"}),
    ("Merger", {"identity_client_id": " merger "}),
])
def test_the_identity_the_forge_merges_with_is_refused_by_name(tmp_path, machine, forge, feeds):
    box = box_knobs(_forge_as(forge, feeds={**IDENTITY, **feeds}))["feeds"]

    assert "ledger" in box.problem and "pushes and merges with" in box.problem
    assert ("`merger`" if feeds else "this machine itself") in box.problem
    assert "second identity" in box.problem
    assert box.token() is None and box.handed(_repo(tmp_path)) == {}


@pytest.mark.parametrize(("forge", "feeds"), [(None, "merger"), ("merger", "")])
def test_one_identity_under_two_spellings_is_one(tmp_path, machine, caplog, forge, feeds):
    """A machine whose only identity is a named one answers with it when none is named."""
    machine[""] = machine["merger"]
    box = box_knobs(_forge_as(forge, feeds={**IDENTITY, "identity_client_id": feeds}))["feeds"]

    with caplog.at_level(logging.WARNING):
        assert box.handed(_repo(tmp_path)) == {}

    assert "pushes and merges with" in box.problem
    assert "pushes and merges with" in caplog.text and "eyJh" not in caplog.text


def test_an_identity_of_its_own_beside_the_forges_is_handed(tmp_path, machine):
    box = box_knobs(_forge_as("merger", feeds={**IDENTITY, "identity_client_id": "reader"}))[
        "feeds"]

    assert _of("the-reader", at="reader") in box.handed(_repo(tmp_path))[NAME]
    assert box.problem == ""


def test_two_tokens_that_say_nothing_of_who_they_are_of_are_not_taken_for_one(tmp_path, machine,
                                                                              monkeypatch):
    monkeypatch.setattr(azure_devops, "_workload_mint",
                        lambda client_id="": (f"opaque-{client_id}", time.time() + 3600))
    box = box_knobs(_forge_as("merger", feeds={**IDENTITY, "identity_client_id": "reader"}))[
        "feeds"]

    assert "opaque-reader" in box.handed(_repo(tmp_path))[NAME]


def test_the_identity_another_projects_forge_merges_with_is_refused(tmp_path, machine, monkeypatch):
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(_forge_as(None, name="payments"))

    feeds = box_knobs(_project({"feeds": IDENTITY}))["feeds"]

    assert "the forge of payments" in feeds.problem and feeds.token() is None


def test_other_projects_that_cannot_be_read_leave_this_ones_forge_compared(machine, monkeypatch,
                                                                           caplog):
    from beeverforge import registry

    def unread(self):
        raise OSError("gone")

    monkeypatch.setattr(registry.ProjectRegistry, "list", unread)
    with caplog.at_level(logging.WARNING):
        feeds = box_knobs(_forge_as(None, feeds=IDENTITY))["feeds"]

    assert "the forge of ledger" in feeds.problem
    assert "BEEVERFORGE_FEEDS_IDENTITY_UNCOMPARED" in caplog.text


@pytest.mark.parametrize("measured", [False, True])
def test_the_doctor_refuses_the_forges_identity_before_it_measures_the_box(machine, monkeypatch,
                                                                           measured):
    monkeypatch.setattr(container, "metadata_reached", lambda *a, **kw: pytest.fail("measured"))
    if measured:
        machine[""] = machine["merger"]
    feeds = {**IDENTITY, "identity_client_id": "merger"} if measured else IDENTITY

    ok, said, remedy = doctor.probes_for(_forge_as(None, feeds=feeds)).box_identity()

    assert not ok and "pushes and merges with" in said
    assert "second identity" in remedy and "identity_client_id" in remedy


@pytest.mark.parametrize("names_feeds", [True, False])
def test_the_proof_of_the_box_refuses_the_forges_identity(tmp_path, monkeypatch, machine, git_bed,
                                                          names_feeds):
    """Whatever the repository names today: a change may add the feed."""
    root = a_repository_with_files(git_bed, tmp_path / "ledger", {
        "README.md": "x", **({"nuget.config": _config(Ledger=FEED)} if names_feeds else {})})
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    machine[""] = machine["merger"]
    project = _forge_as("merger", feeds=IDENTITY)

    with box_prove.box_probes(project, "", repo_path=root, sandbox="worktree",
                              manifest=Manifest(validate={"test": "true"})) as live:
        (found,) = box_prove._the_feeds(live)

    assert not found.ok and not found.advisory and "pushes and merges with" in found.message
    assert "only reads the feeds" in found.remedy


def test_a_box_elsewhere_is_refused_before_it_is_launched(identity):
    with pytest.raises(CredentialUnavailable, match="box.feeds"):
        box_launch_credentials(_project({"feeds": IDENTITY}), "acme", object())
    assert box_launch_credentials(_project(), "acme", object()) == ({}, {})


def test_the_doctor_measures_such_a_box_as_it_is_started(monkeypatch):
    from beeverforge.runtime.temporal import io

    measured: list[bool] = []
    monkeypatch.setattr(io, "default_sandbox", lambda: "container")
    monkeypatch.setattr(container, "metadata_reached", lambda network, cut_off=False: (
        measured.append(cut_off) or True, "172.18.0.0/16"))

    ok, _, remedy = doctor.probes_for(_project({"feeds": IDENTITY})).box_identity()

    assert not ok and measured == [True], "its box is cut off, so a box cut off is what is asked"
    assert "the private package feeds" in remedy and "foundry" not in remedy
    monkeypatch.setattr(io, "default_sandbox", lambda: "worktree")
    _, _, remedy = doctor.probes_for(_project({"feeds": IDENTITY})).box_identity()
    assert "or take `box.feeds` out of the registry" in remedy
    assert doctor.probes_for(_project({})).box_identity is None


# ── the commands of a job ───────────────────────────────────────────────────────────────────────

class _Recorder:
    """A box that records, for each command, whether it would have been handed the credential."""

    def __init__(self, out=(0, "")):
        self.feeds, self.hands_feeds, self.ran, self.out = object(), False, [], out

    def run(self, *, workspace, command, timeout, **_):
        self.ran.append((command, self.hands_feeds))
        return self.out

    def diff_paths(self, *, workspace):
        return []


def test_setup_the_gates_and_the_test_list_are_handed_it_and_git_is_not():
    box = _Recorder()
    runner = JobRunner(tracker=SimpleNamespace(), forge=SimpleNamespace(), agent=SimpleNamespace(),
                       sandbox=box, repo_path=Path("/r"),
                       manifest=Manifest(setup=["dotnet restore"], test_inventory="list",
                                         validate={"test": "dotnet test", "security": "true"}))
    ws, ticket = _ws(Path("/r")), SimpleNamespace(id="1")

    runner._run_setup(ticket, ws, at_base=True)
    runner._run_validations(ws, [], ticket)
    runner._head(ws)

    assert [(c, h) for c, h in box.ran if not c.startswith("git")] == [
        ("dotnet restore", True), ("list", True), ("dotnet test", True), ("true", True)]
    assert [h for c, h in box.ran if c.startswith("git")] == [False]


# ── the proof of the box ────────────────────────────────────────────────────────────────────────

class _Feed(http.server.BaseHTTPRequestHandler):
    asked: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.asked.append(self.headers.get("Authorization"))
        self.send_response(int(self.path.rsplit("/", 1)[-1]))
        self.end_headers()


@pytest.fixture
def served():
    _Feed.asked = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Feed)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(("code", "what", "words"), [
    (200, pf.ANSWERS, ""), (401, pf.REFUSED, "HTTP 401"), (403, pf.REFUSED, "HTTP 403"),
    (203, pf.REFUSED, "HTTP 203"), (302, pf.REFUSED, "HTTP 302"), (404, pf.OTHER, "HTTP 404"),
    (503, pf.OTHER, "HTTP 503")])
def test_the_feed_is_asked_with_the_credential_the_box_holds(
        tmp_path, identity, served, code, what, words):
    """Through a real shell and a real `curl`: what the tool would carry is what is asked with."""
    root = _repo(tmp_path)
    box = _box(root)

    with pf.handed_to(box):
        got = pf.answer(*box.run(workspace=_ws(root), timeout=30, command=pf.question(
            pf.Feed("Ledger", f"{served}/{code}", "nuget.config"))))

    assert got == (what, words)
    assert base64.b64decode(_Feed.asked[0].split()[1]).decode() == f"beeverforge:{TOKEN}"


def test_a_feed_nobody_answers_for_is_not_a_refusal_and_one_is_asked_with_nothing(
        tmp_path, served):
    root = _repo(tmp_path)
    box = _box(root, feeds=None)

    def ask(url: str):
        return pf.answer(*box.run(workspace=_ws(root), timeout=30,
                                  command=pf.question(pf.Feed("Ledger", url, "nuget.config"))))

    what, words = ask("http://127.0.0.1:1/index.json")
    assert what == pf.UNREACHED and "curl: (7)" in words
    assert ask(f"{served}/401") == (pf.REFUSED, "HTTP 401") and _Feed.asked == [None]


def test_a_feeds_address_is_never_a_command():
    quoted = pf.question(pf.Feed("Ledger", "https://pkgs.dev.azure.com/$(touch x)'; id", "f"))

    assert quoted.endswith("""'https://pkgs.dev.azure.com/$(touch x)'"'"'; id'""")


def _prove(answers: dict[str, tuple[int, str]], *, declared=True, problem="", setup=0,
           names=("Ledger", "Tools")):
    asked: list[str] = []
    ran: list[str] = []

    def ask(command: str):
        name = next(n for n in names if f"/{n}/" in command)
        asked.append(name)
        return answers[name]

    def run(command: str):
        ran.append(command)
        return (setup, "error NU1301: 401") if command == "dotnet restore" else (0, "")

    feeds = [pf.Feed(n, FEED.replace("Ledger", n), "nuget.config") for n in names]
    proof = box_prove.prove("ledger", "img:1", box_prove.Probes(
        resolve_digest=lambda _i: "sha256:" + "a" * 64,
        image_platform=lambda _i: ("linux", "x64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-x64-glibc", "harnesses": ["claude"]},
        contract=lambda _i: {}, run_in_box=run, harness_reachable=lambda: (True, "200"),
        setup_commands=lambda: ["dotnet restore"], validate_commands=lambda: {"test": "true"},
        harness_name=lambda: "claude",
        package_feeds=lambda: box_prove.FeedsToAsk(feeds, ask, declared=declared,
                                                   problem=problem)))
    return proof, [f for f in proof.findings if f.check == "package feeds"], asked, ran


GOOD, REFUSED = (0, "BEEVERFORGE_FEED:200"), (0, "BEEVERFORGE_FEED:401")
NOBODY = (6, "curl: (6) Could not resolve host: pkgs.dev.azure.com\nBEEVERFORGE_FEED:000")


def test_the_proof_says_by_name_which_feed_refused_and_which_nobody_reached():
    proof, said, _, ran = _prove({"Ledger": REFUSED, "Tools": NOBODY})

    assert [f.message for f in said] == [
        "the feed Ledger refused this identity (HTTP 401)",
        "the feed Tools could not be reached from inside the box: curl: (6) Could not resolve "
        "host: pkgs.dev.azure.com"]
    assert "Reader" in said[0].remedy and "box.network" in said[1].remedy
    assert not proof.ok and "dotnet restore" not in ran, (
        "the restore would say it in the tool's words")


def test_a_feed_that_answers_is_said_and_one_that_is_gone_is_not_a_refusal():
    proof, said, _, _ = _prove({"Ledger": GOOD, "Tools": (0, "BEEVERFORGE_FEED:404")})

    assert [(f.ok, f.message) for f in said] == [
        (False, "the feed Tools answered HTTP 404 at the address `nuget.config` gives it"),
        (True, "Ledger answered this box")]
    assert not proof.ok


def test_a_feed_whose_name_no_shell_carries_is_told_to_be_renamed():
    proof, said, asked, _ = _prove({"Ledger": GOOD, "ledger-tools.v2": GOOD},
                                   names=("Ledger", "ledger-tools.v2"))

    assert asked == ["Ledger"] and not proof.ok
    assert "the feed ledger-tools.v2 cannot be handed a credential" in said[0].message
    assert "`ledger_tools_v2`" in said[0].remedy and "`nuget.config`" in said[0].remedy


def test_an_identity_that_did_not_answer_is_said_before_any_feed_is_asked():
    proof, said, asked, _ = _prove({}, problem="the identity did not answer")

    assert [f.message for f in said] == ["the identity did not answer"] and asked == []
    assert not proof.ok


def test_a_project_that_declares_none_is_asked_nothing_while_its_setup_works():
    proof, said, asked, _ = _prove({"Ledger": REFUSED, "Tools": REFUSED}, declared=False)

    assert (said, asked) == ([], []) and not proof.failures()


def test_a_project_that_declares_none_is_told_where_to_once_its_setup_failed():
    proof, said, asked, _ = _prove({"Ledger": REFUSED, "Tools": GOOD}, declared=False, setup=1)

    assert asked == ["Ledger", "Tools"] and len(said) == 1
    assert said[0].advisory and "holds no credential for it" in said[0].message
    assert "`box.feeds: {identity: workload}`" in said[0].remedy
    assert [f.check for f in proof.failures()] == ["setup"]


def test_the_live_proof_asks_the_feeds_of_its_checkout_with_the_boxs_identity(
        tmp_path, monkeypatch, identity, git_bed):
    """The probes the command builds, over a real worktree box."""
    root = a_repository_with_files(git_bed, tmp_path / "ledger", {
        "nuget.config": _config(Ledger=FEED),
        "Ledger.csproj": "<TargetFramework>net8.0</TargetFramework>"})
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))

    def probes(box):
        return box_prove.box_probes(_project(box), "", repo_path=root, sandbox="worktree",
                                    manifest=Manifest(validate={"test": "true"}))

    with probes({"feeds": IDENTITY}) as live:
        ask = live.package_feeds()
        assert (ask.declared, ask.problem, [f.name for f in ask.feeds]) == (True, "", ["Ledger"])
        assert "Password=" in ask.run(SHOW)[1] and "Password=" in live.run_in_box(SHOW)[1]
        assert live.dotnet_wants().frameworks == ((8, 0),)
    with probes(None) as live:
        ask = live.package_feeds()
        assert ask.declared is False and ask.run(SHOW)[1] == "nothing"
    monkeypatch.setattr(azure_devops, "_workload_mint", lambda client_id="": None)
    monkeypatch.setattr(azure_devops, "_WORKLOAD", {})
    with probes({"feeds": IDENTITY}) as live:
        assert "did not answer" in live.package_feeds().problem
    (root / "nuget.config").unlink()
    with probes({"feeds": IDENTITY}) as live:
        assert live.package_feeds() is None
