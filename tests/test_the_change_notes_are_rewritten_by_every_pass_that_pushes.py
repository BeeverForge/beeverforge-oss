"""#1196 — the pull request's `## Change notes` are rewritten whole by every pass that pushes, so no
person has to edit a factory pull request's description.

The agent leaves its notes in `.beeverforge/out/pr-notes.md` in its workspace; the platform reads
the file, never commits it, and writes the section above `## What the agent says it did`. The
body is the store: an adjust or a CI repair runs on a fresh runner, so the section is carried over
from the body as it stands.

PROVEN ON REAL CONDITIONS: the last test goes through `beeverforge/testing/local_flow.py` with a real
git repository and branch, the worktree box, a gate run as a real subprocess, the machine's own
`run` and `repair_ci`, and `LocalForge` as the forge (it passes `check_forge`). The rest run the same
machine against the walking skeleton's `FakeForge` and the file-reading path against real files.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    RunResult,
    ValidationResult,
)
from beeverforge.contracts import run as run_contract
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator.machine import _COST_LINE, _NOTES_READ_MAX, JobRunner, _read_pr_notes
from tests.test_walking_skeleton import (
    FakeForge,
    FakeReviewer,
    FakeTracker,
    Ticket,
    _runner,
    _sizing_ticket_id,
)
from tests.test_walking_skeleton import repo as spine_repo

repo = spine_repo  # the fixture: a real repository with a bare origin to push to
NOTES = run_contract.PR_NOTES_HEADING
ACCOUNT = run_contract.AGENT_ACCOUNT_HEADING
PR = "https://forge/pr/1"
GATED = Manifest(validate={"test": "true"})


def run_contract_withheld() -> str:
    from beeverforge.product.model import WITHHELD_CREDENTIAL
    return WITHHELD_CREDENTIAL


def _write_notes(workspace, text: str | None) -> None:
    path = Path(workspace.path) / run_contract.PR_NOTES_FILE
    if text is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class _Notes:
    """An agent that changes the code each pass and leaves `notes[n]` for pass n (None: no file)."""

    def __init__(self, *notes: str | None) -> None:
        self.notes, self.passes = list(notes), 0
        self.tag = uuid.uuid4().hex[:8]  # a fresh runner's agent still changes the code

    def _pass(self, workspace) -> AgentRunResult:
        self.passes += 1
        (Path(workspace.path) / f"change_{self.tag}_{self.passes}.py").write_text("V = 1\n")
        _write_notes(workspace, self.notes[self.passes - 1])
        return AgentRunResult(ok=True, summary=f"pass {self.passes} done", cost_usd=0.01)

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return self._pass(workspace)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return self._pass(workspace)


class _Forge(FakeForge):
    def __init__(self, takes: bool = True) -> None:
        super().__init__()
        self.takes = takes

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        return super().set_pr_body(pr=pr, body=body, repo=repo) if self.takes else False


def _ticket() -> Ticket:
    return Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="a change exists")])


def _first_pass(repo: Path, tmp_path: Path, agent, forge=None):
    forge = forge or _Forge()
    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=agent,
                     reviewer=FakeReviewer(), forge=forge)
    runner.run("#1")
    return runner, forge


def _later_pass(repo: Path, tmp_path: Path, agent, forge, *, human: bool = True):
    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=agent,
                     reviewer=FakeReviewer(), forge=forge)
    return runner, runner.repair_ci("#1", "please change it", pr_url=PR, human=human)


def _section(body: str, heading: str) -> list[str]:
    rows = body.splitlines()
    start = rows.index(heading)
    end = next((i for i in range(start + 1, len(rows))
                if rows[i].startswith(("## ", _COST_LINE))), len(rows))
    return rows[start:end]


def _without(body: str, heading: str) -> str:
    rows = body.splitlines()
    gone = _section(body, heading)
    start = rows.index(heading)
    return "\n".join(rows[:start] + rows[start + len(gone):])


def _tree(tmp_path: Path) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(tmp_path / "origin.git"), "ls-tree", "-r", "--name-only",
         "beeverforge/1"], capture_output=True, text=True, check=True).stdout


# ── the first pass and an adjust, on real git ────────────────────────────────────────────────────

def test_the_first_pass_publishes_its_notes_and_never_commits_the_file(repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A: relies on the forge body write"))

    body = forge.opened["body"]
    assert "NOTES-A: relies on the forge body write" in "\n".join(_section(body, NOTES))
    assert body.index(NOTES) < body.index(ACCOUNT)
    assert "pr-notes.md" not in _tree(tmp_path), "the notes file was committed"
    assert "change_" in _tree(tmp_path)


def test_an_adjust_pass_rewrites_the_notes_and_leaves_the_review_and_the_cost_alone(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    before = forge.opened["body"]

    _later_pass(repo, tmp_path, _Notes("NOTES-B after the adjust"), forge)

    after = forge.opened["body"]
    notes = "\n".join(_section(after, NOTES))
    assert "NOTES-B after the adjust" in notes and "NOTES-A" not in notes
    assert "pr-notes.md" not in _tree(tmp_path)
    review = next(r for r in before.splitlines() if r.startswith("## Review"))
    assert _section(after, review) == _section(before, review)
    # the one `Cost:` line is the first pass's plus this pass's own, so it is a line, not a second
    assert len([r for r in after.splitlines() if r.startswith(_COST_LINE)]) == 1
    assert "NOTES-" not in _without(after, NOTES)


def test_a_pass_that_leaves_no_notes_file_keeps_the_section_and_says_which_pass_did_not_update_it(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))

    _later_pass(repo, tmp_path, _Notes(None), forge)

    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-A first" in notes
    assert "Not updated by adjust" in notes


def test_the_next_pass_that_writes_notes_clears_the_mark(repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    _later_pass(repo, tmp_path, _Notes(None), forge)

    _later_pass(repo, tmp_path, _Notes("NOTES-C again"), forge)

    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-C again" in notes and "Not updated" not in notes and "NOTES-A" not in notes


class _LeavesNotesAlone(_Notes):
    """An agent that changes the code and never touches the notes file: it neither writes nor
    deletes it, so whatever is on disk when the pass starts is what the platform finds."""

    def _pass(self, workspace) -> AgentRunResult:
        self.passes += 1
        (Path(workspace.path) / f"change_{self.tag}_{self.passes}.py").write_text("V = 1\n")
        return AgentRunResult(ok=True, summary=f"pass {self.passes} done", cost_usd=0.01)


class _ReusedBox(WorktreeSandbox):
    """The worktree box, handing out a workspace in which an earlier pass's notes file is still on
    disk, as a reused worktree or a resumed box does."""

    def prepare(self, **kw):
        ws = super().prepare(**kw)
        _write_notes(ws, "NOTES-STALE from an earlier pass")
        return ws


def test_an_earlier_pass_notes_file_left_on_disk_is_not_the_first_pass_notes(
        repo: Path, tmp_path: Path):
    forge = _Forge()
    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=_LeavesNotesAlone(),
                     reviewer=FakeReviewer(), forge=forge,
                     sandbox=_ReusedBox(root=tmp_path / "wt"))
    runner.run("#1")

    assert "NOTES-STALE" not in forge.opened["body"]
    assert NOTES not in forge.opened["body"], "a pass that wrote no notes published a section"


def test_an_earlier_pass_notes_file_left_on_disk_is_marked_not_updated_not_republished(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))

    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=_LeavesNotesAlone(),
                     reviewer=FakeReviewer(), forge=forge,
                     sandbox=_ReusedBox(root=tmp_path / "wt"))
    runner.repair_ci("#1", "please change it", pr_url=PR, human=True)

    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-STALE" not in notes, "an earlier pass's file was published as this pass's"
    assert "NOTES-A first" in notes and "Not updated by adjust" in notes


# ── upgrade: a pull request opened before this change ───────────────────────────────────────────

def test_a_pull_request_opened_before_this_change_gets_the_section_above_the_account_and_nothing_else_moves(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-FIRST"))
    legacy = _without(forge.opened["body"], NOTES)
    assert NOTES not in legacy
    forge.opened = {"body": legacy}

    _later_pass(repo, tmp_path, _Notes("NOTES-A", "NOTES-B"), forge)

    after = forge.opened["body"]
    rows = after.splitlines()
    assert rows.index(NOTES) < rows.index(ACCOUNT)
    assert "NOTES-A" in after, "the section is written from the first pass's file"
    # the rest of the body is what it was, but for the account's own new pass line
    assert _without(after, NOTES).split(ACCOUNT)[0] == legacy.split(ACCOUNT)[0]


# ── failure and cleanup ──────────────────────────────────────────────────────────────────────────

def test_a_forge_that_refuses_the_body_write_does_not_stop_the_job_and_the_card_says_so(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    forge.takes = False
    events = InMemoryEventSink()

    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=_Notes("NOTES-B"),
                     reviewer=FakeReviewer(), forge=forge, events=events)
    result = runner.repair_ci("#1", "please change it", pr_url=PR, human=True)

    assert result.state is JobState.PR_OPEN, "the refusal stopped the job"
    assert "NOTES-B" not in forge.opened["body"]
    assert any("change notes were not published" in e.message for e in events.events)


def test_a_forge_that_cannot_read_the_body_does_not_stop_the_job_and_the_card_says_so(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    before = forge.opened["body"]
    forge.pr_body = lambda *, pr, repo="": None  # the read fails: the forge answers nothing
    events = InMemoryEventSink()

    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path, agent=_Notes("NOTES-B"),
                     reviewer=FakeReviewer(), forge=forge, events=events)
    result = runner.repair_ci("#1", "please change it", pr_url=PR, human=True)

    assert result.state is JobState.PR_OPEN, "the failed read stopped the job"
    assert forge.opened["body"] == before, "a body was written over a read that failed"
    said = [e.message for e in events.events if "change notes were not published" in e.message]
    assert said and "could not be read" in said[0], said


def _read_from_file(tmp_path: Path, text: str) -> tuple[str, int] | None:
    """The notes as the machine reads them: a real file in a real workspace directory."""
    path = tmp_path / run_contract.PR_NOTES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return _read_pr_notes(SimpleNamespace(path=tmp_path))


def _body_from_file(tmp_path: Path, text: str) -> str:
    notes, chars = _read_from_file(tmp_path, text)
    return _body(notes, chars)


def test_a_notes_file_over_the_ceiling_is_cut_with_a_line_giving_both_lengths(tmp_path: Path):
    text = "line of notes\n" * 2000
    body = _body_from_file(tmp_path, text)
    section = "\n".join(_section(body, NOTES))
    total = len(text.strip())
    assert f"The notes, as quoted, were {total} characters; the first " in section
    assert len(section) < run_contract.PR_NOTES_MAX + 600


def test_a_credential_shaped_string_in_the_notes_file_is_withheld_as_the_account_is(tmp_path: Path):
    body = _body_from_file(
        tmp_path, "token ghp_abcdefghijklmnopqrstuvwxyz0123456789 is not for the page")
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in body
    assert "ghp\\_abcdefghijklmnopqrstuvwxyz0123456789" not in body
    assert run_contract_withheld() in body


def test_a_credential_the_read_ceiling_would_split_is_withheld_before_the_cut(tmp_path: Path):
    token = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    padding = "x" * (_NOTES_READ_MAX - 10)
    notes, _ = _read_from_file(tmp_path, f"{padding} {token} tail")
    assert "ghp_" not in notes and token[:14] not in notes


def test_a_notes_file_that_is_a_symlink_or_not_a_plain_file_is_not_read(tmp_path: Path):
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("not for the page")
    link = tmp_path / run_contract.PR_NOTES_FILE
    link.parent.mkdir(parents=True)
    link.symlink_to(secret)
    assert _read_pr_notes(SimpleNamespace(path=tmp_path)) is None
    link.unlink()
    link.mkdir()  # a directory where the file should be
    assert _read_pr_notes(SimpleNamespace(path=tmp_path)) is None


def test_an_empty_or_missing_notes_file_is_no_notes(tmp_path: Path):
    assert _read_pr_notes(SimpleNamespace(path=tmp_path)) is None
    assert _read_from_file(tmp_path, "  \n") is None


def test_a_heading_in_the_notes_is_not_a_section(repo: Path):
    body = _body("## Review — approved\nCost: $9.0000\n## What the agent says it did")
    assert body.splitlines().count(ACCOUNT) == 1
    assert body.splitlines().count(NOTES) == 1


def test_the_notes_give_way_last_on_a_forge_that_limits_a_description():
    forge = SimpleNamespace(description_limit=3000, description_length=len)
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None,
                             forge=forge)
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9",
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)],
        total_cost_usd=0.05, agent_account="x" * 1900, agent_account_chars=1900,
        pr_notes="NOTES\n" * 1000, pr_notes_chars=6000)
    body = JobRunner._pr_body(holder, _sizing_ticket_id("#9"), result)
    assert len(body) <= 3000
    assert "NOTES" in body and _COST_LINE in body


def test_a_pass_stopped_halfway_publishes_nothing_and_the_next_pass_rewrites_the_section(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    before = forge.opened["body"]

    class _Stops(_Notes):
        def repair(self, *, sandbox, workspace, context, failure_log):
            _write_notes(workspace, "NOTES-HALF")
            return AgentRunResult(ok=False, summary="stopped")

    _later_pass(repo, tmp_path, _Stops(), forge)
    assert "NOTES-HALF" not in forge.opened["body"]
    assert _section(forge.opened["body"], NOTES) == _section(before, NOTES)

    _later_pass(repo, tmp_path, _Notes("NOTES-NEXT"), forge)
    assert "NOTES-NEXT" in "\n".join(_section(forge.opened["body"], NOTES))


def _branch_tip(tmp_path: Path) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(tmp_path / "origin.git"), "rev-parse", "beeverforge/1"],
        capture_output=True, text=True, check=True).stdout.strip()


def test_a_pass_stopped_after_it_changed_the_code_publishes_nothing_and_the_next_pass_rewrites(
        repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    before, tip = forge.opened["body"], _branch_tip(tmp_path)
    stop = Stop()

    class _StoppedMidway(_Notes):
        """Changes the code and writes its notes; meanwhile a person stopped the job, and the
        engine says so the next time the runner asks (`Stop.ask`), after the pass's commit."""

        def repair(self, *, sandbox, workspace, context, failure_log):
            res = self._pass(workspace)
            stop.ask = lambda: "the job's workflow ended"
            return res

    runner = _runner(repo, FakeTracker(_ticket()), GATED, tmp_path,
                     agent=_StoppedMidway("NOTES-HALF"), reviewer=FakeReviewer(), forge=forge)
    runner.hears(stop)
    with pytest.raises(JobStopped):
        runner.repair_ci("#1", "please change it", pr_url=PR, human=True)

    assert forge.opened["body"] == before, "a stopped pass wrote the pull request's body"
    assert _branch_tip(tmp_path) == tip, "a stopped pass pushed"

    _later_pass(repo, tmp_path, _Notes("NOTES-NEXT"), forge)
    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-NEXT" in notes and "NOTES-HALF" not in notes and "NOTES-A" not in notes


