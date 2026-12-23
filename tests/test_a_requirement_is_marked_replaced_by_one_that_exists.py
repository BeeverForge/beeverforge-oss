"""One requirement is marked as replaced by another that exists already (#1308).

Before #1305 a requirement whose own prose said "superseded by" was skipped when its revision was
recorded: both stayed in force, the corpus check named the pair as an error, and nothing could act
on it. The mark was only ever written at the moment a replacement was proposed, so the person who
asked for it was told nothing more than that the operators had been told.

Now an admin asks for it in a conversation, reads what it does (the open cards of the old one
included) and says yes: the old requirement carries the mark a proposal would have left, with its
text, number, decisions and history as they were, and no other file changes.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product import authoring, confirm, staging, voice
from beeverforge.product.authoring import (
    NOT_FOUND,
    NOT_REFUSED,
    NOT_VALID,
    NOT_WAITING,
    NOT_YOURS,
    add_decision_row,
    render_requirement,
    supersede_requirement,
)
from beeverforge.product.board import forget_board
from beeverforge.product.corpus import load_corpus
from beeverforge.product.module import ProductModule
from beeverforge.product.restated import restates
from beeverforge.product.role import ProductAnswer, RequirementDraft, read_answer
from tests import the_git_bed
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.the_chat_turn import chat_turn

KEY = staging.key_for(ROOM, ADMIN)


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)
    staging.forget(KEY)
    yield
    staging.forget(KEY)


def _git(*args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout


# ── 1. the writer, on a real repository ─────────────────────────────────────────────────────────

def _text(number: int, title: str, *, status: str = "proposed", supersedes=()) -> str:
    text = render_requirement(
        RequirementDraft(title=title, why="finance closes the month", must_be_true=["it closes"],
                         supersedes=list(supersedes)),
        number=number, asked_by="alice", date="2026-12-01")
    text, _ = add_decision_row(text, day="2026-12-02", decision=f"decided of {number}",
                               who="alice", language="en")
    return text.replace("- **Status:** proposed", f"- **Status:** {status}")


OLD, NEW = "requirements/0001-close-pack.md", "requirements/0002-close-pack-revised.md"


def _repository(bed, tmp_path: Path, *, old: str = "proposed", new: str = "proposed",
                third: str = "", **more) -> Path:
    """Requirement 1 in force and requirement 2 saying that it replaces it: the pair the defect
    left. `third` is a third requirement's status, with what it `claims`."""
    files = {OLD: _text(1, "Close pack", status=old, supersedes=more.get("old_claims", ())),
             NEW: _text(2, "Close pack, revised", status=new, supersedes=more.get("claims", (1,)))}
    if third:
        files["requirements/0003-another.md"] = _text(
            3, "Another", status=third, supersedes=more.get("third_claims", ()))
    src = the_git_bed.a_repository_with_files(bed, tmp_path / "docs", files)
    _git("config", "receive.denyCurrentBranch", "ignore", cwd=src)
    return src


def _mark(src: Path, number: int = 1, by: int = 2, *, spoken: str = "en", language: str = "en"):
    return supersede_requirement(docs_repo="acme/docs", clone_url=str(src), number=number, by=by,
                                 asked_by="ana", language=language, spoken=spoken)


def test_a_pair_left_half_replaced_is_repaired_and_only_that_file_changes(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path)
    before = _git("show", f"main:{OLD}", cwd=src)
    assert [f.code for f in load_corpus(src / "requirements").errors] == ["supersede-not-mutual"]

    result = _mark(src)

    assert result.ok and not result.existed and result.ref == OLD, result
    after = _git("show", f"main:{OLD}", cwd=src)
    assert after == before.replace("- **Status:** proposed", "- **Status:** superseded-by 0002")
    assert "decided of 1" in after and "- **Asked by:** alice" in after
    assert _git("show", "--name-only", "--format=", "main", cwd=src).split() == [OLD]
    assert _git("log", "-1", "--format=%s", "main", cwd=src).strip() == (
        "requirement 0001: replaced by 0002, asked by ana")
    _git("reset", "-q", "--hard", "main", cwd=src)
    corpus = load_corpus(src / "requirements")
    assert corpus.errors == [] and corpus.by_number(1).superseded_by == 2
    assert [r.number for r in corpus.live()] == [2]


