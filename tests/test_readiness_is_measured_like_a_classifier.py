"""The door before the lane is measured like a classifier, and an escape is routed by its cause
(ready-before-the-lane §4 and §5).

THE RULE THIS FILE HOLDS:
  * `tools/evaluate_readiness.py` replays the contract and the rehearsal over cards whose outcome is
    known, with no run and no write, and says per card what was expected, the verdict, what is
    missing and its cause — and the totals CAUGHT, MISSED and WRONGLY REFUSED. On the repository's
    small generic fixture, with the model's answers recorded, it gives the numbers the fixture was
    built for; in a deployment it reads the deployment's registry, repository cache and model;
  * two counters are kept in production: ESCAPED — a run that ended without delivery for a cause
    the door should have caught, with the verdict the card had, the builder's finding and what the
    run cost — and FALSE HOLDS — a card refused, started by an admin's force unchanged, and
    delivered; both are shown on the costs read and the operators' view;
  * a run that delivered nothing because the deployment lacks a capability is told to the operators
    and to the card's requester, and escapes.
Generic examples only: the labelled history of a real project lives in its deployment.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import refinement
from beeverforge.runtime import ready
from tests import the_git_bed

pytestmark = pytest.mark.the_door
git_bed = the_git_bed.git_bed

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "ready_before_the_lane"
TOOL = ROOT / "tools" / "evaluate_readiness.py"


def _tool():
    """The replay tool, imported from its path as a deployment's worker runs it."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("evaluate_readiness", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("evaluate_readiness", module)
    spec.loader.exec_module(module)
    return module


def _offline(*extra: str) -> list[str]:
    return ["--cards", str(FIXTURE / "cards.json"), "--labels", str(FIXTURE / "labels.json"),
            "--code", str(FIXTURE / "code"), "--context", str(FIXTURE / "context"), *extra]


# ── the replay ──────────────────────────────────────────────────────────────────────────────────

def test_the_replay_counts_what_it_caught_missed_and_wrongly_refused(capsys, monkeypatch):
    """On the generic fixture: five stopped cards caught — material only a comment held, a module
    the card names that nobody wrote, a document the contract cites and nobody filed, a criterion
    only a person can verify and nobody accepted, another card's delivery the card is written
    against — one stopped card missed (its plan held: the decision it lacked is nobody's file), and
    two delivered cards wrongly refused, SAID BY CAUSE: one for its content, and one for the
    rehearsal's own failure — a plan that changes a file the card never named — which is the
    factory's and is never counted as the card's content. And the cards the first door refused for
    nothing all start (`test_the_replay_starts_what_the_first_door_refused_for_nothing`). No model
    is asked: the answers are recorded."""
    from beeverforge.adapters.agent import registry as harnesses

    monkeypatch.setitem(harnesses.HARNESSES, "claude_code",
                        lambda **kw: pytest.fail("the replay asked a model it was given answers"))

    assert _tool().main(_offline("--answers", str(FIXTURE / "answers.json"), "--json")) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["totals"] == {"cards": 15, "caught": 5, "missed": 1, "wrongly_refused": 2,
                                "refused_by_cause": {"card-content": 1, "platform-capability": 1},
                                "made_deliverable": 1, "made_deliverable_start": 1,
                                "could_not_run": 0, "unlabelled": 0, "stopped": 6,
                                "delivered_clean": 8}
    by = {c["ref"]: c for c in report["cards"]}
    assert by["#102"]["verdict"] == "refuse" and by["#102"]["cause"] == "card-content"
    assert by["#102"]["pasted"] == 1, "the door would file the table pasted in its thread"
    assert "src/export/xlsx_writer.py" in " ".join(by["#103"]["missing"])
    assert by["#104"]["kind"] == "contract" and by["#104"]["verdict"] == "start"
    assert by["#105"]["kind"] == "contract" and by["#105"]["verdict"] == "refuse"
    assert {c["expected"] for c in report["cards"]} == {"start", "refuse", "start-now"}
    assert by["#115"]["expected"] == "start-now" and by["#115"]["verdict"] == "start", (
        "it stopped when the builder could not open the product's documents; it is lent them now")
    assert by["#111"]["verdict"] == "refuse" and "verified by a person" in by["#111"]["missing"][0]
    assert by["#113"]["verdict"] == "refuse" and by["#113"]["cause"] == "wait"
    assert by["#103"]["cause"] == "card-content", "the card names the module: its content"
    assert by["#114"]["verdict"] == "refuse" and by["#114"]["cause"] == "platform-capability", (
        "only the plan named the file: the rehearsal's own failure, the factory's")


