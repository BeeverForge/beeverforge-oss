"""The role writes the next requirement of the plan it laid out, and does not call an unfinished
plan complete (#485).

The role was asked to plan an increment and then go through it requirement by requirement. It
listed seven requirements to write; after the first was agreed, broken down and queued, it was
told to "go on to the next requirement" and answered "There's no next requirement: requirement 1
is the only one on record. Plan complete." The plan lived only as prose in the transcript, so
"the next requirement" was read off the corpus. The plan is now a durable object per
conversation (`product/plans.py`): its items in order, each with its state, read back from the
project's memory directory by any process. The role is handed it every turn of that
conversation, with the next unwritten item and how many remain, and the item states move only
when a requirement is really written, agreed or broken down.
"""
from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product import case
from tests.test_confirmation_by_click import ADMIN, KEY, _project
from tests.the_chat_turn import chat_turn

SEVEN = ["Cadastro de clientes", "Emissão de boletos", "Conciliação bancária",
         "Relatório mensal", "Alertas de vencimento", "Exportar CSV", "Painel do contador"]
P = SimpleNamespace(name="acme", language="en")


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    """Every plan of this file is written under `tmp_path`: the store lives in the project's memory
    directory, and a plan another run left there would be this run's plan."""
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda project: tmp_path / "memory" / str(getattr(project, "name", "")))
    pc._PENDING.clear()
    case._reset_for_tests()
    yield
    pc._PENDING.clear()
    case._reset_for_tests()


def _seven_with_the_first_written(project=P, conversation=KEY):
    from beeverforge.product import plans

    plans.record(project, conversation, SEVEN, by=ADMIN)
    plans.mark_written(project, conversation, 1, 1)
    return plans.current(project, conversation)


# ── the durable record ──────────────────────────────────────────────────────────────────────────

def test_a_plan_survives_a_new_process(tmp_path):
    from beeverforge.product import plans

    _seven_with_the_first_written()
    home = tmp_path / "memory" / "acme"
    assert (home / plans.PLANS_FILE).is_file()

    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from types import SimpleNamespace\n"
        "import beeverforge.paths\n"
        f"beeverforge.paths.project_memory_dir = lambda project: Path({str(home)!r})\n"
        "from beeverforge.product import plans\n"
        f"plan = plans.current(SimpleNamespace(name='acme'), {KEY!r})\n"
        "print(json.dumps([[i.position, i.title, i.state, i.requirement] for i in plan.items]))\n")
    ran = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                         check=False)
    assert ran.returncode == 0, ran.stderr
    items = json.loads(ran.stdout.strip().splitlines()[-1])

    assert [title for _pos, title, _state, _req in items] == SEVEN
    assert [pos for pos, *_rest in items] == list(range(1, 8))
    assert items[0][2:] == [plans.WRITTEN, 1]
    assert all(state == plans.TO_WRITE and req is None for _p, _t, state, req in items[1:])


def test_restating_the_plan_keeps_its_states_and_states_only_advance():
    from beeverforge.product import plans

    _seven_with_the_first_written()
    restated = ["  cadastro   DE clientes ", *SEVEN[1:]]
    plans.record(P, KEY, restated, by=ADMIN)
    plan = plans.current(P, KEY)
    assert plan.items[0].state == plans.WRITTEN and plan.items[0].requirement == 1

    plans.advance_requirement(P, 1, plans.AGREED)
    assert plans.current(P, KEY).items[0].state == plans.AGREED
    plans.advance_requirement(P, 1, plans.BROKEN_DOWN)
    assert plans.current(P, KEY).items[0].state == plans.BROKEN_DOWN
    plans.advance_requirement(P, 1, plans.AGREED)
    assert plans.current(P, KEY).items[0].state == plans.BROKEN_DOWN, "a state moved back"
    assert all(i.state == plans.TO_WRITE for i in plans.current(P, KEY).items[1:])


# ── the next requirement is the plan's next unwritten item ─────────────────────────────────────