# ── a CI repair: no person asked for it, and it is still a pass that pushes ─────────────────────

def test_a_ci_repair_rewrites_the_notes(repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))

    _, result = _later_pass(repo, tmp_path, _Notes("NOTES-CI after the repair"), forge,
                            human=False)

    assert result.state is JobState.PR_OPEN, result.note
    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-CI after the repair" in notes and "NOTES-A" not in notes
    assert "Written by CI repair" in notes


class _Silences(_Notes):
    """A CI repair that makes the check pass by silencing it, so the pass is held for a person."""

    def _pass(self, workspace) -> AgentRunResult:
        self.passes += 1
        (Path(workspace.path) / f"change_{self.tag}_{self.passes}.py").write_text(
            "V = 1  # noqa: E501\n")
        _write_notes(workspace, self.notes[self.passes - 1])
        return AgentRunResult(ok=True, summary=f"pass {self.passes} done", cost_usd=0.01)


def test_a_ci_repair_held_for_silencing_a_gate_still_rewrites_the_notes(repo: Path,
                                                                        tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))

    _, result = _later_pass(repo, tmp_path, _Silences("NOTES-HELD: silenced a line"), forge,
                            human=False)

    assert result.state is JobState.ON_HOLD and "needs human review" in result.note, result.note
    notes = "\n".join(_section(forge.opened["body"], NOTES))
    assert "NOTES-HELD: silenced a line" in notes and "NOTES-A" not in notes
    assert "Written by CI repair" in notes


