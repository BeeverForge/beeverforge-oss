"""A card held before its start because what it needs is in another repository THE PRODUCT DECLARES
is not a capability the deployment lacks (#1609): the card does not say where it belongs. Who writes
the cards is told, with the repository to give; once given, the card is rehearsed there.

The start check on real parts, over a product of three repositories on the platform's board and
real git, with the model faked at the harness."""
# ruff: noqa: F811 — `git_bed` is the fixture `shelf` needs, imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.contracts import refinement
from beeverforge.product import contract
from beeverforge.runtime import endings, ready, rehearsal
from tests.several_repositories import API, BODY, LIB, OWN
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

OUT = {"criterion": 1, "needed": "the list is drawn by code this checkout does not have",
       "looked": ["the whole checkout"], "who": "operators", "kind": "capability"}


def _parsed(**more) -> tuple:
    return rehearsal.parse({"plan": [], "missing": [{**OUT, **more}]}).missing


def _judged(missing: tuple, *, here: str = OWN) -> tuple:
    return rehearsal.in_another_repository(
        missing, here=here, declared=lambda name: name if name in (OWN, API, LIB) else "")


def test_what_is_in_another_declared_repository_is_the_cards_content():
    [item] = _judged(_parsed(repository=API))

    assert (item.cause, item.who, item.kind) == (
        refinement.CARD_CONTENT, contract.TECH_LEAD, contract.NEED_IN_ANOTHER_REPOSITORY)
    assert API in contract.sentence([item], "en") and item.repository == API
    assert dict(item.what)["repository"] == API
    assert API in contract.sentence([item], "pt-BR")
    assert API in contract.proposed_wording([item], None, "pt-BR")
    assert contract.Missing.from_dict(item.as_dict()) == item


@pytest.mark.parametrize("called", ["capability", "material", "dependency"])
def test_whatever_the_answer_calls_the_need_the_repository_it_names_is_read(called):
    [item] = _judged(_parsed(kind=called, who="requester", repository=API))

    assert (item.who, item.kind) == (contract.TECH_LEAD, contract.NEED_IN_ANOTHER_REPOSITORY)


def test_a_wait_for_a_card_stays_a_wait():
    [item] = _judged(_parsed(kind="dependency", who="tech-lead", card="#7", repository=API))

    assert item.cause == refinement.WAIT and not item.repository


def test_material_missed_in_the_repository_it_was_read_in_is_still_a_persons_to_supply():
    [before] = _parsed(kind="material", who="requester", repository=OWN)

    assert _judged((before,)) == (before,)


def test_what_is_in_the_repository_it_was_read_in_is_the_cards_content_too():
    [before] = _parsed(repository=OWN)
    [item] = _judged((before,))

    assert (item.cause, item.who, item.kind) == (
        refinement.CARD_CONTENT, contract.TECH_LEAD, contract.NEED_WHERE_IT_WAS_READ)
    assert dict(item.what) == {"repository": OWN, "found": before.needed}
    for language in ("en", "pt-BR"):
        assert OWN in contract.sentence([item], language)
        assert OWN in contract.proposed_wording([item], None, language)
    assert contract.Missing.from_dict(item.as_dict()) == item


@pytest.mark.parametrize("named", [{}, {"repository": "acme/elsewhere"}],
                         ids=["none", "not-the-products"])
def test_anything_else_stays_the_operators(named):
    [before] = _parsed(**named)

    assert _judged((before,)) == (before,)
    assert (before.cause, before.who) == (refinement.PLATFORM_CAPABILITY, contract.OPERATORS)


def test_an_answer_without_the_field_reads_as_it_did():
    [item] = _parsed()

    assert "repository" not in item.as_dict()


class _Model:
    def __init__(self):
        self.repository = API
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)

        here = (workspace.path / "README.md").read_text()
        missing = [{**OUT, "repository": self.repository}] if here == f"the code of {OWN}\n" else []
        plan = [] if missing else [{"criterion": 1, "reads": ["code:README.md"],
                                    "changes": ["README.md"], "creates": [],
                                    "check": "read: README.md"}]
        said = {"verdict": "fit", "reasons": "one outcome", "plan": plan, "missing": missing}
        return AgentRunResult(ok=True, summary=f"```json\n{json.dumps(said)}\n```")


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed):
    from types import SimpleNamespace

    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.ops import notice

    for name in ("STATE", "LOG"):
        monkeypatch.setenv(f"BEEVERFORGE_{name}_DIR", str(tmp_path / name.lower()))
    shelf = _shelf(tmp_path, monkeypatch, git_bed)
    model = _Model()
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: model)
    monkeypatch.setattr(ready, "mode_of", lambda project: ready.GATE)
    monkeypatch.setattr(notice, "a_session_looks", lambda project: True)
    operators: list[str] = []
    asked: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: operators.append(sentence) or True)
    monkeypatch.setattr(endings, "ask_the_product_owner",
                        lambda *a, **kw: asked.append("asked") or "asked")
    return SimpleNamespace(shelf=shelf, model=model, operators=operators, asked=asked)


