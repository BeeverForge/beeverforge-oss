"""#740 — `box prove` asks the harness one question on a box that runs an image too.

The container box's proof used to stop at "the {route} route is complete" once the route's
variables were present inside the box. Measured in #740: harness 2.1.309 in the image refused a
`claude setup-token` token under an organisation requirement from its own settings, the proof
said PROVEN, and the first job parked as `agent auth failed`. A variable's presence does not show
the harness accepts it; only an answer does.

WHAT IS PROVEN HERE:

  · a box that runs an image is asked one question, after the route check;
  · a credential the harness refuses fails the proof with the harness's own words, and the remedy
    is about the credential this box carries, not a sign-in on this machine;
  · a vendor or network failure of that question stays advisory;
  · a route already shown missing is not asked — that finding already names the cause;
  · a route that names no variable, or that the box could not be asked about, is still asked;
  · the remedy names the two things that can be wrong: the credential, and the harness version.

AND, THROUGH THE CLOSURE `box_probes` BUILDS AND THE ADAPTER THE PROJECT RUNS (the second half of
this file, where only the box is a double):

  · the question is run in the box the proof built, at the path that box gives the harness, and
    what it cost is recorded;
  · it runs on the planner tier, the smaller of the two model tiers a deployment sets, on each of
    the four harnesses the core ships;
  · it is stopped at a short wall of its own on both box kinds, and a harness that did not answer
    in time is reported as that, advisory, with the seconds it was given;
  · the harness's own words reach the finding in both shapes a CLI can print a refusal in.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

_REFUSED = ("not signed in — Unable to verify organization for the current authentication token. "
            "This machine requires organization 0000-uuid but the token could not be validated.")


def _probes(**over):
    """A container box whose image stations are green and whose route is complete inside it."""
    from beeverforge.box_prove import Probes

    base = dict(
        honours_image=True,
        resolve_digest=lambda img: "sha256:" + "a" * 64,
        image_platform=lambda img: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda img: {},
        run_in_box=lambda cmd: (0, ""),
        harness_reachable=lambda: (True, "200"),
        setup_commands=list,
        validate_commands=lambda: {"test": "true"},
        harness_name=lambda: "claude",
        env_in_box=lambda names: {n: "x" for n in names},
        harness_answers=lambda: (True, "READY", ""),
    )
    base.update(over)
    return Probes(**base)


def _answer(proof):
    return next(f for f in proof.findings if f.check == "harness answer")


def test_a_box_that_runs_an_image_asks_the_harness_after_the_route_check():
    from beeverforge.box_prove import prove

    calls = []

    def _answers():
        calls.append(1)
        return True, "READY", ""

    proof = prove("myapp", "an-image", _probes(harness_answers=_answers))

    assert calls == [1]
    checks = [f.check for f in proof.findings]
    assert "harness answer" in checks
    assert checks.index("harness auth") < checks.index("harness answer")
    answer = _answer(proof)
    assert answer.ok and "READY" in answer.message
    assert proof.ok, [f.message for f in proof.findings if not f.ok]


def test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words():
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image", _probes(harness_answers=lambda: (False, _REFUSED, "auth")))

    assert not proof.ok
    failures = proof.failures()
    refused = [f for f in failures if "Unable to verify organization" in f.message]
    assert refused and refused[0].check == "harness answer"
    # THE REFUSAL IS THE ONLY FAILURE, AND THE ROUTE STATION KEEPS WHAT IT MEASURED. This line was
    # `not any("route is complete" in f.message for f in failures)`, which could not fail: the
    # route finding is ok, so it is never among the failures (review of #865).
    assert [f.check for f in failures] == ["harness answer"]
    route = next(f for f in proof.findings if f.check == "harness auth")
    assert route.ok and "route is complete" in route.message
    assert "sign in" not in refused[0].remedy
    assert "die on the same line" in refused[0].remedy


@pytest.mark.parametrize("cause,detail", [
    ("", "API Error: 529 overloaded_error"),
    ("rate_limit", "the harness is rate limited (resets 2026-09-11T22:00) — usage limit reached"),
])
def test_a_vendor_or_network_failure_stays_advisory_on_a_box_that_runs_an_image(cause, detail):
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image", _probes(harness_answers=lambda: (False, detail, cause)))

    answer = _answer(proof)
    assert not answer.ok and answer.advisory
    assert answer in proof.advisories()
    assert answer not in proof.failures()
    assert proof.ok, [f.message for f in proof.failures()]


def test_a_route_missing_its_variables_is_not_asked_on_a_box_that_runs_an_image():
    from beeverforge.box_prove import prove

    calls = []

    def _answers():
        calls.append(1)
        return True, "READY", ""

    proof = prove("myapp", "an-image", _probes(env_in_box=lambda names: {},
                                                harness_answers=_answers))

    assert calls == []
    route = next(f for f in proof.findings if f.check == "harness auth")
    assert not route.ok
    assert not any(f.check == "harness answer" for f in proof.findings)


def _a_route_that_names_no_variable():
    from beeverforge.adapters.agent.routes import AuthRoute

    return AuthRoute(name="kimi")


@pytest.mark.parametrize("over,route_says", [
    (dict(auth_route=_a_route_that_names_no_variable, env_in_box=lambda names: {}),
     "the kimi route is complete"),
    (dict(env_in_box=lambda names: None), "was not checked inside this box"),
], ids=["a route that names no variable", "a route the box could not be asked about"])
def test_a_route_with_nothing_to_check_is_still_asked_and_a_refusal_fails_the_proof(
        over, route_says):
    """The two ways the route station passes without having seen a variable: the route names none
    (`AuthRoute.requires` is empty, as for a harness whose credentials the core does not know),
    or the box did not answer the presence probe. `route` is an `AuthRoute` in both, never None:
    `Probes.auth_route` always returns one, and the station above reads `route.name` first."""
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image",
                  _probes(harness_answers=lambda: (False, _REFUSED, "auth"), **over))

    route = next(f for f in proof.findings if f.check == "harness auth")
    assert route.ok and route_says in route.message
    assert not proof.ok
    (refused,) = proof.failures()
    assert refused.check == "harness answer"
    assert "Unable to verify organization" in refused.message
    assert refused.remedy and "sign in" not in refused.remedy


def test_the_remedy_names_the_credential_and_the_harness_version():
    """The two things that can be wrong when the harness refuses inside a box that runs an image.
    In #740 it was the second: the same token was accepted by harness 2.1.326 and refused by
    2.1.309, the version in the worker image's toolbox, so a remedy that named the credential
    alone would have sent its reporter to replace a token that was valid."""
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image", _probes(harness_answers=lambda: (False, _REFUSED, "auth")))

    (refused,) = proof.failures()
    assert "box.env" in refused.remedy, "the credential is no longer named"
    assert "worker image" in refused.remedy, (
        "the harness version, which is what refused the token in #740, is not named")


# ── the real closure and the real adapter, over a box double ────────────────────────────────────
#
# Everything above hands `prove` a `harness_answers` double. What follows runs the closure that
# `box_probes` builds and the adapter `build_executor` returns for the project, so a cut in either
# is seen. Only the box is a double: no container is started here, so what a real container holds
# in its environment is not shown by these tests.

#: `(harness, the planner tier's model, the model the project's tickets run)`.
_HARNESSES = [
    ("claude_code", "the-small-tier", "the-tickets-model"),
    ("codex", "the-small-tier", "the-tickets-model"),
    ("kimi", "the-small-tier", "the-tickets-model"),
    ("opencode", "anthropic/the-small-tier", "anthropic/the-tickets-model"),
]

#: The harness's words in #740, as the issue records them.
_ORG = ("Unable to verify organization for the current authentication token.\n"
        "This machine requires organization 0000-uuid but the token could not be validated.")


class _Box:
    """A box that records what was run in it, and answers each command with `said`."""

    def __init__(self, workspace, said):
        self.workspace, self.said, self.ran = workspace, said, []

    def prepare(self, **_kw):
        return self.workspace

    def cleanup(self, **_kw):
        pass

    def harness_path(self, name):
        return f"/opt/beeverforge-toolbox/bin/{name}"

    def run(self, *, workspace, command, timeout, on_output=None):
        self.ran.append((workspace, command, timeout))
        return self.said(command, timeout)

    def asked(self):
        """The commands that carried the proof's one question."""
        return [(w, c, t) for w, c, t in self.ran if "the single word READY" in c]


