"""What a person read before their yes is what their yes does, to the text of a requirement and to
the cards that stand on it.

The new text of a requirement nobody has agreed to keeps its number. Four things followed that
nobody had read: the cards of the text before it were built from that text; the request of one
person was written over with another's words, under the first one's name; a yes that was waiting
agreed to a text its person never saw; and the write decided again whether it revised or replaced.

Played on the real module, a git repository and the local board, through the whole turn. Every
reply of the role is the test's.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.contracts.ticket import EARLIER_TEXT
from beeverforge.orchestrator.machine import spec_verdict
from beeverforge.product import authoring, new_text, semaphore, staging, voice
from beeverforge.product.module import ProductModule
from beeverforge.product.role import Conflict, IssueDraft, ProductAnswer, RequirementDraft
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, a_session, git_bed  # noqa: F401
from tests.the_chat_turn import chat_turn

OTHER = "rui"
HERS, HIS = "room-ana", "room-rui"
FIRST, SECOND = "one pack for everybody", "one pack per client"


@pytest.fixture
def session(tmp_path, monkeypatch, git_bed):
    from beeverforge.product.board import forget_board

    monkeypatch.setattr(authoring, "_MERGE_DELAY", 0)
    staging._PENDING.clear()
    made = a_session(tmp_path, monkeypatch, git_bed, admins=(ADMIN, OTHER))
    monkeypatch.setattr(ProductModule, "_vetter", lambda self, *a, **k: (lambda d: (d, "")))
    _writes(monkeypatch, _front(FIRST))
    yield made
    staging._PENDING.clear()
    forget_board()


def _front(criterion: str, title: str = "Write the pack", **more) -> IssueDraft:
    return IssueDraft(**{"title": title, "objective": f"The pack: {criterion}.",
                         "acceptance_criteria": [criterion], "proves_with": ["test"],
                         "depends_on": [], **more})


def _writes(monkeypatch, *fronts, seen: list | None = None, fails: str = "") -> None:
    """What the writer of the cards answers from here on."""
    def issues_for(*, requirement=None, carrying=None, earlier=None, **_):
        if seen is not None:
            seen.append(([t.number for t in carrying or ()], [t.number for t in earlier or ()]))
        if fails:
            return ProductAnswer(ok=False, error=fails)
        return ProductAnswer(ok=True, issues=[
            f.model_copy(update={"cites": requirement.number}) for f in fronts])

    monkeypatch.setattr(ProductModule, "_role",
                        lambda self, **_: SimpleNamespace(issues_for=issues_for))


class _Classic(ProductModule):
    """The real module; what the role says, and the draft it writes, are the test's."""

    def __init__(self, project, draft, act: str = "[[PEDIDO]]"):
        super().__init__(project, token="t")
        self.drafted, self.act = draft, act

    def answer(self, question, **_):
        from beeverforge.product.role import read_answer

        return read_answer(f"Understood.\n{self.act}")

    def draft(self, request, **_):
        return ProductAnswer(ok=True, draft=self.drafted)


def _draft(must: str, title: str = "Close pack", **more) -> RequirementDraft:
    return RequirementDraft(**{"title": title, "why": "finance closes the month",
                               "must_be_true": [must], **more})


def _says(session: Session, text: str, draft: RequirementDraft, *, user: str = ADMIN,
          thread: str = HERS, language: str = "en", act: str = "[[PEDIDO]]") -> str:
    project = session.project.model_copy(update={"language": language})
    return str(chat_turn(project, text=text, user=user, thread=thread, channel=thread,
                         module=_Classic(project, draft, act)))


def _waiting(session: Session, user: str = ADMIN, thread: str = HERS) -> dict | None:
    return staging.pending_for(staging.key_for(thread, user), project=session.project)


def _module(session: Session, person: str = ADMIN) -> ProductModule:
    return session.desk(person=person).module(fresh=True)


def _proposed(session: Session, must: str = FIRST, title: str = "Close pack", *, by: str = ADMIN,
              **more) -> int:
    done = _module(session, by).propose(
        ProductAnswer(ok=True, draft=_draft(must, title, **more)), actor=by, asked_by=by,
        date="2026-12-18", on_own_behalf=True)
    assert done.ok, done
    return done.number


def _one(session: Session, number: int):
    return _module(session).context(refresh=True).corpus.by_number(number)


def _numbers(session: Session) -> list[int]:
    return [r.number for r in _module(session).context(refresh=True).corpus.requirements]


def _with_its_card(session: Session, **more) -> tuple[int, str]:
    """Ana's requirement as her first yes left it, and the card that yes opened from its text."""
    number = _proposed(session, **more)
    [card] = _module(session).open_cards_for(number, actor=ADMIN)
    assert card.ok and not card.existed, card
    return number, card.ref.lstrip("#")


def _card(session: Session, ref: str):
    return _module(session)._tracker().get_ticket(ref)


def _criteria(session: Session, ref: str) -> list[str]:
    return [c.text for c in _card(session, ref).acceptance_criteria]


def _said_on(session: Session, ref: str) -> list[str]:
    return [c.body for c in _module(session)._tracker().comments(ref) or []]


