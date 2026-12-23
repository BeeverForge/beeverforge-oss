"""The new text of a requirement nobody has agreed to yet is written into that requirement.

Every text used to be minted under a number of its own: a person who changed their mind twice about
one wish had three requirements, two of them marked as replaced, and cards and conversations naming
each. While nobody has agreed to a requirement nothing stands on its words, so its new text goes
into its own file: the number, who asked, when, the decisions and what a person added stay, and the
commit says what changed. One that was agreed is a promise, and is replaced as before by a new one
that says so.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product import authoring, semaphore, staging, voice
from beeverforge.product.authoring import (
    ALREADY_THERE,
    add_decision_row,
    propose_requirement,
    render_requirement,
    revised_requirement,
    settle_questions,
)
from beeverforge.product.corpus import load_corpus
from beeverforge.product.module import ProductModule
from beeverforge.product.role import Conflict, ProductAnswer, RequirementDraft
from beeverforge.product.template import RequirementTemplate, TemplateField, TemplateSection
from tests import the_git_bed
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_product_authoring import DOCS, _Forge
from tests.the_chat_turn import chat_turn

KEY = staging.key_for(ROOM, ADMIN)
PATH = "requirements/0005-close-pack.md"


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(authoring, "_MERGE_DELAY", 0)
    staging.forget(KEY)
    yield
    staging.forget(KEY)


def _git(*args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout


def _draft(title: str = "Close pack, by client", **more) -> RequirementDraft:
    return RequirementDraft(**{"title": title, "why": "each client signs their own",
                               "must_be_true": ["one pack per client", "it is a PDF"],
                               "supersedes": [5], **more})


# ── 1. the document ─────────────────────────────────────────────────────────────────────────────

TEMPLATE = RequirementTemplate(
    fields=[TemplateField(name="Priority"), TemplateField(name="Owner")],
    sections=[TemplateSection(name="Risks"), TemplateSection(name="Users")])


def _asked(status: str = "proposed", **more) -> str:
    """Requirement 5 as it stands: asked by alice, with a decision that answered a question of it,
    another question open, and a section somebody added by hand."""
    draft = RequirementDraft(**{"title": "Close pack", "why": "finance closes the month",
                                "must_be_true": ["it is a PDF", "it closes"],
                                "out_of_scope": ["the import"], "supersedes": [3],
                                "questions": ["Who signs it?", "Which day?"],
                                "conflicts": [Conflict(requirement=2, kind="narrows",
                                                       explanation="less than 2")],
                                "fields": {"Priority": "high", "Owner": "bea"},
                                "sections": {"Risks": "It may be late.", "Users": "Finance."},
                                **more})
    text = render_requirement(draft, number=5, asked_by="alice", date="2026-11-01",
                              source="a conversation", template=TEMPLATE)
    text, _ = add_decision_row(text, day="2026-11-02", decision="finance signs it", who="alice",
                               language="en")
    text, moved = settle_questions(text, ["Who signs it?"], day="2026-11-02", language="en")
    assert moved
    text = text.replace("- **Status:** proposed", f"- **Status:** {status}")
    return text.rstrip("\n") + "\n\n## Notes\n\nCarla: keep this.\n"


def test_the_draft_writes_its_text_and_everything_else_stays_as_it_was():
    now = revised_requirement(_asked(), _draft(fields={"Priority": "low"},
                                               sections={"Risks": "None left."}),
                              number=5, template=TEMPLATE)

    assert now == """\
# REQ-0005 — Close pack, by client

- **Status:** proposed
- **Asked by:** alice
- **Date:** 2026-11-01
- **Supersedes:** REQ-0003
- **Source:** a conversation
- **Priority:** low
- **Owner:** bea

## Why

each client signs their own

## What must be true

- [ ] one pack per client
- [ ] it is a PDF

## Out of scope

- (nothing stated)

## Affects

- (not stated)

## Risks

None left.

## Answered questions

- Who signs it? — answered on 2026-11-02: see the decision register

## Users

Finance.

## Notes

Carla: keep this.

## Decisions taken during execution

