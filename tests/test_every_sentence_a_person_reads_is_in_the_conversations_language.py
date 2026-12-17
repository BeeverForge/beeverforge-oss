"""Every sentence a person reads is in ONE language: the conversation's.

THE CHECK (a sandbox project, 2026-12-13). The project's language was English and the person wrote
European Portuguese. A card of their requirement was refused, and they read: "Não registei: '…',
porque I could not write it the way it needs to be yet — I am trying again on my own…". The reason
was composed by the module in the PROJECT's language (`ProductModule.file_issues`) and framed by
the breakdown's telling in the CONVERSATION's (`confirm.breakdown_told`).

A TURN ALREADY SPEAKS ONE LANGUAGE (`product/language.py::held_in`, #1028): the project it runs on
is a copy whose `language` is the person's and whose `recorded_language` is the declared one, so
every sentence under it is in the first and every record in the second. What speaks to a person
OUTSIDE a turn never was held so:

  1. the breakdown's worker, which composes each card's reason (THE CHECK);
  2. a CLICKED yes or no, answered in the project's language after a conversation in another;
  3. what the platform says by itself in a conversation — every event, a delivery, the reminders,
     the product's room — in the project's language whatever the conversation spoke;
  4. the Tech Lead's answer, embedded whole in "I wrote your instruction … it answered: {said}";
  5. reasons welded in English inside a translated sentence ("… ({why}) …").

What is RECORDED stays in the project's language: the note on a card the breakdown reused.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript
from beeverforge.memory.ledger import ACCEPTANCE, DELIVERY, open_loop, waiting
from beeverforge.product import confirm, door, events, followup, language, staging
from beeverforge.product.authoring import WriteResult
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import ProductBreakdownInput
from tests import test_a_card_only_its_writer_can_mend_is_never_the_persons_task as mend
from tests.test_a_card_only_its_writer_can_mend_is_never_the_persons_task import (  # noqa: F401
    _the_inbox_is_this_tests,
)
from tests.test_the_conversation_is_pinned import ledger, table  # noqa: F401

ANA, OTHER = "ana-asked-77", "bruno-other-42"
PRIVATE, ROOM = f"person:{ANA}", "books"
#: What the person said in their conversation, in European Portuguese, and in English.
PT = "Olá, queria que o ecrã mostrasse quando chegou o último ficheiro. Podes fazer isso?"
EN = "Hello, I would like the list to show when the last import was. Could you do that?"
#: Fragments only an English sentence of the platform holds.
ENGLISH = ("I ", " the ", " is ", " and ", " you ", " not ", " it ", "it's", " was ", " were ")


def _project(**more) -> Project:
    return Project(**{**dict(
        name=ROOM, repo_path="/t", language="en", tracker=ProviderRef(kind="github", repo="a/b"),
        forge=ProviderRef(kind="github", repo="a/b"),
        product=ProductConfig(docs_repo="a/docs", channel_id=ROOM, admins=[ANA],
                              agent_name="Nina")), **more})


def _said_before(text: str, conversation: str = PRIVATE) -> None:
    """The person's own message, in the conversation's record."""
    assert transcript.record(_project(), thread=conversation, role="person", text=text, actor=ANA)


def _portuguese(text: str, *quoted: str) -> None:
    """`text` has no English sentence in it once what it QUOTES (titles, names) is taken out."""
    bare = text
    for q in quoted:
        bare = bare.replace(q, "«»")
    assert bare.strip(), "nothing was said"
    for word in ENGLISH:
        assert word not in f" {bare} ", (word, text)


def _english(text: str) -> None:
    assert any(word in f" {text} " for word in ENGLISH), text


# ── 1. the breakdown ───────────────────────────────────────────────────────────────────────────

@pytest.fixture
def breakdown(tmp_path, monkeypatch):
    """The worker's real activity over the real `file_issues`, vet, floor and telling; the forge,
    the board and the decomposition are the neighbours' doubles. `run(front, …)` answers what the
    person read and the tracker."""
    import beeverforge.product.module as module_

    def run(front=None, *, spoken="pt-PT", rounds_left=1, conversation=PRIVATE, tracker=None,
            project=None, **patched):
        tracker = tracker or mend._Tracker()
        mod, requirement = mend._module(tmp_path, monkeypatch, tracker,
                                        [front or mend._front(proven=False)])
        requirement.is_promise, requirement.came_from_the_code = True, False
        for name, value in patched.items():
            monkeypatch.setattr(mod, name, value)
        monkeypatch.setattr(mod, "_tracker", lambda: tracker)
        monkeypatch.setattr(mod, "_board_or_default", lambda board: None)
        monkeypatch.setattr(mend.cards, "in_a_room", mend._redrafts(None))

        def _built(project, **_kw):
            mod.project = project
            return mod

        monkeypatch.setattr(module_, "ProductModule", _built)
        monkeypatch.setattr(acts, "ProjectRegistry",
                            lambda: SimpleNamespace(get=lambda _n: project or _project(
                                channel="panel")))
        told: list[str] = []

        async def _announce(project, *, id, conversation, text, room="", client=None, asks=""):
            told.append(text)
            return SimpleNamespace(accepted=True)

        monkeypatch.setattr(door, "announce", _announce)
        inp = ProductBreakdownInput(project=ROOM, number=66, actor=ANA, asked_for=False,
                                    conversation=conversation, requester=ANA, language=spoken,
                                    rounds_left=rounds_left)
        return told, tracker, lambda: acts.product_role_break_down(inp)

    return run


async def test_THE_CHECK_a_refused_cards_reason_is_in_the_language_of_the_sentence_around_it(
        breakdown):
    told, tracker, run = breakdown()

    rows = await run()

    [text] = told
    assert tracker.created == [] and rows[0]["retry"] is True
    assert mend.TITLE in text and "porque" in text, text
    _portuguese(text, mend.TITLE)
    _portuguese(rows[0]["because"])
    _portuguese(rows[0]["detail"], mend.TITLE)


async def test_the_reason_told_when_the_operators_were_told_is_in_it_too(breakdown):
    told, _, run = breakdown(rounds_left=0)

    await run()

    [text] = told
    _portuguese(text, mend.TITLE)


async def test_a_card_the_tracker_refused_is_said_in_it_too(breakdown):
    class _Down(mend._Tracker):
        def create_ticket(self, **_kw):
            raise OSError("the tracker did not answer")

    told, _, run = breakdown(mend._front(), tracker=_Down())

    await run()

    [text] = told
    _portuguese(text, mend.TITLE)


async def test_a_breakdown_that_drafted_nothing_is_said_in_it_too(breakdown):
    nothing = SimpleNamespace(ok=False, issues=[], error="the harness did not answer")
    told, _, run = breakdown(_role=lambda **_k: SimpleNamespace(issues_for=lambda **_kw: nothing))

    await run()

    [text] = told
    _portuguese(text)


async def test_an_english_conversation_of_a_portuguese_project_reads_english_throughout(breakdown):
    told, _, run = breakdown(spoken="en", project=_project(channel="panel", language="pt-PT"))

    await run()

    [text] = told
    _english(text)
    assert "não" not in text.lower() and "porque" not in text, text


async def test_a_breakdown_whose_starter_named_no_language_speaks_the_conversations(
        breakdown, table):  # noqa: F811
    _said_before(PT)
    told, _, run = breakdown(spoken="")

    await run()

    _portuguese(told[0], mend.TITLE)


async def test_one_with_nothing_said_in_its_conversation_speaks_the_projects(
        breakdown, table):  # noqa: F811
    told, _, run = breakdown(spoken="")

    await run()

    _english(told[0])


async def test_what_the_breakdown_writes_on_a_card_it_reuses_stays_in_the_projects_language(
        tmp_path, monkeypatch):
    """The record is the team's: one language in the repository and on the board."""
    from beeverforge.product.triage import Ticket

    class _Board(mend._Tracker):
        def __init__(self):
            super().__init__()
            self.comments: list[tuple[str, str]] = []

        def comment(self, ref, text):
            self.comments.append((ref, text))

    tracker = _Board()
    front = mend._front().model_copy(update={"already_on_board": "41"})
    mod, requirement = mend._module(tmp_path, monkeypatch, tracker, [front], read_board=lambda **_k: (
        [Ticket(number="41", title="Show the queue", state="open", body="")], ""))
    mod.project = language.speaking_in(mod.project, "pt-PT")

    [result] = mod.file_issues(requirement, actor=ANA, tracker=tracker, board=None)

    assert result.existed and tracker.comments, result
    _portuguese(result.detail)
    [(_ref, note)] = tracker.comments
    assert "This card also serves requirement" in note, note