def test_an_agreed_one_keeps_that_it_was_agreed_and_the_commit_speaks_the_records_language(
        git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, old="accepted")

    assert _mark(src, language="pt-BR").ok

    assert "- **Status:** superseded-by 0002 (was accepted)" in _git("show", f"main:{OLD}", cwd=src)
    assert _git("log", "-1", "--format=%s", "main", cwd=src).strip() == (
        "requisito 0001: substituído pelo 0002, a pedido de ana")


def test_a_bare_superseded_that_names_nobody_is_given_the_one_it_lacks(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, old="superseded")

    assert _mark(src).ok
    assert "- **Status:** superseded-by 0002" in _git("show", f"main:{OLD}", cwd=src)


def test_one_marked_so_already_is_said_and_nothing_is_written(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, old="superseded-by 0002")
    before = _git("rev-parse", "main", cwd=src)

    result = _mark(src, spoken="pt-BR")

    assert result.ok and result.existed and result.ref == Path(OLD).name
    assert result.detail == "o requisito 1 já estava marcado como substituído pelo 2"
    assert _git("rev-parse", "main", cwd=src) == before


#: each refusal: the two numbers, what the repository holds, the word, and what it names, in both
#: languages
REFUSED = {
    "the same number twice": ((1, 1), {}, NOT_VALID,
                              "o requisito 1 não pode ficar no lugar dele mesmo",
                              "requirement 1 cannot take its own place"),
    "the old one does not exist": ((9, 2), {}, NOT_FOUND, "não encontrei o requisito 9",
                                   "I did not find requirement 9"),
    "the newer one does not exist": ((1, 9), {}, NOT_FOUND, "não encontrei o requisito 9",
                                     "I did not find requirement 9"),
    "replaced by another before": ((1, 2), {"old": "superseded-by 0003", "third": "proposed"},
                                   NOT_WAITING, "o requisito 1 já tinha sido substituído pelo 3",
                                   "requirement 1 had already been replaced by 3"),
    "dropped": ((1, 2), {"old": "dropped"}, NOT_WAITING,
                "o requisito 1 foi dado como abandonado", "requirement 1 was dropped"),
    "the newer one is dropped": ((1, 2), {"new": "dropped"}, NOT_WAITING,
                                 "o requisito 2 já saiu da mesa", "requirement 2 is off the table"),
    "the newer one is replaced": ((1, 2), {"new": "superseded-by 0003", "third": "proposed"},
                                  NOT_WAITING, "o requisito 2 já foi substituído pelo 3",
                                  "requirement 2 has itself been replaced by 3"),
    "another says it is the one": ((1, 2), {"third": "proposed", "third_claims": (1,)},
                                   NOT_WAITING, "requisito 3 diz que é ele que fica no lugar do 1",
                                   "requirement 3 says that it takes the place of 1, not 2"),
    "another says it replaces the newer": (
        (1, 2), {"third": "accepted", "third_claims": (2,)}, NOT_WAITING,
        "requisito 3 diz que ele fica no lugar do 2",
        "requirement 3 says that it takes the place of 2"),
    "the wrong way round": ((2, 1), {}, NOT_WAITING, "requisito 2 diz que ele fica no lugar do 1",
                            "requirement 2 says that it takes the place of 1"),
}


@pytest.mark.parametrize("why", sorted(REFUSED))
def test_what_would_leave_two_readings_is_refused_in_the_persons_words(git_bed, tmp_path, why):
    (number, by), holds, word, pt, en = REFUSED[why]
    src = _repository(git_bed, tmp_path, **holds)
    before = _git("rev-parse", "main", cwd=src)

    for spoken, said in (("pt-BR", pt), ("en", en)):
        result = _mark(src, number, by, spoken=spoken)

        assert not result.ok and result.refusal == word, result
        assert said in result.detail, result.detail
        assert "{" not in result.detail and voice.jargon_in(result.detail) == [], result.detail
    assert _git("rev-parse", "main", cwd=src) == before


def test_one_that_claimed_it_and_was_dropped_claims_nothing(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, third="dropped", third_claims=(1, 2))

    assert _mark(src).ok