def _starts(session: Session, monkeypatch, ref: str, *, job: bool | None = True) -> None:
    """The factory takes card `ref` up: a job holds it, or none does, or the engine does not say."""
    from beeverforge.product.board import forget_board
    from beeverforge.runtime import card_state

    assert _module(session)._board().set_column(issue=ref, issue_url="", name="In progress")
    forget_board()
    rows = [{"project": "acme", "issue": ref, "status": "running", "state": "implementing"}]
    monkeypatch.setattr(card_state, "running_jobs",
                        lambda: None if job is None else rows if job else [])
    monkeypatch.setattr(card_state, "read_now", lambda project, jobs: jobs)


def _lent(session: Session, ref: str) -> str:
    """The text of its requirement a builder of `ref` is handed as the authority."""
    from beeverforge.runtime import product_material

    material = product_material.lend(session.project, _card(session, ref), for_a_run=False)
    product_material.give_back(material)
    return material.requirement_text


def _by_hand(session: Session, number: int, was: str, now: str) -> None:
    """The document of `number` changed in its repository by somebody who uses no conversation."""
    from beeverforge.product.board import forget_board

    module = _module(session)
    work = session.root / f"by-hand-{now[:8].strip()}"
    url = module._clone_url(session.project.product.docs_repo)
    subprocess.run(["git", "clone", "-q", "--no-local", url, str(work)], check=True)
    [file] = (work / "requirements").glob(f"{number:04d}-*.md")
    text = file.read_text()
    assert was in text, text
    file.write_text(text.replace(was, now))
    for args in (["commit", "-qam", "by hand"], ["push", "-q", "origin", "HEAD"]):
        subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    forget_board()


# ── 1. the cards of the text of before ──────────────────────────────────────────────────────────

def test_a_card_not_started_is_written_again_from_the_text_agreed_last(session, monkeypatch):
    """One person, no race: her first yes opened the card, she changes her mind, she agrees."""
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client", already_on_board=ref))
    theirs = _draft(SECOND, "Close pack, by client", supersedes=[number])

    shown = _says(session, "one per client", theirs)

    assert (f"Card #{ref} was written from the text of before and has not started: it starts only "
            f"after it is written again from this one.") in shown, shown
    done = _says(session, "yes", theirs)
    assert f"Card #{ref} was written again from this text." in done, done
    assert "still asks for what the text of before asked" not in done, done
    card = _card(session, ref)
    assert (card.title, card.objective) == ("Write a pack per client", f"The pack: {SECOND}.")
    assert _criteria(session, ref) == [SECOND] and card.earlier_text is None
    assert spec_verdict(card) == "", "it can start"
    [said] = [c for c in _said_on(session, ref) if "I wrote this card again" in c]
    assert "> **Write the pack**" in said and f"> - [ ] {FIRST}" in said, said
    _says(session, "yes", theirs)
    assert _one(session, number).is_promise
    assert SECOND in _lent(session, ref) and FIRST not in _lent(session, ref)
    assert [t.number for t in session.board()] == [ref], "no second card beside it"


def test_a_card_nobody_wrote_again_does_not_start(session, monkeypatch):
    """The writer of the cards fails after the text was written: the card is stopped all the same,
    and points at the text that stands."""
    number, ref = _with_its_card(session)
    _writes(monkeypatch, fails="the model did not answer")
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)

    done = _says(session, "yes", theirs)

    assert (f"Card #{ref} still asks for what the text of before asked, so it does not "
            f"start.") in done, done
    card = _card(session, ref)
    assert card.earlier_text == f"REQ-{number:04d}" and _criteria(session, ref) == [FIRST]
    assert SECOND in _lent(session, ref) and FIRST not in _lent(session, ref)
    assert "written from an earlier text of REQ-0002" in spec_verdict(card)
    from beeverforge.product import contract, readiness

    [problem] = readiness.readiness(card)
    assert problem.kind == readiness.EARLIER_TEXT and readiness.stops_the_start(problem)
    [missing] = contract.validate(card, contract.Reach()).missing
    assert (missing.who, missing.kind) == (contract.PRODUCT_OWNER, readiness.EARLIER_TEXT)
    assert contract.sentence([missing], "pt-BR") == (
        "Não pode começar ainda: o que ele pede vem de um texto anterior do REQ-0002, que foi "
        "escrito de novo depois: precisa ser escrito de novo a partir do texto atual.")
    assert [c for c in _said_on(session, ref) if "It does not start until it is written again" in c]
    assert new_text.behind(_module(session)) == [], "nothing is left to the hourly repair"


def test_it_is_not_offered_for_the_queue_and_the_role_reads_why(session, monkeypatch):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, fails="no answer")
    module = _module(session)
    assert module._readiness(session.board()).ready == [ref]
    _proposed(session, SECOND, supersedes=[number])

    found = _module(session)._readiness(session.board())

    assert (found.ready, found.needs_refinement) == ([], [ref])
    from beeverforge.runtime import startable

    for language, says in (("en", "it was written from an earlier text of REQ-0002, and waits to "
                                  "be written again"),
                           ("pt-BR", "foi escrito a partir de um texto anterior do REQ-0002, e "
                                     "espera ser escrito de novo")):
        why = startable.of(session.project, session.board(), [ref], language=language)[ref]
        assert [w.said for w in why.whys if w.kind == startable.VAGUE] == [says]