# ── 2. a clicked yes or no ─────────────────────────────────────────────────────────────────────

class _Module:
    """What the click's write reaches: a fact noted, or refused in the words a real module uses."""

    def __init__(self, ok: bool = True):
        self.ok, self.project = ok, None

    def note_fact(self, *, term, body, said_by, where=""):
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", "en")
        return WriteResult(ok=self.ok, detail="" if self.ok else record_said(
            "fact_failed", term=term, language=lang))


@pytest.fixture
def clicked(table, ledger):  # noqa: F811
    """`clicked(approved, module)`: a proposal staged in the person's conversation, and the click
    that answers it, through the real `answer_staged`."""
    staging._PENDING.clear()

    def run(*, approved: bool = True, module=None, user: str = ANA, token: str = ""):
        project = _project()
        key = staging.key_for(PRIVATE, ANA)
        staging.remember(key, {"kind": "fact", "term": "erp", "body": "the firm uses Primavera",
                               "said_by": ANA, "requester": ANA, "conversation": PRIVATE},
                         project=project, person=ANA)
        entry = staging.pending_for(key, project=project)
        module = module or _Module()
        module.project = module.project or project
        return confirm.answer_staged(project, token=token or staging.proposal_token(key, entry),
                                     approved=approved, user=user, module=module, via="panel")

    yield run
    staging._PENDING.clear()


