"""The reads the panel makes on every page, on a project whose board and code are on GitHub, with
one job running (#948): what the second of two reads asks of GitHub and parses of the registry, and
that the read after a change carries it. What is held is a number of requests, never a time.

`AGAIN` is what is left: a question to each repository, and what only GitHub knows (its issues,
their threads, and whether anything on the board changed), which anybody can change there. What
does not depend on another answer is asked beside it."""

from __future__ import annotations

import threading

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
    # …and whether a card of its board moved: the role reads this list too, so the cards kept are
    # shown only once the board says that nothing on it changed
    "product_requirements": {"git ls-remote": 2, "gh issue list": 1, "gh graphql changed": 1},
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


@pytest.mark.parametrize(("name", "asked"), [
    ("board and card", ["gh issue list"] * 2), ("product_status", ["git ls-remote"] * 2),
    ("board and card", ["gh issue view number", "gh issue view comments"]),
    ("board and card", ["gh issue list", "gh graphql relations"]),
    ("product_requirements", ["git ls-remote"] * 2),
    ("product_requirements", ["gh issue list", "gh graphql changed"])])
def test_two_questions_that_do_not_depend_on_each_other_are_asked_at_once(
        bed, monkeypatch, name, asked):
    client = bed.client()
    bed.read(client, name)
    bed.calls.take()
    both, one, left = threading.Barrier(2), bed.calls.one, list(asked)

    def meets(what: str) -> None:
        one(what)
        if what in left:        # each waits here until the other is asked too
            left.remove(what)
            both.wait(timeout=20)
    monkeypatch.setattr(bed.calls, "one", meets)

    bed.read(client, name)

    assert not both.broken and not left


@pytest.mark.parametrize("what", ["dragged", "taken off", "a column renamed"])
def test_the_whole_board_is_read_again_when_anything_on_it_changed(bed, what):
    from beeverforge.adapters.board import build_board

    number = bed.hub.file("moves about")
    here = str(number)
    assert build_board(bed.project).columns()[here] == bed.hub.backlog
    bed.calls.take()
    assert build_board(bed.project).columns()[here] == bed.hub.backlog
    assert dict(bed.calls.take()) == {"gh graphql changed": 1}

    if what == "dragged":
        bed.hub.drag(number, "In progress")
    elif what == "taken off":
        bed.hub.take_off(number)
    else:
        bed.hub.rename(bed.hub.backlog, "Later")

    assert build_board(bed.project).columns().get(here) == {
        "dragged": "In progress", "taken off": None, "a column renamed": "Later"}[what]
    assert dict(bed.calls.take()) == {"gh graphql changed": 1, "gh graphql cards": 1}


@pytest.mark.parametrize("why", ["it changed a moment ago", "it does not say when it changed"])
def test_a_board_that_could_hide_a_change_is_not_kept(bed, monkeypatch, why):
    from datetime import UTC, datetime

    from beeverforge.adapters.board import build_board

    monkeypatch.setattr(bed.hub, "changed", None if "say" in why else
                        datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    for _ in range(2):
        assert build_board(bed.project).columns()
    assert dict(bed.calls.take()) == {"gh graphql cards": 2}


def test_a_board_that_changed_between_two_of_its_pages_is_not_kept(monkeypatch):
    from beeverforge.adapters.tracker import github_project
    from beeverforge.adapters.tracker.github_project import GitHubProjectBoard

    forget_everything()
    asked = []

    def page(args, _token):
        after = next((a[7:] for a in args if a.startswith("cursor=")), "")
        asked.append(after)
        nodes = [{"id": f"i{after}", "content": {"number": 2 if after else 1},
                  "fieldValueByName": {"name": "TO-DO"}}]
        return {"data": {"organization": {"projectV2": {
            "id": "P", "updatedAt": "2026-01-01T00:00:0" + ("2Z" if after else "1Z"),
            "field": {"id": "F", "options": []},
            "items": {"totalCount": 2, "nodes": nodes,
                      "pageInfo": {"hasNextPage": not after, "endCursor": "next"}}}}}}
    monkeypatch.setattr(github_project, "_gh_json", page)
    monkeypatch.setenv("BEEVERFORGE_BOT_TOKEN", "bed-token")

    for _ in range(2):
        assert len(GitHubProjectBoard(owner="acme", number="1").columns()) == 2
    assert asked == ["", "next"] * 2
    forget_everything()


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