class _World:
    """The module of a turn, at its boundary: what the role was handed is recorded, and the role's
    answer is whatever the test says."""

    def __init__(self, reply=None):
        self.plans: list[str] = []
        self.reply = reply or {}

    def hand_the_plan(self, block):
        self.plans.append(block)

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def confirmed(self, reply, *, proposal):
        return "neither"

    def context(self):
        return SimpleNamespace(available=True, reason="")

    def answer(self, question, **_kw):
        base = dict(ok=True, text="Certo.", is_defect=False, is_ticket=False, is_reorder=False,
                    is_request=False, gesture="", decisions=[], order=[], violates=None)
        base.update(self.reply)
        return SimpleNamespace(**base)


def test_the_next_requirement_is_the_plans_next_unwritten_item():
    from beeverforge.product import plans

    plan = _seven_with_the_first_written(_project(), KEY)
    assert plans.next_unwritten(plan).position == 2

    world = _World()
    chat_turn(_project(), text="vamos para o próximo requisito", user=ADMIN, thread=KEY,
              module=world)

    (block,) = world.plans
    assert "item 2" in block and SEVEN[1] in block, block
    assert "NOT the next requirement already on record" in block, block
    assert "written as REQ-0001" in block, block


def test_the_plan_the_role_lays_out_is_recorded_from_its_marker():
    from beeverforge.product import plans
    from beeverforge.product.role import read_answer

    laid = read_answer("Aqui está o plano.\n[[PLANO: 1. Cadastro | 2. Boletos | Conciliação]]")
    assert laid.plan == ["Cadastro", "Boletos", "Conciliação"]
    assert "PLANO" not in laid.text and laid.text == "Aqui está o plano."
    item = read_answer("Escrevo o segundo.\n[[PEDIDO]]\n[[ITEM_DO_PLANO: 2]]")
    assert item.plan_item == 2 and item.plan == [] and item.is_request
    assert "ITEM_DO_PLANO" not in item.text

    world = _World(reply={"plan": SEVEN})
    chat_turn(_project(), text="planeja o incremento", user=ADMIN, thread=KEY, module=world)
    plan = plans.current(_project(), KEY)
    assert plan is not None and [i.title for i in plan.items] == SEVEN
    assert all(i.state == plans.TO_WRITE for i in plan.items)


# ── the role's context: how many remain, and never "complete" while any does ───────────────────

def test_the_roles_context_says_how_many_remain_and_never_complete():
    from beeverforge.product import plans
    from beeverforge.product.role import ProductRole

    plan = _seven_with_the_first_written()
    role = ProductRole(None)
    role.plan = plans.block(plan)
    prompt = role._prompt("x", "y", audience="client")
    assert "6 of 7 items still to write" in prompt, prompt
    assert "never say the plan is complete" in prompt
    assert SEVEN[1] in prompt
    assert "fully written" not in prompt
    assert plans.remaining(plan) == 6

    for position in range(2, 8):
        plans.mark_written(P, KEY, position, position)
    done = plans.block(plans.current(P, KEY))
    assert "fully written" in done and "still to write" not in done, done



class _TheModulesOwnRole(_World):
    """The module of a turn whose plan and answer are the REAL `ProductModule`'s: the engine hands
    it the plan, and its `answer` builds the role through `_role` — only the model call is a
    double, which reads the prompt the role it was handed would send."""

    def __init__(self, project, monkeypatch):
        from beeverforge.product.config import ProductLink
        from beeverforge.product.loader import ProductContext
        from beeverforge.product.module import ProductModule
        from beeverforge.product.role import ProductRole, read_answer

        super().__init__()
        self.prompts: list[str] = []
        self.real = ProductModule(project, agent=SimpleNamespace(name="fake"),
                                  context=ProductContext(link=ProductLink(active=True,
                                                                          docs_repo="a/docs")))
        monkeypatch.setattr(self.real, "_workspace", lambda: (None, None))
        monkeypatch.setattr(self.real, "already_asked", lambda _q: "")
        monkeypatch.setattr(self.real, "_board_cards", lambda: {})
        monkeypatch.setattr("beeverforge.product.module._bound_answer", lambda _m, answer: answer)

        def answer(role, *_a, **_kw):
            self.prompts.append(role._prompt("x", "y", audience="client"))
            return read_answer("Certo.")

        monkeypatch.setattr(ProductRole, "answer", answer)

    def hand_the_plan(self, block):
        self.real.hand_the_plan(block)

    def answer(self, question, **kw):
        return self.real.answer(question, **kw)


