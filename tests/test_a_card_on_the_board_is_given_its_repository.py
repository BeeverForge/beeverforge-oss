"""A card that is on the board already is given its repository (#1609): written with none, or with
another, it was held at every start and no tool could put it right.

Through the two tools that correct a card, over a product of three repositories on the platform's
board and real git."""
# ruff: noqa: F811 — `git_bed` is the fixture `shelf` needs, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import front_matter_of
from beeverforge.memory import transcript
from beeverforge.product import card_changes, card_home, card_text
from beeverforge.product.module import ProductModule
from beeverforge.roles import techlead_tools
from beeverforge.roles.hands import Hands
from beeverforge.roles.product_tools import for_the_tech_lead
from beeverforge.roles.techlead_tools import TOOLS
from beeverforge.roles.tool import Refused, fit
from beeverforge.roles.tools import PARTS
from beeverforge.runtime import card_state, job_branch
from beeverforge.runtime.card_repo import _ref_repo
from tests.a_product_session import Session, a_requirement_agreed
from tests.several_repositories import API, CONTEXT, LIB, OWN, commit, git
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

ADMIN = "techlead"
CARD = {"title": "The list loses the chosen filter",
        "objective": "A person who filtered the list finds it filtered when they come back.",
        "criteria": [{"must": "a list filtered by author stays filtered after a reload",
                      "proof": "test"}]}


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: [])
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    monkeypatch.setattr("beeverforge.product.confirm._may_say_yes", lambda *a, **kw: "")
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *a, **kw: True)
    made = _shelf(tmp_path, monkeypatch, git_bed)
    commit(made.paths[CONTEXT], {"requirements/0001-seed.md": a_requirement_agreed()}, "agreed")
    return made


@pytest.fixture
def roles(shelf, monkeypatch):
    made = Roles(shelf)
    monkeypatch.setattr(transcript, "rows_of", lambda project, thread: [
        r for r in made.session.rows if r["ticket"] == thread])
    return made


class Roles:
    """The Tech Lead and the product role, each calling its tools on one board."""

    def __init__(self, shelf):
        self.shelf, self.turn = shelf, 0
        self.session = Session(project=shelf.project, root=shelf.root / "session")

    def _desk(self, person: str):
        self.turn += 1
        self.session.wrote("Do it.", person=person, conversation=person)
        return self.session.desk(person=person, conversation=person, turn=f"m{self.turn}")

    def _call(self, tools, name: str, **given) -> tuple[str, bool]:
        desk = self._desk(ADMIN)
        return Hands(tools, desk).call(next(t for t in tools if t.name == name), given)

    def lead(self, name: str, **given) -> tuple[str, bool]:
        return self._call(TOOLS, name, **given)

    def owner(self, name: str, *, lead_writes: bool = False, **given) -> tuple[str, bool]:
        return self._call(for_the_tech_lead(PARTS) if lead_writes else PARTS, name, **given)

    def a_card(self, *, under: dict | None = None, **given) -> str:
        text, refused = self.lead("write_cards", cards=[{**CARD, **given}], **(under or {}))
        assert not refused, text
        return max((r.ref for r in self.shelf.tracker().list_tickets()), key=int)

    def correct(self, ref: str, repository: str) -> tuple[str, bool]:
        """As the Tech Lead: it reads the card as it is, then corrects it."""
        desk = self._desk(ADMIN)
        hands = Hands(TOOLS, desk)
        look, write = (next(t for t in TOOLS if t.name == n) for n in ("look", "correct_card"))
        hands.call(look, {"number": ref})
        return hands.call(write, {"number": ref, "why": "It belongs there.",
                                  "repository": repository})


def _says_it_is_of(shelf, ref: str, repository: str) -> None:
    card = shelf.tracker().get_ticket(ref)
    assert shelf.tracker().repository_of(ref) == repository
    assert front_matter_of(card.raw).get("belongs_to", "") == repository
    lines = [line for line in card.raw.splitlines() if line.startswith("Its change belongs to")]
    assert lines == ([f"Its change belongs to `{repository}`."] if repository else [])
    assert _ref_repo(shelf.project, f"#{ref}") == (repository or OWN, ref)


def test_the_tech_lead_gives_a_card_its_repository_and_takes_it_away(shelf, roles):
    ref = roles.a_card()

    for repository, recorded in ((API, API), (OWN, "")):
        text, refused = roles.correct(ref, repository)

        assert not refused, text
        _says_it_is_of(shelf, ref, recorded)


def test_a_card_written_for_the_wrong_repository_is_moved_to_the_right_one(shelf, roles):
    ref = roles.a_card(repository=API)

    text, refused = roles.correct(ref, LIB)

    assert not refused, text
    _says_it_is_of(shelf, ref, LIB)


