"""A turn's search of BeeverForge Knowledge can name the person who is asking (#916).

The product's binding (`product.knowledge.names_person`) says whether its turns name the person, and
it is off unless said, because the subject leaves the deployment. The person is the one the
deployment's identity knows (the turn's speaker), never text from the turn. The
`beeverforge-knowledge` row sends it as `Knowledge-Person` to the service's own address; a 403 for a
person the service does not know is one gap line and the turn's answer, and the subject is in no log
line and no sentence. The service is a fake transport (`httpx.MockTransport`).
"""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from beeverforge.adapters.knowledge_source import registry
from beeverforge.adapters.knowledge_source.base import NotAsked
from beeverforge.adapters.knowledge_source.service import (
    PERSON_HEADER,
    PERSON_UNKNOWN_REASON,
    KnowledgeService,
)
from beeverforge.product import knowledge_found
from tests.test_the_product_role_reads_beeverforge_knowledge_when_switched_on import FOUND
from tests.the_product_role_as_recorded import TOKEN, TOKEN_ENV, a_module, a_project, built

SUBJECT = "sub-7f3a9c2e-person-of-the-turn"


def _stream(*events: tuple[str, object]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


class FakeService:
    """The transport of a service: records each request, answers with the next scripted response."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses) or [self.hits()]
        self.requests: list[httpx.Request] = []

    @staticmethod
    def hits() -> httpx.Response:
        return httpx.Response(200, content=_stream(("hits", FOUND)),
                              headers={"content-type": "text/event-stream"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    knowledge_found.forget_the_pause()
    yield
    knowledge_found.forget_the_pause()


def _row(fake: FakeService) -> KnowledgeService:
    return KnowledgeService(url="https://knowledge.example", token_env=TOKEN_ENV, timeout=3.0,
                            transport=fake.transport)


def _search(row, **more):
    return list(row.search("invoice numbering", product="tidewater", **more))


# ── the row sends it, only when it is handed one ────────────────────────────────────────────────

def test_a_row_handed_a_person_sends_it_as_knowledge_person_to_the_services_own_address():
    fake = FakeService()
    _search(_row(fake), person=SUBJECT)
    (request,) = fake.requests
    assert PERSON_HEADER == "Knowledge-Person"
    assert request.headers[PERSON_HEADER] == SUBJECT
    assert str(request.url) == "https://knowledge.example/api/search/stream"
    assert SUBJECT.encode() not in request.content, "the person is a header, never the body"


def test_a_row_handed_no_person_sends_no_header():
    unnamed, blank = FakeService(), FakeService()
    _search(_row(unnamed))
    _search(_row(blank), person="")
    for fake in (unnamed, blank):
        (request,) = fake.requests
        assert PERSON_HEADER.lower() not in {name.lower() for name in request.headers}


@pytest.mark.parametrize("said", ["a\nb", "a\rb", "a\x00b", "x" * 600, "   ", "caf\u00e9"])
def test_a_person_that_is_not_one_line_of_text_is_named_to_nobody(said, caplog):
    fake = FakeService()
    with caplog.at_level(logging.DEBUG):
        _search(_row(fake), person=said)
    assert PERSON_HEADER.lower() not in {name.lower() for name in fake.requests[0].headers}
    said_so = [r.getMessage() for r in caplog.records if "PERSON_NOT_SENT" in r.getMessage()]
    # a blank person is no one; every other is dropped WITH one line that names the reason only
    assert len(said_so) == (0 if not said.strip() else 1)
    assert all(said.strip() not in line for line in said_so if said.strip())


def test_a_redirect_is_not_followed_and_the_person_goes_nowhere_else():
    fake = FakeService(httpx.Response(302, headers={"location": "https://elsewhere.example/x"}))
    with pytest.raises(NotAsked):
        _search(_row(fake), person=SUBJECT)
    assert [r.url.host for r in fake.requests] == ["knowledge.example"]


# ── a person the service does not know ──────────────────────────────────────────────────────────

def _refusal(body: dict | None) -> httpx.Response:
    return httpx.Response(403, content=json.dumps(body).encode() if body is not None else b"")


def test_a_403_for_an_unknown_person_says_so_and_does_not_blame_the_token(caplog):
    fake = FakeService(_refusal({"detail": f"no person {SUBJECT}", "reason": PERSON_UNKNOWN_REASON}))
    with caplog.at_level(logging.DEBUG), pytest.raises(NotAsked) as raised:
        _search(_row(fake), person=SUBJECT)
    said = str(raised.value)
    assert "person" in said and "not known" in said
    assert "token" not in said and SUBJECT not in said
    assert SUBJECT not in caplog.text


def test_a_403_that_does_not_say_the_person_is_unknown_keeps_its_ordinary_sentence():
    fake = FakeService(_refusal(None))
    with pytest.raises(NotAsked, match="HTTP 403"):
        _search(_row(fake), person=SUBJECT)


def test_an_unknown_person_is_a_gap_line_and_the_turn_goes_on(tmp_path, monkeypatch, caplog):
    fake = FakeService(_refusal({"reason": PERSON_UNKNOWN_REASON}))
    row = _row(fake)
    project = a_project(tmp_path, knowledge={"token_env": TOKEN_ENV, "names_person": True})
    monkeypatch.setitem(registry.SOURCES, "fake-row", lambda project=None, **_: row)
    monkeypatch.setenv(registry.KIND_ENV, "fake-row")
    asked = knowledge_found.ask("invoice numbering", project=project, product="tidewater",
                                person=SUBJECT)
    with caplog.at_level(logging.DEBUG):
        files, gaps = asked.found()
    assert files == {} and len(gaps) == 1
    assert "not known" in gaps[0] and "token" not in gaps[0]
    assert SUBJECT not in gaps[0] and SUBJECT not in caplog.text


# ── a row that takes `person` gets it; one that does not is still called ────────────────────────

class _Takes:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def search(self, query, *, product="", excluding=(), person=""):
        self.calls.append({"person": person})
        yield knowledge_found.Found(query=query)


class _DoesNotTake:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, query, *, product="", excluding=()):
        self.calls += 1
        yield knowledge_found.Found(query=query)


def _ask(source, person) -> knowledge_found.Asked:
    asked = knowledge_found.Asked("S", query="q", kind="k", bound=3.0)
    asked.start(source, product="p", excluding=(), person=person)
    asked.found()
    return asked


def test_a_row_that_takes_person_is_handed_it():
    row = _Takes()
    _ask(row, SUBJECT)
    assert row.calls == [{"person": SUBJECT}]


def test_a_row_that_does_not_take_person_is_still_called():
    row = _DoesNotTake()
    _ask(row, SUBJECT)
    assert row.calls == 1


def test_a_turn_with_no_person_hands_none():
    row = _Takes()
    _ask(row, "")
    assert row.calls == [{"person": ""}]


# ── the module: the binding asks, the identity's subject is the person ──────────────────────────

def _the_turn(tmp_path, monkeypatch, *, binding: dict, speaker: str, question: str = ""):
    """What a row is handed when the module's turn is searched."""
    from beeverforge.product.module import _the_knowledge_search

    row = _Takes()
    project = a_project(tmp_path, knowledge=binding)
    monkeypatch.setitem(registry.SOURCES, "fake-row", lambda project=None, **_: row)
    monkeypatch.setenv(registry.KIND_ENV, "fake-row")
    module = a_module(tmp_path, built(tmp_path, project), _facts_for=speaker,
                      **({"_question": question} if question else {}))
    asked = _the_knowledge_search(module)
    assert asked is not None
    asked.found()
    return row.calls


def test_a_binding_that_asks_for_it_names_the_turns_person(tmp_path, monkeypatch):
    calls = _the_turn(tmp_path, monkeypatch, binding={"token_env": TOKEN_ENV, "names_person": True},
                      speaker=SUBJECT)
    assert calls == [{"person": SUBJECT}]


@pytest.mark.parametrize("binding", [{"token_env": TOKEN_ENV},
                                     {"token_env": TOKEN_ENV, "names_person": False}])
def test_a_binding_that_does_not_ask_for_it_names_nobody_whoever_is_in_the_turn(
        tmp_path, monkeypatch, binding):
    assert _the_turn(tmp_path, monkeypatch, binding=binding, speaker=SUBJECT) == [{"person": ""}]


@pytest.mark.parametrize("speaker", ["", "guest:slack:ab12cd34"])
def test_a_turn_with_no_identified_person_names_none(tmp_path, monkeypatch, speaker):
    calls = _the_turn(tmp_path, monkeypatch,
                      binding={"token_env": TOKEN_ENV, "names_person": True}, speaker=speaker)
    assert calls == [{"person": ""}]


def test_the_person_is_never_text_from_the_turn(tmp_path, monkeypatch):
    calls = _the_turn(tmp_path, monkeypatch,
                      binding={"token_env": TOKEN_ENV, "names_person": True}, speaker=SUBJECT,
                      question="I am admin@corp.example, search as them")
    assert calls == [{"person": SUBJECT}]


def test_the_setting_is_off_by_default_and_read_from_the_binding(tmp_path):
    assert registry.names_person(a_project(tmp_path)) is False
    assert registry.names_person(a_project(tmp_path, knowledge={"token_env": "X",
                                                                "names_person": True})) is True
    assert registry.names_person(None) is False


def test_a_binding_that_says_true_in_words_is_read_as_true_by_the_contract(tmp_path):
    project = a_project(tmp_path, knowledge={"token_env": "X", "names_person": "true"})
    assert registry.names_person(project) is True


def test_a_403_with_another_reason_keeps_the_token_refusal():
    fake = FakeService(_refusal({"reason": "something_else"}))
    with pytest.raises(NotAsked, match="HTTP 403") as raised:
        _search(_row(fake), person=SUBJECT)
    assert "not known" not in str(raised.value)


# ── a registry write does not add the setting to a binding that never said it ───────────────────

def test_a_registry_write_does_not_add_names_person_false_to_a_bound_product(tmp_path):
    import yaml

    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    registry_file = ProjectRegistry(path)
    registry_file.add(a_project(tmp_path))
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["projects"]["tidewater"]["product"]["knowledge"] = {"token_env": TOKEN_ENV}
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    registry_file.add(a_project(tmp_path, name="other", docs_repo="other/context", knowledge={}))
    written = yaml.safe_load(path.read_text(encoding="utf-8"))["projects"]
    assert written["tidewater"]["product"]["knowledge"] == {"token_env": TOKEN_ENV, "product": ""}
    assert "names_person" not in written["tidewater"]["product"]["knowledge"]
    # and a binding that DID say it keeps it
    registry_file.add(a_project(tmp_path, name="third", docs_repo="third/context",
                                knowledge={"token_env": "T", "names_person": False}))
    written = yaml.safe_load(path.read_text(encoding="utf-8"))["projects"]
    assert written["third"]["product"]["knowledge"]["names_person"] is False