def _checked(ref: str):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import PreflightInput

    return acts._do_preflight(PreflightInput(project=OWN, issue=ref))


def test_the_tech_lead_is_told_and_the_card_it_corrects_is_rehearsed_there(world):
    from beeverforge.ops import notice
    from beeverforge.product import card_home
    from beeverforge.product.module import ProductModule

    shelf = world.shelf
    ref = shelf.card("List the books", column="todo")

    held = _checked(ref)

    assert held.verdict == "not_ready" and held.cause == refinement.CARD_CONTENT, held
    assert shelf.board().columns()[ref] == "Backlog"
    [told] = notice.for_the_tech_lead(shelf.project)
    assert API in told["seen"], told
    assert world.operators == [] and world.asked == []
    assert not [c for c in shelf.tracker().comments(ref) if "cannot do this" in c.body]

    module = ProductModule(shelf.project, via="api")
    card = shelf.tracker().get_ticket(ref)
    shelf.tracker().update_body(ref, card_home.given(module, ref, card.raw, API))

    after = _checked(ref)

    assert after.verdict == "fit", after
    assert shelf.tracker().repository_of(ref) == API
    assert ready.latest(shelf.project, ref).ready


def test_what_the_product_does_not_declare_is_told_to_the_operators(world):
    world.model.repository = "acme/elsewhere"
    ref = world.shelf.card("List the books", column="todo")

    held = _checked(ref)

    assert held.cause == refinement.PLATFORM_CAPABILITY, held
    assert len(world.operators) == 1
    assert [c for c in world.shelf.tracker().comments(ref) if "cannot do this" in c.body]


def test_a_name_in_another_spelling_is_given_as_the_product_writes_it(world):
    from beeverforge.runtime.temporal import activities as acts

    project = world.shelf.project

    assert acts._the_products(project, f"acme/{API}") == API
    assert acts._the_products(project, API) == API
    assert acts._the_products(project, "acme/elsewhere") == ""
    assert acts._the_products(project, "elsewhere") == ""


def test_a_repository_is_said_in_the_case_the_product_declares_it(world):
    from beeverforge.runtime.temporal import activities as acts

    world.shelf.declares("Acme/Web", OWN)

    assert acts._the_products(world.shelf.project, "acme/web") == "Acme/Web"
    assert acts._other_repositories(world.shelf.project, OWN) == ("Acme/Web",)


def test_a_board_that_keeps_every_card_in_one_place_is_told_as_before(world, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setattr("beeverforge.adapters.tracker.registry.holds_the_repository",
                        lambda project: False)

    assert acts._the_products(world.shelf.project, API) == ""


def test_the_sizer_is_told_the_other_repositories(world):
    _checked(world.shelf.card("List the books", column="todo"))

    [prompt] = world.model.prompts
    _before, _, listed = prompt.partition("## The product's other repositories")
    assert f"- {API}\n- {LIB}\n<<<end " in listed, prompt
    assert f"- {OWN}\n" not in listed


def test_a_product_of_one_repository_is_asked_as_before(world):
    world.shelf.declares(OWN)
    world.model.repository = "acme/elsewhere"

    _checked(world.shelf.card("List the books", column="todo"))

    assert "other repositories" not in world.model.prompts[0]


@pytest.mark.the_door
def test_where_the_product_role_writes_the_cards_a_corrected_card_is_checked_again(world,
                                                                                   monkeypatch):
    """The start check leaves the card in the backlog with the product owner; giving it its
    repository lifts the hold, and queued again it is rehearsed there."""
    from beeverforge.product.authoring import _FROM_A_REQUEST
    from beeverforge.product.module import ProductModule

    monkeypatch.setattr("beeverforge.roles.who_writes_cards.the_tech_lead", lambda project: False)
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *a, **kw: True)
    shelf = world.shelf
    asked_for = next(iter(_FROM_A_REQUEST.values()))        # a card the role itself opened
    ref = shelf.card("List the books", column="todo", body=f"{asked_for}\n\n{BODY}")
    assert _checked(ref).verdict == "not_ready"
    assert shelf.board().columns()[ref] == "Backlog" and world.asked
    held = endings.held_for(shelf.project, shelf.tracker().get_ticket(ref),
                            tracker=shelf.tracker())
    assert held is not None

    written = ProductModule(shelf.project, via="api").correct_card(ref, actor="ana",
                                                                   repository=API)
    assert written.ok, written

    assert endings.held_for(shelf.project, shelf.tracker().get_ticket(ref),
                            tracker=shelf.tracker()) is None
    assert shelf.board().columns()[ref] == "Backlog", "nothing queues it by itself"
    assert shelf.board().set_column(issue=ref, issue_url="", name="TO-DO")
    after = ready.before_the_lane(shelf.project, ref)
    assert after.ok, after
    assert len(world.model.prompts) == 2, "rehearsed again, in the repository given"
    assert ready.latest(shelf.project, ref).ready