@pytest.mark.parametrize("who", ["lead", "handed", "owner"])
def test_a_card_of_a_requirement_says_its_repository_once(shelf, roles, who):
    """Its line stands under `## Source`, where the writer of such a card puts it."""
    ref = roles.a_card(repository=API, under={"requirement_number": 1})
    written = shelf.tracker().get_ticket(ref).raw
    assert "Its change belongs to" in written.partition("## Source")[2]

    for repository, recorded in ((LIB, LIB), (OWN, "")):
        text, refused = (roles.owner("change_card", number=ref, repository=repository)
                         if who == "owner" else _asked(roles, who, ref, repository))

        assert not refused, text
        _says_it_is_of(shelf, ref, recorded)
        assert "Executes **REQ-0001**" in shelf.tracker().get_ticket(ref).raw


def test_the_product_role_that_writes_its_cards_gives_one_its_repository(shelf, roles):
    ref = roles.a_card()

    for repository, recorded in ((API, API), (OWN, "")):
        text, refused = roles.owner("change_card", number=ref, repository=repository)

        assert not refused, text
        _says_it_is_of(shelf, ref, recorded)
    said = "\n".join(c.body for c in shelf.tracker().comments(ref))
    assert API in said and "repository" in said, said


def test_where_the_tech_lead_writes_the_cards_the_repository_is_not_the_roles_to_give():
    asked = {"number": "1", "repository": API}
    its_own, the_leads = (next(t for t in tools if t.name == "change_card")
                          for tools in (PARTS, for_the_tech_lead(PARTS)))

    assert not fit(its_own, asked).problems
    assert fit(the_leads, asked).problems, "the call is turned away before the tool runs"


@pytest.mark.parametrize("who", ["lead", "owner"])
def test_a_repository_the_product_does_not_declare_changes_nothing(shelf, roles, who):
    ref = roles.a_card(repository=API)
    before = shelf.tracker().get_ticket(ref).raw

    text, refused = (roles.correct(ref, "acme/elsewhere") if who == "lead" else
                     roles.owner("change_card", number=ref, title="Another",
                                 repository="acme/elsewhere"))

    assert refused, text
    assert all(name in text for name in ("acme/elsewhere", OWN, API, LIB)), text
    assert shelf.tracker().get_ticket(ref).raw == before
    assert shelf.tracker().get_ticket(ref).title == CARD["title"]


@pytest.mark.parametrize("repository", [LIB, OWN])
def test_a_card_a_job_has_stays_where_the_job_cloned_it(shelf, roles, repository):
    ref = shelf.card("The list", belongs_to=API, column="in_progress")
    before = shelf.tracker().get_ticket(ref).raw

    text, refused = roles.correct(ref, repository)

    assert refused, text
    assert shelf.tracker().repository_of(ref) == API
    assert shelf.tracker().get_ticket(ref).raw == before


def test_the_record_of_the_cards_changes_says_the_repository_changed(shelf, roles):
    ref = roles.a_card()

    text, refused = roles.correct(ref, API)

    assert not refused and "the repository it belongs to" in text, text
    said = "\n".join(c.body for c in shelf.tracker().comments(ref))
    assert f"Repository: {API}" in said, said
    [row] = card_changes._rows(shelf.project, ref)
    assert row["new"] == {"the repository it belongs to": [API]} and row["gone"] == {}


def _asked(roles, who: str, ref: str, repository: str) -> tuple[str, bool]:
    """Through each of the three ways a repository is given: the Tech Lead's correction, the one it
    was handed as an order, and the product role's."""
    if who == "lead":
        return roles.correct(ref, repository)
    if who == "owner":
        return roles.owner("change_card", number=ref, title="Another", repository=repository)
    desk = roles._desk(ADMIN)
    Hands(TOOLS, desk).call(next(t for t in TOOLS if t.name == "look"), {"number": ref})
    card = roles.shelf.tracker().get_ticket(ref)
    try:
        techlead_tools._corrected(desk, SimpleNamespace(number=ref, title=card.title), "Another",
                                  "", "", None, None, repository=repository)
    except Refused as no:
        return str(no), True
    return "", False


def _untouched(shelf, ref: str, before) -> None:
    after = shelf.tracker().get_ticket(ref)
    assert (after.raw, after.title) == (before.raw, before.title)
    assert shelf.tracker().repository_of(ref) == API


def test_the_correction_it_was_handed_gives_a_card_its_repository(shelf, roles):
    ref = roles.a_card()

    for repository, recorded in ((API, API), (OWN, "")):
        text, refused = _asked(roles, "handed", ref, repository)

        assert not refused, text
        _says_it_is_of(shelf, ref, recorded)