def test_the_replay_starts_what_the_first_door_refused_for_nothing(capsys):
    """MEASURED ON ONE REAL PROJECT, AND KEPT HERE AS GENERIC CARDS: the first door refused three
    quarters of the cards that had been delivered, for a section worded with a note of where in it,
    a passage quoted without its markup, a document of the code repository cited as the product's,
    a criterion about a document with no word for "proven by reading", a screen word in a project
    whose gate's command does not say "browser", a test under a folder the card creates, and a part
    of a criterion another card builds. Each of these cards starts."""
    assert _tool().main(_offline("--answers", str(FIXTURE / "answers.json"), "--json")) == 0
    by = {c["ref"]: c for c in json.loads(capsys.readouterr().out)["cards"]}

    for ref in ("#108", "#109", "#110", "#112"):
        assert by[ref]["verdict"] == "start" and by[ref]["kind"] == "rehearsed", (ref, by[ref])
        assert by[ref]["missing"] == []


def test_recorded_answers_and_nowhere_to_record_never_ask_the_model(capsys, tmp_path,
                                                                    monkeypatch, git_bed):
    """`--answers` with no `--record`, in a deployment: a card the set has no answer for COULD NOT
    RUN. It is not asked — a "replay without the model" that asked one, and threw the answer away,
    was measured the hard way."""
    asked = _a_deployment(tmp_path, monkeypatch, git_bed)
    answers = json.loads((FIXTURE / "answers.json").read_text())
    answers.pop("#101")
    (tmp_path / "answers.json").write_text(json.dumps(answers))

    _tool().main(["--cards", str(FIXTURE / "cards.json"), "--labels", str(FIXTURE / "labels.json"),
                  "--project", "invoices", "--answers", str(tmp_path / "answers.json"), "--json"])
    report = json.loads(capsys.readouterr().out)

    assert asked == [], "no model was asked"
    assert {c["ref"]: c["verdict"] for c in report["cards"]}["#101"] == "could-not-run"


def test_a_live_run_records_after_every_card_and_is_never_paid_for_twice(capsys, tmp_path,
                                                                        monkeypatch, git_bed):
    """`--record` is read first and written after every card: a run that stopped is started again
    with the same command and asks only for what it has no answer for. `--shard i/n` and `--only`
    judge a part of the set, so several processes share one."""
    asked = _a_deployment(tmp_path, monkeypatch, git_bed, killed_at="#103")
    record = tmp_path / "recorded.json"
    common = ["--cards", str(FIXTURE / "cards.json"), "--labels", str(FIXTURE / "labels.json"),
              "--project", "invoices", "--record", str(record), "--json"]

    # KILLED AT ITS SECOND CARD: what the first one answered is already on disk
    with pytest.raises(KeyboardInterrupt):
        _tool().main([*common, "--only", "101,103"])
    capsys.readouterr()
    assert sorted(json.loads(record.read_text())) == ["#101"], "written after EVERY card"

    # STARTED AGAIN WITH THE SAME COMMAND: only the card it has no answer for is asked
    _tool().main([*common, "--only", "101,103"])
    first = json.loads(capsys.readouterr().out)
    assert asked == ["#101", "#103", "#103"], "the card it was killed at, and never the first again"
    assert sorted(json.loads(record.read_text())) == ["#101", "#103"]
    assert [c["ref"] for c in first["cards"]] == ["#101", "#103"]

    _tool().main([*common, "--shard", "0/2"])
    again = json.loads(capsys.readouterr().out)
    assert [c["ref"] for c in again["cards"]] == ["#101", "#103", "#105", "#107", "#109", "#111",
                                                  "#113", "#115"]
    assert asked.count("#101") == 1 and asked.count("#103") == 2, "never paid for twice"
    assert "#105" not in asked, "decided by its contract: no model"
    assert {"#107", "#109", "#111", "#113"} <= set(json.loads(record.read_text()))