def test_a_clicked_yes_is_answered_in_the_conversations_language(clicked):
    _said_before(PT)

    code, said = clicked()

    assert code == "done"
    _portuguese(said, "erp")


def test_a_clicked_yes_the_module_refused_is_answered_in_it_with_its_reason(clicked):
    _said_before(PT)

    code, said = clicked(module=_Module(ok=False))

    assert code in ("refused", "failed")
    _portuguese(said, "erp")


@pytest.mark.parametrize("how", [dict(approved=False), dict(user=OTHER), dict(approved=False,
                                                                            user=OTHER),
                                 dict(token="another|token")])
def test_a_clicked_no_and_every_refused_click_are_answered_in_it(clicked, how):
    _said_before(PT)
    if "token" in how:
        how = {"token": f"{staging.key_for(PRIVATE, ANA)}|another"}

    code, said = clicked(**how)

    assert code in ("rejected", "unauthorized", "replaced", "gone")
    _portuguese(said)


def test_a_click_with_nothing_said_before_is_answered_in_the_projects_language(clicked):
    _code, said = clicked()

    _english(said)


def test_a_click_in_an_english_conversation_is_answered_in_english(clicked):
    """The click itself is recorded as the word `sim`, in every language: it is no evidence that
    the person writes Portuguese."""
    _said_before(EN)

    assert clicked()[0] == "done" and clicked()[0] == "done"
    _code, said = clicked()

    _english(said)
    assert language.of_the_conversation(_project(), PRIVATE) == "en"


# ── 3. what the platform says by itself ────────────────────────────────────────────────────────

@pytest.fixture
def happened(table, ledger, monkeypatch, tmp_path):  # noqa: F811
    """The conversation the person wrote Portuguese in, the room they also spoke it in, the card
    they asked for, and what the door was handed."""
    _said_before(PT)
    _said_before(PT, ROOM)
    told: list[dict] = []
    monkeypatch.setattr(door, "announce_now", lambda project, **kw: told.append(kw) or True)
    monkeypatch.setattr("beeverforge.paths.project_memory_dir", lambda p: tmp_path / "memory")
    monkeypatch.setattr(events, "_title_of", lambda project, card: "T500")
    monkeypatch.setattr(events, "_card_url", lambda project, card: "https://x/500")
    ledger.append(open_loop(DELIVERY, "cartao-500", owner="product",
                            ts="2026-12-13T10:00:00+00:00",
                            context={"issues": "500", "ticket": "1",
                                     **followup.delivered_to(PRIVATE, ANA)}))
    return told


def _held_past_the_wait(project):
    events.pull_requests_at_the_gate(project, [("500", "u")], now=1.0)
    events.pull_requests_at_the_gate(project, [("500", "u")], now=1.0 + 72 * 3600)


def _lane_held(project, monkeypatch):
    from beeverforge.runtime import lanes

    monkeypatch.setattr(lanes, "behind", lambda name, card: ["7", "8"])
    events.lanes_held_at_the_gate(project, [("500", "u")], now=1.0)
    events.lanes_held_at_the_gate(project, [("500", "u")], now=1.0 + 72 * 3600)