@pytest.mark.parametrize("who", ["lead", "handed", "owner"])
@pytest.mark.parametrize("case", ["open", "unread", "job", "board"])
def test_a_card_is_not_moved_from_under_its_change(shelf, roles, monkeypatch, who, case):
    ref = roles.a_card(repository=API)
    before = shelf.tracker().get_ticket(ref)
    if case in ("open", "unread"):
        found = "http://forge/pr/1" if case == "open" else None
        monkeypatch.setattr(job_branch, "change_still_open", lambda project, card: found,
                            raising=False)
    elif case == "job":
        monkeypatch.setattr(card_state, "running_jobs", lambda: [
            {"project": OWN, "issue": ref, "status": "running", "state": "coding"}])
    else:
        monkeypatch.setattr(card_home, "holds_the_repository", lambda project: False)

    text, refused = _asked(roles, who, ref, LIB)

    assert refused, text
    said = {"open": "open pull request (http://forge/pr/1)", "unread": "could not be read",
            "job": "job", "board": "keeps no repository"}[case]
    assert said in text, text
    _untouched(shelf, ref, before)


def test_an_open_pull_request_of_the_card_is_found_on_the_forge(shelf, roles, monkeypatch):
    """The forge itself is asked, in the repository the card has: nothing of the reading is
    stood in for."""
    from beeverforge import namespace
    from beeverforge.adapters.forge.local import LocalForge
    from beeverforge.runtime import card_repo

    ref = roles.a_card(repository=API)
    branch = namespace.job_branch(card_repo.branch_id(shelf.project, ref))
    git(shelf.paths[API], "checkout", "-q", "-b", branch)
    commit(shelf.paths[API], {"filter.py": "KEPT = True\n"}, "the filter is kept")
    git(shelf.paths[API], "checkout", "-q", "main")
    forge = job_branch._forge_of(shelf.project)
    where = card_repo.asked_of_its_repository(shelf.project, ref)
    url = forge.open_pr(head=branch, base="main", title="The filter", body="", **where)
    before = shelf.tracker().get_ticket(ref)

    text, refused = roles.correct(ref, LIB)

    assert refused and f"open pull request ({url})" in text, text
    _untouched(shelf, ref, before)

    with monkeypatch.context() as down:
        down.setattr(LocalForge, "pr_status", lambda self, **_: 1 / 0)
        text, refused = roles.correct(ref, LIB)
    assert refused and "could not be read" in text, text
    _untouched(shelf, ref, before)

    forge.close_pr(pr=url)
    text, refused = roles.correct(ref, LIB)
    assert not refused, text
    _says_it_is_of(shelf, ref, LIB)


@pytest.mark.parametrize("who", ["lead", "owner"])
def test_a_write_that_fails_leaves_record_text_and_line_as_they_were(shelf, roles, monkeypatch,
                                                                    who):
    ref = roles.a_card(repository=API)
    before = shelf.tracker().get_ticket(ref)

    def changed(*a):
        raise card_text.CardChanged("changed by somebody else")

    monkeypatch.setattr(card_text, "over", changed)

    text, refused = (roles.correct(ref, OWN) if who == "lead" else
                     roles.owner("change_card", number=ref, repository=OWN))

    assert refused or "IT WAS NOT DONE" in text, text      # the role's door says it in words
    assert "Nothing" in text and "not known" not in text, text
    _untouched(shelf, ref, before)


def test_a_name_two_repositories_share_is_refused_with_both(shelf):
    shelf.declares("acme/api", "other/api")
    module = ProductModule(shelf.project, via="api")

    said = module._not_declared_said("api")

    assert "more than one" in said and "acme/api" in said and "other/api" in said, said
    assert module._home_of(SimpleNamespace(target_repo="api")) == ""
    assert module._not_declared_said("other/api") == ""


def test_the_projects_own_repository_declared_in_another_spelling_is_its_own(shelf):
    shelf.declares(f"acme/{OWN}", API)
    module = ProductModule(shelf.project, via="api")

    for named in (OWN, f"acme/{OWN}"):
        draft = SimpleNamespace(target_repo=named)
        assert module._filing_repo(draft, shelf.tracker()) == ("", ""), named
        assert module._not_declared_said(named) == ""


def test_a_card_named_in_another_spelling_says_how_it_was_recorded(shelf, roles):
    text, refused = roles.lead("write_cards", cards=[{**CARD, "repository": f"acme/{API}"}])

    assert not refused, text
    ref = max((r.ref for r in shelf.tracker().list_tickets()), key=int)
    assert shelf.tracker().repository_of(ref) == API
    assert f"`{API}`" in text, text
    again, refused = roles.lead("write_cards", cards=[{**CARD, "title": "Another list",
                                                       "repository": API}])
    assert not refused and f"`{API}`" not in again, again