| date | decision | who decided, and where |
|---|---|---|
| 2026-11-02 | finance signs it | alice |
"""


def test_what_the_new_text_asks_and_contradicts_takes_the_place_of_what_the_old_one_did():
    now = revised_requirement(_asked(), _draft(
        questions=["In which currency?"],
        conflicts=[Conflict(requirement=4, kind="contradicts", explanation="not with 4")]),
        number=5, template=TEMPLATE)

    assert "- In which currency?" in now and "Which day?" not in now
    assert "REQ-0004 — not with 4" in now and "less than 2" not in now
    assert now.count("## Open questions") == now.count("## Conflicts raised while drafting") == 1


def test_a_field_the_document_did_not_have_is_added_to_its_head():
    text = _asked().replace("- **Owner:** bea\n", "")

    now = revised_requirement(text, _draft(fields={"Owner": "rui"}), number=5, template=TEMPLATE)

    assert "- **Priority:** high\n- **Owner:** rui\n\n## Why" in now, now


def test_a_document_a_person_stripped_is_given_the_title_and_the_register_it_lacks():
    now = revised_requirement("- **Status:** proposed\n\n## Why\n\nolder\n", _draft(), number=5)

    assert now.startswith("# REQ-0005 — Close pack, by client\n\n- **Status:** proposed\n\n## Why")
    assert now.endswith("## Decisions taken during execution\n\n"
                        "| date | decision | who decided, and where |\n|---|---|---|\n"), now


def test_writing_the_same_text_again_changes_nothing():
    once = revised_requirement(_asked(), _draft(), number=5, template=TEMPLATE)

    assert revised_requirement(once, _draft(), number=5, template=TEMPLATE) == once


# ── 2. the write, on a real repository ──────────────────────────────────────────────────────────

def _repository(bed, tmp_path: Path, files: dict[str, str]) -> Path:
    """`files`, beside requirement 3, which requirement 5 replaced when it was written."""
    gone = render_requirement(RequirementDraft(title="Gone", must_be_true=["x"]), number=3).replace(
        "- **Status:** proposed", "- **Status:** superseded-by 0005")
    src = the_git_bed.a_repository_with_files(
        bed, tmp_path / "docs", {"requirements/0003-gone.md": gone, **files})
    _git("config", "receive.denyCurrentBranch", "ignore", cwd=src)
    return src


def _propose(src: Path, draft: RequirementDraft, **more):
    return propose_requirement(**{"docs_repo": DOCS, "clone_url": str(src), "draft": draft,
                                  "number": 6, "asked_by": "alice", "date": "2026-12-19",
                                  "source": "another conversation", "forge": _Forge(),
                                  "language": "en", **more})


def _landed(src: Path) -> list[str]:
    return _git("show", "--name-only", "--format=", "main", cwd=src).split()


def _now(src: Path):
    _git("reset", "-q", "--hard", "main", cwd=src)
    return load_corpus(src / "requirements")


@pytest.mark.parametrize("draft", [
    _draft(), _draft(supersedes=[], conflicts=[Conflict(requirement=5, kind="duplicates",
                                                        explanation="it is that one")])],
    ids=["named", "a duplicate of it"])
def test_the_new_text_of_a_proposed_requirement_is_written_into_its_own_file(
        git_bed, tmp_path, draft):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})

    result = _propose(src, draft)

    assert result.ok and result.merged and not result.existed, result
    assert (result.number, result.revised) == (5, True)
    assert _landed(src) == [PATH]
    corpus = _now(src)
    one = corpus.by_number(5)
    assert [r.number for r in corpus.requirements] == [3, 5] and corpus.errors == []
    assert (one.title, one.status, one.asked_by, one.date) == (
        "Close pack, by client", "proposed", "alice", "2026-11-01")
    assert one.supersedes == [3] and one.has_decisions and "one pack per client" in one.body
    assert "it is that one" not in one.body, "it says of itself that it duplicates itself"


def test_the_commit_says_what_changed(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked(fields={}, sections={}, conflicts=[])})

    assert _propose(src, _draft(out_of_scope=["the import"])).ok

    said = _git("log", "-1", "--format=%B", "main", cwd=src)
    assert said.strip() == """\
REQ-0005: Close pack, by client

