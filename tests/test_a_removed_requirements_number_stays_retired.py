"""A removed requirement's number stays retired (#490, criterion 1).

WHAT HAPPENED. A requirement was removed from the context repository so the product could start
over, and the next requirement was minted with its number: `authoring.next_number` was
`max(numbers in the corpus) + 1`, so deleting the highest file freed it. Every card and loop that
cited the old REQ-0001 then pointed at a new, unrelated REQ-0001.

NOW A NUMBER IS RETIRED once anything used it: a card's `## Source`, a ledger loop, or a file ever
added under the requirements directory in the context repository's history. Each source is proven
alone, and the headline together, through the module's one gathering
(`ProductModule.next_requirement_number`) and the chat's own reading of it (`engine._next_number`).

The context repository is the bed's served tree (`tests/the_git_bed.py`) with REQ-0001 committed and
then removed in the copy; the board is the module's one board read, stood in for; the ledger is the
deployment's SQLite store.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product.corpus import Corpus, Requirement
from tests import the_git_bed
from tests.the_removed_requirement import a_card, a_module, memory, removed_in_history

git_bed = the_git_bed.git_bed

#: `git log --format= --name-only --no-renames --diff-filter=A HEAD -- requirements` over a context
#: repository where REQ-0001, the template, then REQ-0003 and a README were added and REQ-0001
#: later removed (`_the_sampled_history`) — how it was recorded, and how it is held to what git
#: prints, is in the README beside it
RECORDED = Path(__file__).parent / "fixtures" / "git" / "log-name-only-added-requirements.txt"


def test_the_next_number_counts_the_retired_numbers_with_the_corpus():
    from beeverforge.product.authoring import next_number

    three = Corpus(requirements=[Requirement(number=3, slug="x", path="0003-x.md")])

    assert next_number(Corpus(), retired={1}) == 2
    assert next_number(three, retired={5}) == 6
    assert next_number(three, retired={2}) == 4
    assert next_number(three) == 4


def test_removing_req_0001_with_a_card_citing_it_makes_the_next_number_two(
        git_bed, tmp_path, monkeypatch):
    """THE HEADLINE: REQ-0001 removed from the context repository, a card on the board still
    citing it — the number the chat would mint next is 2, never 1 again."""
    from beeverforge.product import engine

    memory(monkeypatch, tmp_path)
    repo = removed_in_history(git_bed, tmp_path)
    module = a_module(tmp_path, monkeypatch, docs_path=str(repo), cards=[a_card("5")])

    assert engine._next_number(module) == 2


def test_a_card_citing_a_removed_requirement_alone_retires_its_number(tmp_path, monkeypatch):
    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch, cards=[a_card("5", state="closed")])

    assert module.next_requirement_number() == 2


def test_a_ledger_loop_alone_retires_its_requirements_number(tmp_path, monkeypatch):
    """The delivery promise a breakdown of REQ-0001 opened, through the card's door — and nothing
    else anywhere remembers REQ-0001."""
    from beeverforge.lifecycle import loops

    memory(monkeypatch, tmp_path)
    module = a_module(tmp_path, monkeypatch)
    owed = module._track_requirement(1, ["5"], conversation="", requester="")
    loops.owe(SimpleNamespace(name=module.project.name), "5", owed)

    assert module.next_requirement_number() == 2


def test_the_context_repositorys_history_alone_retires_a_removed_number(
        git_bed, tmp_path, monkeypatch):
    from beeverforge.product.retired import numbers_in_history

    memory(monkeypatch, tmp_path)
    repo = removed_in_history(git_bed, tmp_path)
    module = a_module(tmp_path, monkeypatch, docs_path=str(repo))

    assert numbers_in_history(str(repo), "requirements") == {1}
    assert module.next_requirement_number() == 2


def test_the_recorded_git_log_is_read_as_the_requirements_ever_added(monkeypatch):
    """The contract sample: what git prints for the one command, read as the numbers ever added —
    the template's 0000 left out, a file that is no requirement ignored."""
    from beeverforge.product import retired

    asked: list[list[str]] = []

    def git(argv, **_kw):
        asked.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=RECORDED.read_text(), stderr="")

    monkeypatch.setattr(retired.subprocess, "run", git)

    assert retired.numbers_in_history("/the/context", "requirements") == {1, 3}
    assert asked == [["git", "-C", "/the/context", "log", "--format=", "--name-only",
                      "--no-renames", "--diff-filter=A", "HEAD", "--", "requirements"]]