# ── the `Cost:` row: the pass's own cost is added to the one row the body carries (#310) ────────

def test_the_cost_row_grows_by_exactly_what_the_later_pass_cost(repo: Path, tmp_path: Path):
    _, forge = _first_pass(repo, tmp_path, _Notes("NOTES-A first"))
    stood = [r for r in forge.opened["body"].splitlines() if r.startswith(_COST_LINE)]
    assert len(stood) == 1

    _, result = _later_pass(repo, tmp_path, _Notes("NOTES-B"), forge)

    assert result.total_cost_usd, "the later pass reported no cost, so nothing is pinned"
    rows = [r for r in forge.opened["body"].splitlines() if r.startswith(_COST_LINE)]
    first = float(stood[0][len(_COST_LINE):])
    assert rows == [f"{_COST_LINE}{first + result.total_cost_usd:.4f}"], (stood, rows)


def _body(notes: str, chars: int | None = None) -> str:
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None)
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9",
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)],
        total_cost_usd=0.05, agent_account="did it", agent_account_chars=6,
        pr_notes=notes, pr_notes_chars=len(notes) if chars is None else chars)
    return JobRunner._pr_body(holder, _sizing_ticket_id("#9"), result)


# ── real conditions, through beeverforge/testing/local_flow.py ──────────────────────────────────