New text of a requirement nobody had agreed to yet, from a conversation with alice. What changed:

- # REQ-0005 — Close pack
+ # REQ-0005 — Close pack, by client
Why:
- finance closes the month
+ each client signs their own
What must be true:
- - [ ] it closes
+ - [ ] one pack per client
Open questions:
- - Which day?

Its number, who asked for it and its decisions stay as they were.
Source: another conversation"""


def test_the_commit_speaks_the_records_language(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})

    assert _propose(src, _draft(), language="pt-BR", source="").ok

    said = _git("log", "-1", "--format=%B", "main", cwd=src)
    assert "de uma conversa com alice. O que mudou:" in said
    assert said.strip().endswith("O número, quem pediu e as decisões ficam como estavam.")


def test_the_same_text_twice_is_found_there_and_not_written_again(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})
    assert _propose(src, _draft()).ok
    before = _git("rev-parse", "main", cwd=src)

    again = _propose(src, _draft())

    assert (again.ok, again.existed, again.merged, again.number, again.revised) == (
        True, True, True, 5, True), again
    assert _git("rev-parse", "main", cwd=src) == before


@pytest.mark.parametrize("status", ["accepted", "observed", "agreed by everybody"])
def test_one_that_was_agreed_or_cannot_be_read_is_replaced_and_never_written_over(
        git_bed, tmp_path, status):
    src = _repository(git_bed, tmp_path, {PATH: _asked(status)})

    result = _propose(src, _draft())

    assert result.ok and (result.number, result.revised) == (6, False), result
    corpus = _now(src)
    assert corpus.by_number(5).superseded_by == 6 and "it closes" in corpus.by_number(5).body
    assert corpus.by_number(6).supersedes == [5] and corpus.by_number(6).asked_by == "alice"
    assert _git("log", "-1", "--format=%B", "main", cwd=src).strip() == (
        "REQ-0006: Close pack, by client\n\nProposed from a product conversation with alice.\n"
        "Source: another conversation")


def test_one_text_in_the_place_of_two_is_a_new_one(git_bed, tmp_path):
    other = render_requirement(RequirementDraft(title="Another", must_be_true=["x"]), number=4)
    src = _repository(git_bed, tmp_path, {PATH: _asked(),
                                          "requirements/0004-another.md": other})

    result = _propose(src, _draft(supersedes=[4, 5]))

    assert result.ok and (result.number, result.revised) == (6, False)
    assert [r.number for r in _now(src).live()] == [6]


def test_one_it_names_that_is_off_the_table_already_does_not_make_it_two(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})

    result = _propose(src, _draft(supersedes=[3, 5]))

    assert result.ok and (result.number, result.revised) == (5, True), result


def test_one_it_names_that_does_not_exist_refuses_the_whole_write(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})
    before = _git("rev-parse", "main", cwd=src)

    assert not _propose(src, _draft(supersedes=[5, 9])).ok
    assert _git("rev-parse", "main", cwd=src) == before


def test_a_file_that_is_not_text_is_never_written_over(git_bed, tmp_path):
    src = _repository(git_bed, tmp_path, {PATH: _asked()})
    (src / PATH).write_bytes(_asked().replace("Carla", "Caf\xe9").encode("latin-1", "replace"))
    _git("commit", "-qam", "saved by an old editor", cwd=src)
    before = _git("rev-parse", "main", cwd=src)

    result = _propose(src, _draft())

    assert not result.ok and "could not mark the old version" in result.detail, result
    assert _git("rev-parse", "main", cwd=src) == before


def test_a_text_of_the_same_title_nobody_named_keeps_its_words(git_bed, tmp_path):
    """It may be another person's request: the draft did not say it is that one."""
    src = _repository(git_bed, tmp_path, {PATH: _asked()})

    result = _propose(src, _draft(title="Close pack", supersedes=[]))

    assert result.ok and (result.number, result.revised) == (6, False)
    old = _now(src).by_number(5)
    assert old.superseded_by == 6 and "it closes" in old.body


