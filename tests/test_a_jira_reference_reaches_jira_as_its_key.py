"""A card's reference reaches Jira as its key, however the caller wrote it.

THE GAP. The platform writes a card's reference as `#412` for a person and passes the same spelling
to the tracker. GitHub and Azure DevOps read it. The Jira row put it in the address as it came, and
`#` starts a URL's fragment, which is never sent: `GET issue/#DAR-1` was asked as `GET issue/`, and
so was everything after the reference (`issue/#DAR-1/comment`). Splitting a card on a Jira tracker
always failed, and the comments the pre-flight and the tech lead leave on a card were lost.

WHAT IS NOW TRUE. `tracker/jira.py::issue_key` reads every reference the row is handed: `DAR-1`,
`#DAR-1` and `owner/name#DAR-1` are `DAR-1`, and what is not a key is refused by name before
anything is sent.

DRIVEN through the real row, the real board, the card's door and `_do_split`, against a site that
stands at `urllib.request.urlopen` and answers the address AS IT IS SENT (`Request.selector`, which
has no fragment; `full_url` keeps it and would hide the defect).
"""

from __future__ import annotations

import io
import json
import re
import urllib.error
import urllib.parse

import pytest

from beeverforge.adapters.board.jira import JiraProjectBoard
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.contracts import JobState
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.registry import ProjectRegistry
from tests.test_a_ticket_the_factory_creates_on_a_scoped_jira_project_lands_inside_its_scope import (  # noqa: E501
    KEY,
    SCOPE,
    SITE,
    _Answer,
    _Site,
)

STATUSES = {"Backlog": "new", "To Do": "new", "Done": "done"}
BODY = "## Objective\nExport the report.\n\n## Acceptance criteria\n- [ ] it exports\n"


class _Jira(_Site):
    """`_Site`, which also holds each issue's status, parent and comments, and answers one issue by
    its key. An address it does not know is a 404, as on Jira."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[tuple[str, str]] = []
        self.comments: dict[str, list[dict]] = {}
        self.ranked: list[dict] = []

    def seed(self, **fields) -> str:
        self.created.append({"labels": ["of-api"], **fields})
        return f"{KEY}-{len(self.created)}"

    def fields(self, key: str) -> dict:
        return self.created[int(key.rsplit("-", 1)[1]) - 1]

    def status(self, key: str) -> str:
        return self.fields(key).get("status", "Backlog")

    def children(self, key: str) -> list[str]:
        return [k for k in self.keys() if (self.fields(k).get("parent") or {}).get("key") == key]

    def keys(self) -> list[str]:
        return [f"{KEY}-{n}" for n in range(1, len(self.created) + 1)]

    def _row(self, key: str) -> dict:
        name = self.status(key)
        return {"key": key, "fields": {**self.fields(key), "status": {
            "name": name, "statusCategory": {"key": STATUSES[name]}}}}

    def _search(self, jql: str) -> dict:
        def said(clause: str) -> str:
            found = re.search(clause + r' "([^"]+)"', jql)
            return found.group(1) if found else ""

        rows = [self._row(k) for k in self.keys()
                if (not said("labels =") or said("labels =") in self.fields(k).get("labels", []))
                and (not said("parent =") or k in self.children(said("parent =")))
                and (not said("status =") or self.status(k) == said("status ="))
                and ("statusCategory != Done" not in jql or STATUSES[self.status(k)] != "done")]
        return {"isLast": True, "issues": rows}

    def urlopen(self, req, timeout=0):
        path, _, query = req.selector.partition("?")
        method, route = req.get_method(), path.split("/rest/", 1)[1].split("/", 2)[2]
        self.asked.append((method, route))
        sent = json.loads(req.data) if req.data else {}
        if route == "search/jql":
            jql = sent.get("jql") or urllib.parse.parse_qs(query)["jql"][0]
            return _Answer(self._search(jql))
        if (method, route) == ("POST", "issue"):
            return super().urlopen(req, timeout)
        if route == "myself":
            return _Answer({"accountId": "me"})
        if route == f"project/{KEY}/statuses":
            return _Answer([{"name": "Task", "statuses": [
                {"name": n, "statusCategory": {"key": c}} for n, c in STATUSES.items()]}])
        if (method, route) == ("PUT", "issue/rank"):
            self.ranked.append(sent)
            return _Answer({})
        key, _, what = route.removeprefix("issue/").partition("/")
        if not route.startswith("issue/") or key not in self.keys():
            raise urllib.error.HTTPError(req.full_url, 404, "refused", {}, io.BytesIO(b"{}"))
        if what == "comment":
            if method == "POST":
                self.comments.setdefault(key, []).append(sent)
            rows = self.comments.get(key, [])
            return _Answer({"comments": rows, "total": len(rows)})
        if what == "transitions":
            if method == "POST":
                self.fields(key)["status"] = list(STATUSES)[int(sent["transition"]["id"])]
            return _Answer({"transitions": [
                {"id": str(n), "to": {"name": name, "statusCategory": {"key": c}}}
                for n, (name, c) in enumerate(STATUSES.items()) if name != self.status(key)]})
        if method == "PUT":
            self.fields(key).update(sent.get("fields") or {})
            return _Answer({})
        return _Answer(self._row(key))


@pytest.fixture
def site(monkeypatch) -> _Jira:
    jira = _Jira()
    monkeypatch.setattr("urllib.request.urlopen", jira.urlopen)
    return jira


@pytest.fixture
def project(tmp_path, monkeypatch) -> Project:
    """A registered project that keeps its cards on `site`, under a scope its labels select."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("JIRA_API_TOKEN", "t")
    ProjectRegistry().add(Project(
        name="api", repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="jira", repo=KEY, options={
            "site": SITE, "email": "alice@acme.ai", "scope_jql": SCOPE,
            "scope_labels": '["of-api"]', "status_map": json.dumps(
                {"backlog": "Backlog", "todo": "To Do", "done": "Done"})})))
    return ProjectRegistry().get("api")


