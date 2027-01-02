"""A card that had no conflict and no repair is asked of the forge, of the box and of the model
exactly as it was before the rule "after a pass the merge is a person's": the same calls, in the
same order, with the same arguments.

WHY A TEST OF ITS OWN. The rule changes what happens AFTER a pass. Twice, a first build of it also
changed a card no pass had touched: one more `git rev-parse` in the box on a clean rebase, one more
GET before the watch's own merge, a refusal where the code before merged. Each was small and each
was found by a reviewer, not by a test. So the calls are recorded here, on three layers, and
compared with the lists THE CODE BEFORE THE RULE recorded with this same file
(`fixtures/the_calls_of_a_card_no_pass_touched.json`):

  * the first walk (`JobRunner.run`, real git): every method asked of the forge, every method asked
    of the box with the whole command, and every brief the builder and the reviewer were given;
    with the merge a person's and the platform's, the base still and moved, and the project's tests
    counted or not;
  * the job's watch (the real `JobWorkflow`): every activity it schedules and what it hands it, on
    the roads a merge takes with no pass made;
  * the merges that watch asks for, on the real Azure DevOps adapter over a recording client and on
    the real GitHub adapter over a recording `gh`.

A field that holds nothing is left out of both lists: one added since must be empty on such a card.

TO RECORD AGAIN, on a tree whose lists are the reference: delete the fixture and run
`RECORD_THE_CALLS=1 pytest <this file>` there. NEVER on a tree whose lists are in question.
"""
# ruff: noqa: F811 — `repo`, `env` and `_fresh` are fixtures, imported by name

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.worker import Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh, env  # noqa: F401

from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCheck,
    AgentRunResult,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
)
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import MergeCheckInput, ReviewPassInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_walking_skeleton import (  # noqa: F401
    FakeTracker,
    _git,
    _runner,
    _sizing_ticket_id,
    repo,
)

RECORDED = Path(__file__).parent / "fixtures" / "the_calls_of_a_card_no_pass_touched.json"
PR = "https://dev.azure.com/o/p/_git/repo/pullrequest/7"
GH_PR = "https://github.com/acme/app/pull/7"
HEAD = "a" * 40


def _the_same(road: str, calls) -> None:
    """Compare `calls` with what the code before the rule recorded for `road`, or record them."""
    calls = json.loads(json.dumps(calls, default=repr))
    known = json.loads(RECORDED.read_text()) if RECORDED.exists() else {}
    if os.environ.get("RECORD_THE_CALLS"):
        known[road] = calls
        RECORDED.write_text(json.dumps(known, indent=1, sort_keys=True) + "\n")
        return
    assert road in known, f"nothing was recorded for {road!r}"
    assert calls == known[road], f"{road}: a card no pass touched is not asked as it was"


def _what_it_holds(value):
    """`value` without the fields that hold nothing, at every depth."""
    if isinstance(value, dict):
        held = {k: _what_it_holds(v) for k, v in value.items()}
        return {k: v for k, v in held.items() if v not in (None, "", [], {}, False)}
    if isinstance(value, list):
        return [_what_it_holds(v) for v in value]
    return value


# ── the first walk ──────────────────────────────────────────────────────────────────────────────

class RecordingForge:
    """Every method the runner calls on its forge, with its arguments, and every capability it
    only asked about (a method this forge does not have is recorded as asked for)."""

    def __init__(self) -> None:
        self.calls, self.opened = [], None

    def _log(self, name, kw):
        self.calls.append([name, {k: (v if k != "body" else "<body>") for k, v in kw.items()}])

    def push_remote(self):
        self._log("push_remote", {})

    def pr_for_head(self, head, **kw):
        self._log("pr_for_head", {"head": head, **kw})
        return ""

    def open_pr(self, **kw):
        self._log("open_pr", kw)
        self.opened = {"body": kw.get("body")}
        return PR

    def pr_merged(self, **kw):
        self._log("pr_merged", kw)
        return False

    def pr_status(self, **kw):
        self._log("pr_status", kw)
        return "open"

    def pr_body(self, **kw):
        self._log("pr_body", kw)
        return (self.opened or {}).get("body")

    def set_pr_body(self, **kw):
        self._log("set_pr_body", kw)
        self.opened = {"body": kw.get("body")}
        return True

    def mergeable_state(self, **kw):
        self._log("mergeable_state", kw)
        return "clean"

    def __getattr__(self, name):
        if name in ("review_pr", "request_reviewers", "merge_pr", "disable_auto_merge",
                    "force_merge"):
            return lambda **kw: self._log(name, kw)
        if not name.startswith("_"):
            self._log("asked whether it has", {"name": name})
        raise AttributeError(name)