def _the_sampled_history(git_bed, tmp_path) -> Path:
    """The history the sample was taken over: the bed's REQ-0001 commit, then the template, then
    REQ-0003 with a README, then REQ-0001 removed."""
    repo = removed_in_history(git_bed, tmp_path)
    run = {"cwd": repo, "capture_output": True, "check": True}
    commit = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
              "commit", "-qm"]
    (repo / "requirements").mkdir(exist_ok=True)   # the removal left it empty, so it went too
    for names in (["0000-template.md"], ["0003-export-the-list.md", "README.md"]):
        for name in names:
            (repo / "requirements" / name).write_text(f"# {name}\n")
        subprocess.run(["git", "add", *(f"requirements/{n}" for n in names)], **run)
        subprocess.run([*commit, f"add {', '.join(names)}"], **run)
    return repo


def test_the_recorded_sample_is_what_git_prints_for_the_command(git_bed, tmp_path):
    """THE SAMPLE IS HELD TO THE TOOL: the same command, run by the suite's own git over the
    history the sample describes, prints it byte for byte — so a git whose layout differs (no
    blank separator, another order) fails here, not in production."""
    repo = _the_sampled_history(git_bed, tmp_path)

    printed = subprocess.run(["git", "-C", str(repo), "log", "--format=", "--name-only",
                              "--no-renames", "--diff-filter=A", "HEAD", "--", "requirements"],
                             capture_output=True, text=True, check=True).stdout

    assert printed == RECORDED.read_text(), printed


def test_an_unreadable_history_is_none_and_not_an_empty_set(tmp_path):
    from beeverforge.product.retired import numbers_in_history

    assert numbers_in_history(str(tmp_path), "requirements") is None
    assert numbers_in_history("", "requirements") is None


@pytest.mark.parametrize("kind,subject,context,counted", [
    ("delivery", "1", {"issues": "5"}, {1}),
    ("acceptance", "2", {"issues": "5"}, {2}),
    ("delivery", "defeito-88", {"defect": "1"}, set()),
    ("delivery", "cartao-12", {"ticket": "1"}, set()),
    ("delivery", "7", {"defect": "1"}, set()),
    # a release's acceptance, as `followup` opens it: the requirement rides in its context
    ("acceptance", "release-44", {"release_issue": "44", "requirement": "3"}, {3}),
])
def test_the_ledger_retires_the_requirement_numbers_its_loops_hold(kind, subject, context,
                                                                   counted):
    from beeverforge.memory.ledger import open_loop
    from beeverforge.product.retired import numbers_in_ledger

    loop = open_loop(kind, subject, owner="product", ts="t", context=context)

    assert numbers_in_ledger([loop]) == counted


@pytest.mark.parametrize("kind,owner", [
    ("question", "product"),       # followup.to_open: a card the product asked about
    ("card_question", "techlead"),  # lifecycle.loops.ask: the card's bare ref
    ("remedy", "techlead"),        # the sweep's remedy on a ticket
    ("finding", "techlead"),       # a finding on an issue
    ("delivery", "techlead"),      # a delivery somebody else owns is no requirement's promise
])
def test_a_loop_about_a_card_retires_no_requirement_number(kind, owner):
    """A CARD'S NUMBER IS NOT A REQUIREMENT'S. These loops have a card's or an issue's number for
    their subject: counted, a question about card 812 would mint REQ-0813 after REQ-0003."""
    from beeverforge.memory.ledger import open_loop
    from beeverforge.product.retired import numbers_in_ledger

    loop = open_loop(kind, "812", owner=owner, ts="t", context={"requirement": "812"})

    assert numbers_in_ledger([loop]) == set()


