"""A login nobody registered by invitation is still said as a person, once, when an operator named it.

SEEN ON A LIVE CHECK: a refusal read "ask Ana Example, aexample or gexample": two logins of one
person shown as two names, and a bare login where a name belongs. The names came only from the
people store (people registered by invitation); the accounts people use on the tracker have no row
there, and the platform keeps no display name of a tracker account anywhere else (a tracker names
its commenters in its own answers and nothing stores them).

THE RULE, held here: an operator says what a login is called (`people_name <login> <display>`, a
row of the people store like the others); `as_people` says a login by that name first, else by its
registered person's, else as it is — never a name nobody gave — and logins with the same name are
one name.
"""

from __future__ import annotations

import asyncio

import pytest

from beeverforge import actions
from beeverforge.identity import people
from beeverforge.observability.query import StoreUnreadable

_REAL = people.PeopleStore


class _Rows:
    """Both kinds of row of the people store, in memory."""

    def __init__(self, *registered):
        self.registered = [people.Person(id=i, display=d) for i, d in registered]
        self.named: list[dict] = []
        self.durable = True

    def store(self) -> people.PeopleStore:
        s = _REAL(read=lambda: [], write=self._write, read_names=lambda: list(self.named))
        s.people = lambda: list(self.registered)       # type: ignore[method-assign]
        return s

    def _write(self, event: str, extra: dict, *, expires_at=None, kind=people.KIND) -> bool:
        if not self.durable:
            return False
        assert (event, kind, expires_at) == ("named", people.NAME_KIND, None), (
            "a name is a permanent row of a kind of its own")
        self.named.append({"extra": {"event": event, **extra}})
        return True


def test_a_login_with_no_row_is_said_by_the_name_an_operator_gave_it():
    rows = _Rows(("rexample", "Ana Example"))
    s = rows.store()
    assert s.name("gexample", "Bruno Example", by="admin") == ""

    assert people.as_people(["rexample", "gexample"], store=s) == ["Ana Example", "Bruno Example"]


def test_two_logins_of_one_person_are_one_name():
    rows = _Rows(("rexample", "Ana Example"))
    s = rows.store()
    assert s.name("aexample", "Ana Example", by="admin") == ""

    assert people.as_people(["rexample", "aexample"], store=s) == ["Ana Example"]
    assert people.as_people(["aexample", "rexample", "gexample"], store=s) == [
        "Ana Example", "gexample"], "a login nobody can name is said as it is"


def test_the_name_an_operator_gave_beats_the_one_a_registration_has():
    rows = _Rows(("gexample", "gexample"))
    s = rows.store()
    s.name("GExample", "Bruno Example", by="admin")

    assert people.as_people(["gexample"], store=s) == ["Bruno Example"]


def test_the_last_name_given_is_the_one():
    rows = _Rows()
    s = rows.store()
    s.name("gexample", "B. Example", by="admin")
    s.name("gexample", "Bruno Example", by="admin")

    assert people.as_people(["gexample"], store=s) == ["Bruno Example"]


def test_a_name_needs_a_login_a_display_and_who_gave_it():
    s = _Rows().store()

    assert s.name("", "Ana Example", by="admin") and s.name("two words", "Ana", by="admin")
    assert s.name("aexample", "  ", by="admin") and s.name("aexample", "Ana", by="")


def test_a_name_nothing_kept_is_not_said_to_be_kept():
    rows = _Rows()
    rows.durable = False

    assert "not recorded" in rows.store().name("aexample", "Ana Example", by="admin")


def test_names_that_cannot_be_read_leave_the_registered_names_and_say_so(caplog):
    rows = _Rows(("aexample", "Ana Example"))

    def broken():
        raise OSError("no sink")

    s = people.PeopleStore(read=lambda: [], write=lambda *a, **k: True, read_names=broken)
    s.people = lambda: list(rows.registered)           # type: ignore[method-assign]

    assert people.as_people(["aexample", "gexample"], store=s) == ["Ana Example", "gexample"]
    assert "BEEVERFORGE_PEOPLE_NAMES_UNREAD" in caplog.text


# ── the row ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def row(monkeypatch):
    rows = _Rows()
    monkeypatch.setattr(people, "sink_is_durable", lambda: "")
    monkeypatch.setattr(people, "PeopleStore", lambda *a, **k: rows.store())
    return rows


def _name(by, **params):
    return asyncio.run(actions.perform("people_name", by=by, **params))


def test_an_admin_names_a_login_through_the_row(row):
    out = _name(actions.Actor(id="admin", via="panel", admin=True),
                person="aexample", display="Ana Example")

    assert out.ok, out.message
    assert people.as_people(["aexample"], store=row.store()) == ["Ana Example"]
    assert row.named[0]["extra"]["by"] == "admin"


def test_who_is_not_an_admin_is_refused_by_name(row):
    out = _name(actions.Actor(id="leo", via="panel", admin=False),
                person="aexample", display="Ana Example")

    assert out.code == actions.DENIED and row.named == []


def test_a_sink_that_keeps_nothing_is_said_before_anything_is_written(row, monkeypatch):
    monkeypatch.setattr(people, "sink_is_durable", lambda: "the sink keeps nothing")
    out = _name(actions.Actor(id="admin", via="panel", admin=True),
                person="aexample", display="Ana Example")

    assert not out.ok and "keeps nothing" in out.message and row.named == []


def test_the_store_that_cannot_be_read_is_unavailable(monkeypatch):
    monkeypatch.setattr(people, "sink_is_durable", lambda: "")

    class Broken:
        def name(self, *a, **k):
            raise StoreUnreadable("no sink")

    monkeypatch.setattr(people, "PeopleStore", lambda *a, **k: Broken())
    out = _name(actions.Actor(id="admin", via="panel", admin=True),
                person="aexample", display="Ana Example")

    assert out.code == actions.UNAVAILABLE


def test_a_name_is_a_permanent_row_of_a_kind_that_never_crowds_the_accounts(monkeypatch):
    """The accounts are the oldest rows of the `person` kind and fill its read window first, so a
    name is a kind of its own; and a name does not lapse."""
    seen = []

    class Sink:
        def record(self, rec):
            seen.append(rec)
            return True

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink", Sink)

    assert _REAL().name("aexample", "Ana Example", by="admin") == ""

    [rec] = seen
    assert rec.kind == people.NAME_KIND != people.KIND and not rec.expires_at
    assert rec.extra["id"] == "aexample" and rec.extra["display"] == "Ana Example"