class Model:
    """The builder and the reviewer: what each is called for, and the digest of its whole brief."""

    def __init__(self, origin: Path, tmp: Path, moves_base: bool) -> None:
        self.origin, self.tmp, self.moves_base, self.calls = origin, tmp, moves_base, []

    def _log(self, what, *brief) -> None:
        # …less `asked`, a field added since, while it holds nothing (the module's rule)
        said = _scrubbed("\n".join(
            b.model_dump_json(exclude=_empty_since(b))
            if hasattr(b, "model_dump_json") else repr(b) for b in brief), self.tmp)
        self.calls.append([what, _digest(said)])

    def execute(self, *, sandbox, workspace, context):
        self._log("execute", context)
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        (workspace.path / "test_feature.py").write_text("def test_value(): ...\n")
        if self.moves_base:  # somebody merges another card while this one is built: no conflict
            (self.origin / "test_other.py").write_text("def test_other(): ...\n")
            _git(["add", "-A"], self.origin)
            _git(["commit", "-m", "another card"], self.origin)
            _git(["push", "origin", "main"], self.origin)
        return AgentRunResult(ok=True, summary="added", cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log):
        self._log("repair", context, failure_log)
        return AgentRunResult(ok=True)

    def review(self, *, sandbox, workspace, review_input):
        self._log("review", review_input)
        return ReviewResult(decision="approved", score=95, summary="it does what the card says",
                            acceptance=[AcceptanceCheck(criterion="the feature exists",
                                                        status="passed",
                                                        evidence="gate:test — the suite ran it")])


#: fields added to a review input since the calls were recorded: left out while they hold nothing
_ADDED_SINCE = ("asked", "decision", "said_since", "another_pass")


def _empty_since(brief) -> set | None:
    if type(brief).__name__ != "ReviewInput":   # the builder's brief always had these fields
        return {"asked"} if hasattr(brief, "asked") and not getattr(brief, "asked") else None
    left = {f for f in _ADDED_SINCE if not getattr(brief, f)}
    return left or None


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _scrubbed(text: str, tmp: Path) -> str:
    text = text.replace(str(tmp), "<tmp>")
    text = re.sub(r"\b[0-9a-f]{40}\b", "<sha>", text)
    return re.sub(r"/tmp/[\w./-]+|/var/[\w./-]+", "<tmp>", text)


def _recorded(box, tmp: Path) -> list:
    """Every public method asked of the box from here on, the whole command of a `run` included
    (its first words, and the digest of all of it)."""
    calls: list = []

    def watched(name, real):
        def asked(*args, **kw):
            said = _scrubbed(str(kw.get("command", "")), tmp)
            calls.append([name, said[:120], _digest(said)] if name == "run" else [name])
            return real(*args, **kw)
        return asked

    for name in dir(type(box)):
        if not name.startswith("_") and callable(getattr(type(box), name)):
            setattr(box, name, watched(name, getattr(box, name)))
    return calls


WALKS = [(policy, moves, counts) for policy in ("auto", "human") for moves in (False, True)
         for counts in (False, True)]


@pytest.mark.parametrize("policy, moves, counts", WALKS, ids=[
    f"{p}, the base {'moved' if m else 'still'}, tests {'counted' if c else 'not counted'}"
    for p, m, c in WALKS])
def test_the_first_walk_asks_the_forge_the_box_and_the_model_what_it_always_did(
        repo, tmp_path, policy, moves, counts):
    forge, model = RecordingForge(), Model(repo, tmp_path, moves)
    runner = _runner(repo, FakeTracker(_sizing_ticket_id("#30")),
                     Manifest(merge_policy=policy, validate={"test": "true", "security": "true"},
                              **({"test_inventory": "ls test_*.py 2>/dev/null; true"}
                                 if counts else {})),
                     tmp_path, agent=model, reviewer=model, forge=forge,
                     sandbox=WorktreeSandbox(root=tmp_path / "wt"))
    box = _recorded(runner.sandbox, tmp_path)

    result = runner.run("#30")

    assert result.state is JobState.PR_OPEN, result.note
    assert result.auto_merge is (policy == "auto")
    assert getattr(result, "pushed_after_review", "") == ""   # no such field before the rule
    assert (result.test_census_after is not None) is counts
    _the_same(f"the first walk | {policy} | {'moved' if moves else 'still'} | "
              f"{'counted' if counts else 'not counted'}",
              {"forge": json.loads(_scrubbed(json.dumps(forge.calls), tmp_path)), "box": box,
               "model": model.calls})


# ── the job's watch: what it asks, and with what ────────────────────────────────────────────────

