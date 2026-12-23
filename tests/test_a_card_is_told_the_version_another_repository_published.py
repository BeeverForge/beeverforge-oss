"""A card that waited for a card of another repository is told which version that one published
(#1288, and the wait "until it is delivered" between two repositories).

THE GAP. "Wait until delivered" already holds a consumer until the library's watched pipeline is
green. What the consumer has to pin was nowhere: the library's code is not in the base it is built
from, and its builder chose a version from memory.

THE RULE: for each card it waited for that lives in ANOTHER repository, the run that delivered it is
asked what it published — its package files, and the tags of its commit. The version is said in the
builder's brief, in the rehearsal's, and on the card; and when none can be read, that is said, with
what is missing. A card whose every wait is in its own repository asks and says nothing.
"""
# ruff: noqa: F811 — `git_bed` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.contracts import Ticket
from beeverforge.runtime import published
from beeverforge.runtime.published import Published, package_of, said
from beeverforge.runtime.temporal import activities as acts
from beeverforge.util.bounded import BoundedDict
from tests.several_repositories import API, BODY, LIB, OWN, commit, git
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

MERGE, RUN_SHA = "a" * 40, "b" * 40

pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")


@pytest.mark.parametrize(("name", "version"), [
    ("Books.Contracts.1.4.2.nupkg", "Books.Contracts 1.4.2"),
    ("drop/Books.Contracts.2.0.0-beta.3.nupkg", "Books.Contracts 2.0.0-beta.3"),
    ("books_contracts-1.4.2-py3-none-any.whl", "books_contracts 1.4.2"),
    ("acme-contracts-1.4.2.tgz", "acme-contracts 1.4.2"),
    ("books-contracts-1.4.2.jar", "books-contracts 1.4.2"),
    ("books-contracts-1.4.2.tar.gz", "books-contracts 1.4.2"),
    ("Books.Contracts.1.4.2.snupkg", ""),
    ("test-results.xml", ""), ("drop", ""), ("report-2026.tgz", ""),
])
def test_a_package_file_names_its_version(name, version):
    assert package_of(name) == version


class _Forge:
    """A forge whose pipeline went green on a commit after the merge, and kept `files`."""

    def __init__(self, files=(), tags=None, runs=None, **kw):
        self.files, self.tags = list(files), tags or {}
        self.runs = runs if runs is not None else [
            {"id": "77", "sha": RUN_SHA, "status": "success", "url": "https://ci/77", "at": ""}]
        self.unlisted = kw.get("unlisted", False)

    def deploy_runs(self, *, workflow, branch, limit=20):
        return self.runs

    def contains(self, *, sha, commit):
        return sha == MERGE

    def run_artefacts(self, *, run):
        if self.unlisted:
            raise RuntimeError("503")
        return [{"name": "drop"}]

    def artefact_files(self, *, run, artefact, timeout):
        return self.files

    def tags_at(self, *, sha):
        return self.tags.get(sha, [])


def _look(forge, workflow="publish") -> Published:
    return published.look(forge, merge=MERGE, workflow=workflow, branch="main")


def test_the_version_is_read_from_the_run_that_holds_the_merge():
    found = _look(_Forge(["Books.Contracts.1.4.2.nupkg", "readme.md"],
                         tags={RUN_SHA: ["v1.4.2"]}))

    assert found.packages == ("Books.Contracts 1.4.2",) and found.tags == ("v1.4.2",)
    assert found.run == "https://ci/77" and not found.missing


def test_a_tag_on_the_merge_is_a_version_where_no_pipeline_is_watched():
    assert _look(_Forge(tags={MERGE: ["v3.0.0"]}), workflow="").tags == ("v3.0.0",)