@pytest.mark.parametrize("who, number", [("alice", 5), ("<@alice>", 5), ("carla", 6), ("", 6)])
def test_only_the_request_of_the_same_person_is_written_anew(git_bed, tmp_path, who, number):
    """Whoever they are: an administrator's words went into another person's requirement, which
    still said the other had asked for it."""
    src = _repository(git_bed, tmp_path, {PATH: _asked()})

    assert _propose(src, _draft(), asked_by=who).number == number


def test_a_revised_title_is_the_one_two_requirements_are_compared_by(git_bed, tmp_path):
    """Its file keeps the name it was born with. Compared by that name, a later request for the old
    title retired the requirement that no longer has it, and one for the new title did not."""
    src = _repository(git_bed, tmp_path, {PATH: _asked()})
    assert _propose(src, _draft()).ok

    old_title = _propose(src, _draft(title="Close pack", supersedes=[]))

    assert old_title.number == 6
    corpus = _now(src)
    assert [r.number for r in corpus.live()] == [5, 6] and corpus.errors == []
    new_title = _propose(src, _draft(supersedes=[]), number=7)
    assert new_title.number == 7 and _now(src).by_number(5).superseded_by == 7


def test_two_requirements_of_one_title_are_found_whatever_their_files_are_called(tmp_path):
    (tmp_path / "0001-one.md").write_text(render_requirement(_draft(supersedes=[]), number=1))
    (tmp_path / "0002-two.md").write_text(render_requirement(_draft(supersedes=[]), number=2))
    for name in ("0003-bare.md", "0004-as-bare.md"):
        (tmp_path / name).write_text("- **Status:** proposed\n")

    assert [f.code for f in load_corpus(tmp_path).errors] == ["same-promise-twice"]


def test_a_base_that_refuses_the_write_gets_it_as_a_proposal_on_a_branch_of_its_own(
        git_bed, tmp_path, monkeypatch):
    src = _repository(git_bed, tmp_path, {PATH: _asked(title="Close pack, by client")})
    _git("config", "receive.denyCurrentBranch", "refuse", cwd=src)
    came_in_by = "req/0005-close-pack-by-client"
    forge = _Forge(proposed={came_in_by: "https://x/pull/1"})

    result = _propose(src, _draft(), forge=forge)

    assert result.ok and result.merged and (result.number, result.revised) == (5, True), result
    assert result.ref.startswith(f"{came_in_by}-") and result.url != "https://x/pull/1"
    assert _git("show", "--name-only", "--format=", result.ref, cwd=src).split() == [PATH]
    again = _propose(src, _draft(), forge=forge)
    assert (again.ok, again.existed, again.url, again.ref, again.number, again.revised) == (
        True, True, result.url, result.ref, 5, True), again


# ── 3. the product: who, what is said, and two at once ──────────────────────────────────────────

def _proposed(session: Session, title: str = "Close pack", *, by: str = ADMIN, seen=None,
              **more):
    module = session.desk(person=by).module(fresh=True)
    return module.propose(
        ProductAnswer(ok=True, draft=RequirementDraft(**{"title": title, "why": "because",
                                                         "must_be_true": ["it holds"], **more})),
        actor=by, asked_by=by, date="2026-12-18", on_own_behalf=True, seen=seen)


def _corpus(session: Session):
    return session.desk().module(fresh=True).context(refresh=True).corpus


def test_a_person_who_may_not_agree_changes_their_own_request_and_not_anothers(session):
    theirs, anothers = _proposed(session, by=OUTSIDER).number, _proposed(session, "Mine").number

    assert _proposed(session, "Close pack, by client", by=OUTSIDER,
                     supersedes=[theirs]).number == theirs
    beside = _proposed(session, "Mine, changed", by=OUTSIDER, supersedes=[anothers])

    assert not beside.revised and beside.number not in (theirs, anothers)
    assert _corpus(session).by_number(anothers).title == "Mine"


