"""The Tech Lead's tools over a real product (the local board, a real context repository) with what
lives outside the platform faked as the real ones answer: the forge, the engine's jobs, and the
catalogue's acts.

NOT A TEST FILE, so no shard owns it: the test files of the Tech Lead's tools import it from here.

THE FAKES ANSWER AS THE REAL ONES DO. The forge's `pr_ci_status` speaks the five words of the port
(`success`, `failure`, `pending`, `none`, `advisory`), `mergeable_state` the four (`clean`,
`behind`, `dirty`, `unknown`), `changed_files` answers `ChangedFile` rows, `rerun_failed` answers
`Reran` or raises `RerunRefused`, and `change_refs` the `ChangeRefs` of the three real rows. A fake
catalogue answers `Outcome`s.
"""

# ruff: noqa: F811 — `git_bed` is the fixture `a_session` needs, imported by name

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from beeverforge.actions.base import Outcome
from beeverforge.adapters.forge.base import ChangedFile, ChangeRefs, Reran
from beeverforge.contracts import Manifest, ReviewResult, RunResult, ValidationResult
from beeverforge.roles import techlead_tools
from beeverforge.roles.desk import Desk
from beeverforge.roles.hands import Hands
from beeverforge.roles.techlead_tools import TOOLS
from tests.a_product_session import Session, a_session, git_bed  # noqa: F401

TECH_LEAD = "techlead"
PR = "https://forge.example/acme/app/pull/7"
HEAD = "a" * 40
CARD_TEXT = {"title": "Closing pack: collect the ledger lines",
             "objective": "Finance gets every ledger line of the month in one place.",
             "criteria": [{"must": "collecting a month with 3 lines returns 3 lines",
                           "proof": "test"}]}


#: the result of a change no rule of the policy holds, read at `HEAD`
CLEAR = {"ticket_id": "7", "state": "pr_open", "read_at": HEAD,
         "validations": [ValidationResult(name="test", command="pytest", exit_code=0,
                                          passed=True)],
         "review": ReviewResult(decision="approved", score=90, summary="it does what was asked")}


class FakeForge:
    """One open pull request, and what a forge says about it."""

    def __init__(self) -> None:
        self.ci = "success"
        self.mergeable = "clean"
        self.status = "open"
        self.branch = "beeverforge/7"
        self.base = "main"
        self.head = HEAD
        self.files = [ChangedFile(path="src/app.py", how="CHANGED")]
        self.rerun: object = Reran(["build"])
        self.calls: list[str] = []
        self.asked_for: list[str] = []
        self.found: str | None = ""
        self.remote = "https://x-access-token:SECRET@forge.example/acme/app.git"

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        return self.status

    def pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        self.asked_for.append(head)
        return self.found

    def pr_ci_status(self, *, pr: str) -> str:
        self.calls.append("pr_ci_status")
        return self.ci

    def pr_checks(self, *, pr: str) -> list[dict]:
        return [{"name": "build", "bucket": "pass" if self.ci == "success" else "fail"}]

    def mergeable_state(self, *, pr: str) -> str:
        return self.mergeable

    def failed_ci_logs(self, *, pr: str) -> str:
        return "FAILED tests/test_app.py::test_total - assert 3 == 4"

    def pr_diff(self, *, pr: str, repo: str = "", max_chars: int = 60000) -> str | None:
        return "diff --git a/src/app.py b/src/app.py\n+x = 2\n"

    def changed_files(self, *, pr: str) -> list[ChangedFile] | None:
        return self.files

    def change_refs(self, *, pr: str) -> ChangeRefs:
        return ChangeRefs(branch=self.branch, base=self.base, head=self.head)

    def rerun_failed(self, *, pr: str):
        self.calls.append("rerun_failed")
        if isinstance(self.rerun, Exception):
            raise self.rerun
        return self.rerun

    def push_remote(self) -> str:
        return self.remote

    # WHETHER A MERGE IS ARMED ON THE CHANGE (`forge.base.arming_of`): nobody's unless a test says
    # so (`armed_by`: "us" is the platform's own account, anything else a person's name)
    armed_by = ""

    def auto_merge_armed(self, *, pr: str):
        from beeverforge.adapters.forge.base import Arming

        self.calls.append("auto_merge_armed")
        return Arming(armed=bool(self.armed_by), ours=self.armed_by == "us",
                      by="" if self.armed_by in ("", "us") else self.armed_by,
                      is_open=self.status == "open")

    def disable_auto_merge(self, *, pr: str) -> None:
        self.calls.append("disable_auto_merge")
        self.armed_by = ""


