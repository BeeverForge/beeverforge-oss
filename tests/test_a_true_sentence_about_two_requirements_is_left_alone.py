"""A reply that says a requirement is accepted is held to the record for THE REQUIREMENT ITS VERB IS
ABOUT, and for no other one the sentence happens to name.

FOUND IN REVIEW. Every requirement a sentence named was held against "accepted". Right after an
acceptance a role names the new requirement and the one it replaces, so a true reply was asked for
again (one more model call) and then rewritten: "REQ-0030 was accepted yesterday and replaces
REQ-0012." became "REQ-0012 is not accepted: the record says it was replaced by REQ-0030.", and
what it said of REQ-0030 was gone.
"""

# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import known
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.test_a_requirement_already_written_is_agreed_by_its_number import _status, _written


class _Corpus:
    def __init__(self, rows):
        self.rows = rows

    def by_number(self, number):
        return self.rows.get(int(number))


def _req(status: str, by: int | None = None):
    return SimpleNamespace(status=status, superseded_by=by)


#: REQ-0030 is accepted and took the place of REQ-0012; REQ-0031 waits for somebody's agreement.
RECORD = {30: _req("accepted"), 12: _req("superseded", 30), 31: _req("proposed")}


def _held(reply: str, language: str = "en"):
    module = SimpleNamespace(context=lambda: SimpleNamespace(corpus=_Corpus(RECORD)))
    return known._a_requirement_said_accepted(module, reply, language)


@pytest.mark.parametrize("reply", [
    "REQ-0030 was accepted yesterday and replaces REQ-0012.",
    "O REQ-0030 foi aceito ontem e substitui o REQ-0012.",
    "REQ-0030 is accepted; REQ-0031 still waits for Ana.",
    "O REQ-0030 está aceito, o REQ-0031 ainda espera pela Ana.",
    "REQ-0030, which replaces REQ-0012, is accepted.",
    "O REQ-0030, que substitui o REQ-0012, está aceito.",
    "REQ-0030 replaces REQ-0012 and is now accepted.",
    "The text that replaced REQ-0012 is accepted: it is REQ-0030.",
    "O texto que substituiu o REQ-0012 está aceito: é o REQ-0030.",
    "REQ-0030 was accepted in place of REQ-0012.",
])
def test_a_true_sentence_that_names_two_requirements_is_left_alone(reply):
    assert _held(reply) is None


@pytest.mark.parametrize("language, reply, wrong, line", [
    ("en", "REQ-0012 is now accepted, recorded as REQ-0030.", 12, "replaced by REQ-0030"),
    ("pt-BR", "O REQ-0012 já está aceite: ficou registado como REQ-0030.", 12,
     "substituído pelo REQ-0030"),
    ("en", "REQ-0030 is accepted and REQ-0031 is accepted too.", 31, "waits for the agreement"),
    ("pt-BR", "O REQ-0030 está aceito, e o REQ-0031 também está aceito.", 31,
     "espera a concordância"),
    ("en", "REQ-0031 is accepted; REQ-0030 still waits for Ana.", 31, "waits for the agreement"),
    ("pt-BR", "O REQ-0031 está aceito, o REQ-0030 ainda espera pela Ana.", 31,
     "espera a concordância"),
    ("en", "REQ-0012 is accepted (it is REQ-0030 from now on).", 12, "replaced by REQ-0030"),
    ("pt-BR", "O REQ-0012 já está aceito — ficou como REQ-0030.", 12, "substituído pelo REQ-0030"),
])
def test_a_sentence_that_names_two_is_corrected_when_the_verbs_own_one_is_not_accepted(
        language, reply, wrong, line):
    found = _held(reply, language)
    assert found is not None, reply
    assert f"REQ-{wrong:04d}" in found.line and line in found.line, found.line
    assert f"it says REQ-{wrong:04d} is accepted" in found.note, found.note
    said = found.out_of(reply)
    assert reply not in said and said.endswith(found.line), said


@pytest.mark.parametrize("language, reply", [
    ("en", "What is now accepted is REQ-0012."),
    ("pt-BR", "Já está aceito o REQ-0012."),
    ("en", "REQ-0012, as you asked, is now accepted."),
    ("pt-BR", "O REQ-0012, como pediste, já está aceito."),
])
def test_a_sentence_that_names_one_requirement_is_about_it_wherever_it_stands(language, reply):
    found = _held(reply, language)
    assert found is not None and "REQ-0012" in found.line, reply


@pytest.mark.parametrize("language, true, false", [
    ("en", "REQ-0030 is accepted.", "REQ-0012 is accepted too."),
    ("pt-BR", "O REQ-0030 está aceito.", "O REQ-0012 também está aceito."),
])
def test_the_true_sentence_beside_a_wrong_one_stays_in_the_reply(language, true, false):
    found = _held(f"{true} {false}", language)
    assert found is not None and "REQ-0012" in found.line
    assert found.out_of(f"{true} {false}") == f"{true}\n\n{found.line}"


def test_the_record_is_not_read_for_a_reply_that_says_nothing_is_accepted():
    def unread():
        raise AssertionError("the record was read for a reply that says no requirement is accepted")

    module = SimpleNamespace(context=unread)
    for reply in ("REQ-0012 replaces nothing.", "Is REQ-0012 accepted?",
                  "REQ-0012 is not accepted yet.", "Aceito o REQ-0012."):
        assert known._a_requirement_said_accepted(module, reply, "en") is None


# ── on a real record, by the door every reply of the role goes through ──────────────────────────

@pytest.mark.parametrize("language, true, wrong", [
    ("en", "REQ-{new:04d} was accepted yesterday and replaces REQ-{old:04d}.",
     "REQ-{old:04d} is now accepted, recorded as REQ-{new:04d}."),
    ("pt-BR", "O REQ-{new:04d} foi aceito ontem e substitui o REQ-{old:04d}.",
     "O REQ-{old:04d} já está aceite: ficou registado como REQ-{new:04d}."),
])
def test_the_reply_of_a_role_right_after_an_acceptance_is_said_as_it_was_written(
        session, language, true, wrong):
    old = _written(session)
    assert session.desk().module(fresh=True).accept(old, actor=ADMIN).ok
    new = _written(session, supersedes=(old,))
    session.desk().module(fresh=True).accept(new, actor=ADMIN)
    assert (_status(session, old), _status(session, new)) == ("superseded", "accepted")

    def held(text: str) -> list:
        return known.against_the_record(
            session.desk().module(fresh=True), SimpleNamespace(text=text, gesture=""), asked="",
            conversation="", language=language)

    assert held(true.format(old=old, new=new)) == []
    [found] = held(wrong.format(old=old, new=new))
    assert f"REQ-{old:04d}" in found.line and f"REQ-{new:04d}" in found.line