_ASKED: list[MergeCheckInput] = []
#: whether the forge lands a merge it was asked for, and whether the watch's own lands
_LANDS = [True]
_HEALS: list[MergeCheckInput] = []
#: whether a reading comes back with a verdict
_READS = [True]


@activity.defn(name="merge_pr_saying_why")
async def mock_merge(inp: MergeCheckInput) -> str:
    _ASKED.append(inp)
    if _LANDS[0]:
        gate._MERGED.append(inp.pr_url)
    return ""


@activity.defn(name="force_merge_pr")
async def mock_self_heal(inp: MergeCheckInput) -> bool:
    _HEALS.append(inp)
    gate._MERGED.append(inp.pr_url)
    return True


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/12", auto_merge=head._AUTO[0],
                     validations=head._gates(("test", True)),
                     review=ReviewResult(decision="approved_with_findings", score=86,
                                         summary="one criterion only read"))


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    head._READS.append(inp)
    if not _READS[0]:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, note="the diff could not be read")
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=head.READ, auto_merge=head._MERGES[0])


_OURS = {"merge_pr_saying_why", "force_merge_pr", "run_job", "review_pr"}
MOCKS = [*(m for m in head.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_merge, mock_self_heal, mock_run_job, mock_review]


async def _armed_and_the_watch_completes_it(env, h):
    """The platform armed it, the forge reads it clean and never lands it: the self-heal."""


async def _armed_behind_its_base_then_completed(env, h):
    for _ in range(200):
        if gate._UPDATES:
            break
        await env.sleep(timedelta(seconds=30))
    gate._MSTATE[0] = "clean"


async def _a_person_merges(env, h):
    await head._at_the_gate(h)
    await answer_merge_gate(h, "merge", "", "ana")


async def _a_person_merges_and_the_watch_completes_it(env, h):
    _LANDS[0] = False
    await _a_person_merges(env, h)


async def _read_again_and_the_policy_merges(env, h):
    head._MERGES[0] = True
    await head._at_the_gate(h)
    await answer_merge_gate(h, "review", "", "ana")


async def _read_again_held_then_a_person_merges(env, h):
    await head._at_the_gate(h)
    await answer_merge_gate(h, "review", "", "ana")
    await head._at_the_gate(h, after=1, of=head._READS)
    await answer_merge_gate(h, "merge", "", "ana")


async def _read_again_to_nothing_then_a_person_merges(env, h):
    _READS[0] = False
    await _read_again_held_then_a_person_merges(env, h)


#: each road: whether the first decision armed it, what the forge says of its state, what is done,
#: and how many merges the gate's arm and the watch itself then ask for
WATCHES = {
    "armed, and the watch completes it":
        (True, "clean", _armed_and_the_watch_completes_it, 0, 1),
    "armed, behind its base, then completed":
        (True, "behind", _armed_behind_its_base_then_completed, 0, 1),
    "a person merges": (False, "blocked", _a_person_merges, 1, 0),
    "a person merges and the watch completes it":
        (False, "clean", _a_person_merges_and_the_watch_completes_it, 1, 1),
    "read again for a person, and the policy merges":
        (False, "blocked", _read_again_and_the_policy_merges, 1, 0),
    "read again for a person, held, and they merge":
        (False, "blocked", _read_again_held_then_a_person_merges, 1, 0),
    "read again for a person, to nothing, and they merge":
        (False, "blocked", _read_again_to_nothing_then_a_person_merges, 1, 0),
}


async def _what_it_scheduled(h) -> list:
    """Every activity the job scheduled and what it handed it, and every marker it recorded, in
    the order of its history; a turn of the watch repeated with nothing new is one."""
    said = []
    for event in (await h.fetch_history()).to_json_dict()["events"]:
        kind = event.get("activityTaskScheduledEventAttributes")
        if kind:
            handed = [json.loads(_decoded(p)) for p in kind["input"]["payloads"]]
            said.append([kind["activityType"]["name"], _what_it_holds(handed)])
        marker = event.get("markerRecordedEventAttributes")
        if marker:
            said.append(["marker", json.loads(json.dumps(
                [_decoded(p) for d in marker["details"].values() for p in d["payloads"]]))])
    text = json.dumps(said).replace(h.id, "<the job>").replace(
        h.first_execution_run_id or "<no run>", "<the run>")
    # a person's answer is sealed with the hour and a number used once
    return json.loads(re.sub(r"\bv1\.\d+\.[0-9a-f]+\.[0-9a-f]+", "<a seal>", text))


def _decoded(payload: dict) -> str:
    import base64

    return base64.b64decode(payload["data"]).decode()


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("road", list(WATCHES))
async def test_the_watch_asks_what_it_always_did_on_a_job_no_pass_was_made_on(env, road):
    armed, state, what_is_done, asks, completes = WATCHES[road]
    _ASKED.clear(), _HEALS.clear()
    _READS[0] = True
    gate._CI[0], gate._MSTATE[0], head._AUTO[0], _LANDS[0] = head.QUIET, state, armed, True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await what_is_done(env, h)
        done = await head._merged(h)

    assert done.state is JobState.MERGED and not head._REPAIRS and not head._ADJUSTS
    assert (len(_ASKED), len(_HEALS)) == (asks, completes)
    _the_same(f"the watch | {road}", await _what_it_scheduled(h))


# ── the merges it asks for, on the real adapters ────────────────────────────────────────────────

class _Org:
    """An Azure DevOps organisation that records what it is sent."""

    def __init__(self, head: str) -> None:
        self.head, self.sent = head, []

    def call(self, method, path, body=None, **kw):
        self.sent.append([method, path, body])
        if path == "connectionData":
            return {"authenticatedUser": {"id": "BOT"}}
        if method == "GET":
            return {"pullRequestId": 7, "status": "active", "mergeStatus": "succeeded",
                    "sourceRefName": "refs/heads/beeverforge/30",
                    "targetRefName": "refs/heads/main",
                    "lastMergeSourceCommit": {"commitId": self.head},
                    "repository": {"name": "repo", "project": {"id": "p"}}}
        return {}

    def values(self, path, **kw):
        self.sent.append(["GET", path, kw])
        return []


class _Ado(AzureReposForge):
    def __init__(self, org) -> None:
        self.org = org

    def _client(self):
        return self.org

    def _client_for(self, repo):
        return self.org


class _Gh(GitHubForge):
    """The GitHub adapter over a `gh` that records its arguments and answers an open, unarmed pull
    request at `head`."""

    def __init__(self, head: str) -> None:
        self.repo, self.head, self.sent = "acme/app", head, []

    def _gh(self, args, timeout=120, *, stdin=None):
        self.sent.append(list(args))
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "mergedAt": None, "autoMergeRequest": None, "state": "OPEN",
            "headRefOid": self.head, "mergeStateStatus": "CLEAN"}), "")

    def _repo_or_self(self, repo):
        return repo or self.repo