@pytest.fixture
def tracker(site, project):
    return build_tracker(project)


# ── splitting a card ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def split(site, project, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    monkeypatch.setattr(acts, "_pf_emit", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda *_a, **_k: SimpleNamespace(split_to_todo=True))
    children = [{"title": f"part {n}", "objective": f"export part {n}",
                 "criteria": [f"part {n} exports"]} for n in (1, 2, 3)]
    return lambda issue: acts._do_split(SplitInput(
        project="api", issue=issue, children=children, reasons="too large"))


@pytest.mark.parametrize("written", ["DAR-1", "#DAR-1"])
def test_a_card_is_split_on_jira(site, tracker, split, written):
    """The parts are created inside the project's scope, under the card, in the queue and in
    order, and the card is closed naming them."""
    parent = site.seed(summary="Plan 7 — Export", description=tracker._adf(BODY), status="To Do")

    said = split(written)

    parts = ["DAR-2", "DAR-3", "DAR-4"]
    assert said == "split into DAR-2, DAR-3, DAR-4"
    assert site.children(parent) == parts
    assert [site.fields(p)["labels"] for p in parts] == [["of-api"]] * 3
    assert [site.status(p) for p in parts] == ["To Do"] * 3
    assert site.status(parent) == "Done"
    assert "DAR-2, DAR-3, DAR-4" in tracker._text(site.comments[parent][0]["body"])


def test_the_parts_wait_for_each_other_by_their_bare_keys(site, tracker, split):
    """What each part waits for is in its front matter, and reads back from Jira's own document."""
    site.seed(summary="Plan 7 — Export", description=tracker._adf(BODY), status="To Do")

    split("DAR-1")

    assert [tracker.get_ticket(p).depends_on for p in ("DAR-2", "DAR-3", "DAR-4")] == [
        [], ["DAR-2"], ["DAR-2", "DAR-3"]]


def test_the_pickup_starts_the_first_part_alone(site, tracker, split):
    """All three are in the queue; the second and the third are held, and each is told so."""
    import asyncio

    from beeverforge.runtime.temporal import activities as acts

    site.seed(summary="Plan 7 — Export", description=tracker._adf(BODY), status="To Do")
    split("DAR-1")
    parts = JiraProjectBoard(tracker).items_in_status("To Do")

    started = asyncio.run(acts._not_while_a_prerequisite_is_open(
        "api", parts, parts, {p: tracker.get_ticket(p) for p in parts}, tracker=tracker))

    assert parts == ["DAR-2", "DAR-3", "DAR-4"] and started == ["DAR-2"]
    assert [len(site.comments.get(p, [])) for p in parts] == [0, 1, 1]