def test_the_turn_hands_the_plan_to_the_role_the_module_builds(monkeypatch):
    project = _project()
    _seven_with_the_first_written(project, KEY)
    module = _TheModulesOwnRole(project, monkeypatch)

    chat_turn(project, text="vamos para o próximo requisito", user=ADMIN, thread=KEY,
              module=module)

    (prompt,) = module.prompts
    assert "6 of 7 items still to write" in prompt, prompt
    assert SEVEN[1] in prompt and "never say the plan is complete" in prompt, prompt


def test_a_plan_that_cannot_be_read_hands_the_module_no_plan(monkeypatch):
    """Review of #485: when the store can't be read, the module is told "no plan" rather than
    left holding whatever block it was handed before — a reused module never answers from a
    stale plan."""
    from beeverforge.product import engine, plans

    def unreadable(*_a, **_k):
        raise OSError("the plan store cannot be read")

    module = _World()
    module.plans.append("a block from an earlier turn")
    monkeypatch.setattr(plans, "current", unreadable)

    engine._hand_the_plan(P, KEY, module)

    assert module.plans[-1] == "", module.plans


# ── the confirm executors move the item ────────────────────────────────────────────────────────

class _Writer:
    def __init__(self, number=2):
        self.number = number

    def propose(self, answer, *, actor, asked_by="", date="", source="", **_):
        return SimpleNamespace(ok=True, number=self.number, url="", merged=False, detail="")

    def accept(self, number, *, actor):
        return SimpleNamespace(ok=True, existed=False, nothing_to_build=False, detail="")


def _draft_entry(position):
    return {"kind": "draft", "answer": SimpleNamespace(draft=SimpleNamespace(title=SEVEN[1])),
            "asked_by": ADMIN, "conversation": KEY, "plan_item": position,
            "plan_conversation": KEY}


def test_a_yes_on_the_plans_draft_marks_its_item_written_and_says_what_is_next():
    from beeverforge.product import plans
    from beeverforge.product.confirm import _confirm_draft

    _seven_with_the_first_written()
    said = _confirm_draft(P, _draft_entry(2), module=_Writer(2), user=ADMIN, lang="en")

    item = plans.current(P, KEY).items[1]
    assert item.state == plans.WRITTEN and item.requirement == 2
    assert SEVEN[2] in said and "5 of 7" in said, said


def test_offer_draft_links_only_an_item_still_to_write():
    from beeverforge.product.engine import offer_draft
    from beeverforge.product.role import RequirementDraft

    _seven_with_the_first_written()

    class _Drafter:
        def draft(self, request, *, asked_by=""):
            return SimpleNamespace(ok=True, draft=RequirementDraft(
                title="Emissão de boletos", must_be_true=["o boleto sai em PDF"]))

        def context(self):
            raise RuntimeError("no corpus here")

    offer_draft(P, request="o próximo", user=ADMIN, thread=KEY, module=_Drafter(),
                plan_item=1)
    written = pc.pending_for(KEY, project=P)
    assert written is not None and "plan_item" not in written, "a written item was linked again"
    pc._PENDING.clear()
    offer_draft(P, request="o próximo", user=ADMIN, thread=KEY, module=_Drafter(),
                plan_item=2)
    entry = pc.pending_for(KEY, project=P)
    assert entry["plan_item"] == 2 and entry["plan_conversation"] == KEY