def test_what_the_question_says_before_the_yes_is_what_the_yes_does(session):
    theirs, anothers = _proposed(session, by=OUTSIDER).number, _proposed(session, "Mine").number
    module = session.desk().module(fresh=True)

    def says(*supersedes, of=ADMIN):
        does = module.what_a_yes_does(RequirementDraft(title="x", supersedes=list(supersedes)),
                                      asked_by=of)
        return does.number, [one.number for one in does.replaces]

    assert (says(theirs), says(anothers)) == ((0, [theirs]), (anothers, []))
    assert (says(anothers, of=OUTSIDER), says(theirs, of=f"<@{OUTSIDER}>")) == (
        (0, [anothers]), (theirs, []))
    assert (says(), says(1), says(99)) == ((0, []), (0, [1]), (0, []))
    assert says(theirs, anothers) == (0, [theirs, anothers])
    assert session.desk().module(fresh=True).drop(theirs, actor=ADMIN).ok
    module.context(refresh=True)
    assert says(theirs, anothers) == (anothers, []), "one off the table is not a second one"


def test_a_text_written_anew_meanwhile_is_not_written_over(session):
    """Two people change one proposed requirement: the second yes is told, whatever the two texts
    are called, and no model is asked whether they are the same."""
    number = _proposed(session).number
    seen = semaphore.sequence(session.project)
    assert _proposed(session, "Close pack, by client", supersedes=[number], seen=seen).revised

    late = _proposed(session, "Quite another name", supersedes=[number], seen=seen)

    assert not late.ok and late.refusal == ALREADY_THERE and late.number == number
    assert late.detail == voice.just_revised(number=number, title="Close pack, by client",
                                             language="en")
    assert _corpus(session).by_number(number).title == "Close pack, by client"


def test_two_at_the_same_moment_take_their_turn_and_one_is_told(session):
    number = _proposed(session).number
    seen, results = semaphore.sequence(session.project), []
    both = [threading.Thread(target=lambda name=name: results.append(
        _proposed(session, name, supersedes=[number], seen=seen))) for name in ("One", "Two")]
    for one in both:
        one.start()
    for one in both:
        one.join()

    assert sorted((r.ok, r.number) for r in results) == [(False, number), (True, number)]
    [kept] = [r for r in _corpus(session).requirements if r.number == number]
    assert kept.title in ("One", "Two")


@pytest.mark.parametrize("language, says", [
    ("pt-BR", "O *requisito 5* acabou de ser escrito de novo em outra conversa: *Pack*. Não gravei "
              "o seu texto por cima do que ficou lá."),
    ("en", "*Requirement 5* has just been written anew in another conversation: *Pack*. I did not "
           "write your text over what is there.")])
def test_the_one_who_came_second_reads_what_became_of_their_text(language, says):
    said = voice.just_revised(number=5, title="Pack", language=language)
    assert said.startswith(says) and voice.jargon_in(said) == []


def test_a_question_the_new_text_does_not_ask_waits_for_nobody(session, monkeypatch):
    from beeverforge.product import action_sessions

    settled = []
    monkeypatch.setattr(action_sessions, "settle_requirement",
                        lambda project, number, **k: settled.append((number, k["how"], k["by"])))
    number = _proposed(session, questions=["Which day?"]).number
    _proposed(session, "Close pack, still asked", supersedes=[number], questions=["Which hour?"])
    assert settled == []

    _proposed(session, "Close pack, settled", supersedes=[number])
    _proposed(session, "Another wish")

    assert settled == [(number, "revised", ADMIN)]


@pytest.mark.parametrize("language, says", [
    ("pt-BR", "REQ-0005 tem um texto novo que não pergunta isto, então não precisa mais de "
              "resposta."),
    ("en", "REQ-0005 has a new text that does not ask this, so it needs no answer.")])
def test_the_question_that_is_no_longer_asked_says_why(language, says):
    from beeverforge.product.action_sessions import _say

    assert _say("action.ack.requirement.revised", language, requirement="REQ-0005") == says


# ── 4. the classic role ─────────────────────────────────────────────────────────────────────────

class _Classic(ProductModule):
    """The real module; the role's reply, its draft and the cards it opens are the test's."""

    def __init__(self, project, draft: RequirementDraft):
        super().__init__(project, token="t")
        self.drafted = draft

    def answer(self, question, **_):
        from beeverforge.product.role import read_answer

        return read_answer("Understood.\n[[PEDIDO]]")

    def draft(self, request, **_):
        return ProductAnswer(ok=True, draft=self.drafted)

    def open_cards_for(self, number, **_):
        return []


