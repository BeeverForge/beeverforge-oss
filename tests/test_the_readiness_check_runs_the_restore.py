"""The readiness check runs a project's `setup:` in the box, and names the feed it cannot read (#1289).

A feed that wants a credential, or that the box's network does not reach, failed the restore with a
remedy listing three usual causes; and after a proof was taken nothing asked again. Real here: the
repository, the box (a git worktree on this machine), the commands it runs and the files it leaves.
The restore is a script that prints NuGet's own sentences: no .NET SDK ran and no feed was asked.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge import box_prove as bp
from beeverforge.onboarding import readiness as R
from tests import the_git_bed
from tests.test_box_prove import _probes
from tests.test_three_commands_one_verdict import by_check, probes

git_bed = the_git_bed.git_bed

FEED = "https://pkgs.dev.azure.com/acme/_packaging/shop/nuget/v3/index.json"
NUGET = "https://api.nuget.org/v3/index.json"


def _unread(feed: str, then: str) -> str:
    """Two lines, as `dotnet restore` prints them for one project."""
    return (f"/src/Shop.csproj : error NU1301: Unable to load the service index for source {feed}. "
            f"[/src/Shop.sln]\n/src/Shop.csproj : error NU1301:   {then} [/src/Shop.sln]\n")


REFUSED = _unread(FEED, "Response status code does not indicate success: 401 (Unauthorized).")
NO_ROUTE = _unread(NUGET, "No such host is known. (api.nuget.org:443)")


def _setup_of(out: str, rc: int = 1) -> bp.Finding:
    proof = bp.prove("shop", "img", _probes(
        setup_commands=lambda: ["dotnet restore"],
        run_in_box=lambda cmd: (rc, out) if cmd == "dotnet restore" else (0, "")))
    return next(f for f in proof.findings if f.check == "setup")


# ── naming the feed ─────────────────────────────────────────────────────────────────────────────

def test_a_feed_that_refused_the_box_is_named_with_what_to_do():
    found = _setup_of(REFUSED * 8)

    assert not found.ok
    assert found.message.splitlines()[0] == (
        f"`dotnet restore` exited 1: the feed {FEED} refused the box (401)")
    assert "box.env" in found.remedy and "Three usual causes" not in found.remedy
    assert "its address, the proxy" not in found.remedy


def test_a_feed_the_box_could_not_read_is_not_a_credential_s_fault():
    found = _setup_of(NO_ROUTE)

    assert f"the box could not read the feed {NUGET}" in found.message.splitlines()[0]
    assert "the proxy" in found.remedy and "box.env" not in found.remedy


def test_each_feed_is_said_with_its_own_answer():
    found = _setup_of(NO_ROUTE + REFUSED)

    said = found.message.splitlines()[0]
    assert f"the box could not read the feed {NUGET}" in said
    assert f"the feed {FEED} refused the box (401)" in said
    assert "the proxy" in found.remedy and "box.env" in found.remedy


def test_a_feed_that_answers_not_found_is_not_a_tool_missing_from_the_image():
    """The shell's words for a command it has not got are the server's for a page it has not got."""
    found = _setup_of(_unread(
        FEED, "Response status code does not indicate success: 404 (Not Found)."))

    assert f"the box could not read the feed {FEED}" in found.message.splitlines()[0]
    assert "does not exist in this image" not in found.remedy


def test_a_package_s_own_read_names_its_feed_without_what_precedes_the_host():
    found = _setup_of("error NU1301: Failed to retrieve information about 'Shop.Core' from remote "
                      "source 'https://me:a-secret@feed.example/v3/shop.core/index.json'.\n")

    first = found.message.splitlines()[0]
    assert "the feed https://feed.example/v3/shop.core/index.json" in first
    assert "a-secret" not in first


@pytest.mark.parametrize("rc,out,said", [
    (1, "Shop.cs(3,1): error CS1002: ; expected", "Three usual causes"),
    (127, "sh: 1: dotnet: not found", "`dotnet` does not exist in this image"),
])
def test_any_other_failure_keeps_its_remedy(rc, out, said):
    assert said in _setup_of(out, rc).remedy


def test_a_feed_the_restore_went_on_without_is_not_why_the_command_failed():
    """NuGet says an unread source it may ignore in the same sentence, as a warning. Here the
    compiler failed the command, and the remedy pointed at the proxy."""
    found = _setup_of(REFUSED.replace("error NU1301", "warning NU1801")
                      + "Shop.cs(3,1): error CS1002: ; expected [/src/Shop.csproj]\n")

    assert found.message.splitlines()[0] == "`dotnet restore` exited 1"
    assert "Three usual causes" in found.remedy


def test_a_warning_s_status_is_not_taken_for_the_feed_s_that_failed():
    found = _setup_of(NO_ROUTE + REFUSED.replace("error NU1301", "warning NU1801"))

    assert found.message.splitlines()[0] == (
        f"`dotnet restore` exited 1: the box could not read the feed {NUGET}")


# ── running it ──────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def shop(tmp_path, monkeypatch, git_bed):
    """A registered project on this disk whose box is a worktree. `shop(script)` declares the
    script as its `setup:`; None declares none."""
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")

    def make(script: str | None):
        from beeverforge.registry import ProjectRegistry

        setup = 'setup: ["sh restore.sh"]\n' if script is not None else ""
        repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "shop", {
            ".beeverforge/project.yaml": "version: 1\nbase_branch: main\n" + setup
                                         + f"validate:\n  test: touch {tmp_path / 'tested'}\n",
            "restore.sh": script or ""})
        (tmp_path / "registry.yaml").write_text(json.dumps({"projects": {"shop": {
            "name": "shop", "repo": "acme/shop", "repo_path": str(repo)}}}))
        return ProjectRegistry().get("shop")

    return make


def test_the_restore_runs_in_the_box_and_records_nothing(shop, tmp_path):
    project = shop(f"echo \"$PWD\" > {tmp_path / 'where'}\n")

    ran = bp.restore(project)

    assert ran.ok, ran.message
    where = (tmp_path / "where").read_text().strip()
    assert where and where != project.repo_path, "it ran in the checkout and not in the box"
    assert bp.load("shop") is None, "a run with no gate was recorded as a proof"
    assert not (tmp_path / "tested").exists(), "the gates ran too"


def test_the_check_says_the_feed_the_restore_could_not_read(shop):
    project = shop("cat <<'END'\n" + REFUSED + "END\nexit 1\n")

    said = by_check(R.readiness_for(project, restore=True))["restore"]

    assert not said.ok and said.answered
    assert f"the feed {FEED} refused the box (401)" in said.message
    assert "box.env" in said.remedy


def test_the_check_runs_nothing_unless_asked(shop, tmp_path):
    report = R.readiness_for(shop(f"touch {tmp_path / 'ran'}\n"))

    assert "restore" not in by_check(report)
    assert not (tmp_path / "ran").exists()


def test_a_project_with_no_setup_is_not_told_its_restore_passed(shop):
    said = by_check(R.readiness_for(shop(None), restore=True))["restore"]

    assert not said.answered and "no `setup:`" in said.message


def test_a_restore_is_not_run_over_a_proof_of_the_same_project():
    """They would share one box. The check says so, and its report goes on."""
    def busy():
        raise bp.ProveBusy("shop")

    said = by_check(R.assess(probes(restore=busy)))["restore"]

    assert not said.answered and "already running" in said.message


def test_a_restore_is_refused_while_a_proof_of_the_project_holds_its_box(shop, tmp_path):
    """The lock itself, held as another run of `box prove` holds it."""
    project = shop(f"touch {tmp_path / 'ran'}\n")
    held, over = threading.Event(), threading.Event()

    def a_proof():
        lock = bp._hold_the_proof_of("shop")
        held.set()
        over.wait(30)
        lock.release()

    running = threading.Thread(target=a_proof)
    running.start()
    assert held.wait(30)
    try:
        with pytest.raises(bp.ProveBusy):
            bp.restore(project)
        assert not (tmp_path / "ran").exists()
    finally:
        over.set()
        running.join(30)

    assert bp.restore(project).ok and (tmp_path / "ran").exists()


def test_a_box_that_does_not_start_is_not_the_restore_s_failure(shop, monkeypatch):
    from beeverforge.adapters.sandbox import registry as boxes

    def refuses(**_kw):
        raise RuntimeError("no space left on device")

    project = shop("exit 0\n")
    monkeypatch.setattr(boxes, "build_sandbox",
                        lambda *_a, **_k: SimpleNamespace(prepare=refuses))

    said = bp.restore(project)

    assert not said.ok and said.check == "box" and "no space left" in said.message


def test_a_failing_restore_does_not_hold_pickup():
    """Pickup reads the proof. NOT ready, and no hold that the poller would not act on."""
    report = R.assess(probes(restore=lambda: bp.Finding("setup", False, "exited 1", "fix it")))

    assert report.holds == [] and report.exit_code != 0


def test_a_project_before_its_code_has_no_restore():
    report = R.assess(probes(before_its_code=lambda: ("shop", "no code yet"),
                             restore=lambda: pytest.fail("there is nothing to run")))

    assert "restore" not in by_check(report)


def test_a_failed_proof_on_record_says_what_failed_first():
    """What the check says of a feed without running anything."""
    proof = bp.Proof(project="shop", image="img", ok=False, findings=[
        bp.Finding("image", True, "pulled"),
        bp.Finding("lint", False, "an advisory gate", advisory=True),
        _setup_of(REFUSED)])

    said = by_check(R.assess(probes(proof=lambda: proof)))["box_proof"]

    assert said.message.endswith(
        f": setup — `dotnet restore` exited 1: the feed {FEED} refused the box (401)"), said.message


@pytest.mark.parametrize("said_first", [
    "the box could not be started: https://ci:hunter2hunter2@registry.acme.example/v2/ said no",
    "`dotnet nuget add source https://ci:hunter2hunter2@feed.acme.example/v3` exited 1"])
def test_the_reason_on_record_is_said_without_a_credential(said_first):
    """The panel shows the line, and it quotes a command, or a box that did not start."""
    proof = bp.Proof(project="shop", image="img", ok=False, findings=[
        bp.Finding("box", False, said_first)])

    said = by_check(R.assess(probes(proof=lambda: proof)))["box_proof"].message

    assert "hunter2" not in said and "acme.example" in said, said


# ── who may ask ─────────────────────────────────────────────────────────────────────────────────

def _ask(via: str, *, admin: bool = True, **params):
    import asyncio

    return asyncio.run(actions.perform("env_check", project="shop", **params, by=actions.Actor(
        id="ops", display="ops", via=via, admin=admin)))


def test_the_restore_is_the_shell_s_alone(shop, tmp_path):
    """The row asks for no authority, and this runs the repository's commands for as long as they
    take."""
    shop(f"touch {tmp_path / 'ran'}\n")

    for out in (_ask("panel", restore=True), _ask("cli", admin=False, restore=True)):
        assert not out.ok and "beeverforge env check shop --restore" in out.message
    assert not (tmp_path / "ran").exists()

    out = _ask("cli", restore=True)
    assert out.ok and (tmp_path / "ran").exists(), out.message
    assert [f["ok"] for f in out.data["findings"] if f["check"] == "restore"] == [True]


def test_a_word_that_is_not_true_or_false_is_refused(shop, tmp_path):
    """`perform` refuses it for every row whose runner declares a `bool`, so `"true"` is never a
    check that ran without the restore and said nothing of it."""
    shop(f"touch {tmp_path / 'ran'}\n")

    out = _ask("cli", restore="true")

    assert not out.ok and "takes restore as true or false, not a string" in out.message
    assert not (tmp_path / "ran").exists()


def test_the_command_asks_for_it(shop, tmp_path):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    shop(f"touch {tmp_path / 'ran'}\n")

    assert "restore" not in CliRunner().invoke(app, ["env", "check", "shop"]).output
    assert not (tmp_path / "ran").exists()
    said = CliRunner().invoke(app, ["env", "check", "shop", "--restore"]).output
    assert (tmp_path / "ran").exists() and "`setup:` ran in the box just now" in said, said