def test_a_file_that_cannot_be_stamped_is_a_failure_said_and_nothing_is_written(
        git_bed, tmp_path, caplog):
    src = _repository(git_bed, tmp_path, old="proposed")
    (src / OLD).write_text("# REQ-0001 — Close pack\n\nNo line here says where it stands.\n")
    _git("commit", "-qam", "a person rewrote it", cwd=src)
    before = _git("rev-parse", "main", cwd=src)

    result = _mark(src, spoken="pt-BR")

    assert not result.ok and result.refusal == NOT_REFUSED
    assert "não consegui marcar o requisito 1 como substituído" in result.detail
    assert _git("rev-parse", "main", cwd=src) == before
    assert any("BEEVERFORGE_PRODUCT_REPLACE_UNWRITTEN" in r.getMessage() for r in caplog.records)


def test_a_repository_that_refuses_the_write_says_so_in_the_persons_language(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path)
    _git("config", "receive.denyCurrentBranch", "refuse", cwd=src)

    result = _mark(src, spoken="pt-BR")

    assert not result.ok and result.refusal == NOT_REFUSED
    assert "o repositório não aceita registro direto" in result.detail, result.detail


# ── 2. the module: what is read before the yes, and the write ───────────────────────────────────

def _newer(session: Session, title: str = "The seed, better", **more) -> int:
    made = session.desk().module(fresh=True).propose(
        ProductAnswer(ok=True, draft=RequirementDraft(title=title, why="because",
                                                      must_be_true=["it holds"], **more)),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18")
    assert made.ok, made.detail
    return int(made.number)


def _a_card_of(session: Session, number: int, title: str, *, marker: str = "") -> str:
    module = session.desk().module(fresh=True)
    body = (f"## Source\n\nExecutes **REQ-{number:04d}** in `acme/docs` — "
            f"`requirements/0001-seed.md`.\n{marker}")
    ref = module._tracker().create_ticket(title=title, body=body).lstrip("#")   # noqa: SLF001
    forget_board()
    return ref


def _corpus(session: Session):
    return session.desk().module(fresh=True).context(refresh=True).corpus


def test_the_question_is_made_of_what_the_record_and_the_board_hold(session):
    newer = _newer(session)
    card = _a_card_of(session, 1, "Build the seed")
    fault = _a_card_of(session, 1, "The seed broke", marker="\n**Type:** defect\n")
    _a_card_of(session, newer, "Of the other one")
    closed = _a_card_of(session, 1, "Done long ago")
    session.desk().module()._tracker().close_ticket(f"#{closed}", reason="x")   # noqa: SLF001
    forget_board()

    entry, refused = session.desk().module(fresh=True).prepare_supersede(1, newer)

    assert entry.pop("as_read"), "the two texts, which its yes is to"
    assert refused == "" and entry == {
        "number": 1, "in_favour_of": newer, "title": "Seed",
        "by_title": "The seed, better", "was_a_promise": True, "by_is_a_promise": False,
        "open_cards": [f"#{card}"], "open_faults": [f"#{fault}"]}


def test_what_is_refused_is_refused_before_the_question_in_the_language_asked(session):
    module = session.desk().module(fresh=True)

    assert module.prepare_supersede(1, 1, language="pt-BR") == (
        None, "o requisito 1 não pode ficar no lugar dele mesmo, então não mexi em nada. Me diga "
              "os dois números: o que sai e o que fica.")
    module.project = module.project.model_copy(update={"language": "pt-BR"})
    assert module.prepare_supersede(1, 1)[1].startswith("o requisito 1 não pode ficar no lugar")
    assert module.prepare_supersede(1, 1, language="en")[1].startswith("requirement 1 cannot take")


def test_a_board_that_was_not_read_is_not_a_board_with_no_cards(session, monkeypatch):
    newer = _newer(session)
    monkeypatch.setattr(ProductModule, "_read_board", lambda self, **_k: ([], "429"))

    entry, _refused = session.desk().module(fresh=True).prepare_supersede(1, newer)

    assert entry["open_cards"] is None and entry["open_faults"] == []


def test_documents_that_cannot_be_read_are_not_a_requirement_that_does_not_exist(
        session, monkeypatch):
    monkeypatch.setattr(ProductModule, "context", lambda self, **_k: SimpleNamespace(
        available=False, reason="down"))
    module = session.desk().module(fresh=True)

    assert module.prepare_supersede(1, 2, language="pt-BR") == (
        None, voice.unavailable(language="pt-BR"))
    result = module.supersede(1, by=2, actor=ADMIN)
    assert not result.ok and result.refusal == NOT_REFUSED


def test_only_who_may_decide_what_the_product_promises_marks_one(session):
    newer = _newer(session)

    result = session.desk().module(fresh=True).supersede(1, by=newer, actor=OUTSIDER)

    assert not result.ok and result.refusal == NOT_YOURS
    assert _corpus(session).by_number(1).is_promise


def test_what_was_read_before_the_write_is_not_what_is_answered_after_it(session):
    newer = _newer(session)
    module = session.desk().module(fresh=True)
    assert module.context().corpus.by_number(1).is_live

    assert module.supersede(1, by=newer, actor=ADMIN).ok

    assert module.context().corpus.by_number(1).superseded_by == newer


def test_a_write_that_broke_says_that_nothing_changed(session, monkeypatch):
    from beeverforge.product import module as module_

    def broke(**_k):
        raise RuntimeError("fatal: the network went away")

    monkeypatch.setattr(module_, "supersede_requirement", broke)
    result = session.desk().module(fresh=True).supersede(1, by=2, actor=ADMIN)

    assert not result.ok and result.refusal == NOT_REFUSED
    assert result.detail.startswith("I could not mark requirement 1 as replaced just now")


# ── 3. what a person reads ──────────────────────────────────────────────────────────────────────

ENTRY = {"kind": "supersede", "number": 23, "in_favour_of": 24, "title": "Receipts",
         "by_title": "Receipts, by month", "was_a_promise": False, "by_is_a_promise": False,
         "open_cards": [], "open_faults": []}

#: what the entry holds → what the question says, pt and en, and what it does not
SAID = {
    "nobody agreed to it": ({}, ["O 23 não tem nenhum cartão aberto."],
                            ["23 has no open card."], ["acordado", "agreed"]),
    "agreed, and the newer one too": (
        {"was_a_promise": True, "by_is_a_promise": True},
        ["a fábrica defende o 24 no lugar dele"], ["the factory defends 24 in its place"],
        ["nenhum dos dois", "neither"]),
    "agreed, and the newer one is not": (
        {"was_a_promise": True}, ["até alguém aceitar o 24, a fábrica não defende nenhum dos dois"],
        ["until somebody accepts 24, the factory defends neither"], ["no lugar dele"]),
    "cards, the newer agreed": (
        {"open_cards": ["#7", "#9"], "by_is_a_promise": True},
        ["Cartões abertos do 23: #7, #9. Nenhum se fecha. Na próxima hora passam a citar o 24"],
        ["Open cards of 23: #7, #9. None is closed. Within the hour they cite 24"],
        ["Quando o 24", "When 24"]),
    "cards, the newer not agreed": (
        {"open_cards": ["#7"]},
        ["Cartões abertos do 23: #7. Nenhum se fecha nem muda agora. Quando o 24 for aceito"],
        ["Open cards of 23: #7. None is closed or changed now. When 24 is accepted"],
        ["Na próxima hora", "Within the hour"]),
    "the board was not read": (
        {"open_cards": None}, ["Não consegui ler os cartões agora"],
        ["I could not read the cards just now"], ["nenhum cartão aberto", "no open card"]),
    "a fault against it": (
        {"open_faults": ["#8"]}, ["Problemas em aberto sobre o 23, que ficam como estão: #8."],
        ["Open problems about 23, which stay as they are: #8."], []),
}


@pytest.mark.parametrize("what", sorted(SAID))
def test_the_question_says_what_stays_what_stops_and_what_becomes_of_the_cards(what):
    more, pt, en, never = SAID[what]
    for language, says, always, asks in (
            ("pt-BR", pt, "o *requisito 23: Receipts* fica marcado como **substituído** pelo "
                          "*requisito 24: Receipts, by month*", "Confirma?"),
            ("en", en, "*requirement 23: Receipts* is marked as **replaced** by *requirement 24: "
                       "Receipts, by month*", "Confirm?")):
        said = voice.supersede_confirmation({**ENTRY, **more}, language=language)

        assert always in said and said.endswith(f"\n\n{asks}"), said
        assert all(one in said for one in says), said
        assert not [one for one in never if one in said], said
        assert voice.jargon_in(said) == [] and "{" not in said, said


def test_what_was_done_is_said_with_the_roles_name_when_it_has_one():
    assert voice.superseded(number=23, by=24, language="pt-BR", agent_name="Nina") == (
        "Nina: Registrado: o *requisito 23* fica marcado como substituído pelo *requisito 24*. O "
        "texto, as decisões e o histórico dele continuam guardados.")
    assert voice.superseded(number=23, by=24, language="en").startswith(
        "Recorded: *requirement 23* is marked as replaced by *requirement 24*.")


def test_a_button_of_one_never_marks_it_replaced_by_another():
    """The token of what was shown is made of both numbers."""
    tokens = {staging.proposal_token("k", {**ENTRY, "in_favour_of": by}) for by in (24, 25)}
    assert len(tokens) == 2
    for language, act, yes in (("pt-BR", "marcar REQ-0023 como substituído", "sim, REQ-0023"),
                               ("en", "marking REQ-0023 as replaced", "yes, REQ-0023")):
        # the yes it offers is one the reader takes to this act, and to no other requirement
        assert restates(yes, ENTRY) and not restates(yes.replace("23", "24"), ENTRY)
        said = voice.still_waits(ENTRY, language=language, takes=lambda one: restates(one, ENTRY))
        assert act in said and yes in said, said


# ── 4. the yes ──────────────────────────────────────────────────────────────────────────────────

class _Module:
    def __init__(self, result):
        self.result, self.asked = result, []

    def supersede(self, number, *, by, actor):
        self.asked.append((number, by, actor))
        return self.result


def _performed(result):
    project = SimpleNamespace(name="p", language="en", product=SimpleNamespace(agent_name="Nina"))
    module = _Module(result)
    said = confirm._EXECUTORS["supersede"](project, dict(ENTRY), module=module, user=ADMIN,  # noqa: SLF001
                                           lang="en")
    assert module.asked == [(23, 24, ADMIN)]
    return said, confirm._performed_row(ENTRY, said)                                # noqa: SLF001


def test_the_yes_marks_it_and_the_record_of_it_names_the_requirement():
    said, row = _performed(authoring.WriteResult(ok=True, ref="r"))

    assert said.startswith("Nina: Recorded: *requirement 23* is marked as replaced")
    assert (row["card"], row["written"], row["unchanged"]) == ("REQ-0023", True, False)


def test_a_yes_to_what_is_so_already_is_recorded_as_nothing_written():
    said, row = _performed(authoring.WriteResult(ok=True, existed=True, detail="it was already"))

    assert said == "it was already" and (row["written"], row["unchanged"]) == (False, True)


def test_a_yes_the_record_refuses_says_why():
    said, row = _performed(authoring.WriteResult(ok=False, refusal=NOT_WAITING, detail="no, why"))

    assert isinstance(said, confirm.Refused) and said == "no, why" and not row["written"]


# ── 5. the session ──────────────────────────────────────────────────────────────────────────────



def test_a_sessions_refusal_is_given_before_anything_is_shown(session):
    session.wrote("REQ-0001 was replaced by REQ-0009")
    desk = session.desk(turn="t1")

    text, refused = session.call(desk, "mark_replaced", number=1, by=9)

    assert refused and "nothing was written: I did not find requirement 9" in text, text






# ── 6. the classic role ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("marker, captured", [
    ("[[DESCARTE: REQ-0001; em favor de REQ-0002]]", {"number": "0001", "in_favour_of": "0002"}),
    ("[[DESCARTE: 1; em favor do 2]]", {"number": "1", "in_favour_of": "2"}),
    ("[[DESCARTE: REQ-1; in favor of REQ-2]]", {"number": "1", "in_favour_of": "2"}),
    ("[[DESCARTE: REQ-1; in favour of REQ-2; it says it better]]",
     {"number": "1", "in_favour_of": "2"}),
    ("[[DESCARTE: REQ-1; em favor de algo mais simples]]",
     {"number": "1", "reason": "em favor de algo mais simples"}),
    ("[[DESCARTE: REQ-1]]", {"number": "1"}),
])
def test_the_marker_that_names_another_never_gives_the_first_up(marker, captured):
    answer = read_answer(f"Certo.\n{marker}")

    assert answer.gesture == "drop" and answer.gesture_args == captured, answer.gesture_args
    assert answer.text == "Certo."