def test_the_replay_says_its_totals_in_words_too(capsys):
    _tool().main(_offline("--answers", str(FIXTURE / "answers.json")))
    out = capsys.readouterr().out
    assert "CAUGHT 5  MISSED 1  WRONGLY REFUSED 2" in out
    assert "wrongly refused, by cause: card-content 1, platform-capability 1" in out
    assert "MADE DELIVERABLE 1 of 1 start" in out
    assert "#103" in out and "src/export/xlsx_writer.py" in out


def test_a_card_with_no_answer_and_no_model_could_not_run_and_is_counted_apart(capsys, tmp_path):
    answers = json.loads((FIXTURE / "answers.json").read_text())
    answers.pop("#101")
    (tmp_path / "answers.json").write_text(json.dumps(answers))

    _tool().main(_offline("--answers", str(tmp_path / "answers.json"), "--json"))
    report = json.loads(capsys.readouterr().out)

    assert report["totals"]["could_not_run"] == 1
    assert {c["ref"]: c["verdict"] for c in report["cards"]}["#101"] == "could-not-run"


def _a_deployment(tmp_path, monkeypatch, git_bed, *, killed_at: str = "") -> list[str]:
    """A deployment the replay reads with `--project invoices`: its registry entry, the fixture's
    trees served from the bed as a forge serves its own, and a model behind its harness that
    answers each card with the fixture's recorded answer. Returns the refs the model was asked.
    `killed_at`: the card at which the run is killed, the first time it is asked."""
    import beeverforge.credentials as credentials
    import beeverforge.factory as factory
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    for name in ("code", "context"):
        the_git_bed.a_served_tree(git_bed, FIXTURE / name, tmp_path / name)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(
                            tmp_path / ("context" if "context" in str(repo) else "code")))
    monkeypatch.setattr(credentials, "forge_token", lambda: None)
    monkeypatch.setattr(factory, "github_app_token_from_env", lambda: None)
    ProjectRegistry().add(Project(name="invoices", repo_path=str(tmp_path / "w"),
                                  tracker=ProviderRef(kind="github", repo="acme/invoices"),
                                  product=ProductConfig(docs_repo="acme/invoices-context")))
    recorded = json.loads((FIXTURE / "answers.json").read_text())
    asked: list[str] = []

    class _Model:
        def ask(self, *, sandbox, workspace, prompt, phase="ask"):
            from beeverforge.contracts import AgentRunResult

            ref = next(r for r in recorded if f"# Ticket {r}:" in prompt)
            if ref == killed_at and ref not in asked:
                asked.append(ref)
                raise KeyboardInterrupt("the run was killed")
            asked.append(ref)
            return AgentRunResult(ok=True, summary=recorded[ref])

    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: _Model())
    return asked


