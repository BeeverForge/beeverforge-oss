"""The engine's own words, importable WITHOUT the engine's client (#178).

THREE NAMES, ONE DEFINITION EACH, AND NO `temporalio` ON THE WAY TO THEM. Which states need a
person, the `action.kind` a job carries while its pull request waits, and the sentence that says
what that wait is on are decided by the durable half — and read by surfaces that must serve
without it: the panel's page renders all three, the tech-lead's snapshot reads the second, and the
attention bar counts the first.

THEY LIVED BESIDE THE CODE THAT PRODUCES THEM, in `view.py` and `workflow.py`, which both import
`temporalio` at the top. So the page paid for the engine's client to read three literals, and an
install made without the `runtime` extra had a panel process that was up and a page that was not.
Measured on `main` at `1512d0a`, the app served through `TestClient` with `temporalio` made
unimportable and a local project registered, every GET route asked once: **12 of 41** answered 500
with `ModuleNotFoundError: No module named 'temporalio'` — `/` and every other page route
(`/p/…`, `/logs…`, `/product/…`), `/api/floor` and `/api/attention` — while three modules said in
their docstrings that the panel is built to serve without that extra. With this module in place
the same sweep answers no 500.

`view.py` and `workflow.py` IMPORT THESE FROM HERE, so `tv.ATTENTION_STATES`, `tv.MERGE_WAIT` and
`workflow.merge_wait_note` are still the names every other caller already uses; what changed is
which of the modules is safe to import. The one hand copy that existed for exactly this reason
(`techlead/conversation.py::_MERGE_WAIT_KIND`, "spelled here because importing
`runtime.temporal.view` costs `temporalio`") is now bound to the definition instead.

KEEP THIS MODULE FREE OF ENGINE IMPORTS — of `temporalio`, and of any sibling that imports it
(`view`, `workflow`, `activities`, `connection`, `schedule`, `poller`, `worker`).
`tests/test_the_panel_serves_without_the_engines_client.py` holds that line: it imports the app
and the floor in an interpreter where `temporalio` cannot be found, and asks every GET route.
"""

from __future__ import annotations

from beeverforge.contracts.project import ADJUST_PASSES_CEILING

# The DOMAIN outcome (merged / needs_refinement / on_hold / paused / awaiting_approval /
# failed) is what an operator actually needs — the raw Temporal status can't tell a clean
# merge from a needs-refinement (both "completed"). These are the ones that wait for a person.
ATTENTION_STATES = {
    "failed", "needs_refinement", "on_hold", "blocked", "paused", "awaiting_prod_approval",
    "awaiting_your_merge",  # the PR is ready and only the OPERATOR's merge advances the queue
    "needs_workflow_change",  # a person applies the dropped workflow patch, then Resumes (#1122)
}

#: The per-project standing schedules' id prefixes. Here because the panel reads them off the
#: schedules answer and must serve without the engine's client.
PRODUCT_SCHEDULE_PREFIX = "beeverforge-product-sweep"
WATCH_SCHEDULE_PREFIX = "beeverforge-techlead-watch"

#: The `action.kind` a job carries while its pull request waits for a person.
#:
#: THREE SURFACES READ THIS ONE STRING and they must never disagree about it: the panel paints the
#: `Merge · Adjust… · Discard` row from it, the chat decides from it which job a typed "merge" is
#: about, and the attention bar counts it. It is a constant here, reached by the only line that
#: produces it (`view.py`), because a second spelling would not fail — it would quietly mean
#: "nothing is waiting", which is a sentence every one of those surfaces is willing to say.
MERGE_WAIT = "merge_wait"

#: WHERE A JOB'S PLACE IN ITS PROJECT'S LANE STANDS (ADR-0065, `JobWorkflow.place`): held while it
#: works, given up while it waits for a person, asked for again once the person answered.
HELD, WAITING, ASKED = "held", "waiting", "asked"
#: The state, and the `action.kind`, of a job that was answered and waits for a place to go on: no
#: person is waited for.
ITS_TURN = "waiting_its_turn"
#: WHO HAS A STOP WHERE THE PROJECT'S TECH LEAD IS A SESSION, as the job says it in what it waits
#: for (`lead`, beside `acting`): the session, before any person; nobody but the person, because the
#: merge is theirs to decide; a person the session asked; a person, because the session gave it up
#: or, the last, said nothing of it in the time it has. Absent on every other project.
LEAD_HAS_IT, LEAD_THEIRS, LEAD_ASKED, LEAD_GAVE_UP, LEAD_UNHEARD = (
    "has_it", "theirs", "asked", "gave_up", "unheard")
#: What the session says to the job of the stop it is in (`JobWorkflow.the_lead_says`): it began to
#: look, it answered, its turn ended with no answer, it gives the stop up.
LOOKING, LOOKED, SILENT, GIVES_UP = "looking", "looked", "silent", "gives_up"


def the_lead_has_it(action: object) -> bool:
    """Whether a job's wait is the Tech Lead's session's, so that no person is asked anything."""
    return isinstance(action, dict) and action.get("lead") == LEAD_HAS_IT


#: Why no other answer is taken about a pull request whose next pass waits for a place.
TURN_IS_WAITED = ("the next pass on this pull request waits for a place in the project's lane, and "
                  "begins by itself at the next one free — skip the card to set it aside instead")