def _says(session: Session, text: str, draft: RequirementDraft, *, language: str = "en") -> str:
    project = session.project.model_copy(update={"language": language})
    return str(chat_turn(project, text=text, user=ADMIN, thread=ROOM, channel=ROOM,
                         module=_Classic(project, draft)))


@pytest.mark.parametrize("language, asked, yes, before, after", [
    ("pt-BR", "queria um por cliente, por favor", "sim", "Este é um texto novo do *requisito {n}*, que ninguém aceitou ainda: ele "
                     "continua com o mesmo número, as mesmas decisões e quem o pediu.",
     "É o mesmo requisito {n} de antes, agora com este texto: o número, as decisões e quem o pediu "
     "ficaram como estavam."),
    ("en", "one per client, please", "yes", "This is a new text of *requirement {n}*, which nobody has agreed to yet: it "
                  "keeps its number, its decisions and who asked for it.",
     "It is the same requirement {n} as before, now with this text: its number, its decisions and "
     "who asked for it are as they were.")])
def test_the_classic_role_says_it_before_the_yes_and_after_it(
        session, language, asked, yes, before, after):
    number = _proposed(session).number
    draft = _draft(supersedes=[number])

    shown = _says(session, asked, draft, language=language)

    entry = staging.pending_for(KEY, project=session.project)
    assert before.format(n=number) in shown, shown
    assert (entry["revises"], entry["number"]) == (number, number)
    from beeverforge.product.engine import proposal_of

    assert proposal_of(entry, session.project).supersedes == []
    done = _says(session, yes, draft, language=language)
    assert after.format(n=number) in done, done
    assert voice.jargon_in(before) == voice.jargon_in(after) == []
    assert _corpus(session).by_number(number).title == "Close pack, by client"


def test_the_classic_role_says_nothing_of_it_for_a_new_requirement(session):
    draft = _draft(supersedes=[1])           # agreed: it is replaced, as before

    shown = _says(session, "one per client, please", draft)

    entry = staging.pending_for(KEY, project=session.project)
    assert "new text of" not in shown and (entry["revises"], entry["number"]) == (0, 2)
    assert "It is the same requirement" not in _says(session, "yes", draft)
    assert _corpus(session).by_number(1).superseded_by == 2


# ── 5. the session ──────────────────────────────────────────────────────────────────────────────

TERMS = {"title": "Close pack, by client", "why": "each client signs their own",
         "must_be_true": ["one pack per client"]}
CARD = {"title": "The pack: one per client", "objective": "One pack per client.",
        "criteria": [{"must": "the export writes one pack per client", "proof": "test"}]}


@pytest.fixture
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)






def test_its_cards_are_checked_under_the_number_it_keeps(session, monkeypatch):
    from beeverforge.roles import product_tools

    seen = []
    monkeypatch.setattr(product_tools, "checked_cards", lambda project, module, cards, found:
                        seen.append(found.number) or ([], []))
    number = _proposed(session).number
    session.wrote("one per client, please")
    for turn, replaces in (("t1", number), ("t2", 1)):
        session.call(session.desk(turn=turn), "propose_requirement", **TERMS, replaces=replaces,
                     cards=[CARD])

    assert seen == [number, number + 1]


def test_whose_yes_it_takes_is_whoever_asked_for_it(session, monkeypatch):
    """The head keeps who asked. Asked only of the proposal's own author, the yes wrote the new text
    and its agreement was refused a moment later."""
    from beeverforge.roles import door_acts

    project = session.project.model_copy(deep=True)
    project.product.admins = [ADMIN, "rui"]
    module = SimpleNamespace(context=lambda: SimpleNamespace(corpus=SimpleNamespace(
        by_number=lambda n: SimpleNamespace(asked_by="rui") if n == 5 else None)))

    def refused(**entry):
        return door_acts.refused(project, {"act": "proposal", "by": ADMIN, **entry}, ADMIN,
                                 via="api", module=module)

    assert "rui" in refused(revises=True, replaces=5)
    assert refused(revises=False, replaces=5) == refused(revises=True, replaces=9) == ""