def test_the_replay_reads_a_deployment_and_records_what_its_model_answered(
        capsys, tmp_path, monkeypatch, git_bed):
    """`--project`: the deployment's registry entry, the card's checkout through its repository
    cache, the product's documents, and the model behind its harness — with nothing written to any
    card, and every answer kept with `--record` so the set replays without the model."""
    asked = _a_deployment(tmp_path, monkeypatch, git_bed)
    recorded = json.loads((FIXTURE / "answers.json").read_text())

    _tool().main(["--cards", str(FIXTURE / "cards.json"), "--labels",
                  str(FIXTURE / "labels.json"), "--project", "invoices", "--json",
                  "--record", str(tmp_path / "recorded.json")])
    report = json.loads(capsys.readouterr().out)

    assert sorted(asked) == sorted(recorded), "one model call per card nobody built by contract"
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import product_material

    assert product_material.last_lent(ProjectRegistry().get("invoices"), "#101") is None, (
        "NO WRITE: a replay's rehearsal is no run, and the deployment's record of what each run "
        "was lent does not say one was")
    assert report["totals"]["caught"] == 5 and report["totals"]["wrongly_refused"] == 2
    assert report["totals"]["made_deliverable_start"] == 1
    assert sorted(json.loads((tmp_path / "recorded.json").read_text())) == sorted(recorded)


# ── the two counters ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    for name, value in {"BEEVERFORGE_BOARD_DB": "board.db", "BEEVERFORGE_REGISTRY": "reg.yaml",
                        "BEEVERFORGE_LOG_DIR": "logs", "BEEVERFORGE_STATE_DIR": "state",
                        "BEEVERFORGE_METRICS_DB": "metrics.db"}.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en", lane=1,
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=["po-admin-7"])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _card(project, title: str = "Map the pricing rules") -> str:
    from beeverforge.adapters.board import build_board

    ref = _tracker(project).create_ticket(
        title=title, body="## Objective\n\nMap them.\n\n## Acceptance criteria\n\n- Mapped.\n",
        author="requester-3")
    build_board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


FINDING = {"needed": "the pricing rules spreadsheet", "looked": ["docs/", "src/pricing"],
           "unblocks": "file the spreadsheet with the requirement", "by": "builder"}


def test_a_run_that_discovered_its_card_needs_refinement_is_counted_as_escaped(store):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _card(store)
    ready.record(store, ready.Verdict(card=ref, digest="d1", ready=True, kind=ready.REHEARSED,
                                      code_commit="c1"))

    asyncio.run(acts.end_for_refinement(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement", note="changed nothing",
        finding=FINDING, cause=refinement.CARD_CONTENT, cost_usd=1.25)))

    counted = ready.counters(store)
    assert counted["escaped"] == 1 and counted["false_holds"] == 0
    [row] = counted["rows"]
    assert row["cause"] == refinement.CARD_CONTENT and row["cost_usd"] == 1.25
    assert row["finding"]["needed"] == "the pricing rules spreadsheet"
    assert row["verdict"]["kind"] == ready.REHEARSED and row["verdict"]["ready"] is True


def test_a_broken_environment_is_no_escape(store):
    ref = _card(store)
    assert not ready.escaped(store, ref, cause=refinement.ENVIRONMENT, reason="docker down")
    assert ready.counters(store)["escaped"] == 0


def test_a_card_refused_forced_unchanged_and_delivered_is_a_false_hold_counted_once(store):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _card(store)
    ready.record(store, ready.Verdict(card=ref, digest="d1", ready=False, kind=ready.REHEARSED,
                                      said="It cannot start yet: criterion 1 needs a table.",
                                      code_commit="c1"))
    ready.force(store, ref, by="po-admin-7", digest="d1")

    for _ in range(2):
        asyncio.run(acts.settle_ticket(HoldSyncInput(project="acme", issue=ref, state="merged",
                                                     note="merged")))

    counted = ready.counters(store)
    assert counted["false_holds"] == 1, "counted once per card and text"
    assert counted["rows"][0]["refused"]["said"].startswith("It cannot start yet")


def test_a_forced_card_whose_text_changed_since_its_refusal_is_no_false_hold(store):
    ref = _card(store)
    ready.record(store, ready.Verdict(card=ref, digest="d1", ready=False, said="no"))
    ready.force(store, ref, by="po-admin-7", digest="d2")
    assert not ready.delivered(store, ref) and ready.counters(store)["false_holds"] == 0