def test_a_front_under_the_title_of_the_card_is_written_over_it_and_a_new_one_is_a_new_card(
        session, monkeypatch):
    number, ref = _with_its_card(session)
    seen: list = []
    _writes(monkeypatch, _front(SECOND), _front("the pack is sent", "Send the pack"), seen=seen)
    _proposed(session, SECOND, supersedes=[number])

    first, new = _module(session).open_cards_for(number, actor=ADMIN)

    assert seen == [([], [ref])], "told apart from the cards that carry the requirement"
    assert (first.ref.lstrip("#"), first.rewritten, first.existed) == (ref, True, False)
    assert new.ok and not new.rewritten and new.ref.lstrip("#") != ref
    assert _criteria(session, ref) == [SECOND]
    again = _module(session).open_cards_for(number, actor=ADMIN)
    assert all(r.existed and not r.rewritten for r in again), "once"


def test_a_card_the_new_text_has_no_work_for_stays_stopped_and_is_said(session, monkeypatch):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client"))
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)

    done = _says(session, "yes", theirs)

    assert f"Card #{ref} still asks for what the text of before asked" in done, done
    assert "Tell me whether to close it or, once you have agreed, to align it" in done
    assert _card(session, ref).earlier_text
    assert [_criteria(session, t.number) for t in session.board()] == [[FIRST], [SECOND]]


def test_two_fronts_that_name_one_card_are_two_cards(session, monkeypatch):
    """The second would have been said to be carried by a card that asks nothing of it."""
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, "Write it", already_on_board=ref),
            _front("the pack is sent", "Send it", already_on_board=ref))
    _proposed(session, SECOND, supersedes=[number])

    one, two = _module(session).open_cards_for(number, actor=ADMIN)

    assert one.rewritten and not two.rewritten and not two.existed and two.ref != one.ref


@pytest.mark.parametrize("read", [True, False], ids=["the board says so", "the board is unread"])
def test_a_card_is_not_written_again_to_wait_for_one_that_waits_for_it(
        session, monkeypatch, read):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front("the pack is sent", "Send the pack", depends_on=[f"#{ref}"]))
    [later] = _module(session).open_cards_for(number, actor=ADMIN)
    assert later.ok, later
    _proposed(session, SECOND, supersedes=[number])
    _writes(monkeypatch, _front(SECOND, already_on_board=ref, depends_on=[later.ref]))
    module, whole = _module(session), ProductModule._read_board
    if not read:
        reads = iter([whole(module, whole=True)])
        monkeypatch.setattr(ProductModule, "_read_board",
                            lambda self, **k: next(reads, ([], "the board is down")))
        monkeypatch.setattr("beeverforge.product.module._Fence.before", lambda self, draft: None)

    [done] = module.open_cards_for(number, actor=ADMIN)

    assert not done.ok and done.refusal == ("not_valid" if read else ""), done
    assert done.because and _criteria(session, ref) == [FIRST] and _card(session, ref).earlier_text


def test_a_card_a_person_checks_is_asked_about_again_when_it_is_written_again(
        session, monkeypatch):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, proves_with=["manual-verify"]))
    _proposed(session, SECOND, supersedes=[number])

    [again] = _module(session).open_cards_for(number, actor=ADMIN)

    assert again.rewritten and again.manual_verify == [SECOND]


@pytest.mark.parametrize("language, asked, says", [
    ("en", "one per client, please",
     "Card #{ref} is already being built from the text of before. I do not touch it: it delivers "
     "what that text asked, and what is new here needs another card."),
    ("pt-BR", "queria um por cliente, por favor",
     "O cartão #{ref} já está sendo construído a partir do texto de antes. Não mexo nele: ele "
     "entrega o que aquele texto pedia, e o que é novo aqui precisa de outro cartão.")])
def test_a_card_being_built_is_never_changed_and_the_person_reads_which(
        session, monkeypatch, language, asked, says):
    number, ref = _with_its_card(session)
    _starts(session, monkeypatch, ref)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client"))
    before = _card(session, ref).raw
    theirs = _draft(SECOND, supersedes=[number])

    shown = _says(session, asked, theirs, language=language)
    _says(session, "yes" if language == "en" else "sim", theirs, language=language)

    assert says.format(ref=ref) in shown, shown
    assert _card(session, ref).raw == before and _said_on(session, ref) == []
    assert SECOND in _one(session, number).body
    assert new_text.behind(_module(session)) == [], "nor by the hourly repair"


@pytest.mark.parametrize("job, stands", [(True, "going"), (None, "going"), (False, "waiting")],
                         ids=["a job holds it", "the engine does not say", "no job is behind it"])
def test_a_column_does_not_say_that_a_card_is_being_built(session, monkeypatch, job, stands):
    number, ref = _with_its_card(session)
    _starts(session, monkeypatch, ref, job=job)

    cards = new_text.cards_of(_module(session), number)

    assert [t.number for t in getattr(cards, stands)] == [ref]


def test_a_delivered_card_is_said_as_that(session, monkeypatch):
    number, ref = _with_its_card(session)
    _module(session)._tracker().close_ticket(ref, "delivered")
    theirs = _draft(SECOND, supersedes=[number])

    shown = _says(session, "one per client", theirs)

    assert f"Card #{ref} was delivered from the text of before and stays as it is" in shown, shown