@contextmanager
def _real_probes(tmp_path, monkeypatch, said, *, harness="claude_code", model=None,
                 honours_image=True):
    """`box_probes` itself, for a project on `harness`, over a `_Box` that answers with `said`."""
    from beeverforge import box_prove
    from beeverforge.adapters.sandbox import registry as sandboxes
    from beeverforge.contracts.project import Project

    box, built = _Box(SimpleNamespace(path=str(tmp_path)), said), {}

    def build(kind, **kwargs):
        built.update(kwargs, kind=kind)
        return box

    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")  # its lock, never /var/lib
    monkeypatch.setattr(sandboxes, "installed_box_traits",
                        lambda _kind: SimpleNamespace(honours_image=honours_image))
    monkeypatch.setattr(sandboxes, "build_sandbox", build)
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    project = Project(name="myapp", repo_path=str(tmp_path), harness=harness, model=model)
    manifest = SimpleNamespace(base_branch="main", setup=[], validation={})
    with box_prove.box_probes(project, "an-image", repo_path=tmp_path, manifest=manifest,
                              key="myapp",
                              sandbox="container" if honours_image else "worktree") as probes:
        yield probes, box, built


def _claude_answers(word: str) -> str:
    from tests import claude_cli_output as cli

    return cli.stdout(cli.init_event(), cli.assistant_event(word, tokens=(12, 1)),
                      cli.result_event(word, cost=0.01, tokens=(12, 1)))