class _Classic(ProductModule):
    """The real module; the role's words are the test's."""

    def __init__(self, project, says: str):
        super().__init__(project, token="t")
        self.says = says

    def answer(self, question, **_):
        return read_answer(self.says)


def _asked(session: Session, says: str, *, person: str = ADMIN, project=None) -> str:
    project = project or session.project
    return str(chat_turn(project, text="the newer one took its place", user=person, thread=ROOM,
                         channel=ROOM, module=_Classic(project, says)))


def test_the_classic_role_puts_it_in_front_of_the_person_and_their_yes_does_it(session):
    newer = _newer(session)

    said = _asked(session, f"It is the newer one.\n[[DESCARTE: REQ-0001; em favor de REQ-{newer}]]")

    entry = staging.pending_for(KEY, project=session.project)
    assert said.startswith("It is the newer one.\n\n") and "is marked as **replaced** by" in said
    assert "[[" not in said
    assert (entry["kind"], entry["number"], entry["in_favour_of"]) == ("supersede", 1, newer)
    assert entry["asked_by"] == ADMIN and entry["channel"] == ROOM
    assert _corpus(session).by_number(1).is_live, "nobody had said yes"
    done = str(chat_turn(session.project, text="yes", user=ADMIN, thread=ROOM, channel=ROOM,
                         module=_Classic(session.project, "nothing")))
    assert "is marked as replaced by" in done, done
    assert _corpus(session).by_number(1).superseded_by == newer