def test_the_yes_on_a_staged_plan_draft_writes_the_item_it_was_staged_for():
    """The round trip of the staged entry: `offer_draft` keeps the item on what it stages, and the
    person's yes (`confirm`, the one entry point) reads it back and marks that item written."""
    from beeverforge.product import plans
    from beeverforge.product.confirm import confirm
    from beeverforge.product.engine import offer_draft
    from beeverforge.product.role import RequirementDraft

    project = _project()
    _seven_with_the_first_written(project, KEY)

    class _DraftsAndWrites(_Writer):
        def draft(self, request, *, asked_by=""):
            return SimpleNamespace(ok=True, draft=RequirementDraft(
                title=SEVEN[1], must_be_true=["o boleto sai em PDF"]))

        def context(self):
            raise RuntimeError("no corpus here")

    module = _DraftsAndWrites(2)
    offer_draft(project, request="o próximo", user=ADMIN, thread=KEY, module=module, plan_item=2)
    staged = pc.pending_for(KEY, project=project)
    assert staged is not None and plans.current(project, KEY).items[1].state == plans.TO_WRITE

    said = confirm(project, key=KEY, entry=staged, module=module, user=ADMIN, lang="pt-BR")

    item = plans.current(project, KEY).items[1]
    assert item.state == plans.WRITTEN and item.requirement == 2, said
    assert SEVEN[2] in said, said

class _DraftsTheSecond(_Writer):
    """Drafts the plan's second item, and writes it as REQ-2."""

    def draft(self, request, *, asked_by=""):
        from beeverforge.product.role import RequirementDraft

        return SimpleNamespace(ok=True, draft=RequirementDraft(
            title=SEVEN[1], must_be_true=["o boleto sai em PDF"]))

    def context(self):
        raise RuntimeError("no corpus here")


def _staged_for_the_second_item(project):
    """The plan of seven with the first written, and a draft of item 2 staged for its yes. It was
    laid out first with an item it then dropped, so no item's id is its position: a draft staged
    by position cannot pass for one staged by item."""
    from beeverforge.product import plans
    from beeverforge.product.engine import offer_draft

    plans.record(project, KEY, ["Abertura da conta", *SEVEN], by=ADMIN)
    plans.record(project, KEY, SEVEN, by=ADMIN)
    plans.mark_written(project, KEY, plans.current(project, KEY).items[0].id, 1)
    module = _DraftsTheSecond(2)
    offer_draft(project, request="o próximo", user=ADMIN, thread=KEY, module=module, plan_item=2)
    staged = pc.pending_for(KEY, project=project)
    assert staged is not None
    return staged, module


def test_a_yes_after_the_plan_was_restated_writes_the_item_the_draft_was_staged_for():
    """The role inserts an item ahead of the drafted one before the person's yes: the staged
    draft names the ITEM, not its position, so the yes writes the item it was staged for and the
    reply names the real next item — never the inserted one marked written in its place."""
    from beeverforge.product import plans
    from beeverforge.product.confirm import confirm

    project = _project()
    staged, module = _staged_for_the_second_item(project)
    plans.record(project, KEY, [SEVEN[0], "Login com Google", *SEVEN[1:]], by=ADMIN)

    said = confirm(project, key=KEY, entry=staged, module=module, user=ADMIN, lang="en")

    plan = plans.current(project, KEY)
    drafted = next(i for i in plan.items if i.title == SEVEN[1])
    assert (drafted.position, drafted.state, drafted.requirement) == (3, plans.WRITTEN, 2), said
    inserted = plan.items[1]
    assert inserted.title == "Login com Google" and inserted.state == plans.TO_WRITE, said
    assert plans.next_unwritten(plan) is inserted
    assert "Login com Google" in said and "6 of 8" in said, said