HAPPENINGS = {
    events.CI_RED: lambda p, m: events.ci_went_red(p, card="500", pr_url="u"),
    events.PR_WAITING: lambda p, m: _held_past_the_wait(p),
    events.LANE_HELD: _lane_held,
    events.PREVIEW_UP: lambda p, m: events.preview_up(p, card="500", url="https://x/p"),
    events.DOCUMENT_INGESTED: lambda p, m: events.document_ingested(p, name="T500",
                                                                    conversation=PRIVATE),
    events.IMPORTED: lambda p, m: events.imported(p, ident="i1", origin="T500",
                                                  counts={"new": 2, "revision": 1, "beside": 1}),
    events.CARD_MOVED: lambda p, m: events.card_moved(p, card="500", notice="back",
                                                      event_id="e1", title="T500"),
    events.READY_FOR_YOU: lambda p, m: events.ready_to_try(p, card="500", pr_url="u"),
    events.MERGED: lambda p, m: events.went_in(p, card="500", pr_url="u", stages_follow=True),
    events.STAGED: lambda p, m: events.to_try_at_the_stage(p, card="500", where="https://x/s"),
    events.TRIED: lambda p, m: events.tried_it_right(p, card="500", run="r1"),
}


def test_every_kind_of_event_is_held_to_it():
    """A kind added tomorrow joins this list, or says here why it is told elsewhere."""
    assert set(HAPPENINGS) | {events.DELIVERED} == set(events.KINDS)


@pytest.mark.parametrize("kind", sorted(HAPPENINGS))
def test_an_event_is_told_in_the_language_of_the_conversation_it_is_told_in(
        happened, monkeypatch, kind):
    HAPPENINGS[kind](_project(), monkeypatch)

    assert happened, f"{kind} was not told"
    for one in happened:
        _portuguese(one["text"], "T500", "https://x/500", "https://x/p", "https://x/s")


def test_an_event_in_a_conversation_nobody_wrote_in_is_in_the_projects_language(
        table, monkeypatch, tmp_path):  # noqa: F811
    told: list[dict] = []
    monkeypatch.setattr(door, "announce_now", lambda project, **kw: told.append(kw) or True)
    monkeypatch.setattr("beeverforge.paths.project_memory_dir", lambda p: tmp_path / "memory")
    monkeypatch.setattr(events, "_title_of", lambda project, card: "T500")

    events.ci_went_red(_project(), card="900", pr_url="u")

    _english(told[0]["text"])


def test_a_delivery_is_announced_in_the_language_of_the_conversation_that_asked_for_it(happened):
    from beeverforge.lifecycle import loops

    _written, missed = loops.announce(_project(), delivered={"500"})

    assert missed == 0
    _portuguese(happened[0]["text"])


def test_the_reminder_of_a_did_it_work_is_in_the_language_it_was_asked_in(happened, ledger,  # noqa: F811
                                                                          monkeypatch):
    from beeverforge.product.triage import TriageReport

    monkeypatch.setattr(acts, "_land_product_proposals", lambda project, **kw: [])
    monkeypatch.setattr(acts, "_the_door_converges", lambda project: [])
    ledger.clear()
    ledger.append(open_loop(ACCEPTANCE, "cartao-500", owner="product",
                            ts="2026-01-01T00:00:00+00:00",
                            context={"issues": "500", "ticket": "1", "conversation": PRIVATE}))
    project = _project()

    acts._product_followup(project, SimpleNamespace(_board_tickets=[], token=""), TriageReport(),
                           project.product)

    [one] = happened
    assert one["conversation"] == PRIVATE
    _portuguese(one["text"])


def test_the_invitation_after_a_green_deploy_is_in_the_rooms_language(happened, monkeypatch):
    monkeypatch.setattr(acts, "_tracker_for", lambda project: SimpleNamespace(
        get_ticket=lambda ref: SimpleNamespace(title="T500", raw="", deliverable="",
                                               acceptance_criteria=[])))

    acts._invite_the_client_to_look(_project(), SimpleNamespace(
        project=ROOM, issue="500", url="https://x/app", env="live"))

    [one] = happened
    _portuguese(one["text"], "T500", "https://x/app")


