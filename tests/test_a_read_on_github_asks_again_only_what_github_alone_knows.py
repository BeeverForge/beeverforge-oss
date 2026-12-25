"""The reads the panel makes on every page, on a project whose board and code are on GitHub, with
one job running (#948): what the second of two reads asks of GitHub and parses of the registry, and
that the read after a change carries it. What is held is a number of requests, never a time.

`AGAIN` is what is left: a question to each repository, and what only GitHub knows (its issues and
their threads), which anybody can change there."""

from __future__ import annotations

import pytest

from tests import the_git_bed
from tests.github_panel_bed import JOB, REPO, GitHubBed, forget_everything
from tests.panel_reads_bed import PROJECT, READS, publish

git_bed = the_git_bed.git_bed

AGAIN = {
    "projects": {"git ls-remote": 1},
    "floor": {"git ls-remote": 1},
    "floor of one": {"git ls-remote": 1},
    "factory": {"git ls-remote": 1},
    "board and card": {"gh issue list": 2, "gh issue view number": 1, "gh issue view comments": 1,
                       "gh graphql relations": 1},
    "product_status": {"git ls-remote": 2},
    # …and the columns of its cards, read again each time: a copy would show a card the worker
    # moved late, and the role reads this list too
    "product_requirements": {"git ls-remote": 2, "gh issue list": 1, "gh graphql cards": 1},
}

assert set(AGAIN) == {name for name, _method, _path in READS}


@pytest.fixture
def bed(tmp_path, monkeypatch, git_bed):
    yield GitHubBed(tmp_path / "bed", monkeypatch, git_bed)
    forget_everything()


@pytest.mark.parametrize("name", list(AGAIN))
def test_a_read_made_again_asks_only_what_github_alone_knows(bed, name):
    client = bed.client()
    first = bed.read(client, name)
    bed.calls.take()
    bed.take_parses()

    again = bed.read(client, name)

    assert dict(bed.calls.take()) == AGAIN[name]
    assert bed.take_parses() == 0
    assert again == first


def test_a_project_switched_off_is_in_the_next_reads(bed):
    from beeverforge.registry import ProjectRegistry

    client = bed.client()
    assert bed.read(client, "projects")[0]["enabled"]
    assert bed.read(client, "factory")["pickup_enabled"]
    floor = bed.read(client, "floor of one")
    bed.take_parses()

    ProjectRegistry().set_enabled(PROJECT, False)

    assert not bed.read(client, "projects")[0]["enabled"]
    assert not bed.read(client, "factory")["pickup_enabled"]
    assert bed.read(client, "floor of one") != floor
    assert bed.take_parses() > 0


@pytest.mark.parametrize("name", ["floor", "floor of one"])
def test_a_job_that_ended_is_off_the_next_floor(bed, monkeypatch, name):
    from beeverforge.runtime.temporal import view

    client = bed.client()
    assert f"{PROJECT} #90" in str(bed.read(client, name))
    # another process ended it: the job list is remembered for `LIST_TTL_S`, which has passed
    monkeypatch.setattr(view, "LIST_TTL_S", 0.0)

    bed.engine.runs.clear()
    bed.engine.job(JOB, title="card 90", result={"state": "merged"})

    assert f"{PROJECT} #90" not in str(bed.read(client, name))


def test_what_was_merged_is_in_the_next_reads(bed):
    client = bed.client()
    count = bed.read(client, "product_status")["data"]["requirements"]
    numbers = len(bed.read(client, "product_requirements")["data"]["requirements"])
    assert bed.read(client, "factory")["review_mode"] == "advisory"

    requirements = bed.tree("context") / "requirements"
    first = sorted(requirements.glob("0*.md"))[0].read_text()
    (requirements / "0009-a-new-promise.md").write_text(first.replace("# ", "# New: ", 1))
    publish(bed.origins, "context")
    manifest = bed.tree(PROJECT) / ".beeverforge" / "project.yaml"
    manifest.write_text(manifest.read_text() + "review_mode: blocking\n")
    publish(bed.origins, PROJECT)

    assert bed.read(client, "product_status")["data"]["requirements"] == count + 1
    assert len(bed.read(client, "product_requirements")["data"]["requirements"]) == numbers + 1
    assert bed.read(client, "factory")["review_mode"] == "blocking"


def test_what_was_done_on_github_is_on_the_next_board(bed):
    client = bed.client()
    bed.read(client, "board and card")

    filed = bed.hub.file("filed just now")
    bed.hub.comment(90, "said just now")
    board = bed.read(client, "board and card")

    assert str(filed) in {c["ref"].lstrip("#") for c in board["cards"]}
    assert [c["body"] for c in board["card"]["comments"]] == ["said just now"]


def _column_of(board: dict, number: int) -> str:
    return next(c["column"] for c in board["cards"] if c["ref"].lstrip("#") == str(number))


def _stage_of(listed: dict, number: int) -> str:
    return next(card["stage"] for row in listed["data"]["requirements"]
                for card in (row["filed"]["cards"] or []) if card["ref"] == f"#{number}")


def test_a_card_the_platform_moved_is_moved_on_the_next_reads(bed):
    from beeverforge.adapters.board import build_board

    number = bed.hub.file("part of a requirement", body="## Source\n\nREQ-0001\n")
    client = bed.client()
    assert _column_of(bed.read(client, "board and card"), number) == "Backlog"
    assert _stage_of(bed.read(client, "product_requirements"), number) == "backlog"

    assert build_board(bed.project).set_column(
        issue=f"#{number}", issue_url=f"https://github.com/{REPO}/issues/{number}",
        name="In progress")

    assert _column_of(bed.read(client, "board and card"), number) == "In progress"
    assert _stage_of(bed.read(client, "product_requirements"), number) == "in_progress"


def test_a_card_dragged_on_github_is_moved_once_the_shared_read_ages(bed, monkeypatch):
    """A drag says nothing on the issue. The board page keeps one read of the columns for
    `BOARD_SHARED_FOR_S` and shows the drag once that has aged; the requirements list reads the
    columns again each time."""
    from beeverforge.adapters.tracker import github_project

    number = bed.hub.file("part of a requirement", body="## Source\n\nREQ-0001\n")
    client = bed.client()
    bed.read(client, "board and card")
    bed.read(client, "product_requirements")
    bed.hub.drag(number, "In progress")
    monkeypatch.setattr(github_project._SHARED_BOARD, "_ttl", 0.0)

    assert _column_of(bed.read(client, "board and card"), number) == "In progress"
    assert _stage_of(bed.read(client, "product_requirements"), number) == "in_progress"