def test_a_retried_split_files_no_part_twice(site, tracker, split):
    """Once whole, and once stopped after the first part, before it was linked."""
    parent = site.seed(summary="Plan 7 — Export", description=tracker._adf(BODY), status="To Do")
    split("DAR-1")
    assert split("DAR-1") == "already split into DAR-2, DAR-3, DAR-4"
    assert site.keys() == ["DAR-1", "DAR-2", "DAR-3", "DAR-4"]

    del site.created[2:]
    site.fields("DAR-2").pop("parent")
    site.fields(parent)["status"] = "To Do"

    assert split("DAR-1") == "split into DAR-2, DAR-3, DAR-4"
    assert site.children(parent) == ["DAR-2", "DAR-3", "DAR-4"]


# ── a comment ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("written", ["DAR-1", "#DAR-1", " #DAR-1 ", "acme/api#DAR-1"])
def test_a_comment_lands_on_the_card_however_it_is_written(site, tracker, written):
    site.seed(summary="t")

    tracker.comment(written, "held: it names no criteria")

    assert site.asked == [("POST", "issue/DAR-1/comment")]
    assert "held: it names no criteria" in tracker._text(site.comments["DAR-1"][0]["body"])


def test_a_sentence_the_preflight_says_on_a_card_is_said_once(site, tracker, project):
    from beeverforge.runtime.temporal import activities as acts

    site.seed(summary="t")

    for _ in range(2):
        acts._WAITS_SAID.clear()
        acts._say_on_the_card(project, tracker, "#DAR-1", "it waits for its size")

    assert len(site.comments["DAR-1"]) == 1


# ── what is not a key ───────────────────────────────────────────────────────────────────────────

NOT_KEYS = ["", "#", "  ", None, "12", "#12", "DAR", "DAR-", "DAR-1/comment", "DAR-1?x=1",
            "DAR-1#x", "../myself", 'DAR-1" OR key != "', "DAR-1\nDAR-2", "DAR 1"]

#: Every method of the port that is handed a card, and raises when it cannot do what was asked.
RAISES = {
    "get_ticket": lambda t, ref: t.get_ticket(ref),
    "set_state": lambda t, ref: t.set_state(ref, JobState.DONE),
    "comment": lambda t, ref: t.comment(ref, "x"),
    "assignees": lambda t, ref: t.assignees(ref),
    "set_assignees": lambda t, ref: t.set_assignees(ref, ["a"]),
    "add_label": lambda t, ref: t.add_label(ref, "x"),
    "remove_label": lambda t, ref: t.remove_label(ref, "x"),
    "update_body": lambda t, ref: t.update_body(ref, "x"),
    "update_title": lambda t, ref: t.update_title(ref, "x"),
    "close_ticket": lambda t, ref: t.close_ticket(ref, ""),
    "withdraw": lambda t, ref: t.close_ticket(ref, "x", delivered=False),
    "reopen_ticket": lambda t, ref: t.reopen_ticket(ref),
}


@pytest.mark.parametrize("ref", NOT_KEYS)
def test_a_comment_on_what_is_not_a_key_is_refused_by_name(site, tracker, ref):
    with pytest.raises(RuntimeError) as refused:
        tracker.comment(ref, "x")

    said = str(refused.value)
    assert said.startswith(f"{ref!r} is not a Jira issue key") and said.count(". ") == 0
    assert site.asked == []


@pytest.mark.parametrize("method", sorted(RAISES))
def test_every_method_reads_the_reference_the_same_way(site, tracker, method):
    site.seed(summary="t")

    with pytest.raises(RuntimeError, match="is not a Jira issue key"):
        RAISES[method](tracker, "#")
    assert site.asked == []

    RAISES[method](tracker, "#DAR-1")
    assert site.asked and {route.split("/")[1] for _m, route in site.asked} == {"DAR-1"}


def test_the_methods_that_never_raise_answer_as_they_do_and_send_nothing(site, tracker, caplog):
    """`comments` answers `None` for a thread it did not read, a link is best effort, and a card
    whose address cannot be told has none."""
    site.seed(summary="t")
    with caplog.at_level("INFO"):
        assert tracker.comments("#") is None
        assert tracker.children_of("#") == []
        tracker.link_child("#", "DAR-1")
        tracker.link_child("DAR-1", "#")
        assert tracker.ticket_url("#") == ""

    assert site.asked == []
    assert caplog.text.count("'#' is not a Jira issue key") >= 4


