"""An identity provider may ask the signed-in person to prove it again (#1230, part 1 of #42).

`step_up(subject, *, within, proof="")` is optional on the port. The local row checks the password
against the people store; the OIDC row requires an `auth_time` within the window, and asks the
issuer with `max_age`. Nothing calls it yet. Its answer is always a result, never an exception and
never a guess: failure is `refused` with a reason.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import parse_qs, urlparse

import pytest
from test_sso_is_a_row_the_core_ships import CLIENT, DROP, Issuer, provider

from beeverforge.identity import oidc, people
from beeverforge.identity.base import (
    EXPIRED,
    REFUSED,
    SATISFIED,
    StepUp,
    Subject,
    ask_step_up,
)
from beeverforge.identity.local import LocalIdentity

PASSWORD = "correct horse battery"
WINDOW = 300


class Clock:
    def __init__(self, now: int = 1_000_000) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(clock):
    """The REAL people store, over an in-memory row list: invite, register — nothing stubbed."""
    rows: list[dict] = []
    def write(event, extra, **_):
        rows.append({"role": event, "extra": {"event": event, **extra}})
        return True

    s = people.PeopleStore(read=lambda: list(rows), write=write, now=clock, read_names=lambda: [])
    return s


def _registered(store) -> Subject:
    made = store.invite("ana@acme.example", display="Ana", by="operator")
    assert not isinstance(made, str), made
    token, _ = made
    person = store.register(token=token, display="Ana", password=PASSWORD)
    assert not isinstance(person, str), person
    return Subject(id=person.id, display=person.display, via="local")


# ── the hook is optional ─────────────────────────────────────────────────────────────────────

def test_a_provider_without_step_up_still_works_and_the_hook_is_absent():
    class Plain:
        def identify(self, *, credential, via=""):
            return Subject(id="x", via="plain")

    p = Plain()
    assert p.identify(credential="t").id == "x"
    assert ask_step_up(p, Subject(id="x", via="plain"), within=WINDOW) is None


def test_a_hook_that_answers_anything_but_a_step_up_is_refused_never_taken_for_absent():
    """A hook that returns `None` must not read as "this provider has no hook": slice 2 treats
    absent as "cannot step up", and a broken provider would then pass for one without the hook."""
    class Broken:
        def __init__(self, answer) -> None:
            self.answer = answer

        def identify(self, *, credential, via=""):
            return None

        def step_up(self, subject, *, within, proof=""):
            return self.answer

    for answer in (None, True, False, "satisfied", {"status": SATISFIED}, (SATISFIED,), 1, object()):
        got = ask_step_up(Broken(answer), Subject(id="x", via="broken"), within=WINDOW)
        assert got is not None, answer
        assert got.status == REFUSED and got.reason, answer
        assert type(answer).__name__ in got.reason, answer
        assert not got.holds(0) and got.within == WINDOW, answer


def test_a_hook_that_raises_is_refused_with_the_exception_named_never_approved():
    """The provider's failure reaches `ask_step_up` as an exception (review of #1230, finding 2):
    the answer is `refused`, the reason names the exception type, and nothing escapes."""
    class Raising:
        def __init__(self, exc: Exception) -> None:
            self.exc = exc

        def identify(self, *, credential, via=""):
            return None

        def step_up(self, subject, *, within, proof=""):
            raise self.exc

    for exc in (RuntimeError("down"), KeyError("who"), TimeoutError()):
        got = ask_step_up(Raising(exc), Subject(id="x", via="raising"), within=WINDOW,
                          proof=PASSWORD)
        assert got is not None and got.status == REFUSED, exc
        assert type(exc).__name__ in got.reason, exc
        assert PASSWORD not in got.reason and not got.holds(0), exc


def test_a_hook_written_without_proof_is_refused_never_raised():
    """A hook to the bare `step_up(subject, *, within)` cannot take the credential: it fails
    closed, a refusal naming the TypeError."""
    class NoProof:
        def step_up(self, subject, *, within):
            return StepUp(SATISFIED, "", 0, within)

    got = ask_step_up(NoProof(), Subject(id="x", via="np"), within=WINDOW)
    assert got is not None and got.status == REFUSED and "TypeError" in got.reason


# ── local ────────────────────────────────────────────────────────────────────────────────────

def test_local_a_correct_password_is_satisfied(store, clock):
    who = _registered(store)
    got = LocalIdentity(env={}, store=store, now=clock).step_up(who, within=WINDOW, proof=PASSWORD)
    assert got.status == SATISFIED and got.at == clock.now and got.holds(clock.now)


def test_local_a_wrong_or_missing_password_is_refused_with_a_reason(store, clock):
    who = _registered(store)
    local = LocalIdentity(env={}, store=store, now=clock)
    for proof in ("nope", ""):
        got = local.step_up(who, within=WINDOW, proof=proof)
        assert got.status == REFUSED and got.reason and not got.holds(clock.now)


def test_local_an_unknown_person_is_refused_like_a_wrong_password(store, clock):
    _registered(store)
    got = LocalIdentity(env={}, store=store, now=clock).step_up(
        Subject(id="ghost@acme.example", via="local"), within=WINDOW, proof=PASSWORD)
    assert got.status == REFUSED


def test_local_a_satisfied_step_up_older_than_the_window_is_expired(store, clock):
    who = _registered(store)
    got = LocalIdentity(env={}, store=store, now=clock).step_up(who, within=WINDOW, proof=PASSWORD)
    assert got.holds(clock.now + WINDOW)
    later = got.at_time(clock.now + WINDOW + 1)
    assert later.status == EXPIRED and later.reason and not later.holds(clock.now + WINDOW + 1)


def test_a_providers_own_answer_held_past_its_window_reads_as_expired(store, clock, issuer):
    """The providers answer `satisfied` with the moment of proof; `StepUp.at_time` is how a
    holder of that answer judges it later. Both rows, through the port."""
    who = _registered(store)
    local = ask_step_up(LocalIdentity(env={}, store=store, now=clock), who, within=WINDOW,
                        proof=PASSWORD)
    assert local is not None and local.status == SATISFIED
    assert local.at_time(clock.now + WINDOW) is local
    assert local.at_time(clock.now + WINDOW + 1).status == EXPIRED

    sso = provider(issuer)
    now = int(time.time())
    sso._now = lambda: now
    tok = issuer.token(iat=now, exp=now + 3600, auth_time=now - 30)
    got = ask_step_up(sso, Subject(id="ana@acme.example", via="oidc"), within=WINDOW, proof=tok)
    assert got is not None and got.status == SATISFIED
    later = got.at_time(now - 30 + WINDOW + 1)
    assert later.status == EXPIRED and later.reason and not later.holds(now - 30 + WINDOW + 1)


def test_local_has_no_side_effect_and_never_logs_the_password(store, clock, caplog):
    who = _registered(store)
    before = store.snapshot()
    caplog.set_level(logging.DEBUG)
    local = LocalIdentity(env={}, store=store, now=clock)
    for proof in (PASSWORD, "wrong-password-xyz"):
        local.step_up(who, within=WINDOW, proof=proof)
    after = store.snapshot()
    assert before.sessions == after.sessions and before.people == after.people
    assert PASSWORD not in caplog.text and "wrong-password-xyz" not in caplog.text


def test_local_compares_in_constant_time(store, clock, monkeypatch):
    who = _registered(store)
    seen: list[tuple] = []
    real = people._password_matches
    monkeypatch.setattr("beeverforge.identity.local._password_matches",
                        lambda pw, stored: seen.append((pw, stored)) or real(pw, stored),
                        raising=False)
    LocalIdentity(env={}, store=store, now=clock).step_up(who, within=WINDOW, proof="x" * 12)
    assert seen, "the store's own salted, constant-time comparison is the one used"


def test_local_a_store_that_fails_is_refused_never_raised(clock):
    def broken():
        raise RuntimeError("store down")

    s = people.PeopleStore(read=broken, write=lambda *a, **k: True, now=clock,
                           read_names=lambda: [])
    got = LocalIdentity(env={}, store=s, now=clock).step_up(
        Subject(id="a", via="local"), within=WINDOW, proof=PASSWORD)
    assert got.status == REFUSED and got.reason


# ── oidc ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def issuer() -> Issuer:
    return Issuer()


@pytest.fixture(autouse=True)
def _fresh_cache():
    oidc.reset_cache()
    yield
    oidc.reset_cache()


def _subject(issuer, sso) -> Subject:
    return sso.identify(credential=issuer.token())


def test_oidc_a_fresh_auth_time_is_satisfied(issuer):
    sso = provider(issuer)
    now = int(time.time())
    sso._now = lambda: now
    tok = issuer.token(iat=now, exp=now + 3600, auth_time=now - 30)
    who = Subject(id="ana@acme.example", via="oidc")
    got = sso.step_up(who, within=WINDOW, proof=tok)
    assert got.status == SATISFIED and got.at == now - 30


def test_oidc_an_auth_time_older_than_the_window_is_expired(issuer):
    sso = provider(issuer)
    now = int(time.time())
    sso._now = lambda: now
    tok = issuer.token(iat=now, exp=now + 3600, auth_time=now - WINDOW - 10)
    got = sso.step_up(Subject(id="ana@acme.example", via="oidc"), within=WINDOW, proof=tok)
    assert got.status == EXPIRED and got.reason


def test_oidc_no_auth_time_a_bad_token_or_another_person_is_refused(issuer):
    sso = provider(issuer)
    now = int(time.time())
    sso._now = lambda: now
    ana = Subject(id="ana@acme.example", via="oidc")
    no_claim = issuer.token(iat=now, exp=now + 3600, auth_time=DROP)
    other = issuer.token(iat=now, exp=now + 3600, auth_time=now, email="bob@acme.example")
    for proof in (no_claim, other, "garbage", ""):
        got = sso.step_up(ana, within=WINDOW, proof=proof)
        assert got.status == REFUSED and got.reason, proof


def test_oidc_an_auth_time_that_is_not_a_number_or_in_the_future_is_refused(issuer):
    sso = provider(issuer)
    now = int(time.time())
    sso._now = lambda: now
    ana = Subject(id="ana@acme.example", via="oidc")
    for auth_time in (DROP, True, str(now), None):
        got = sso.step_up(ana, within=WINDOW, proof=issuer.token(iat=now, exp=now + 3600,
                                                                 auth_time=auth_time))
        assert got.status == REFUSED and "auth_time" in got.reason, auth_time
    ahead = issuer.token(iat=now, exp=now + 3600, auth_time=now + oidc.LEEWAY_SECONDS + 60)
    got = sso.step_up(ana, within=WINDOW, proof=ahead)
    assert got.status == REFUSED and "future" in got.reason


def test_oidc_a_failure_inside_the_check_is_refused_never_raised(issuer):
    def broken_clock():
        raise RuntimeError("clock")

    sso = provider(issuer)
    sso._now = broken_clock
    now = int(time.time())
    got = sso.step_up(Subject(id="ana@acme.example", via="oidc"), within=WINDOW,
                      proof=issuer.token(iat=now, exp=now + 3600, auth_time=now))
    assert got.status == REFUSED and got.reason


def test_oidc_an_unreachable_issuer_is_refused_never_raised(issuer):
    def down(url):
        raise RuntimeError("issuer down")

    sso = provider(issuer)
    sso._fetch = down
    got = sso.step_up(Subject(id="ana@acme.example", via="oidc"), within=WINDOW,
                      proof=issuer.token(auth_time=1))
    assert got.status == REFUSED and got.reason


def test_oidc_the_request_to_the_issuer_carries_max_age(issuer):
    sso = provider(issuer)
    out = sso.begin_login(callback_url="http://x/auth/callback", next_path="/", max_age=WINDOW)
    assert not isinstance(out, str)
    q = parse_qs(urlparse(out[0]).query)
    assert q["max_age"] == [str(WINDOW)]
    plain = sso.begin_login(callback_url="http://x/auth/callback", next_path="/")
    assert "max_age" not in parse_qs(urlparse(plain[0]).query)
    assert CLIENT in out[0]
