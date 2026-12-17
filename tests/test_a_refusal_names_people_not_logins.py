"""A sentence that sends a person to the approvers or the operators names PEOPLE, never accounts.

SEEN ON A LIVE CHECK: a refusal said "ana, alima or bruno": the logins of the project's
admins list, one person twice (two logins), and a business user reading account names.

THE RULE, held here: one function (`identity.people.as_people`) says the logins a list holds as the
people they are — each login by the display name the people store has, two logins of one person as
one name, a login nobody registered as it is — and every sentence that names approvers or operators
is built from it (`module.approvers_of`, the Tech Lead's operators sentence, the blockers' words).
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.identity import people
from beeverforge.product import module, voice
from beeverforge.techlead import comments


class _Store:
    def __init__(self, *rows):
        self._rows = [people.Person(id=i, display=d) for i, d in rows]

    def people(self):
        return self._rows


STORE = _Store(("login-a", "Rita Rocha"), ("login-b", "Rita Rocha"), ("login-c", "Caio Costa"),
               ("login-d", ""))


def test_two_logins_of_one_person_are_one_name():
    assert people.as_people(["login-a", "login-b"], store=STORE) == ["Rita Rocha"]


def test_each_login_is_its_persons_display_name_in_order():
    assert people.as_people(["login-c", "login-a", "login-b"], store=STORE) == [
        "Caio Costa", "Rita Rocha"]


def test_a_login_nobody_registered_is_kept_as_it_is():
    assert people.as_people(["stranger", "login-c"], store=STORE) == ["stranger", "Caio Costa"]
    assert people.as_people(["login-d"], store=STORE) == ["login-d"]


def test_a_login_is_matched_without_regard_to_case():
    assert people.as_people(["LOGIN-C"], store=STORE) == ["Caio Costa"]


def test_blank_and_missing_lists_name_nobody():
    assert people.as_people([" ", ""], store=STORE) == [] and people.as_people(None) == []


def test_a_store_that_cannot_be_read_gives_the_logins_and_says_so(caplog):
    class Broken:
        def people(self):
            raise OSError("no sink")

    assert people.as_people(["login-a", "login-b"], store=Broken()) == ["login-a", "login-b"]
    assert "BEEVERFORGE_PEOPLE_UNREAD" in caplog.text


@pytest.fixture
def known(monkeypatch):
    monkeypatch.setattr(people, "PeopleStore", lambda *a, **k: STORE)


@pytest.mark.parametrize("language,fragment", [("en", "Rita Rocha or Caio Costa"),
                                               ("pt-BR", "Rita Rocha ou Caio Costa")])
def test_the_approvers_a_refusal_names_are_people(known, language, fragment):
    project = SimpleNamespace(product=SimpleNamespace(admins=["login-a", "login-b", "login-c"]))

    said = voice.hold_not_lifted(ref="7", language=language,
                                 approvers=module.approvers_of(project))

    assert fragment in said and "login-" not in said


def test_the_logins_stay_available_for_deciding_who_is_who():
    project = SimpleNamespace(product=SimpleNamespace(admins=["login-a", "login-b"]))

    assert module.approver_logins(project) == ["login-a", "login-b"]


@pytest.mark.parametrize("language,fragment", [("en", "Rita Rocha"), ("pt-BR", "Rita Rocha")])
def test_the_operators_a_refusal_names_are_people(known, language, fragment):
    project = SimpleNamespace(admins=["login-a", "login-b"])

    said = comments._operators_named(project, language)

    assert fragment in said and said.count("Rita Rocha") == 1 and "login-" not in said
