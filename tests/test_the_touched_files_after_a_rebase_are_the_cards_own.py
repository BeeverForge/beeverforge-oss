"""After the base is brought to the branch, the files a card touched are still the card's own.

WHAT WENT WRONG. The touched files were read from the commit the branch was cut from, also after the
job rebased it onto a base that had advanced. The base's own new files then read as the card's, so
the re-validation ran the checks of components the card never changed, at their risk.

Driven through the real `JobRunner` over real git, on the worktree box and on the container box
(with a `docker` that runs its commands in the host clone). The builder is the only fake.
"""

from __future__ import annotations

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.contracts import Manifest, RiskLevel
from beeverforge.orchestrator import base_rules, check_base, merge_conflict
from beeverforge.orchestrator.validation import applicable_validations, as_gate
from tests import test_a_check_is_told_the_commit_its_branch_is_based_on as beds
from tests import the_git_bed

git_bed = the_git_bed.git_bed
world = beds.world

#: The base's own change, in a component the card never touches.
OTHERS = {"others.py": "OTHERS = 1\n"}
BOT = ("GIT_COMMITTER_NAME=b GIT_COMMITTER_EMAIL=b@x GIT_AUTHOR_NAME=b "
       "GIT_AUTHOR_EMAIL=b@x ")


#: Every check the python stack would add by itself (`mypy`, `bandit`), named here: those are tools
#: of whoever runs this suite, and they are on no PATH where its interpreter is called by its path.
NO_TOOL = {"lint": "true", "type": "true", "security": "true"}


def _two_components(world: beds.World, own_check: str = "") -> dict:
    return {
        "validate": {},
        "components": {
            "own": {"path": "shared.py", "stack": "python",
                    "validate": {**NO_TOOL, "test": own_check or world.check("own")}},
            "other": {"path": "others.py", "stack": "python", "risk": "high",
                      "validate": {**NO_TOOL, "test": "true",
                                   "other": world.check("other")}},
        },
    }


def test_the_checks_of_this_file_are_no_tools_of_this_machine(world):
    """Resolved as the runner does: a check the stack adds and nobody named here fails HERE, on any
    machine, and not as a job that held where the tool is missing."""
    manifest = Manifest(**_two_components(world))

    resolved = applicable_validations(["own", "other"], manifest)

    ours = {"true", world.check("own"), world.check("other")}
    assert {"lint", "type", "security", "test", "other"} <= set(resolved)
    for component in manifest.components:
        for role, gate in applicable_validations([component], manifest).items():
            assert as_gate(gate).command in ours, (
                f"the `{role}` check of `{component}` runs `{as_gate(gate).command}`, a tool of "
                "whoever runs this suite: name it in NO_TOOL")


def _ran(world: beds.World, name: str) -> int:
    return len(world.told(name))


def _the_card_alone(world: beds.World, runner) -> None:
    assert _ran(world, "other") == 0, "a check of a component the card never changed ran"
    assert list(runner._risk.touched) == ["own"]
    assert runner._risk.level is RiskLevel.NORMAL
    assert runner._diff_paths == ["shared.py"]


def test_a_rebase_onto_a_base_that_changed_another_component_checks_the_cards_alone(world):
    forge = beds.Forge(world, lambda: world.the_base_moves(OTHERS))
    runner = beds._runner(world, forge=forge, **_two_components(world))

    result = runner.run("#41")

    assert result.pr_url, result.note
    assert _ran(world, "own") == 2, "the card's own check did not run again on the new base"
    _the_card_alone(world, runner)


def test_after_a_conflict_is_resolved_the_touched_files_are_the_cards_alone(world):
    builder = beds.Builder()
    forge = beds.Forge(world, lambda: world.the_base_moves(
        {"shared.py": beds.FIRST.replace("ALPHA = 1", "ALPHA = 100"), **OTHERS}))
    runner = beds._runner(world, forge=forge, builder=builder, **_two_components(world))

    result = runner.run("#41")

    assert builder.repairs == 1, result.note
    assert _ran(world, "own") == 2, result.note
    _the_card_alone(world, runner)


def test_a_repair_of_a_red_gate_on_the_new_base_is_checked_on_the_cards_files(world):
    builder = beds.Builder()
    forge = beds.Forge(world, lambda: world.the_base_moves(OTHERS))
    # red for the card's change on the new base only, and green on that base alone
    red_on_the_new_base = f"{world.check('own')} && ! {{ test -f others.py && " \
                          "grep -qx 'ALPHA = 10' shared.py; }"
    runner = beds._runner(world, forge=forge, builder=builder,
                          **_two_components(world, red_on_the_new_base))

    result = runner.run("#41")

    assert builder.repairs == 1, result.note
    assert result.touched_components == ["own"], result.note
    _the_card_alone(world, runner)


def _a_card_on_a_base_that_moved(world: beds.World) -> tuple[Workspace, str, str]:
    """A workspace with the card's commit on it, and a base that advanced since it was cut."""
    ws = world.prepare()
    tip = beds._commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "the card's")
    return ws, tip, world.the_base_moves(OTHERS)


def test_the_rules_a_job_is_held_to_stay_those_of_the_commit_it_was_cut_from(world):
    ws, _tip, _new = _a_card_on_a_base_that_moved(world)

    assert check_base.rebase(world.box, ws, base="main",
                             remote_url=str(world.origin)) == "rebased"

    assert world.box.diff_paths(workspace=ws) == ["shared.py"]
    assert base_rules._base_of(ws, ws.host_path) == world.first
    assert ws.base_commit == world.first


def test_a_merge_that_is_put_back_leaves_the_touched_files_as_they_were(world):
    ws, tip, _new = _a_card_on_a_base_that_moved(world)
    started = merge_conflict.start(world.box, ws, base="main", remote_url=str(world.origin),
                                   as_the_bot=BOT)
    assert started.ok
    assert merge_conflict.put_back(world.box, ws, tip)

    assert world.box.diff_paths(workspace=ws) == ["shared.py"]


def test_a_base_that_did_not_move_reads_what_it_always_read(world):
    ws = world.prepare()
    beds._commit(ws.host_path, {"shared.py": "ALPHA = 10\n"}, "the card's")

    assert check_base.rebase(world.box, ws, base="main",
                             remote_url=str(world.origin)) == "up_to_date"

    assert world.box.diff_paths(workspace=ws) == ["shared.py"]


def test_a_box_that_does_not_name_its_bases_reads_from_the_commit_it_was_cut_from(world):
    ws, _tip, _new = _a_card_on_a_base_that_moved(world)
    check_base.rebase(world.box, ws, base="main", remote_url=str(world.origin))
    ws.bases = None

    assert world.box.diff_paths(workspace=ws) == ["others.py", "shared.py"]