def test_the_tech_leads_line_that_settles_a_needs_action_is_in_its_conversations_language(
        table, monkeypatch, tmp_path):  # noqa: F811
    from beeverforge.product import action_sessions, shared

    monkeypatch.setattr("beeverforge.paths.project_memory_dir", lambda p: tmp_path / "memory")
    project = _project()
    thread = action_sessions.open_session(
        project, ticket=SimpleNamespace(id="41", title="T500"), to_person=["Which day?"],
        requester=ANA, language="en", asked_at="2026-12-13T10:00:00+00:00")
    _said_before(PT, thread)

    assert action_sessions.after_the_card_moved(project, "41", "merged", by="the workflow",
                                                language="en") == [thread]

    last = transcript.rows_of(project, thread)[-1]
    _portuguese(str(last["extra"]["text"]))
    assert shared.get(action_sessions._product(project), thread).about["settled_where"]


# ── 4. the Tech Lead's answer inside the product owner's ────────────────────────────────────────

def test_the_tech_leads_answer_to_the_ask_to_queue_is_in_the_conversations_language(
        tmp_path, monkeypatch):
    """The real row (`product_ask_queue`) and the real Tech Lead (`techlead_asks`), over a board
    that holds no such card: the answer is framed by the product owner's sentence."""
    from beeverforge.product import shared_files
    from beeverforge.product.voice import instruction_written
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    project = _project(tracker=ProviderRef(kind="local", repo=ROOM, options={}),
                       forge=None, repo_path=str(tmp_path))
    ProjectRegistry().add(project)

    told = shared_files.ask_to_queue(language.speaking_in(project, "pt-PT"), "404", by=ANA)
    in_english = shared_files.ask_to_queue(project, "404", by=ANA)

    assert not told.ok and not in_english.ok
    _english(in_english.why)
    _portuguese(told.why)
    _portuguese(instruction_written(card="404", written=True, queued=False, said=told.said or
                                    told.why, why=told.why, asked=True, first="T500",
                                    language="pt-PT"), "T500", "Tech Lead")


class _Card(SimpleNamespace):
    """A card in the backlog, as the Tech Lead's world reads it."""


def _asked_to_queue(monkeypatch, *, language: str = "pt-PT", door=None, moves: bool = True) -> str:
    """The real Tech Lead's answer (`techlead_asks._queue`) over the live world, whose start check
    passes, whose door answers `door`, and whose card's door takes the move or not."""
    import asyncio

    from beeverforge.actions import catalog
    from beeverforge.product import techlead_asks
    from beeverforge.runtime import ready
    from beeverforge.techlead import sight

    card = _Card(id="41", title="T500", raw="", depends_on=[], labels=[])
    world = catalog._LiveWorld(_project(), SimpleNamespace(get_ticket=lambda ref: card), None,
                               SimpleNamespace(id=ANA, via="product"), language=language)
    monkeypatch.setattr(world, "stage_of", lambda ref: "backlog")
    monkeypatch.setattr(world, "unchanged", lambda c: "")
    monkeypatch.setattr(sight, "queue", lambda project, tracker=None: SimpleNamespace(
        cards=[], places={}, column=[], why=""))

    def _judge(project, cards, judged, **_k):
        judged.add("41")
        return {"41": None}, True

    monkeypatch.setattr(sight, "judge", _judge)
    monkeypatch.setattr(ready, "before_the_lane", lambda project, ref, by: door or
                        SimpleNamespace(ok=True, could_not_run="", said="", kind=""))

    async def _perform(name, **_k):
        return SimpleNamespace(ok=moves, message="the board did not take the move of the card")

    monkeypatch.setattr("beeverforge.actions.perform", _perform)
    return asyncio.run(techlead_asks._queue(world, "41"))["said"]


def test_what_the_start_door_found_is_said_in_the_askers_language_or_where_it_is_written(
        monkeypatch):
    """The door's reason is written on the card in the project's language, and quoted whole only to
    somebody who reads that language."""
    found = SimpleNamespace(ok=False, could_not_run="", kind="contract",
                            said="The second criterion names no file that the builder can read.")

    _portuguese(_asked_to_queue(monkeypatch, door=found), "#41")
    assert "#41" in _asked_to_queue(monkeypatch, door=found)
    assert found.said in _asked_to_queue(monkeypatch, language="en", door=found)


def test_a_move_the_cards_door_refused_is_said_with_its_reason_in_the_askers_language(monkeypatch):
    _portuguese(_asked_to_queue(monkeypatch, moves=False), "#41")
    assert "did not take the move" in _asked_to_queue(monkeypatch, language="en", moves=False)


@pytest.mark.parametrize("kind", ["unsaid", "refused", "cannot-rank", "not-placed",
                                  "on-the-card"])