def _refused_in_the_stream() -> str:
    """The pinned CLI's own stream for a call it could not authenticate (measured with no
    credential, `tests/fixtures/claude_cli/`), saying the words of #740 where it said `Not logged
    in`. The issue records the words and not the stream they arrived in, so both shapes a CLI can
    print a refusal in are held: this one, and plain output with no result event."""
    from tests import claude_cli_output as cli

    init, said, result = cli.measured("stream-json-verbose.stdout.jsonl")
    said = {**said, "message": {**said["message"], "content": [{"type": "text", "text": _ORG}]}}
    return cli.stdout(init, said, {**result, "result": _ORG})


def test_the_question_is_run_in_the_box_the_proof_built_and_its_cost_is_recorded(
        tmp_path, monkeypatch):
    from beeverforge.observability.registry import deployment_metrics_sink

    with _real_probes(tmp_path, monkeypatch,
                      lambda command, timeout: (0, _claude_answers("READY"))) as (probes, box, built):
        answered = probes.harness_answers()

    assert answered == (True, "READY", "")
    assert built["kind"] == "container" and built["image"] == "an-image"
    ((workspace, command, _wall),) = box.asked()
    assert workspace is box.workspace, "the question ran outside the workspace the proof prepared"
    assert command.startswith("/opt/beeverforge-toolbox/bin/claude "), (
        "the harness was not run at the path the box gives it")
    (row,) = deployment_metrics_sink().records_of_kind("myapp", "agent_run")
    assert row["role"] == "prove" and row["ticket"] == "prove:myapp"
    assert row["harness"] == "claude_code" and row["cost_usd"] == 0.01


@pytest.mark.parametrize("harness,planner,tickets", _HARNESSES)
def test_the_question_runs_on_the_planner_tier_never_on_the_tickets_model(
        harness, planner, tickets, tmp_path, monkeypatch):
    """The planner tier is the smaller of the two model tiers a deployment sets (`plan cheap/fast,
    execute strong`, docs/configuration.md §10), and every shipped adapter's `ask` runs it. The
    core names no model of its own, so this is the smallest tier it can choose."""
    monkeypatch.setenv("BEEVERFORGE_PLANNER_MODEL", planner)

    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""),
                      harness=harness, model=tickets) as (probes, box, _built):
        probes.harness_answers()

    ((_workspace, command, _wall),) = box.asked()
    assert planner in command, f"the {harness} question did not name the planner tier's model"
    assert tickets not in command, f"the {harness} question ran the model the tickets run"