def test_a_card_that_started_before_the_yes_stops_the_write_and_is_shown(session, monkeypatch):
    """It was read as one that is written again: by the yes it is being built."""
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client"))
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)
    _starts(session, monkeypatch, ref)

    done = _says(session, "yes", theirs)

    assert done.count(f"I wrote nothing: what exists has changed since I showed you this. Card "
                      f"#{ref} has started to be built. This is what your yes does now:") == 1, done
    assert f"Card #{ref} is already being built" in done
    assert FIRST in _one(session, number).body
    _says(session, "yes", theirs)
    assert SECOND in _one(session, number).body, "and the next yes does what was read now"


def test_a_board_that_cannot_be_read_is_said_and_then_nothing_is_written(session, monkeypatch):
    number, ref = _with_its_card(session)
    theirs = _draft(SECOND, supersedes=[number])
    real = ProductModule._read_board
    with monkeypatch.context() as down:
        down.setattr(ProductModule, "_read_board", lambda self, **k: ([], "the board is down"))
        shown = _says(session, "one per client", theirs)
        done = _says(session, "yes", theirs)
    assert ProductModule._read_board is real

    assert "I could not read its cards just now, so I cannot say which were written" in shown, shown
    assert f"I wrote nothing: I could not read the cards of requirement {number} to see" in done
    assert FIRST in _one(session, number).body and _card(session, ref).earlier_text is None
    _says(session, "yes", theirs)
    assert SECOND in _one(session, number).body, "the yes was not lost"


# ── 2. a card stopped by it is let go by whoever writes it again ────────────────────────────────

def _stopped(session: Session, monkeypatch) -> tuple[int, str]:
    number, ref = _with_its_card(session)
    _proposed(session, SECOND, supersedes=[number])
    assert _card(session, ref).earlier_text
    return number, ref


def test_aligning_it_writes_what_it_is_for_and_its_criteria(session, monkeypatch):
    number, ref = _stopped(session, monkeypatch)
    assert _module(session).accept(number, actor=ADMIN).ok
    asked: list[str] = []
    monkeypatch.setattr(ProductModule, "_role", lambda self, **_: SimpleNamespace(
        ask_json=lambda *, prompt, **_k: asked.append(prompt) or {
            "criteria": [SECOND], "objective": "Each client has a pack."}))

    done = _module(session).align_card(ref, requirement=number, actor=ADMIN)

    card = _card(session, ref)
    assert done.ok and card.earlier_text is None and spec_verdict(card) == ""
    assert (card.objective, _criteria(session, ref)) == ("Each client has a pack.", [SECOND])
    assert card.acceptance_criteria[0].verified_by in (None, ""), "no proof of another criterion"
    assert 'Add `"objective": str`' in asked[0]
    assert _module(session).align_card(ref, requirement=number, actor=ADMIN).ok
    assert 'Add `"objective": str`' not in asked[1], "a card of this very text keeps its own"


@pytest.mark.parametrize("parts, free", [
    ({"objective": "Each client has a pack."}, False),
    ({"criteria": [{"must": SECOND, "proof": "test"}]}, True),
    ({"criteria": [{"must": FIRST, "proof": "test"}]}, True)],
    ids=["its objective alone", "its criteria", "the same criteria, said again"])
def test_a_correction_that_gives_its_criteria_lets_it_go(session, monkeypatch, parts, free):
    _number, ref = _stopped(session, monkeypatch)

    assert _module(session).correct_card(ref, actor=ADMIN, parts=parts).ok

    assert (_card(session, ref).earlier_text is None) is free


def test_a_correction_of_how_the_work_is_split_lets_it_go(session, monkeypatch):
    _number, ref = _stopped(session, monkeypatch)

    assert _module(session).correct_split(ref, actor=ADMIN, criteria=[SECOND]).ok

    assert _card(session, ref).earlier_text is None and _criteria(session, ref) == [SECOND]


# ── 3. what the act left behind ─────────────────────────────────────────────────────────────────

def test_the_hourly_repair_stops_what_the_act_did_not(session, monkeypatch):
    """The worker died between the text and its card."""
    number, ref = _with_its_card(session)
    with monkeypatch.context() as dies:
        dies.setattr(new_text, "hold", lambda module, n: ([], []))
        _proposed(session, SECOND, supersedes=[number])
    assert _card(session, ref).earlier_text is None and FIRST in _lent(session, ref)
    from beeverforge.runtime.temporal import activities as acts

    assert acts._hold_the_cards_of_an_earlier_text(session.project) == "held:1 refused:0"

    assert _card(session, ref).earlier_text and SECOND in _lent(session, ref)
    assert acts._hold_the_cards_of_an_earlier_text(session.project) == "held:0 refused:0"
    assert len(_said_on(session, ref)) == 1


def test_a_tracker_that_refuses_is_said_and_taken_by_the_next_round(session, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker

    number, ref = _with_its_card(session)
    _writes(monkeypatch, fails="no answer")
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)

    def refuses(self, *_a, **_k):
        raise OSError("read only")

    with monkeypatch.context() as down:
        down.setattr(LocalTracker, "update_body_over", refuses)
        done = _says(session, "yes", theirs)
        assert new_text.hold_the_behind(_module(session)) == ([], [f"#{ref}"])

    assert (f"I could not mark card #{ref}, which still asks for what the text of before asked. I "
            f"try again within the hour") in done, done
    assert new_text.hold_the_behind(_module(session)) == ([f"#{ref}"], [])


