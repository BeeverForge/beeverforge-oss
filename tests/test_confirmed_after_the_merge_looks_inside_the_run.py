"""A criterion seen after the merge that names an artefact is confirmed only when the run has it.

WHAT THE WATCH SAW. A criterion proven by `after-merge` was met when the project's watched pipeline
went green on a run that contains the merge, and the factory never looked at what that run
published: a green run that published nothing confirmed a criterion about a published digest.

THE RULE. Where the project's forge can list what a run published, the watch lists it — bounded, and
within a time — and a criterion that names an artefact is confirmed only when it is there:
  * there: the card is delivered, and says which run published what;
  * not there: the card says exactly what is missing and what the run did publish, it is not
    delivered, and the operators are told;
  * could not be asked: "unknown", said on the card, and nothing is assumed either way.
A later green run of the pipeline delivers the card only when it, too, has what is named.

At the start a criterion that says only that a run publishes a file it names takes this path; one
that claims more than presence, and every project whose forge cannot list a run, keeps the failing
check in the pipeline — and the card is told which.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from beeverforge.contracts import criteria as c
from beeverforge.contracts.run import ExpectedArtefact, RunResult
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import readiness as r
from beeverforge.runtime import later_deploy, run_contents
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    DEPLOY,
    ROOM,
    _asked_for,
    _history,
    _merged_and_held,
    _said_on,
    _where,
    board,
    deployment,
    told,
    tracker,
)
from tests.test_a_merged_change_is_delivered_by_a_later_green_deploy import MERGE, _Forge, _run

PUBLISHES = "One trunk run publishes refunds.json as a trunk artifact"
HOLDS_TOO = "The trunk run publishes refunds.json, which lists every refund of the day"
BUILDS_TOO = "One trunk run builds the image once and publishes refunds.json"
NO_NAME = "The digest is recorded in the trunk artefact"
GREEN = "After the merge the trunk run goes green"


def _card(*criteria) -> Ticket:
    return Ticket(id="#3", title="t", objective="o", repo="o/a", acceptance_criteria=[
        AcceptanceCriterion(text=t, verified_by=v) for t, v in criteria])


class Runs(_Forge):
    """The forge double, whose run `run` published `published`: `{artefact: its files, or None}`.
    `published` None: the forge refuses to list."""

    def __init__(self, published, runs=(), **kw):
        super().__init__(list(runs), **kw)
        self.published, self.opened = published, []

    def run_artefacts(self, *, run):
        found = self.published.get(run) if isinstance(self.published, dict) else self.published
        if found is None:
            raise RuntimeError("403: the credential may not read the run")
        return [{"id": n, "name": n} for n in found]

    def artefact_files(self, *, run, artefact, timeout):
        self.opened.append(artefact["name"])
        return self.published[run][artefact["name"]]


def _expects(*names, criterion=1) -> ExpectedArtefact:
    return ExpectedArtefact(criterion=criterion, names=list(names))


# ── 1. the look ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("published, outcome", [
    ({"refunds.json": ["x"]}, "confirmed"),                     # the artefact itself
    ({"records": ["out/refunds.json"], "logs": []}, "confirmed"),  # a file of one
    ({"records": ["refunds.json.bak", "old-refunds.json"]}, "missing"),
    ({}, "missing"),                                            # a green run that left nothing
    ({"records": None}, "unknown"),                             # nobody could look inside it
])
def test_an_artefact_is_there_or_not_there_or_nobody_could_tell(published, outcome):
    seen = run_contents.look(Runs({"7": published}), run="7", expected=[_expects("refunds.json")])

    assert bool(seen.confirmed) is (outcome == "confirmed")
    assert [names for _n, names in seen.missing] == ([["refunds.json"]] if outcome == "missing"
                                                     else [])
    assert bool(seen.unknown) is (outcome == "unknown")
    assert seen.ok is (outcome == "confirmed")


def test_every_name_must_be_there_and_the_missing_ones_are_named():
    seen = run_contents.look(Runs({"7": {"a.json": [], "b.json": []}}), run="7", expected=[
        _expects("a.json", "c.json"), _expects("b.json", criterion=2)])

    assert seen.missing == [(1, ["c.json"])] and seen.confirmed == [(2, ["b.json"])]
    assert not seen.ok


def test_a_criterion_about_a_published_digest_is_not_confirmed_by_a_run_that_published_nothing():
    """THE DEFECT: named by no file, it is still a claim that the run left something."""
    nothing = run_contents.look(Runs({"7": {}}), run="7", expected=[_expects()])
    something = run_contents.look(Runs({"7": {"image-records": []}}), run="7",
                                  expected=[_expects()])

    assert nothing.missing == [(1, [])] and not nothing.ok
    assert something.ok and something.published == ["image-records"]


@pytest.mark.parametrize("forge, why", [
    (Runs(None), "403"), (_Forge([]), "cannot list"),
    (SimpleNamespace(run_artefacts=lambda *, run: "nope", artefact_files=lambda **k: []),
     "could not be read")])
def test_a_forge_that_cannot_be_asked_is_unknown_and_never_missing(forge, why):
    seen = run_contents.look(forge, run="7", expected=[_expects("refunds.json")])

    assert why in seen.unknown and not seen.missing and not seen.confirmed and not seen.ok


def test_a_run_with_no_address_is_unknown():
    assert run_contents.look(Runs({"7": {}}), run="", expected=[_expects("a.json")]).unknown


def test_the_look_is_bounded_in_artefacts_and_in_time():
    many = {f"part-{i}": [] for i in range(run_contents.ARTEFACTS_OPENED + 5)}
    forge = Runs({"7": many})
    seen = run_contents.look(forge, run="7", expected=[_expects("refunds.json")])
    assert len(forge.opened) == run_contents.ARTEFACTS_OPENED
    assert seen.unknown and not seen.missing, "what was not opened is not 'not there'"

    ticks = iter(range(0, 10_000, 45))
    slow = Runs({"7": {"a": [], "b": [], "c": []}})
    late = run_contents.look(slow, run="7", expected=[_expects("refunds.json")], within=60,
                             clock=lambda: next(ticks))
    assert len(slow.opened) < 3 and late.unknown and not late.missing


def test_an_artefact_found_by_its_name_opens_nothing():
    forge = Runs({"7": {"refunds.json": None, "big": None}})

    assert run_contents.look(forge, run="7", expected=[_expects("Refunds.json")]).ok
    assert forge.opened == []


# ── 2. what the card expects, and how its criterion was classified ─────────────────────────────

@pytest.mark.parametrize("said, text, names", [
    ("after-merge: refunds.json", "The run leaves its record", ["refunds.json"]),
    ("after-merge", PUBLISHES, ["refunds.json"]),
    ("after-merge", "The trunk run leaves the artefact `image-records`", ["image-records"]),
    ("after-merge: the `drop` artifact", "x", ["drop"]),
    ("after-merge", NO_NAME, []),
])
def test_a_criterion_seen_after_the_merge_says_what_the_run_must_have_left(said, text, names):
    assert c.expected_artefacts(_card(("x", "test"), (text, said))) == [(2, names)]


@pytest.mark.parametrize("said, text", [
    ("after-merge", GREEN), ("after-merge: run", "It is deployed to staging"),
    ("test", PUBLISHES), ("reading", NO_NAME), ("after-merge", "A página fica no ar"),
    ("after-merge", "Após o merge a execução fica verde"),
    ("after-merge", "The v1.2 release is live after the merge")])
def test_a_criterion_about_the_run_alone_expects_no_artefact(said, text):
    assert c.expected_artefacts(_card((text, said))) == []


def test_a_claim_that_a_run_publishes_a_file_it_names_is_looked_for_where_the_forge_can_list():
    def one(text, artefacts):
        return c.decide([AcceptanceCriterion(text=text)], document=False, artefacts=artefacts)[0]

    looked = one(PUBLISHES, True)
    assert (looked.proof.spelled, looked.because) == ("after-merge: refunds.json", c.THE_ARTEFACT)
    for text, artefacts in ((PUBLISHES, False),   # the forge cannot list: as before
                            (HOLDS_TOO, True),    # it claims what the file holds, too
                            (BUILDS_TOO, True),   # …or another thing the run does
                            (NO_NAME, True)):     # …or names no file
        kept = one(text, artefacts)
        assert (kept.proof.kind, kept.because) == (c.TEST, c.WHAT_THE_RUN_DOES), text


def test_the_card_is_told_which_path_it_takes():
    looked = r.how_it_ends(_card((PUBLISHES, None)), pipeline="trunk", artefacts=True)
    checked = r.how_it_ends(_card((PUBLISHES, None)), pipeline="trunk")

    assert "confirmed after the merge by the trunk run" in looked
    assert "Criterion 1 is met only if that run published refunds.json: the factory looks inside " \
           "it." in looked
    assert "a pipeline step or a test that fails without it" in checked and "looks inside" not in \
        checked
    pt = r.how_it_ends(_card((PUBLISHES, None)), pipeline="trunk", artefacts=True,
                       language="pt-BR")
    assert "publicou refunds.json" in pt and "looks" not in pt


def test_a_named_artefact_on_a_forge_that_cannot_list_stops_the_start_and_says_why():
    card = _card((PUBLISHES, "after-merge: refunds.json"))

    def gaps(artefacts):
        return [p for p in r.readiness(card, gates=["test: pytest"], watch=True,
                                       artefacts=artefacts) if p.kind == r.PROJECT_GAP]

    [gap] = gaps(False)
    assert gap.causes == (r.NO_LISTING,) and r.stops_the_start(gap)
    assert "cannot list what a run published" in gap.text
    assert "cannot list" in r.said(gap, "en") and "não consegue listar" in r.said(gap, "pt-BR")
    assert gaps(True) == [] and gaps(None) == [], "what is not known is not judged"
    plain = _card((GREEN, "after-merge"))
    assert r.readiness(plain, gates=["test: pytest"], watch=True, artefacts=False) == []


def test_the_start_asks_the_projects_own_forge_whether_it_can_list(monkeypatch):
    from beeverforge.adapters.forge import registry
    from beeverforge.product import criterion_kinds

    watched = SimpleNamespace(post_merge_deploy=DEPLOY, merge_policy="auto")
    project = SimpleNamespace(name="p", language="en")
    for forge, lists in ((Runs({}), True), (_Forge([]), False)):
        monkeypatch.setattr(registry, "build_forge", lambda _p, *, forge=forge: forge)
        assert criterion_kinds.looks_inside_the_run(project, watched) is lists
    monkeypatch.setattr(registry, "build_forge", lambda _p: Runs({}))
    assert criterion_kinds.looks_inside_the_run(
        project, SimpleNamespace(post_merge_deploy=None)) is False, "nothing watches a run"


# ── 3. the run's result carries it to the watch ────────────────────────────────────────────────

def test_the_result_carries_what_the_watch_must_look_for():
    from beeverforge.orchestrator.machine import _the_plan

    plan = _the_plan(_card((PUBLISHES, "after-merge: refunds.json"), (GREEN, "after-merge")),
                     ("docs",))

    assert plan["expected_artefacts"] == [_expects("refunds.json")]
    assert len(plan["after_merge"]) == 2
    assert RunResult(ticket_id="#3", state="merged").expected_artefacts == []


def test_the_merge_note_says_the_run_is_looked_inside():
    from beeverforge import after_merge

    said = after_merge.delivered_when_deployed(DEPLOY, still=["1. " + PUBLISHES],
                                               inside=[_expects("refunds.json")])

    assert "criterion 1 only if that run published refunds.json" in said
    assert after_merge.delivered_when_deployed(DEPLOY, still=["1. x"]) == \
        after_merge.delivered_when_deployed(DEPLOY, still=["1. x"], inside=[])


def test_the_builder_is_told_the_pipeline_must_publish_it_and_the_pull_request_says_so():
    from beeverforge.adapters.agent.base import proofs_section
    from beeverforge.contracts import JobState
    from beeverforge.orchestrator.machine import _plan_lines

    card = _card((PUBLISHES, "after-merge: refunds.json"), (GREEN, "after-merge"))

    told = proofs_section(card)
    assert "only if the watched run published refunds.json" in told[2]
    assert "nothing to build for it" in told[3] and "nothing to build" not in told[2]
    lines = "\n".join(_plan_lines(RunResult(
        ticket_id="#3", state=JobState.PR_OPEN, proofs=["after-merge: refunds.json", "after-merge"],
        criteria=[PUBLISHES, GREEN], expected_artefacts=[_expects("refunds.json")])))
    assert "goes green and published refunds.json" in lines and "goes green (run)" in lines


# ── 4. the activity the watch runs, over the real sentences ────────────────────────────────────

URL = "https://github.com/acme/app/actions/runs/7"


def _looked(monkeypatch, forge, *expected, language="en"):
    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import RunContentsInput

    monkeypatch.setattr(acts, "_forge_for", lambda project: forge)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: SimpleNamespace(
        name=name, language=language))
    return asyncio.run(ActivityEnvironment().run(acts.run_contents, RunContentsInput(
        project="acme", issue="12", run_url=URL, env="staging", expected=list(expected))))


def test_what_is_missing_is_said_exactly_on_the_card_and_to_the_operators(monkeypatch):
    out = _looked(monkeypatch, Runs({"7": {"logs": []}}), _expects("refunds.json", criterion=3))

    assert out["ok"] is False
    for said in (out["note"], out["told"]):
        assert "Criterion 3" in said and "refunds.json" in said and "logs" in said and URL in said
    assert "acme#12" in out["told"]
    assert out["stage"] == "its run did not publish refunds.json"


def test_what_could_not_be_asked_is_said_as_unknown_and_assumes_nothing(monkeypatch):
    out = _looked(monkeypatch, Runs(None), _expects("refunds.json"))

    assert out["ok"] is False and "403" in out["told"]
    assert "could not be read" in out["note"] and "did not publish" not in out["note"]
    assert "403" not in out["note"], "the forge's own words are the operators'"


def test_what_is_there_is_said_with_the_run_that_published_it(monkeypatch):
    out = _looked(monkeypatch, Runs({"7": {"refunds.json": []}}), _expects("refunds.json"))

    assert out["ok"] is True and out["told"] == ""
    assert "Criterion 1 is confirmed: the run published refunds.json" in out["note"]


def test_a_forge_that_cannot_even_be_built_is_unknown(monkeypatch):
    from beeverforge.runtime.temporal import activities as acts

    def down(_project):
        raise RuntimeError("no credential")

    _looked(monkeypatch, Runs({}))  # the registry's stand-in, before the forge's
    monkeypatch.setattr(acts, "_forge_for", down)
    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal.io import RunContentsInput

    out = asyncio.run(ActivityEnvironment().run(acts.run_contents, RunContentsInput(
        project="acme", issue="12", run_url=URL, env="staging", expected=[_expects("a.json")])))
    assert out["ok"] is False and "could not be read" in out["note"]


@pytest.mark.parametrize("language", ["pt-BR", "pt-PT"])
def test_the_sentences_are_the_projects_language(monkeypatch, language):
    for forge in (Runs({"7": {}}), Runs(None), Runs({"7": {"a.json": []}})):
        out = _looked(monkeypatch, forge, _expects("a.json"), language=language)
        assert "critério 1" in (out["note"] + out["told"]).lower()
        assert "criterion" not in out["note"] + out["told"]


def test_the_operators_are_told_what_the_watch_found_and_nobody_is_invited_to_look(monkeypatch):
    from temporalio.testing import ActivityEnvironment

    import beeverforge.factory as factory
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import DeployNotifyInput

    heard: list[tuple[str, str]] = []
    invited: list[object] = []
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: SimpleNamespace(
        name=name, language="en"))
    monkeypatch.setattr(factory, "notifier_for_project", lambda project: SimpleNamespace(
        notify=lambda *, message, level: heard.append((message, level))))
    monkeypatch.setattr(acts, "_invite_the_client_to_look", lambda *a: invited.append(a))

    asyncio.run(ActivityEnvironment().run(acts.notify_deploy, DeployNotifyInput(
        project="acme", issue="12", status="success", env="staging", url="https://stg",
        delivers=True, told="its run did not publish refunds.json")))

    assert heard == [("its run did not publish refunds.json", "error")] and invited == []


# ── 5. a card held for it is delivered by a later run that has it ──────────────────────────────

@pytest.fixture
def held(deployment, tracker, board, told, monkeypatch):
    """A merged card held at its last stage whose criterion names `refunds.json`."""
    from beeverforge.actions import catalog

    ref = _asked_for(deployment, tracker, board, body=(
        "---\nproves_with: [\"after-merge: refunds.json\"]\n---\n## Objective\n\nRefunds\n\n"
        f"## Acceptance criteria\n\n- {PUBLISHES}\n"))
    _merged_and_held(ref, "failure")
    state = SimpleNamespace(forge=None)
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda name: (
        deployment, SimpleNamespace(post_merge_deploy=DEPLOY, base_branch="main",
                                    environments=None), state.forge))
    return SimpleNamespace(ref=ref, tracker=tracker, state=state)


def _recheck():
    from beeverforge import actions

    by = actions.Actor(id="op", display="op", via="cli", admin=True, scopes=None)
    return asyncio.run(actions.perform("recheck_held", by=by, project=ROOM))


def test_a_later_green_run_without_the_artefact_delivers_nothing_and_says_what_is_missing(held):
    held.state.forge = Runs({"4": {"logs": []}}, [_run(4, "c4", "success")],
                            contains={(MERGE, "c4"): True})

    out = _recheck()

    assert out.ok and out.data["delivered"] == [] and _where(held.ref)[0] == "open"
    assert "did not publish refunds.json" in out.message


def test_a_later_green_run_that_has_it_delivers_the_card_and_says_so(held):
    held.state.forge = Runs({"5": {}, "4": {"refunds.json": []}},
                            [_run(5, "c5", "success"), _run(4, "c4", "success")],
                            contains={(MERGE, "c5"): True, (MERGE, "c4"): True})

    out = _recheck()

    assert out.data["delivered"] == [held.ref], out.message
    assert _history(held.ref).latest_move.facts["deploy"]["run"] == "4", "the run that has it"
    assert "published refunds.json" in " ".join(_said_on(held.tracker, held.ref))


def test_a_run_nobody_could_look_inside_delivers_nothing_yet(held):
    held.state.forge = Runs(None, [_run(4, "c4", "success")], contains={(MERGE, "c4"): True})

    out = _recheck()

    assert out.data["delivered"] == [] and "could not be read" in out.message


def test_the_look_reads_the_contents_of_a_bounded_number_of_runs():
    runs = [_run(i, f"c{i}", "success") for i in range(9, 0, -1)]
    forge = Runs({str(i): {} for i in range(1, 10)}, runs,
                 contains={(MERGE, f"c{i}"): True for i in range(1, 10)})
    asked: list[str] = []
    listed = forge.run_artefacts
    forge.run_artefacts = lambda *, run: asked.append(run) or listed(run=run)

    found = later_deploy.look(forge, merge_sha=MERGE, workflow="deploy.yml", branch="main",
                              expected=[_expects("refunds.json")])

    assert found.proof is None and len(asked) == later_deploy.RUNS_OPENED


# ── 6. the forge port, on each row ─────────────────────────────────────────────────────────────

def _zip(*names) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        for name in names:
            z.writestr(name, "x")
    return held.getvalue()


def test_github_lists_a_runs_artefacts_and_reads_the_names_inside_one(monkeypatch):
    from beeverforge.adapters.forge.github import ARTEFACT_BYTES, GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/app"
    asked: list[list[str]] = []

    def gh(args, timeout=120, *, stdin=None):
        asked.append(list(args))
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
            "total_count": 2, "artifacts": [
                {"id": 1, "name": "records", "size_in_bytes": 90, "expired": False},
                {"id": 2, "name": "images", "size_in_bytes": ARTEFACT_BYTES + 1}]}))

    monkeypatch.setattr(forge, "_gh", gh, raising=False)
    monkeypatch.setattr(forge, "_gh_bytes", lambda args, timeout: _zip("out/refunds.json"),
                        raising=False)

    first, second = forge.run_artefacts(run="7")

    assert asked[0][1].startswith("repos/acme/app/actions/runs/7/artifacts?per_page=")
    assert (first["name"], second["name"]) == ("records", "images")
    assert forge.artefact_files(run="7", artefact=first, timeout=5) == ["out/refunds.json"]
    assert forge.artefact_files(run="7", artefact=second, timeout=5) is None, "too large to open"
    monkeypatch.setattr(forge, "_gh_bytes", lambda args, timeout: b"not a zip", raising=False)
    assert forge.artefact_files(run="7", artefact=first, timeout=5) is None


def test_github_that_holds_more_artefacts_than_one_page_says_it_did_not_read_them_all(monkeypatch):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/app"
    monkeypatch.setattr(forge, "_gh", lambda args, timeout=120, **_k: SimpleNamespace(
        returncode=0, stderr="", stdout=json.dumps({"total_count": 300, "artifacts": [
            {"id": 1, "name": "a", "size_in_bytes": 1}]})), raising=False)
    monkeypatch.setattr(forge, "_gh_bytes", lambda args, timeout: _zip("other.json"),
                        raising=False)

    seen = run_contents.look(forge, run="7", expected=[_expects("refunds.json")])
    assert seen.unknown and not seen.missing


def test_azure_devops_lists_a_builds_artefacts_and_reads_the_names_inside_each_kind(monkeypatch):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge.__new__(AzureReposForge)
    forge.repo, forge.organization, forge.project = "app", "acme", "Acme"

    class _Client:
        def values(self, path, *, params=None, project_scoped=True, api_version=None, timeout=60):
            if path == "build/builds/41/artifacts":
                return [{"id": 1, "name": "records", "resource": {
                            "type": "PipelineArtifact", "data": "ABC123"}},
                        {"id": 2, "name": "drop", "resource": {
                            "type": "Container", "data": "#/99/drop"}},
                        {"id": 3, "name": "share", "resource": {"type": "FilePath"}}]
            assert path == "resources/Containers/99" and not project_scoped
            assert params["itemPath"] == "drop"
            return [{"path": "drop", "itemType": "folder"},
                    {"path": "drop/app.zip", "itemType": "file"}]

        def call(self, method, path, *, params=None, timeout=60, **_k):
            assert (path, params["fileId"], params["artifactName"]) == (
                "build/builds/41/artifacts", "ABC123", "records")
            return {"items": [{"path": "/refunds.json", "blob": {"size": 3}}]}

    monkeypatch.setattr(forge, "_client", lambda: _Client(), raising=False)
    rows = forge.run_artefacts(run="41")

    assert [x["name"] for x in rows] == ["records", "drop", "share"]
    files = [forge.artefact_files(run="41", artefact=x, timeout=5) for x in rows]
    assert files == [["refunds.json"], ["drop/app.zip"], None]


def test_the_local_forge_runs_no_pipeline_and_cannot_list_one(tmp_path):
    from beeverforge.adapters.forge.base import lists_a_run
    from beeverforge.adapters.forge.local import LocalForge

    assert not lists_a_run(LocalForge("acme", str(tmp_path)))
    assert lists_a_run(Runs({})) and not lists_a_run(object())