def _models_in(command: str) -> list[str]:
    """The `--model` the box was told to start the harness with, READ THE WAY THE HARNESS READS
    IT: the command is split as a shell splits it and the flag's value is taken, so a model's name
    turning up somewhere else in the command (the question, a path) cannot satisfy a test."""
    import shlex

    return [w.split("=", 1)[1] for w in shlex.split(command) if w.startswith("--model=")]


@pytest.mark.parametrize("harness,_planner,tickets", _HARNESSES)
def test_with_no_planner_tier_the_question_runs_the_model_the_tickets_run(
        harness, _planner, tickets, tmp_path, monkeypatch):
    """THE QUESTION MUST NAME A MODEL THE ROUTE SERVES, or it proves nothing about the route.

    The planner tier is `BEEVERFORGE_PLANNER_MODEL`, one value for the whole worker, and most
    deployments set none. The claude adapter keeps two model slots and the registry fills only
    `executor_model` on the executor build the proof asks through, while its `ask` reads the other
    slot (#919). So the question went out with no `--model`, and Claude Code asked the endpoint for
    its built-in default name: a 404 on a resource whose deployment carries another name, reported
    as "the harness did not answer: not signed in", with the project refused at the next pickup.
    codex, kimi and opencode already fall back to the model the project chose in that slot."""
    monkeypatch.delenv("BEEVERFORGE_PLANNER_MODEL", raising=False)

    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""),
                      harness=harness, model=tickets) as (probes, box, _built):
        probes.harness_answers()

    ((_workspace, command, _wall),) = box.asked()
    assert _models_in(command) == [tickets], harness


@pytest.mark.parametrize("harness,_planner,tickets", _HARNESSES)
def test_the_model_the_executor_environment_sets_is_asked_when_the_project_chose_none(
        harness, _planner, tickets, tmp_path, monkeypatch):
    """`BEEVERFORGE_EXECUTOR_MODEL` is the model the tickets run for a project that chose none
    (configuration §10), so it is the one the question has to name."""
    monkeypatch.setenv("BEEVERFORGE_EXECUTOR_MODEL", tickets)

    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""),
                      harness=harness) as (probes, box, _built):
        probes.harness_answers()

    ((_workspace, command, _wall),) = box.asked()
    assert _models_in(command) == [tickets], harness


@pytest.mark.parametrize("harness,_planner,_tickets", _HARNESSES)
def test_a_project_that_chose_no_model_is_asked_with_none(
        harness, _planner, _tickets, tmp_path, monkeypatch):
    """The regression side: a deployment that has not chosen a model must not get one invented.
    A `--model` out of nowhere would pin the question to whatever string this code made up."""
    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""),
                      harness=harness) as (probes, box, _built):
        probes.harness_answers()

    ((_workspace, command, _wall),) = box.asked()
    assert _models_in(command) == [], harness


@pytest.mark.parametrize("harness,_planner,tickets", _HARNESSES)
def test_a_project_with_a_model_per_role_is_asked_with_the_one_its_tickets_run(
        harness, _planner, tickets, tmp_path, monkeypatch):
    """`model` may be one value or one per role. The proof asks through the harness that writes
    the code, so the model is the executor's and not a judging role's."""
    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""), harness=harness,
                      model={"executor": tickets, "reviewer": "someone-elses-model"}
                      ) as (probes, box, _built):
        probes.harness_answers()

    ((_workspace, command, _wall),) = box.asked()
    assert _models_in(command) == [tickets], harness