def test_a_text_that_reached_the_base_later_stops_its_card_then(session, monkeypatch):
    number, ref = _with_its_card(session)
    _by_hand(session, number, f"- [ ] {FIRST}", f"- [ ] {SECOND}")

    assert [(c.number, r.number) for c, r in new_text.behind(_module(session))] == [(ref, number)]


@pytest.mark.parametrize("change", ["agreed", "decided", "a question answered", "a note beside"])
def test_what_is_no_other_text_stops_no_card(session, change):
    number, ref = _with_its_card(session)
    if change == "agreed":
        assert _module(session).accept(number, actor=ADMIN).ok
    elif change == "decided":
        assert _module(session).record_decision(number, decision="it is a PDF", actor=ADMIN).ok
    elif change == "a question answered":
        _by_hand(session, number, "## Decisions taken", "## Answered questions\n\n- Who? — "
                                                        "answered\n\n## Decisions taken")
    else:
        _by_hand(session, number, "- **Date:** 2026-12-18", "- **Date:** 2026-12-17")

    assert new_text.behind(_module(session)) == []


def test_a_card_written_from_a_text_that_was_agreed_is_not_this_repairs(session):
    number = _proposed(session)
    assert _module(session).accept(number, actor=ADMIN).ok
    [card] = _module(session).break_down(number, actor=ADMIN, asked_for=True)
    assert card.ok
    _by_hand(session, number, f"- [ ] {FIRST}", f"- [ ] {SECOND}")

    assert new_text.behind(_module(session)) == []


def test_a_fault_is_not_a_card_of_the_text(session, monkeypatch):
    """It restores what the requirement promises, and its own words say what is broken."""
    number, ref = _with_its_card(session)
    done = _module(session).file_defect(restated="it fails", reported_by=ADMIN, violates=number)
    assert done.ok

    cards = new_text.cards_of(_module(session), number)

    assert [t.number for t in cards.waiting] == [ref]
    _by_hand(session, number, f"- [ ] {FIRST}", f"- [ ] {SECOND}")
    assert [c.number for c, _r in new_text.behind(_module(session))] == [ref]


def test_a_new_text_never_lands_under_a_decision_about_the_one_before(session):
    """The base refused the push once, the review request stayed open, and the requirement as it
    was got agreed to: the hourly sweep put the new text under that agreement."""
    class Forge:
        merged: list = []

        def list_branches(self, repo, prefix=""):
            return ["req/0002-close-pack-0a1b2c3d", "req/0005-another", "req/0006-of-6-0a1b2c3d"]

        def pr_for_head(self, *, head, repo):
            return f"https://x/{head}"

    forge, landed = Forge(), []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(authoring, "_pr_state", lambda *a: "open")
        patch.setattr(authoring, "_already_proposed", lambda f, r, b: f"https://x/{b}")
        patch.setattr(authoring, "outside_requirements", lambda *a: "")
        patch.setattr(authoring, "_merge_and_confirm",
                      lambda f, **k: landed.append(k["pr"]) or True)
        patch.setattr(authoring, "_delete_landed_branch", lambda *a: None)
        authoring.land_open_proposals(docs_repo="x/docs", forge=forge, settled=frozenset({2, 5}))

    assert landed == ["https://x/req/0005-another", "https://x/req/0006-of-6-0a1b2c3d"]


def test_the_round_says_which_requirements_somebody_decided_about(session, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    _proposed(session)
    given: dict = {}
    monkeypatch.setattr(authoring, "land_open_proposals", lambda **k: given.update(k) or [])

    acts._land_product_proposals(session.project)

    assert given["settled"] == frozenset({1}), "the one agreed to, and not the one proposed"


# ── 4. somebody else's request ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, asked, yes, says", [
    ("en", "I would like a pack at the end of the month", "yes",
     "It takes the place of *requirement {n}: Close pack*, which rui asked for and nobody has "
     "agreed to yet. With your yes that one is no longer in force, and this one is your request, "
     "under a number of its own."),
    ("pt-BR", "queria um pacote no fim do mês", "sim",
     "Ele fica no lugar do *requisito {n}: Close pack*, que rui pediu e ninguém aceitou ainda. Com "
     "o seu sim, aquele deixa de valer, e este fica como pedido seu, com um número próprio.")])
def test_asking_for_what_somebody_asked_for_never_writes_over_their_request(
        session, language, asked, yes, says):
    """The drafter reports a request already made as a `duplicates` conflict."""
    number = _proposed(session, by=OTHER)
    hers = _draft("a pack for my clients", "Pack for the month's close", conflicts=[Conflict(
        requirement=number, kind="duplicates", explanation="this was asked for already")])

    shown = _says(session, asked, hers, language=language)

    assert says.format(n=number) in shown, shown
    _says(session, yes, hers, language=language)
    his, new = _one(session, number), _one(session, number + 1)
    assert (his.asked_by, his.title, his.superseded_by) == (OTHER, "Close pack", number + 1)
    assert FIRST in his.body and "a pack for my clients" not in his.body
    assert (new.asked_by, new.status) == (ADMIN, "proposed")