@pytest.mark.parametrize(("forge", "workflow", "missing"), [
    (_Forge(), "", published.NO_PIPELINE),
    (_Forge(runs=[]), "publish", published.NO_RUN),
    (_Forge(["readme.md"]), "publish", published.NO_PACKAGE),
    (_Forge(unlisted=True), "publish", published.UNREAD),
    (SimpleNamespace(deploy_runs=_Forge().deploy_runs, contains=_Forge().contains), "publish",
     published.NOT_LISTED),
])
def test_a_version_nobody_could_read_says_what_is_missing(forge, workflow, missing):
    found = _look(forge, workflow)

    assert not found.known and found.missing == missing
    for language, knows in (("en", "not known"), ("pt-BR", "não se sabe")):
        sentence = said(Published("12", LIB, missing=missing), language=language)
        assert knows in sentence and f"`{LIB}`" in sentence and "#12" in sentence


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_known_version_is_said_whole(language):
    sentence = said(Published("12", LIB, packages=("Books.Contracts 1.4.2",), tags=("v1.4.2",)),
                    language=language)

    assert all(x in sentence for x in ("#12", f"`{LIB}`", "`Books.Contracts 1.4.2`", "`v1.4.2`"))


# ── which waits are asked about ─────────────────────────────────────────────────────────────────

def _told(homes: dict[str, str], home: str, ask=None) -> list[Published]:
    asked = ask or (lambda ref, repo: Published("", "", tags=("v1",)))
    return published.of_what_it_waited_for(SimpleNamespace(name="p"), list(homes),
                                           repository_of=homes.__getitem__, home=home, ask=asked)


def test_only_a_wait_in_another_repository_is_asked_about():
    found = _told({"1": OWN, "2": LIB, "3": API}, home=OWN)

    assert [(p.card, p.repository) for p in found] == [("2", LIB), ("3", API)]


def test_one_that_cannot_be_asked_is_said_as_not_read():
    def down(ref, repo):
        raise RuntimeError("down")

    assert [p.missing for p in _told({"2": LIB}, home=OWN, ask=down)] == [published.UNREAD]


# ── from the board to the brief, over real repositories ─────────────────────────────────────────

@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    # what this process already said on a card: the boards of two tests number their cards alike
    monkeypatch.setattr(acts, "_WAITS_SAID", BoundedDict(16))
    return _shelf(tmp_path, monkeypatch, git_bed)


def _delivered(shelf, *, belongs_to: str = LIB, tag: str = "") -> str:
    """A card of `belongs_to` whose change merged there, tagged `tag`."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.runtime.card_repo import _runner_view, branch_of

    ref = shelf.card("the shared code", belongs_to=belongs_to)
    where, branch = shelf.paths[belongs_to], branch_of(shelf.project, ref)
    git(where, "checkout", "-q", "-b", branch)
    commit(where, {"shared.py": "VERSION = 2\n"}, "the shared code")
    git(where, "checkout", "-q", "main")
    pr = build_forge(_runner_view(shelf.project, ref)[0]).open_pr(
        head=branch, base="main", title="the shared code", body="")
    build_forge(shelf.project).merge_pr(pr=pr)
    if tag:
        git(where, "tag", tag)
    shelf.tracker().close_ticket(ref, "", delivered=True)
    return ref


def _consumer(shelf, waits_for: str, belongs_to: str = API) -> str:
    return shelf.card("the list", body=f"---\nbelongs_to: {belongs_to}\n"
                                       f"depends_on: ['#{waits_for}']\n---\n{BODY}")


def test_a_card_is_told_the_tag_the_library_it_waited_for_was_released_with(shelf):
    library = _delivered(shelf, tag="v2.0.0")
    ref = _consumer(shelf, library)
    tracker = shelf.tracker()

    sentences = acts._the_versions_said(shelf.project, ref, tracker)
    acts._the_versions_said(shelf.project, ref, tracker)

    assert len(sentences) == 1 and "`v2.0.0`" in sentences[0] and f"#{library}" in sentences[0]
    assert [c.body for c in tracker.comments(ref)] == sentences, "said on the card, and once"


def test_a_library_that_published_nothing_that_can_be_read_is_said(shelf):
    ref = _consumer(shelf, _delivered(shelf))

    [sentence] = acts._the_versions_said(shelf.project, ref, shelf.tracker())

    assert "not known" in sentence and "declares no pipeline" in sentence


def test_a_wait_in_the_cards_own_repository_asks_the_forge_nothing(shelf, monkeypatch):
    library = _delivered(shelf, belongs_to=API)
    ref = _consumer(shelf, library)
    monkeypatch.setattr(acts, "_forge_for", lambda p: pytest.fail("the forge was asked"))

    assert acts._the_versions_said(shelf.project, ref, shelf.tracker()) == []
    assert shelf.tracker().comments(ref) == []


def test_a_card_that_was_split_is_asked_about_by_its_parts(shelf, monkeypatch):
    from beeverforge.runtime import predecessors

    part = _delivered(shelf, tag="v2.0.0")
    whole = shelf.card("the shared code, whole", belongs_to=LIB)
    ref = _consumer(shelf, whole)
    row = SimpleNamespace(event="closed", facts={"split_into": f"#{part}"})
    real = predecessors._history
    monkeypatch.setattr(predecessors, "_history", lambda project, asked: (
        (SimpleNamespace(rows=(row,)), "") if str(asked).lstrip("#") == whole
        else real(project, asked)))

    assert [p.card.lstrip("#") for p in acts._what_it_waited_for_published(
        shelf.project, ref, shelf.tracker())] == [part]


def test_the_run_is_handed_what_was_published(shelf, monkeypatch):
    """The job's activity hands it to the runner, and a job with none is run as it always was."""
    from beeverforge.runtime.temporal.io import RunJobInput

    library = _delivered(shelf, tag="v2.0.0")
    handed: dict[str, dict] = {}

    class _Runner:
        tracker = shelf.tracker()

        def run(self, issue, **kw):
            handed[issue] = kw
            return SimpleNamespace(knowledge=None)

        def knowledge_arm(self):
            return None

    monkeypatch.setattr(acts, "build_runner", lambda *a, **kw: _Runner())
    monkeypatch.setattr(acts, "_a_job_started", lambda *a: [])
    consumer, plain = _consumer(shelf, library), shelf.card("the page")
    for ref in (consumer, plain):
        acts._do_run_job(RunJobInput(project=OWN, issue=ref, sandbox="worktree"))

    assert "`v2.0.0`" in handed[consumer]["published"][0]
    assert "published" not in handed[plain]


