"""A card of another repository of the product has its change there (`owner/name#3` is the branch of
`3` in `owner/name`), and a card on its second change is read at that change, not at the first one
that already merged. The bench is the project's own repository only: a card of another is refused
there rather than pushed to the wrong one."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from beeverforge.roles import techlead_tools
from tests.a_techlead_session import PR, floor, git_bed  # noqa: F401


def test_the_branch_of_a_card_of_another_repository_is_its_own(floor):
    desk = floor.desk()

    assert techlead_tools._is_its_own(desk, "acme/web#3", "beeverforge/3")
    assert techlead_tools._is_its_own(desk, "acme/web#3", "beeverforge/3-2")
    assert not techlead_tools._is_its_own(desk, "acme/web#3", "beeverforge/4")
    assert techlead_tools._is_its_own(desk, "3", "beeverforge/3")


def test_the_change_of_a_card_of_another_repository_is_looked_for_in_that_repository(floor):
    asked = []
    floor.forge.pr_for_head = lambda head, *, repo="": asked.append((head, repo)) or PR

    techlead_tools._pr_of(floor.desk(), "acme/web#3", {})

    assert asked == [("beeverforge/3", "acme/web")]


def test_the_change_of_a_card_of_the_projects_own_repository_is_looked_for_without_one(floor):
    asked = []
    floor.forge.pr_for_head = lambda head, *, repo="": asked.append((head, repo)) or PR

    techlead_tools._pr_of(floor.desk(), "3", {})

    assert asked == [("beeverforge/3", "")]


def test_the_second_change_of_a_card_is_read_and_not_the_first(floor):
    """The park's payload has no `pr_url`; it says which change it is on."""
    asked = []
    floor.forge.pr_for_head = lambda head, *, repo="": asked.append(head) or PR
    job = {"issue": "7", "status": "running", "state": "on_hold",
           "action": {"kind": "impediment", "change": 1, "note": "a test fails"}}

    techlead_tools._pr_of(floor.desk(), "7", job)

    assert asked == ["beeverforge/7-2"]


def test_a_card_of_another_repository_is_not_taken_to_the_bench(floor, monkeypatch):
    card = floor.a_card()
    monkeypatch.setattr(techlead_tools, "_where", lambda desk, ref: ("acme/web", ref))
    floor.parked(card)

    text, refused = floor.call("take", number=card)

    assert refused and "another repository" in text and "Nothing was done" in text