def test_one_of_her_own_that_was_agreed_is_said_before_it_goes_out_of_force(session):
    shown = _says(session, "another seed", _draft("it grows", "Seed, by client", supersedes=[1]))

    assert ("It takes the place of *requirement 1: Seed*, which was agreed to. With your yes that "
            "one is no longer in force.\n") in shown, shown


def test_a_request_nobody_is_recorded_as_asking_for_is_replaced(session):
    number = _proposed(session, by=OTHER)
    _by_hand(session, number, "- **Asked by:** rui", "- **Asked by:** unrecorded")

    assert _proposed(session, SECOND, supersedes=[number]) == number + 1








# ── 5. a yes agrees to the text its person read ─────────────────────────────────────────────────

def _asked_to_agree(session: Session) -> int:
    """Rui wrote a requirement and was asked to agree to it, two hours ago or a minute."""
    his = _draft(FIRST)
    _says(session, "one pack please", his, user=OTHER, thread=HIS)
    _says(session, "yes", his, user=OTHER, thread=HIS)
    asked = _says(session, "that is what I want", his, user=OTHER, thread=HIS,
                  act="[[ACORDO: REQ-2]]")
    entry = _waiting(session, OTHER, HIS)
    assert entry and entry["kind"] == "accept", asked
    return entry["number"]


def test_a_yes_to_another_text_agrees_to_nothing_and_the_text_is_shown(session):
    number = _asked_to_agree(session)
    rule = "no pack at all, as https://acme.example/docs/rules.md says"
    again = _draft(rule, "Quite another pack", supersedes=[number], out_of_scope=["the import"])
    _says(session, "change it, no pack", again, user=OTHER, thread="room-elsewhere")
    _says(session, "yes", again, user=OTHER, thread="room-elsewhere")
    assert _one(session, number).title == "Quite another pack"
    assert _module(session).record_decision(number, decision="Ana | Rui sign it", actor=ADMIN).ok

    done = _says(session, "yes", _draft(FIRST), user=OTHER, thread=HIS)

    assert not _one(session, number).is_promise
    assert done.startswith(
        f"I did not record your yes: the text of requirement {number} has changed since I asked "
        f"you. It now says:\n\n*Quite another pack*\n\nfinance closes the month\n\n• {rule}"
        f"\n\nLeft out of it:\n• the import\n\nDecisions recorded in it:\n• Ana | Rui sign "
        f"it\n\nDo you agree to this text?"), done
    _says(session, "yes", _draft(FIRST), user=OTHER, thread=HIS)
    assert _one(session, number).is_promise, "the next yes is to the text just shown"


def test_the_second_yes_asked_right_after_the_first_is_to_the_text_just_written(
        session, monkeypatch):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, already_on_board=ref))
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)
    _says(session, "yes", theirs)
    entry = _waiting(session)
    assert entry["kind"] == "accept" and entry["as_read"] == authoring.text_digest(
        _one(session, number).body)
    _by_hand(session, number, f"- [ ] {SECOND}", "- [ ] no pack at all")

    done = _says(session, "yes", theirs)

    assert "• no pack at all" in done and not _one(session, number).is_promise


def test_two_agreements_to_two_texts_are_two_buttons(session):
    """A button shown for the first text did the second's when only the number told them apart."""
    tokens = set()
    for text in ("a", "a", "b"):
        tokens.add(staging.proposal_token("k", {"kind": "accept", "number": 2, "as_read": text}))
    assert len(tokens) == 2
    assert staging.proposal_token("k", {"kind": "accept", "number": 2}) == staging.proposal_token(
        "k", {"kind": "accept", "number": 2, "as_read": ""}), "one staged by the version before"


def test_an_agreement_staged_by_the_version_before_is_given_as_it_was(session):
    number = _proposed(session)
    key = staging.key_for(HERS, ADMIN)
    staging.remember(key, {"kind": "accept", "number": number, "channel": HERS,
                           "asked_by": ADMIN}, lang="en", project=session.project, person=ADMIN)
    _by_hand(session, number, f"- [ ] {FIRST}", f"- [ ] {SECOND}")

    _confirms(session, key)

    assert _one(session, number).is_promise


def _confirms(session: Session, key: str, *, user: str = ADMIN, draft=None, project=None) -> str:
    from beeverforge.product.confirm import confirm

    project = project or session.project
    entry = staging.pending_for(key, project=project)
    return str(confirm(project, key=key, entry=entry, user=user, lang="en",
                       module=_Classic(project, draft)))


def test_a_requirement_is_taken_back_only_as_it_was_read(session):
    """Read as one nobody agreed to; agreed to by the time of the yes."""
    number = _proposed(session)
    asked = _says(session, "we do not need it", _draft(FIRST), act="[[DESCARTE: REQ-2]]")
    entry = _waiting(session)
    assert entry["kind"] == "drop" and not entry["was_a_promise"], asked
    assert _module(session).accept(number, actor=ADMIN).ok

    done = _says(session, "yes", _draft(FIRST))

    assert _one(session, number).is_promise
    assert "It was agreed to. Do you still want it taken out of force?" in done, done
    assert _waiting(session)["was_a_promise"] is True
    _says(session, "yes", _draft(FIRST))
    assert _one(session, number).status == "dropped"