def test_the_brief_and_the_rehearsal_carry_it_as_data():
    from beeverforge.adapters.agent.techlead import _ticket_text

    ticket = Ticket(id="#3", title="t", objective="o", repo=OWN)
    line = said(Published("12", LIB, packages=("Books.Contracts 1.4.2",)))
    for render in (ticket_brief, _ticket_text):
        told = render(AgentContext(ticket=ticket, published=[line]))
        assert line in told and "never `latest`" in told
        assert "Published by the cards" not in render(AgentContext(ticket=ticket))


def test_a_remote_box_is_handed_the_same_sentences():
    from beeverforge.runtime.boxed_job import _published

    lines = [said(Published("12", LIB, tags=("v2",)))]

    assert _published(acts._the_published_env(lines)["BEEVERFORGE_PUBLISHED"]) == lines
    assert acts._the_published_env([]) == {} and _published("{not json") == []


# ── the wait itself, between two repositories ───────────────────────────────────────────────────

def test_the_consumer_waits_until_the_librarys_watched_pipeline_is_green(shelf, monkeypatch):
    """The library's change merged, its repository declares a pipeline, and it has not gone green:
    the consumer of another repository stays in the queue. Delivered, it starts."""
    import asyncio

    from temporalio.testing import ActivityEnvironment

    from beeverforge.contracts import JobState
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.runtime.temporal.io import HoldSyncInput

    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **kw: None)
    library = shelf.card("the shared code", belongs_to=LIB, column="in_review")
    ref = _consumer(shelf, library)
    assert not transition(shelf.project, ref, CardEvent.PROMOTED, by="ana").refused
    assert shelf.queued() == [], "its library is still in review"

    merged = transition(shelf.project, library, CardEvent.MERGED, by="the factory", facts={
        "pr_url": "x", "stages_follow": True, "job_state": "merged"})
    assert not merged.refused, merged.refused
    assert shelf.queued() == [], "merged is not delivered: its pipeline has not gone green"

    asyncio.run(ActivityEnvironment().run(acts.settle_ticket, HoldSyncInput(
        project=OWN, issue=library, state=JobState.DONE.value, note="the pipeline went green")))
    assert shelf.queued() == [ref]