#: the merges a card no pass touched can meet, as the workflow asks for them: the activity, and
#: what it is handed besides the project and the pull request
ROADS = {
    "a person's Merge at the gate": ("merge_pr_saying_why", {}),
    "a person's Merge, on a job from before its sentence": ("merge_pr_now", {}),
    "the policy's merge after a re-review a person asked for": ("merge_pr_saying_why", {}),
    "the watch's own merge, the head as it was armed": ("force_merge_pr", {}),
    "the watch's own merge, the head moved by a person": ("force_merge_pr", {"moved": True}),
    "the watch's own merge, the head not on the answer": ("force_merge_pr", {"missing": True}),
    "the named check's merge, at the head it passed on": ("force_merge_pr", {"head": HEAD}),
    "whether it can be merged": ("pr_mergeable_state", {}),
}


@pytest.mark.parametrize("road", list(ROADS))
@pytest.mark.parametrize("which", ["azure-devops", "github"])
def test_the_watchs_merges_send_the_forge_what_they_always_did(monkeypatch, which, road):
    name, how = ROADS[road]
    stands_at = "" if how.get("missing") else "b" * 40 if how.get("moved") else HEAD
    forge = _Ado(_Org(stands_at)) if which == "azure-devops" else _Gh(stands_at)
    pr = PR if which == "azure-devops" else GH_PR
    monkeypatch.setattr(acts, "_forge_for", lambda project: forge)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: type("R", (), {"get": lambda s, n: n})())

    answer = asyncio.run(getattr(acts, name)(
        MergeCheckInput(project="p", pr_url=pr, head=how.get("head", ""))))

    sent = forge.org.sent if which == "azure-devops" else forge.sent
    assert sent or which == "azure-devops"
    _the_same(f"{road} | {which}", {"answer": answer, "sent": sent})


@pytest.mark.parametrize("which", ["azure-devops", "github"])
def test_the_first_walks_arming_sends_the_forge_what_it_always_did(which):
    forge = _Ado(_Org(HEAD)) if which == "azure-devops" else _Gh(HEAD)
    pr = PR if which == "azure-devops" else GH_PR

    forge.merge_pr(pr=pr), forge.pr_merged(pr=pr)

    _the_same(f"the first walk's arming | {which}",
              forge.org.sent if which == "azure-devops" else forge.sent)


def test_every_road_is_recorded():
    known = json.loads(RECORDED.read_text())
    assert len(known) == len(WALKS) + len(WATCHES) + 2 * len(ROADS) + 2