def test_one_that_changed_and_nobody_agreed_to_is_asked_about_as_that(session):
    number = _proposed(session)
    _says(session, "we do not need it", _draft(FIRST), act="[[DESCARTE: REQ-2]]")
    _by_hand(session, number, f"- [ ] {FIRST}", f"- [ ] {SECOND}")

    done = _says(session, "yes", _draft(FIRST))

    assert done.endswith(f"• {SECOND}\n\nDo you still want it taken out of force?"), done


def test_one_is_marked_replaced_only_as_both_were_read(session):
    old, new = _proposed(session), _proposed(session, SECOND, "Pack by client")
    module = _module(session)
    entry, refused = module.prepare_supersede(old, new, language="en")
    assert not refused
    key = staging.key_for(HERS, ADMIN)
    staging.remember(key, {"kind": "supersede", **entry, "channel": HERS, "asked_by": ADMIN},
                     lang="en", project=session.project, person=ADMIN)
    _by_hand(session, new, f"- [ ] {SECOND}", "- [ ] no pack at all")

    done = _confirms(session, key)

    assert _one(session, old).is_live and "what exists has changed" in done, done
    assert voice.supersede_confirmation(entry, language="en") in done
    _confirms(session, key)
    assert _one(session, old).superseded_by == new


def test_one_that_can_no_longer_be_marked_is_refused_with_nothing_left_to_ask(
        session, monkeypatch):
    old, new = _proposed(session), _proposed(session, SECOND, "Pack by client")
    entry, _refused = _module(session).prepare_supersede(old, new, language="en")
    key = staging.key_for(HERS, ADMIN)
    staging.remember(key, {"kind": "supersede", **entry, "channel": HERS, "asked_by": ADMIN},
                     lang="en", project=session.project, person=ADMIN)
    _by_hand(session, new, f"- [ ] {SECOND}", "- [ ] no pack at all")
    monkeypatch.setattr(ProductModule, "prepare_supersede",
                        lambda self, *a, **k: (None, "The newer one is gone."))

    done = _confirms(session, key)

    assert _one(session, old).is_live and done == "The newer one is gone."
    assert staging.pending_for(key, project=session.project) is None






# ── 6. what was read decides whether it revises or replaces ─────────────────────────────────────

def test_one_agreed_to_meanwhile_is_not_put_out_of_force(session):
    """"It keeps its number", she read; the requirement was agreed to before her yes."""
    number = _proposed(session)
    theirs = _draft(SECOND, "Close pack, by client", supersedes=[number])
    shown = _says(session, "one per client", theirs)
    assert "nobody has agreed to yet: it keeps its number" in shown, shown
    assert _module(session).accept(number, actor=ADMIN).ok

    done = _says(session, "yes", theirs)

    assert _one(session, number).is_promise and _numbers(session) == [1, number]
    assert f"Requirement {number} was agreed to. This is what your yes does now:" in done, done
    assert f"It takes the place of *requirement {number}: Close pack*, which was agreed to" in done
    _says(session, "yes", theirs)
    assert _one(session, number).superseded_by == number + 1, "read now, and done"


def test_one_of_somebody_elses_agreed_to_meanwhile_is_not_either(session):
    number = _proposed(session, by=OTHER)
    hers = _draft(SECOND, "Pack by client", supersedes=[number])
    _says(session, "one per client", hers)
    assert _module(session, OTHER).accept(number, actor=OTHER).ok

    done = _says(session, "yes", hers)

    assert _one(session, number).is_promise and _numbers(session) == [1, number], done
    assert f"Requirement {number} was agreed to." in done
    assert "which rui asked for and was agreed to." in done


@pytest.mark.parametrize("what, says", [
    ("dropped", "Requirement 2 is no longer in force."),
    ("changed", "Requirement 2 has another text."),
    ("a twin", "Requirement 3, with the same title, was written.")])
def test_whatever_else_changed_is_said_and_shown_again(session, what, says):
    number = _proposed(session)
    theirs = _draft(SECOND, "Pack by client", supersedes=[number])
    _says(session, "one per client", theirs)
    if what == "dropped":
        assert _module(session).drop(number, actor=ADMIN).ok
    elif what == "changed":
        _by_hand(session, number, f"- [ ] {FIRST}", "- [ ] no pack at all")
    else:
        _module(session).propose(ProductAnswer(ok=True, draft=_draft("x", "Pack by client")),
                                 actor=OTHER, asked_by=OTHER, seen=None)
    before = _numbers(session)

    entry = _waiting(session)
    entry["seq"] = semaphore.sequence(session.project)      # …past the check of what was saved
    done = _says(session, "yes", theirs)

    assert says in done and _numbers(session) == before, done
    again = _waiting(session)
    assert again["kind"] == "draft" and again["as_read"] != entry["as_read"]


def test_a_draft_staged_by_the_version_before_does_what_it_was_shown_to_do(session):
    """It was shown as a new requirement, so it is one."""
    number = _proposed(session)
    theirs = _draft(SECOND, "Close pack, by client", supersedes=[number])
    key = staging.key_for(HERS, ADMIN)
    staging.remember(key, {"answer": ProductAnswer(ok=True, draft=theirs), "asked_by": ADMIN,
                           "date": "", "source": "", "kind": "draft", "channel": HERS,
                           "seq": None, "number": number + 1}, lang="en",
                     project=session.project, person=ADMIN)

    _confirms(session, key, draft=theirs)

    assert _one(session, number).superseded_by == number + 1
    assert FIRST in _one(session, number).body and SECOND in _one(session, number + 1).body