def test_the_costs_read_and_the_operators_view_show_both_counters(store):
    from beeverforge.api.metrics_view import cost_dashboard
    from beeverforge.floor.ladder import FloorInputs, state
    from beeverforge.floor.reading import _projects

    ref = _card(store)
    ready.escaped(store, ref, cause=refinement.CARD_CONTENT, reason="changed nothing",
                  cost_usd=0.5, once="run-1")
    ready.record(store, ready.Verdict(card=ref, digest="d1", ready=False, said="no"))
    ready.force(store, ref, by="po-admin-7", digest="d1")
    ready.delivered(store, ref)

    costs = cost_dashboard(project="acme")["readiness"]
    assert costs["read"] is True and costs["escaped"] == 1 and costs["false_holds"] == 1
    assert costs["verdicts"]["forced:ready"] == 1

    rows = _projects()
    [mine] = [r for r in rows if r["name"] == "acme"]
    assert mine["readiness"]["escaped"] == 1 and mine["readiness"]["false_holds"] == 1
    floor = state(FloorInputs(projects=rows, jobs=[]))
    assert floor.per_project["acme"]["readiness"] == {
        "escaped": 1, "false_holds": 1, "held": 0, "would_have_held": 0, "caught": 0,
        "ended_unsaid": 0, "plans_recorded": 0, "plans_compared": 0, "plans_matched": 0,
        "door": "gate", "rows": mine["readiness"]["rows"][:10]}


def test_a_store_that_would_not_answer_is_said_as_unknown_never_as_zero(store, monkeypatch):
    from beeverforge.api.metrics_view import readiness_block

    assert readiness_block([], "acme", failed=RuntimeError("down"))["escaped"] is None
    monkeypatch.setattr(ready, "_sink", lambda: SimpleNamespace(
        records_under=lambda *a: (_ for _ in ()).throw(RuntimeError("down"))))
    assert ready.counters(store) is None


# ── if one escapes: routed by its cause ─────────────────────────────────────────────────────────

def test_a_capability_the_run_lacked_is_told_to_the_operators_and_the_requester_and_escapes(
        store, monkeypatch):
    """The run delivered nothing because this deployment could not lend it what it needed: its
    park stays a park about the run, the operators are told with the finding, the requester is told
    plainly that the factory cannot do this yet — and the escape is counted with its cost."""
    import beeverforge.factory as factory
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    told: list[str] = []
    monkeypatch.setattr(factory, "notifier_for_project", lambda row: SimpleNamespace(
        notify=lambda *, message, level="info": told.append(message)))
    ref = _card(store)

    asyncio.run(acts.mark_needs_action(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement",
        note="the box could not be lent the product's documents",
        cause=refinement.PLATFORM_CAPABILITY, finding=FINDING, cost_usd=2.0)))

    [operators] = told
    assert f"#{ref}" in operators and "lent the product's documents" in operators
    said = [c.body for c in _tracker(store).comments(ref) or []]
    assert any("cannot do this card yet" in c for c in said), said
    counted = ready.counters(store)
    assert counted["escaped"] == 1 and counted["rows"][0]["cost_usd"] == 2.0


def test_a_card_content_end_is_still_the_product_owners_and_escapes(store, monkeypatch):
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    asked: list = []
    monkeypatch.setattr(endings, "ask_the_product_owner",
                        lambda *a, **kw: asked.append(kw) or "asked")
    ref = _card(store)

    asyncio.run(acts.end_for_refinement(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement", note="changed nothing",
        finding=FINDING, cause=refinement.CARD_CONTENT, cost_usd=0.75)))

    assert len(asked) == 1, "the product owner takes it to its requester"
    assert ready.counters(store)["escaped"] == 1