@dataclass
class Floor:
    """What the Tech Lead's tools stand on in one test."""

    session: Session
    forge: FakeForge
    jobs: list[dict] = field(default_factory=list)
    performed: list[tuple[str, dict]] = field(default_factory=list)
    refuses: dict[str, str] = field(default_factory=dict)
    #: the project's manifest, and what the job on the card says it last read of its change
    #: (`JobWorkflow.the_change_as_read`): a change nothing holds, read at the head it has
    manifest: Manifest = field(default_factory=lambda: Manifest(merge_policy="auto"))
    change: RunResult = field(default_factory=lambda: RunResult(**CLEAR))
    unread: bool = False
    after_a_pass: bool = False
    #: what the job on the card was told of the pushes: `("on", card, the commit it took)` and
    #: `("off", card, the commit, whether a push was tried)`, beside the forge's calls; and why it
    #: could not be told ("" when it answers)
    hands: list[tuple] = field(default_factory=list)
    deaf: str = ""
    #: what was put beside the merge a person decides, and whether the job takes it
    beside: list[tuple[str, str]] = field(default_factory=list)
    gate_hears: bool = True

    def beside_the_gate(self, ref: str, words: str) -> bool:
        if self.gate_hears:
            self.beside.append((ref, words))
        return self.gate_hears

    def hand_on(self, ref: str, was: str) -> bool:
        if self.deaf:
            raise RuntimeError(self.deaf)
        if not any(j.get("status") == "running" for j in self.jobs):
            return False
        self.hands.append(("on", ref, was))
        self.forge.calls.append("the job is told")
        return True

    def as_read(self) -> dict:
        if not any(j.get("status") == "running" for j in self.jobs):
            return {}
        return {"result": self.change.what_the_policy_reads(), "read_at": self.change.read_at,
                "unread": self.unread, "after_a_pass": self.after_a_pass}

    def desk(self, turn: str = "t1") -> Desk:
        return self.session.desk(turn=turn, person=TECH_LEAD, conversation="techlead")

    def call(self, name: str, desk: Desk | None = None, **given) -> tuple[str, bool]:
        tool = next(t for t in TOOLS if t.name == name)
        return Hands(TOOLS, desk or self.desk()).call(tool, given)

    def a_card(self, title: str = "") -> str:
        """A card on the board, as a fault (no requirement behind it); a title of its own writes
        another card, the same one is the card that is already there."""
        card = {**CARD_TEXT, **({"title": title} if title else {})}
        text, refused = self.session.call(self.session.desk(turn=f"seed-{title}", person="ana"),
                                          "write_cards", cards=[card], fault=True,
                                          requirement_number=1)
        assert not refused, text
        return str(max(int(t.number) for t in self.session.board()))

    def stopped_at_the_merge(self, card: str) -> None:
        """A row as `view._enriched` builds it for a job at its human merge: the state
        `awaiting_your_merge`, `attention` set, and the gate's payload under `action` with the
        kind `merge_wait` (`runtime/temporal/vocabulary.MERGE_WAIT`)."""
        from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT

        self.jobs[:] = [{"issue": card, "status": "running", "state": "awaiting_your_merge",
                         "attention": True,
                         "action": {"kind": MERGE_WAIT, "pr_url": PR, "auto": False,
                                    "can_address": False}}]

    def merging_by_itself(self, card: str) -> None:
        """The same gate with the merge armed (`state` `merging`): nobody is asked."""
        from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT

        self.jobs[:] = [{"issue": card, "status": "running", "state": "merging",
                         "attention": False,
                         "action": {"kind": MERGE_WAIT, "pr_url": PR, "auto": True}}]

    def mended_by_a_builder(self, card: str) -> None:
        """A builder is on the change the gate holds (`working`): the engine says `repairing`."""
        from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT

        self.jobs[:] = [{"issue": card, "status": "running", "state": "repairing",
                         "attention": False,
                         "action": {"kind": MERGE_WAIT, "pr_url": PR, "auto": False,
                                    "working": True}}]

    def parked(self, card: str) -> None:
        """A park as `view._domain_state` answers it: the park's own state, `attention` set, and
        `{kind, state, note, pr_url}`."""
        self.jobs[:] = [{"issue": card, "status": "running", "state": "on_hold",
                         "attention": True,
                         "action": {"kind": "impediment", "state": "on_hold",
                                    "note": "the build failed", "pr_url": PR}}]

    def worked_on(self, card: str) -> None:
        self.jobs[:] = [{"issue": card, "status": "running", "state": "running",
                         "attention": False, "action": None}]

    def acts(self, name: str | None = None) -> list[tuple[str, dict]]:
        return [x for x in self.performed if name is None or x[0] == name]


@pytest.fixture
def floor(tmp_path, monkeypatch, git_bed):
    from beeverforge.product.board import forget_board

    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    session = a_session(tmp_path, monkeypatch, git_bed)
    made = Floor(session=session, forge=FakeForge())

    def perform(desk, name, **params):
        made.performed.append((name, params))
        if name in made.refuses:
            return Outcome(ok=False, message=made.refuses[name], code="conflict")
        return Outcome(ok=True, message=f"{name} done on {params.get('issue') or params.get('card')}")

    monkeypatch.setattr(techlead_tools, "_forge", lambda desk: made.forge)
    monkeypatch.setattr(techlead_tools, "_jobs", lambda desk: made.jobs)
    monkeypatch.setattr(techlead_tools, "_manifest", lambda desk: made.manifest)
    monkeypatch.setattr(techlead_tools, "_as_read", lambda desk, ref: made.as_read())
    monkeypatch.setattr(techlead_tools, "_a_hand_on", lambda desk, ref, was: made.hand_on(ref, was))
    monkeypatch.setattr(techlead_tools, "_beside_the_gate",
                        lambda desk, ref, words: made.beside_the_gate(ref, words))
    monkeypatch.setattr(techlead_tools, "_the_hand_off", lambda desk, ref, was, tried:
                        made.hands.append(("off", ref, was, tried)))
    monkeypatch.setattr(techlead_tools, "_perform", perform)
    monkeypatch.setattr(techlead_tools, "_sleep", lambda seconds: None)
    yield made
    forget_board()