def test_the_classic_role_says_what_is_refused_and_stages_nothing(session):
    said = _asked(session, "Marked, as you asked.\n[[DESCARTE: REQ-0001; em favor de REQ-0009]]")

    assert "I did not find requirement 9" in said, said
    assert staging.pending_for(KEY, project=session.project) is None


@pytest.mark.parametrize("person, told", [(OUTSIDER, True), (ADMIN, False)])
def test_somebody_whose_yes_does_not_count_reads_whose_does(session, person, told):
    newer = _newer(session)
    project = session.project.model_copy(deep=True)
    project.product.accept_on_behalf = True

    said = _asked(session, f"Ok.\n[[DESCARTE: REQ-0001; em favor de REQ-{newer}]]",
                  person=person, project=project)

    assert "is marked as **replaced**" in said, said
    assert (voice.admins_must_confirm(ADMIN, "decision", language="en") in said) is told, said


def test_the_classic_role_is_told_when_the_marker_names_another():
    from beeverforge.product import acts

    assert "[[DESCARTE: REQ-NNNN; em favor de REQ-MMMM]]" in acts.procedure("drop")
    assert "`; em favor de REQ-M`" in acts.grammar("facts")


# ── 7. the platform's own record of it ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, says", [
    ("pt-BR", "REQ-0023 foi substituído por outro, então isto não precisa mais de resposta."),
    ("en", "REQ-0023 was replaced by another, so this no longer needs an answer.")])
def test_a_question_about_the_one_replaced_needs_no_answer_any_more(language, says):
    from beeverforge.product.action_sessions import _say

    assert _say("action.ack.requirement.replaced", language, requirement="REQ-0023") == says


@pytest.mark.parametrize("language, says", [("pt-BR", "REQ-0023 ficou marcado como substituído."),
                                            ("en", "REQ-0023 was marked as replaced.")])
def test_the_line_beside_a_sessions_reply(language, says):
    from beeverforge.roles.door_says import did
    from beeverforge.roles.tool import Act

    assert did(Act("supersede", "REQ-0023", True, "x"), language) == says


def test_a_yes_that_goes_on_is_to_the_one_it_names():
    from beeverforge.product.restated import restates

    assert restates("yes, REQ-0023", ENTRY) and not restates("yes, start REQ-0023", ENTRY)


def test_a_yes_to_what_takes_something_away_is_plain_or_names_it_whole():
    """A bare number could be a card, so it never confirms marking a requirement replaced."""
    from beeverforge.product.restated import restates

    assert not restates("yes, 23", ENTRY) and not restates("yes, the 23", ENTRY)
    assert restates("yes", ENTRY)