def test_a_judging_role_that_chose_no_model_does_not_start_running_the_executors(
        tmp_path, monkeypatch):
    """The gap is filled on the proof's own instance and nowhere else. The claude adapter's `ask`
    is the primitive every judging role is built on, and a reviewer or tech lead that chose no
    model runs the CLI's default; filling `ask`'s fallback from the executor's slot would move
    them all onto `BEEVERFORGE_EXECUTOR_MODEL`, the tickets' model, in every deployment that sets
    it, and nobody asked for that."""
    from beeverforge.adapters.agent.registry import build_asker
    from beeverforge.contracts.project import Project

    monkeypatch.setenv("BEEVERFORGE_EXECUTOR_MODEL", "the-tickets-model")
    project = Project(name="myapp", repo_path=str(tmp_path), harness="claude_code")
    box = _Box(SimpleNamespace(path=str(tmp_path)), lambda command, timeout: (1, ""))

    build_asker(project, role="reviewer").ask(
        sandbox=box, workspace=box.workspace, prompt="a question", phase="review")

    ((_workspace, command, _wall),) = box.ran
    assert _models_in(command) == []


@pytest.mark.parametrize("honours_image", [True, False],
                         ids=["a box that runs an image", "a box that runs none"])
@pytest.mark.parametrize("harness,_planner,tickets", _HARNESSES)
def test_the_question_is_stopped_at_a_short_wall_of_its_own(
        harness, _planner, tickets, honours_image, tmp_path, monkeypatch):
    """Every adapter runs its CLI under the wall of a coding pass (`AGENT_TIMEOUT`, four hours)
    whatever the phase, so a harness that hung on the one question held the proof, and its lock,
    that long. A hang is the shape a trust-store fault takes (#122, `agent_answer.py`)."""
    with _real_probes(tmp_path, monkeypatch, lambda command, timeout: (1, ""), harness=harness,
                      model=tickets, honours_image=honours_image) as (probes, box, _built):
        probes.harness_answers()

    walls = [wall for _workspace, _command, wall in box.asked()]
    assert walls, "the harness ran nothing in the box"
    assert max(walls) <= 300, (
        f"the one question was given {max(walls)}s — a harness that hangs holds the proof that long")


@pytest.mark.parametrize("harness,_planner,tickets", _HARNESSES)
def test_a_harness_that_does_not_answer_in_time_is_reported_as_that_and_is_advisory(
        harness, _planner, tickets, tmp_path, monkeypatch):
    """The box stops the command at the wall it was given and says so (`timeout_result`). The
    adapters' own sentence for a wall names the coding pass's four hours, which this question was
    never given, so the proof says how long it waited in its own words. Not answering in time is
    not a refused credential: it is advisory, like any failure that is not `auth`."""
    from beeverforge import box_prove
    from beeverforge.adapters.sandbox.timeouts import timeout_result

    with _real_probes(tmp_path, monkeypatch, timeout_result, harness=harness,
                      model=tickets) as (probes, _box, _built):
        proof = box_prove.prove("myapp", "an-image",
                                _probes(harness_answers=probes.harness_answers))

    answer = _answer(proof)
    assert not answer.ok and answer.advisory
    assert "4h" not in answer.message, "the proof names the four-hour wall of a coding pass"
    assert f"within {box_prove.ONE_WORD_SECONDS}s" in answer.message, answer.message
    assert proof.ok, [f.message for f in proof.failures()]


@pytest.mark.parametrize("printed", [_refused_in_the_stream, lambda: _ORG + "\n"],
                         ids=["in the stream's result event", "as plain output, no result event"])
def test_the_harness_own_words_reach_the_proof_however_the_cli_printed_them(
        printed, tmp_path, monkeypatch):
    """Exit 1 both ways. With no result event the adapter still reads the cause (`auth`, from the
    lines that are not events), and its summary then describes the stream, not what the CLI said:
    the proof failed with "no result event in agent output" and none of the harness's words."""
    from beeverforge.box_prove import prove

    with _real_probes(tmp_path, monkeypatch,
                      lambda command, timeout: (1, printed())) as (probes, _box, _built):
        proof = prove("myapp", "an-image", _probes(harness_answers=probes.harness_answers))

    assert not proof.ok
    (refused,) = proof.failures()
    assert refused.check == "harness answer"
    assert "Unable to verify organization for the current authentication token" in refused.message
    assert "requires organization 0000-uuid" in refused.message