class EngineUnreachable(RuntimeError):
    """The engine did not answer inside the deadline, or did not a moment ago.

    A DISTINCT TYPE so a caller can tell "it is not there" from "it said no": every read-side caller
    already degrades on an exception, and the ones that report a reason now have one to report.

    DEFINED HERE, NOT IN `view.py`, so a surface that must serve without `temporalio` can still
    name it (#674): the panel answers it with a 503 for every route, and the action layer with
    `UNAVAILABLE`, where it used to reach the client as a 500 and a traceback. `view.py` raises it
    and keeps it as `tv.EngineUnreachable`."""


#: What the worker half of the deployment calls itself when it announces its build (#135). The
#: panel reads it back off the shared state volume, and `beeverforge doctor` reads it to say which
#: half runs a different build — by importing `worker.py`, until the static sweep of #178 found it:
#: one string, at the price of `temporalio`. `worker.WORKER_ROLE` is still the worker's name for it.
WORKER_ROLE = "worker"


def merge_wait_note(auto: bool) -> str:
    """What the standing PR wait is ON, in the engine's own words — ONE definition (#148).

    The merge loop is shared by both paths, and for a long time so was this sentence: a PR on the
    HUMAN path was told "waiting for CI / the merge" to a reader who *was* the wait. Naming the
    wrong blocker is worse than naming none — it sends somebody to wait out a build that already
    finished. Pure, so the guard can read it straight rather than driving the engine."""
    return "waiting for CI / the merge" if auto else "waiting for your review and merge"


def pr_unverified_note(why: str) -> str:
    """What a standing wait on a pull request says while its forge cannot be read: the state is NOT
    KNOWN, which is neither open nor merged, and it is asked again by itself."""
    return (f"the state of the pull request could not be verified on the forge ({why}) — it is "
            f"asked again every minute, and nothing is decided until it answers")


def release_passes_spent_note(passes: int, factory: int = 0) -> str:
    """`adjusts_spent_note`, at the LAST gate (#448 slice 4): the change there is merged, so what a
    person decides between is releasing it as it is or leaving it — never a merge or a discard."""
    return (f"the {passes} extra passes this project allows a person to ask for one change are "
            f"spent{_the_factorys_own(factory)} (`adjust_passes` in the registry) — a person "
            f"decides now: release it as it is, or "
            f"leave it unreleased and start the card again")


def _the_factorys_own(n: int) -> str:
    """The factory's own corrections, said apart from the person's passes (none: nothing said)."""
    return (f"; the factory made {n} correction{'s' if n != 1 else ''} of its own besides"
            if n else "")


#: Why a grant of one more pass was not taken (`why_no_grant`), read by the job, the seam every
#: grant crosses and the sentences said of it (`product/voice.py::grant_said`).
NOT_AT_THE_GATE, PASS_RUNNING, CANNOT_HEAR = "not_waiting", "working", "deaf"
PASSES_LEFT, AT_THE_CEILING, SEAL_REFUSED = "left", "ceiling", "seal"
#: …and the seam's own: the job did not say what became of it
UNCONFIRMED = "unconfirmed"


def why_no_grant(gate: dict | None, *, turn: bool = False) -> str:
    """Why a card whose merge gate publishes `gate` takes no grant of one more pass, "" when it
    does. ONE DEFINITION for the seam and the job: only a gate a person holds, with no pass
    running and none left, below the ceiling of `adjust_passes`."""
    if not gate or gate.get("auto"):
        return NOT_AT_THE_GATE
    if gate.get("working") or turn:
        return PASS_RUNNING
    if gate.get("gate_live") is False or gate.get("cannot_hear") or "adjusts_left" not in gate:
        return CANNOT_HEAR
    if gate["adjusts_left"] > 0:
        return PASSES_LEFT
    if int(gate.get("adjust_passes") or 0) >= ADJUST_PASSES_CEILING:
        return AT_THE_CEILING
    return ""


def adjusts_spent_note(passes: int, factory: int = 0, *, granted: int = 0,
                       grantable: bool = True) -> str:
    """What a gate whose passes are spent says to the floor: WHAT HAPPENS NEXT, never only what is
    refused (#448). "2 adjust passes already spent" was the whole sentence, and it named a wall and
    no door. ONE definition: the job's standing note, its refusal of an answer that raced the seam,
    and the floor row's refusal at the seam read it. The requester hears their own version, in the
    project's language (`product/voice.py::adjust_said`).

    `granted` of the `passes` were given beyond the project's number. `grantable` is False where
    nobody can grant one (any stop but the merge gate), and the ceiling says so by itself."""
    allows = (f"a person may ask for on this change, {granted} of them granted beyond the "
              f"project's number," if granted
              else "this project allows a person to ask for one change")
    one_more = (" — or somebody who administers the product grants one more pass, with a reason "
                "(`product_grant_pass`)" if grantable and passes < ADJUST_PASSES_CEILING else "")
    return (f"the {passes} extra passes {allows} are "
            f"spent{_the_factorys_own(factory)} (`adjust_passes` in the registry) — a person "
            f"decides now: merge it as it is, or discard it and the card goes back to the "
            f"backlog{one_more}")