def test_an_admins_yes_to_an_outsiders_draft_writes_over_nobody(session):
    project = session.project.model_copy(deep=True)
    project.product.accept_on_behalf = True
    number = _proposed(session, by=OTHER)
    theirs = _draft(SECOND, "Close pack, by client", supersedes=[number])
    shown = str(chat_turn(project, text="one per client", user=OUTSIDER, thread=ROOM, channel=ROOM,
                          module=_Classic(project, theirs)))
    assert "which rui asked for" in shown, shown

    _confirms(session, staging.key_for(ROOM, OUTSIDER), draft=theirs, project=project)

    assert FIRST in _one(session, number).body and _one(session, number).asked_by == OTHER
    assert _one(session, number + 1).asked_by == OUTSIDER


def test_what_it_touches_is_said_every_time_the_draft_is_shown(session):
    number = _proposed(session)
    theirs = _draft(SECOND, "Close pack, by client", supersedes=[number])
    _says(session, "one per client", theirs)
    says = "This is a new text of *requirement 2*, which nobody has agreed to yet"

    assert says in _says(session, "show it", theirs)
    from beeverforge.product.engine import _offer_again, proposal_of

    entry = _waiting(session)
    assert says in str(_offer_again(session.project, staging.key_for(HERS, ADMIN), entry, "expired",
                                    user=ADMIN, lang="en"))
    assert proposal_of(entry, session.project).supersedes == []
    _says(session, "another seed", _draft("it grows", "Seed", supersedes=[]), thread="room-3")
    other = _waiting(session, thread="room-3")
    assert proposal_of(other, session.project).supersedes == []




def test_a_sessions_card_under_the_same_title_is_written_over_the_one_of_before(
        session, monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    number, ref = _with_its_card(session)
    session.wrote("one per client, please")
    desk = session.desk(turn="t1")
    text, refused = session.call(
        desk, "propose_requirement", title="Close pack, by client", why="each signs",
        must_be_true=[SECOND], replaces=number, cards=[
            {"title": "Write the pack", "objective": "One pack per client.",
             "criteria": [{"must": SECOND, "proof": "test"}]}])
    assert not refused, text

    _after, did = session.yes(desk)

    assert did["outcome"] == "done" and [t.number for t in session.board()] == [ref], did
    assert _criteria(session, ref) == [SECOND] and _card(session, ref).earlier_text is None


def test_a_card_let_go_meanwhile_is_not_written_over(session, monkeypatch):
    """Somebody corrected it after the board was read: their words stay."""
    number, ref = _stopped(session, monkeypatch)
    held = session.board()
    assert _module(session).correct_card(ref, actor=ADMIN, parts={
        "criteria": [{"must": "their own words", "proof": "test"}]}).ok
    monkeypatch.setattr(new_text, "earlier_of", lambda cards: held)

    [found] = _module(session).open_cards_for(number, actor=ADMIN)

    assert found.existed and not found.rewritten and _criteria(session, ref) == ["their own words"]




# ── 7. the mark on a card ───────────────────────────────────────────────────────────────────────

SOURCE = ("## Source\n\nExecutes **REQ-0002** in `x/docs` — `requirements/0002-a.md` @ "
          "`aaaaaaaaaaaa`.\n\nIts change belongs to `x/web`.")


@pytest.mark.parametrize("head", ["", "---\nrequester: \"ana\"\nproves_with: [\"test\"]\n---\n\n"])
def test_a_card_is_marked_and_let_go_with_every_other_word_as_it_was(head):
    body = f"{head}## Objective\n\nA --- dash.\n\n{SOURCE}"

    held = new_text.held(body, number=2, path="requirements/0002-a.md", commit="b" * 40)

    assert new_text.is_held(held) and not new_text.is_held(body)
    assert f"{EARLIER_TEXT}: \"REQ-0002\"\n" in held
    assert "`requirements/0002-a.md` @ `bbbbbbbbbbbb`" in held and "belongs to `x/web`" in held
    assert new_text.held(held, number=2, path="requirements/0002-a.md", commit="b" * 40) == held
    assert new_text.lifted(held).lstrip("\n") == body.replace("a" * 12, "b" * 12)
    assert new_text.lifted(body) == body


def test_no_word_of_it_is_jargon():
    for language in ("en", "pt-BR"):
        kinds = ("waiting", "going", "delivered", "unread", "again", "left", "unheld")
        every = [voice.earlier_cards(k, c, language=language) for k in kinds
                 for c in (["3"], ["3", "4"])]
        every += [voice.changed_since(k, number=2, cards=["3"], language=language)
                  for k in ("agreed", "gone", "another", "written", "started", "board")]
        every += [voice.it_replaces(number=2, title="t", agreed=a, asked_by=w, language=language)
                  for a in (True, False) for w in ("", "rui")]
        every += [voice.asked_by_another(number=2, who="rui", language=language),
                  voice.show_it_again(language), voice.now_it_does(language=language)]
        assert [s for s in every if voice.jargon_in(s) or "{" in s] == []
    assert voice.earlier_cards("left", ["3", "4"], language="pt-BR").startswith(
        "Os cartões #3 e #4 ainda pedem o que o texto de antes pedia, então nenhum deles começa.")
