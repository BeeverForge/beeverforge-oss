"""The board read carries parents, children and dependencies from every hosted tracker (#510).

Each tracker answers for the whole board in one bulk relation read, paged as its service pages it,
never a request per card: GitHub an aliased GraphQL query, Jira a search for the cards and what
they parent, Azure DevOps the batch read of work items with their relations.
A tracker that cannot answer leaves the board readable and says the relations are unknown.

The shapes are the vendors' documented ones: GitHub's GraphQL schema (`Issue.parent`, `subIssues`,
`blockedBy`), Jira Cloud's issue-linking model, Azure Boards' link types.
"""

# ruff: noqa: F811 — the `deployment` fixture is imported, and pytest asks for it by name
from __future__ import annotations

import json
import re

import pytest

from beeverforge.adapters.tracker.base import CardRelations
from tests.test_board_read_carries_a_cards_relations import (  # noqa: F401 — `deployment` is a fixture
    Board,
    deployment,
)
from tests.test_the_tracker_has_a_read_side import ADO_STATES, _ado_tracker, _Gh, _Jira


def _board() -> dict:
    from beeverforge.api.app import board_view

    return board_view("acme")


# ── GitHub ──────────────────────────────────────────────────────────────────────────────────────

def _issue(number: int, repo: str = "acme/app") -> dict:
    return {"number": number, "repository": {"nameWithOwner": repo}}


def _github_relations(number: int) -> dict:
    subs = [_issue(2), _issue(3)] if number == 1 else []
    return {"parent": _issue(10) if number == 1 else None,
            "subIssues": {"pageInfo": {"hasNextPage": False}, "nodes": subs},
            "blockedBy": {"nodes": [_issue(4, "acme/api")] if number == 1 else []}}


class GitHub(_Gh):
    def __init__(self, cards: int = 3, *, refused: bool = False, relations=_github_relations):
        super().__init__({}, repo="acme/app")
        self.cards, self.refused, self.relations = cards, refused, relations

    def _gh(self, args, timeout: int = 60, *, stdin=None):
        if args[0] == "issue":
            opened = args[args.index("--state") + 1] == "open"
            self._answers = {"issue": [{"number": n, "title": f"card {n}", "state": "OPEN"}
                                       for n in range(1, self.cards + 1)] if opened else []}
        elif self.refused:
            self._answers = {"api": ({"errors": [{"message": "Field 'blockedBy' doesn't exist"}]},
                                     1, "gh: Field 'blockedBy' doesn't exist on type 'Issue'")}
        else:
            query = next(a for a in args if a.startswith("query="))
            asked = [int(n) for n in re.findall(r"i(\d+): issue\(", query)]
            self._answers = {"api": {"data": {"repository": {
                f"i{n}": self.relations(n) for n in asked}}}}
        return super()._gh(args, timeout, stdin=stdin)

    def relation_reads(self) -> int:
        return sum(1 for args in self.argv if args[0] == "api")


# ── Jira ────────────────────────────────────────────────────────────────────────────────────────