def test_through_the_local_flow_the_first_pass_writes_notes_A_and_an_adjust_rewrites_them_as_B(
        tmp_path: Path, monkeypatch):
    """The whole thing as the project controls it, real: the git repository the flow clones from
    and the branch the job pushes to it, the worktree box, the gate (a shell command that really
    runs in the workspace), and the job runner's own `run` and `repair_ci`.

    FAKED, as the story rules allow: the model (`_Notes`, the reviewer) and the tracker. THE FORGE
    IS `LocalForge`, which the conformance suite passes (`check_forge`, asserted below) and which
    keeps the pull request's body in `board.db` — a real write and a real read-back."""
    from beeverforge.adapters.forge.local import LocalForge
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
    from beeverforge.conformance.adapters import check_forge
    from beeverforge.testing import local_flow

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    made: dict[str, Path] = {}
    real_repo = local_flow._tiny_repo

    def capture(*a, **kw) -> Path:
        made["origin"] = real_repo(*a, **kw)
        return made["origin"]

    monkeypatch.setattr(local_flow, "_tiny_repo", capture)
    gates = Manifest(validate={"test": "ls change_*.py"})  # really runs, and really can fail
    seen: dict[str, object] = {}

    def code(issue: str) -> object:
        origin = made["origin"]
        forge = LocalForge("testbed", str(origin))
        assert check_forge(forge) == [], "the forge the flow trusts is not the port's contract"
        ticket = Ticket(id=f"#{issue}", title="add feature", objective="add a feature",
                        repo="testbed/app",
                        acceptance_criteria=[AcceptanceCriterion(text="a change exists")])

        def runner(agent):
            return JobRunner(tracker=FakeTracker(ticket), forge=forge, agent=agent,
                             sandbox=WorktreeSandbox(root=tmp_path / "wt"), manifest=gates,
                             repo_path=origin, reviewer=FakeReviewer(),
                             events=InMemoryEventSink())

        first = runner(_Notes("NOTES-A: relies on the forge body write; a refusal is reported"))
        opened = first.run(issue)
        pr = opened.pr_url
        seen["pr"], seen["forge"], seen["before"] = pr, forge, forge.pr_body(pr=pr)
        seen["tree"] = subprocess.run(
            ["git", "-C", str(origin), "ls-tree", "-r", "--name-only", f"beeverforge/{issue}"],
            capture_output=True, text=True, check=True).stdout
        later = runner(_Notes("NOTES-B: after the adjust, the table moved here")).repair_ci(
            f"#{issue}", "please change it", pr_url=pr, human=True)
        seen["after"] = forge.pr_body(pr=pr)
        return opened.state, later.state

    run = local_flow.run_flow(seed_title="add feature", sizer=lambda n, t, b: {
        "verdict": "fit", "reasons": "one change"}, code=code)

    assert list(run.coded.values()) == [(JobState.PR_OPEN, JobState.PR_OPEN)], run.coded
    branch = f"beeverforge/{next(iter(run.coded))}"
    before, after = seen["before"], seen["after"]
    # pass 1: the body carries A, above the account, and the commit does not contain the file
    assert "NOTES-A" in "\n".join(_section(before, NOTES))
    assert before.index(NOTES) < before.index(ACCOUNT)
    assert "pr-notes.md" not in seen["tree"] and "change_" in seen["tree"]
    # the adjust: the section reads B and not A; the review and `Cost:` sections are as they were
    notes = "\n".join(_section(after, NOTES))
    assert "NOTES-B" in notes and "NOTES-A" not in notes
    review = next(r for r in before.splitlines() if r.startswith("## Review"))
    assert _section(after, review) == _section(before, review)
    assert len([r for r in after.splitlines() if r.startswith(_COST_LINE)]) == 1
    assert "pr-notes.md" not in subprocess.run(
        ["git", "-C", str(made["origin"]), "ls-tree", "-r", "--name-only", branch],
        capture_output=True, text=True, check=True).stdout