def test_what_comes_back_out_is_the_bare_key(site, tracker):
    parent, child = site.seed(summary="t"), site.seed(summary="u")

    tracker.link_child("#DAR-1", "#DAR-2")

    assert site.fields(child)["parent"] == {"key": parent}
    assert tracker.children_of("#DAR-1") == ["DAR-2"]
    assert tracker.get_ticket("#DAR-1").id == "DAR-1"
    assert tracker.comments("#DAR-1") == []
    assert tracker.ticket_url("#DAR-1") == f"{SITE}/browse/DAR-1"


# ── the board beside it ─────────────────────────────────────────────────────────────────────────

def test_the_relations_of_cards_are_asked_by_key_alone(site, tracker, monkeypatch):
    """The references go inside a query here, where a quote would end the string it stands in. What
    is not a key is left out of the answer, which is what a card whose relations are unknown is."""
    asked: list[str] = []
    real = site._search
    monkeypatch.setattr(site, "_search", lambda jql: asked.append(jql) or real(jql))
    first = site.seed(summary="a")
    second = site.seed(summary="b", parent={"key": first})

    found = tracker.relations_of([f"#{first}", second, "#12", 'DAR-1") OR (key != "'])

    assert list(found) == [f"#{first}", second], "keyed by the reference as it was given"
    assert found[f"#{first}"].children == [second]
    assert asked == [f'parent in ("{first}", "{second}") OR key in ("{first}", "{second}") '
                     f"ORDER BY key"]


def test_the_board_moves_and_ranks_the_card_the_reference_names(site, tracker):
    for _ in range(2):
        site.seed(summary="t")
    board = JiraProjectBoard(tracker)

    assert board.set_column(issue="#DAR-1", issue_url="", name="To Do") is True
    assert site.status("DAR-1") == "To Do"
    assert board.place_after(issue="#DAR-1", issue_url="", after="#DAR-2", column="To Do") is True
    assert board.place_after(issue="#DAR-1", issue_url="", after=None, column="To Do") is True
    assert site.ranked == [{"issues": ["DAR-1"], "rankAfterIssue": "DAR-2"}]


def test_the_board_refuses_what_is_not_a_key_and_says_why(site, tracker, caplog):
    board = JiraProjectBoard(tracker)

    assert board.set_column(issue="#", issue_url="", name="To Do") is False
    assert board.place_after(issue="#", issue_url="", after="DAR-2", column="To Do") is False

    assert site.asked == [] and caplog.text.count("'#' is not a Jira issue key") == 2


# ── a number in a card's text ───────────────────────────────────────────────────────────────────

def test_a_number_that_names_no_jira_card_needs_no_decision(site, project, tracker):
    """`#12` in a card's text reads as a card, and on Jira it can be none: no card is what it was
    while Jira was asked for it, and "could not be read just now" would put it to the Tech Lead."""
    from beeverforge.runtime.temporal import activities as acts

    other = site.seed(summary="the other card", description=None)
    ref = tracker.create_ticket(title="export", body=BODY.replace(
        "Export the report.", f"Export the report. It follows #12 and {other}."))
    site.asked.clear()

    asked = [named for named, _said in acts._waits_to_judge(project, tracker,
                                                            tracker.get_ticket(ref))]

    assert asked == [other]


@pytest.mark.parametrize("ref", NOT_KEYS)
def test_what_is_not_a_key_is_read_as_no_such_card(site, tracker, ref):
    from beeverforge.runtime.temporal import activities as acts

    with pytest.raises(RuntimeError) as refused:
        tracker.get_ticket(ref)
    assert acts._not_found(refused.value)


@pytest.mark.parametrize("written", ["DAR-1", "#DAR-1", "acme/api#DAR-1"])
def test_whether_the_slice_holds_a_card_is_asked_by_its_key(site, tracker, monkeypatch, written):
    asked: list[str] = []
    real = site._search
    monkeypatch.setattr(site, "_search", lambda jql: asked.append(jql) or real(jql))
    site.seed(summary="a")

    assert JiraProjectBoard(tracker).holds(written) is True

    assert [jql.rpartition(" AND ")[2] for jql in asked] == ['key = "DAR-1"']


@pytest.mark.parametrize("ref", NOT_KEYS)
def test_the_slice_holds_nothing_that_is_not_a_key_and_jira_is_not_asked(site, tracker, ref):
    site.seed(summary="a")

    assert JiraProjectBoard(tracker).holds(ref) is False
    assert site.asked == []