def _jira_row(n: int) -> dict:
    fields = {"summary": f"card {n}", "status": {"statusCategory": {"key": "new"}}}
    if n == 1:
        fields["parent"] = {"key": "SHOP-10"}
        blocks = {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
        fields["issuelinks"] = [{"type": blocks, "inwardIssue": {"key": "OTH-4"}},
                                # the other direction: SHOP-1 blocks it, and does not wait for it
                                {"type": blocks, "outwardIssue": {"key": "SHOP-9"}}]
    return {"key": f"SHOP-{n}", "fields": fields}


class Jira(_Jira):
    def __init__(self, cards: int = 3, *, refused: bool = False):
        super().__init__({}, project_key="SHOP")
        self.cards, self.refused = cards, refused

    def _call(self, method, path, payload=None):
        jql = (payload or {}).get("jql", "")
        self.calls.append((method, path, payload))
        if jql.startswith("parent in ("):
            if self.refused:
                raise RuntimeError("POST search/jql → 400")
            keys = re.findall(r'"([^"]+)"', jql)
            rows = {k: _jira_row(int(k.rsplit("-", 1)[1])) for k in dict.fromkeys(keys)}
            if "SHOP-1" in keys:
                for k in ("SHOP-2", "SHOP-3"):
                    rows[k] = {"key": k, "fields": {"parent": {"key": "SHOP-1"}}}
            return {"isLast": True, "issues": list(rows.values())}
        rows = [] if "statusCategory = Done" in jql else [
            _jira_row(n) for n in range(1, self.cards + 1)]
        return {"isLast": True, "issues": rows}

    def relation_reads(self) -> int:
        return sum(1 for _m, _p, body in self.calls if (body or {}).get("jql", "").startswith("parent in ("))


# ── Azure DevOps ────────────────────────────────────────────────────────────────────────────────

def _link(kind: str, number: int) -> dict:
    return {"rel": f"System.LinkTypes.{kind}",
            "url": f"https://dev.azure.com/acme/_apis/wit/workItems/{number}"}


def _ado(cards: int = 3, *, refused: bool = False):
    def item(n: int) -> dict:
        area = "factory\\api" if n in (4, 10) else "factory"
        return {"id": n, "fields": {"System.Id": n, "System.State": "Doing",
                                    "System.WorkItemType": "Issue", "System.AreaPath": area,
                                    **({"System.Parent": 10} if n == 1 else {})}}

    def batch(_body, params):
        rows = [item(int(n)) for n in params["ids"].split(",")]
        assert len(rows) <= 200 and params.get("errorPolicy", "omit") == "omit"
        if params.get("$expand") != "relations":
            return {"value": rows}
        assert "fields" not in params
        if refused:
            raise RuntimeError("403 Forbidden")
        for row in rows:
            if row["id"] == 1:
                row["relations"] = [
                    _link("Hierarchy-Reverse", 10), _link("Hierarchy-Forward", 2),
                    _link("Hierarchy-Forward", 3), _link("Dependency-Reverse", 4),
                    _link("Dependency-Forward", 9), _link("Related", 8)]
        return {"value": rows}

    def wiql(body, _params):
        closed = "IN ('Done')" in body["query"]
        return {"workItems": [] if closed else [{"id": n} for n in range(1, cards + 1)
                                                if n != 4]}

    tracker = _ado_tracker({("POST", "wit/wiql"): wiql, ("GET", "wit/workitems"): batch},
                           states=ADO_STATES, default_repo="factory/app")
    tracker.relation_reads = lambda: sum(
        1 for c in tracker.recorded.calls if c["params"].get("$expand") == "relations")
    return tracker


#: kind → (the tracker, its card 1, and the parent, children and dependency it must name)
TRACKERS = {
    "github": (GitHub, "1", "10", ["2", "3"], ["acme/api#4"]),
    "jira": (Jira, "SHOP-1", "SHOP-10", ["SHOP-2", "SHOP-3"], ["OTH-4"]),
    "azure_devops": (_ado, "1", "factory/api#10", ["2", "3"], ["factory/api#4"]),
}


def _place(deployment, tracker, ref: str, cards: int) -> None:
    prefix = ref[:-1]
    deployment(tracker, Board({f"{prefix}{n}": "Backlog" for n in range(1, cards + 1)}))


@pytest.mark.parametrize("kind", TRACKERS)
def test_a_card_carries_its_parent_two_children_and_a_dependency_elsewhere(deployment, kind):
    make, ref, parent, children, depends_on = TRACKERS[kind]
    _place(deployment, make(), ref, 3)

    cards = {card["ref"]: card for card in _board()["cards"]}

    assert cards[ref]["parent"] == parent
    assert cards[ref]["children"] == children
    assert cards[ref]["depends_on"] == depends_on
    assert cards[ref]["relations_read"] is True and cards[ref]["children_more"] is False
    other = cards[f"{ref[:-1]}2"]
    assert (other["parent"], other["children"], other["depends_on"]) == (None, [], [])
    assert other["relations_read"] is True


def test_what_a_card_says_it_waits_for_joins_the_trackers_own_link(deployment):
    class Saying(GitHub):
        def _gh(self, args, timeout: int = 60, *, stdin=None):
            done = super()._gh(args, timeout, stdin=stdin)
            if args[0] != "issue":
                return done
            rows = json.loads(done.stdout)
            for row in rows:
                if row["number"] == 1:
                    row["body"] = "---\ndepends_on: [7]\n---\n"
            done.stdout = json.dumps(rows)
            return done

    _place(deployment, Saying(), "1", 3)

    card = next(c for c in _board()["cards"] if c["ref"] == "1")

    assert card["depends_on"] == ["7", "acme/api#4"]


def test_a_jira_link_orders_nothing_the_pickup_does_not_know_of():
    """The product role's queue is ordered by what the list says a card waits for, and the pickup
    by the card's text: a link on the list alone would make the two orders differ."""
    first = Jira().list_tickets(state="open")[0]
    assert (first.ref, first.depends_on, first.children) == ("SHOP-1", [], [])


@pytest.mark.parametrize("kind", TRACKERS)
def test_the_relation_read_does_not_grow_with_the_cards(deployment, kind):
    make, ref, *_ = TRACKERS[kind]
    reads = []
    for cards in (3, 60):
        tracker = make(cards)
        _place(deployment, tracker, ref, cards)
        assert len(_board()["cards"]) >= cards - 1
        reads.append(tracker.relation_reads())

    # Azure reads the linked item outside the board in the same expanded batch or by its area. The
    # second board shows 57 cards the first did not, whatever their number one question more (#948):
    # those of the cards shown last time were asked while the lists were read
    assert reads == [1, 2]
    assert len(_board()["cards"]) >= 59 and tracker.relation_reads() == 3


@pytest.mark.parametrize("kind,cards,pages", [("github", 101, 2), ("jira", 101, 2),
                                              ("azure_devops", 202, 2)])
def test_a_large_board_is_read_in_pages(deployment, kind, cards, pages):
    make, ref, *_ = TRACKERS[kind]
    tracker = make(cards)
    _place(deployment, tracker, ref, cards)

    _board()

    assert tracker.relation_reads() == pages


@pytest.mark.parametrize("kind", TRACKERS)
def test_a_tracker_that_cannot_answer_leaves_the_board_and_says_unknown(deployment, kind):
    make, ref, *_ = TRACKERS[kind]
    _place(deployment, make(refused=True), ref, 3)

    board = _board()
    cards = {card["ref"]: card for card in board["cards"]}
    other = cards[f"{ref[:-1]}2"]

    assert board["columns"] and ref in cards
    assert other["relations_read"] is False
    assert other["children"] is None and other["depends_on"] is None
    assert other["children_more"] is None


def test_what_the_list_carried_is_kept_when_the_relation_read_fails(deployment):
    _place(deployment, Jira(refused=True), "SHOP-1", 3)

    card = next(c for c in _board()["cards"] if c["ref"] == "SHOP-1")

    assert card["relations_read"] is False
    assert (card["parent"], card["children"], card["depends_on"]) == (
        "SHOP-10", None, None)


def test_one_issue_github_does_not_answer_is_unknown_and_the_others_are_read(deployment):
    tracker = GitHub(relations=lambda n: None if n == 2 else _github_relations(n))
    _place(deployment, tracker, "1", 3)

    cards = {card["ref"]: card for card in _board()["cards"]}

    assert cards["2"]["relations_read"] is False and cards["2"]["children"] is None
    assert cards["1"]["relations_read"] is True and cards["1"]["children"] == ["2", "3"]


@pytest.mark.parametrize("more_pages,hidden", [(True, False), (False, True)])
def test_github_says_when_a_card_has_children_it_did_not_name(more_pages, hidden):
    def relations(n: int) -> dict:
        answer = _github_relations(n)
        answer["subIssues"]["pageInfo"]["hasNextPage"] = more_pages
        if hidden:
            answer["subIssues"]["nodes"].append(None)
        return answer

    assert GitHub(relations=relations).relations_of(["1"])["1"].children_more is True


def test_a_card_with_more_children_than_a_board_read_names_says_so():
    from beeverforge.api.app import CHILDREN_SHOWN_AT_MOST, _with_relations

    class Many:
        def relations_of(self, refs):
            return {"1": CardRelations(children=[str(n) for n in range(2, 300)])}

    card = {"ref": "1", "parent": None, "children": [], "depends_on": []}
    _with_relations([card], Many())

    assert len(card["children"]) == CHILDREN_SHOWN_AT_MOST and card["children_more"] is True