def test_a_question_about_a_high_card_does_not_move_the_next_number(tmp_path, monkeypatch):
    """Through the module's one gathering, over the deployment's ledger: REQ-0003 is the highest
    requirement, card 812 was asked about — the next requirement is REQ-0004."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import QUESTION, open_loop

    memory(monkeypatch, tmp_path)
    three = Corpus(requirements=[Requirement(number=3, slug="x", path="0003-x.md")])
    module = a_module(tmp_path, monkeypatch, corpus=three)
    loop_store.write(module.project.name,
                     [open_loop(QUESTION, "812", owner="product", ts="t", context={"q": "?"})])

    assert module.next_requirement_number() == 4


def test_the_three_sources_are_one_set_and_an_unread_history_adds_nothing():
    from beeverforge.product.retired import retired

    assert retired({1}, {4}, {2, 9}) == {1, 2, 4, 9}
    assert retired({1}, set(), None) == {1}


# ── the import mints from the same floor (#490, the review of PR #848) ──────────────────────────

def _a_folder_with_one_requirement(tmp_path) -> Path:
    """A folder an import brings: one requirement, numbered 1 in the folder."""
    from beeverforge.product.authoring import render_requirement
    from beeverforge.product.role import RequirementDraft

    folder = tmp_path / "folder" / "requirements"
    folder.mkdir(parents=True)
    (folder / "0001-totals.md").write_text(render_requirement(
        RequirementDraft(title="Totals", why="the client asked", must_be_true=["it holds"]),
        number=1))
    return folder.parent


def _an_importing_module(git_bed, tmp_path, monkeypatch):
    """The module over the context repository whose REQ-0001 was removed, a card still citing it,
    and the forge's one answer an import needs: no proposal branch on its way."""
    from beeverforge.product import importing

    memory(monkeypatch, tmp_path)
    repo = removed_in_history(git_bed, tmp_path)
    module = a_module(tmp_path, monkeypatch, docs_path=str(repo), cards=[a_card("5")])
    monkeypatch.setattr(module, "_forge", lambda: SimpleNamespace(
        list_branches=lambda repo="", *, prefix="": []))
    return module, repo, importing.read(_a_folder_with_one_requirement(tmp_path))


def test_an_import_plans_its_first_requirement_past_a_removed_number(
        git_bed, tmp_path, monkeypatch):
    """REQ-0001 removed — in the history, and cited by a card on the board: the import's plan
    numbers the requirement it brings 2, never 1 again."""
    module, _repo, brought = _an_importing_module(git_bed, tmp_path, monkeypatch)

    planned = module.plan_import(brought, actor="po")

    assert planned.ok, planned.detail
    assert [r.number for r in planned.plan.requirements] == [2], planned.plan.as_dict()


def test_an_import_lands_its_first_requirement_past_a_removed_number(
        git_bed, tmp_path, monkeypatch):
    """The landing re-plans under the semaphore against a fresh clone: it mints from the same
    floor, so the requirement lands as REQ-0002 and the plan the person said yes to still holds."""
    module, repo, brought = _an_importing_module(git_bed, tmp_path, monkeypatch)
    bare = tmp_path / "context.git"
    subprocess.run(["git", "clone", "-q", "--bare", "--no-local", str(repo), str(bare)],
                   capture_output=True, check=True)
    monkeypatch.setattr(module, "_clone_url", lambda _repo: str(bare))
    # what follows a landing — the knowledge read again, the room told — is not this test's
    monkeypatch.setattr(module, "_refresh_after_import", lambda _landed: None)
    monkeypatch.setattr("beeverforge.product.events.imported", lambda *_a, **_k: None)
    token = module.plan_import(brought, actor="po").plan.token

    landed = module.import_requirements(brought, actor="po", token=token)

    assert landed.ok and not landed.moved, landed.detail
    assert [r.number for r in landed.plan.requirements] == [2], landed.plan.as_dict()
    names = subprocess.run(["git", "--git-dir", str(bare), "ls-tree", "--name-only", "main",
                            "requirements/"], capture_output=True, text=True, check=True).stdout
    assert "requirements/0002-totals.md" in names.split(), names