def test_each_reason_of_the_tech_lead_exists_in_every_language(kind):
    from beeverforge.product.techlead_asks import why_not_moved

    said = {lang: why_not_moved(kind, lang, card="41") for lang in ("en", "pt-BR", "pt-PT")}

    assert all(said.values()) and said["en"] != said["pt-BR"], said
    _portuguese(said["pt-PT"], "#41")


def test_a_tech_lead_who_could_not_be_asked_is_said_in_it_too(monkeypatch):
    from beeverforge import actions
    from beeverforge.product import shared_files

    def _down(*_a, **_k):
        raise OSError("the engine did not answer")

    monkeypatch.setattr(actions, "perform", _down)

    told = shared_files.ask_to_queue(language.speaking_in(_project(), "pt-PT"), "41", by=ANA)

    assert not told.ok
    _portuguese(told.why, "Tech Lead")


# ── 5. reasons welded in English ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("broken", ["read", "write", "empty"])
def test_an_instruction_that_was_not_written_says_why_in_it(monkeypatch, broken, tmp_path):
    from beeverforge.adapters.tracker import registry as trackers
    from beeverforge.product import shared_files

    class _Tracker:
        def get_ticket(self, ref):
            if broken == "read":
                raise OSError("the tracker did not answer")
            return SimpleNamespace(id=ref, title="T500", raw="", state="open")

        def update_body(self, ref, body):
            raise OSError("the tracker did not answer")

    monkeypatch.setattr(trackers, "build_tracker", lambda project, **_k: _Tracker())

    def _transition(project, ref, event, *, act, **_k):
        return SimpleNamespace(answer=act(), refused="")

    monkeypatch.setattr("beeverforge.lifecycle.transition", _transition)

    told = shared_files.instruct_card(language.speaking_in(_project(), "pt-PT"), "41",
                                      "" if broken == "empty" else "o prazo", by=ANA)

    assert not told.ok
    _portuguese(told.why)


@pytest.mark.parametrize("where", ["card", "conversation", "forced"])
def test_an_answer_already_given_says_where_in_it(where):
    from beeverforge.product import action_sessions
    from beeverforge.product.voice import tl_answer_said

    item = SimpleNamespace(about={"settled_where": where})

    said = tl_answer_said("already", language="pt-PT",
                          where=action_sessions._where_settled(item, "pt-PT"))

    _portuguese(said)


def test_an_answer_with_no_conversation_to_give_it_in_says_so_in_it(table):  # noqa: F811
    from beeverforge.product import action_sessions

    given = action_sessions.give_answer(language.speaking_in(_project(), "pt-PT"), None,
                                        {"thread": "room:none"}, by=ANA)

    assert not given.ok
    _portuguese(given.detail, "Tech Lead")


# ── the helper itself ──────────────────────────────────────────────────────────────────────────

def test_the_conversations_language_is_what_its_people_write(table):  # noqa: F811
    project = _project()
    assert language.of_the_conversation(project, PRIVATE) == "en", "nothing said: the project's"
    assert language.of_the_conversation(project, "") == "en"
    _said_before(EN)
    _said_before(PT)
    assert language.of_the_conversation(project, PRIVATE) == "pt-PT"
    _said_before("ok")
    assert language.of_the_conversation(project, PRIVATE) == "pt-PT", "a bare word decided"
    _said_before(EN)
    assert language.of_the_conversation(project, PRIVATE) == "en", "a change was not followed"


def test_a_conversation_whose_record_cannot_be_read_speaks_the_projects_language(
        monkeypatch, caplog):
    from beeverforge.observability import query

    def _down(*_a, **_k):
        raise OSError("the store did not answer")

    monkeypatch.setattr(transcript, "recent", _down)
    del query

    assert language.of_the_conversation(_project(), PRIVATE) == "en"
    assert "BEEVERFORGE_PRODUCT_LANGUAGE_UNREAD" in caplog.text


def test_a_project_spoken_to_in_another_language_records_in_its_own():
    held = language.speaking_in(_project(), "pt-PT")

    assert (held.language, language.recorded(held)) == ("pt-PT", "en")
    assert language.speaking_in(held, "en").language == "en"
    assert language.recorded(language.speaking_in(held, "es")) == "en"
    stand_in = SimpleNamespace(name="x", language="en")
    assert language.speaking_in(stand_in, "pt-PT") is stand_in
    assert waiting([]) == []