def test_a_yes_after_the_plan_dropped_the_item_marks_nothing(caplog):
    """The plan was restated without the drafted item before the yes: no other item takes the
    write, and the log says why nothing was marked."""
    from beeverforge.product import plans
    from beeverforge.product.confirm import confirm

    project = _project()
    staged, module = _staged_for_the_second_item(project)
    plans.record(project, KEY, [SEVEN[0], *SEVEN[2:]], by=ADMIN)

    with caplog.at_level("INFO", logger="beeverforge.product.plans"):
        confirm(project, key=KEY, entry=staged, module=module, user=ADMIN, lang="en")

    plan = plans.current(project, KEY)
    assert [i.state for i in plan.items] == [plans.WRITTEN] + [plans.TO_WRITE] * 5
    assert "BEEVERFORGE_PRODUCT_PLAN_ITEM_GONE" in caplog.text, caplog.text


def test_an_items_id_is_never_given_to_another_item():
    """An item dropped from the plan takes its id with it: a new item never gets it, so a draft
    staged for the dropped item marks nothing — and a title said twice is two items."""
    from beeverforge.product import plans

    plans.record(P, KEY, ["Cadastro", "Boletos"], by=ADMIN)
    staged_for = plans.to_write_at(plans.current(P, KEY), 2).id
    plans.record(P, KEY, ["Cadastro", "Cadastro", "Extrato"], by=ADMIN)
    plans.mark_written(P, KEY, staged_for, 2)

    plan = plans.current(P, KEY)
    assert all(i.state == plans.TO_WRITE for i in plan.items), plan.items
    assert len({i.id for i in plan.items}) == 3 and staged_for not in {i.id for i in plan.items}


def test_deleting_a_conversation_deletes_its_plan_and_no_other(monkeypatch, tmp_path):
    """A plan's titles came from its conversation: a person who deletes the conversation deletes
    them too (`sessions.delete`), and another conversation's plan stays."""
    from beeverforge.product import plans
    from beeverforge.product.sessions import delete

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "m.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    project = _project()
    plans.record(project, KEY, SEVEN, by=ADMIN)
    plans.record(project, "C0OTHER", ["Carrinho"], by=ADMIN)

    delete(project, conversation=KEY)

    assert plans.current(project, KEY) is None, "the deleted conversation's plan was left behind"
    assert [i.title for i in plans.current(project, "C0OTHER").items] == ["Carrinho"]


def test_agreeing_and_breaking_down_advance_the_item(monkeypatch):
    from beeverforge.product import breaking, plans
    from beeverforge.product.confirm import _confirm_accept, _confirm_breakdown

    _seven_with_the_first_written()
    monkeypatch.setattr(breaking, "start_now", lambda *_a, **_k: breaking.WAITS)
    _confirm_accept(P, {"number": 1, "conversation": KEY}, module=_Writer(), user=ADMIN,
                    lang="en")
    assert plans.current(P, KEY).items[0].state == plans.AGREED, "a waiting breakdown moved it"

    monkeypatch.setattr(breaking, "start_now", lambda *_a, **_k: breaking.RUNNING)
    _confirm_breakdown(P, {"number": 1, "conversation": KEY}, module=_Writer(), user=ADMIN,
                       lang="en")
    assert plans.current(P, KEY).items[0].state == plans.BROKEN_DOWN

    plans.mark_written(P, KEY, 2, 2)
    _confirm_accept(P, {"number": 2, "conversation": KEY}, module=_Writer(), user=ADMIN,
                    lang="en")
    assert plans.current(P, KEY).items[1].state == plans.BROKEN_DOWN, (
        "the acceptance's own breakdown did not move the item")


# ── the engine's sentence about the plan ───────────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_plan_progress_says_done_only_when_nothing_remains(language):
    from beeverforge.product.voice import plan_progress

    going = plan_progress(next_position=3, next_title=SEVEN[2], remaining=5, total=7,
                          language=language)
    done = plan_progress(remaining=0, total=7, language=language)
    assert SEVEN[2] in going and "5" in going and "7" in going, going
    assert going != done
    assert SEVEN[2] not in done and "7" in done, done
    finished = {"pt-BR": "Todos os", "en": "Every item"}[language]
    assert finished in done and finished not in going
