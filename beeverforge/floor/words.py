"""The words the server owns, for any front end to read (#783, ADR-0059 D5).

A front end was handed none of them, so it kept copies, and they drifted: two maps from a state to a
station that disagreed with each other, a list of the states past the merge that missed four of
them, and a reason for a rate-limited park that was not `floor.ladder.need_kind`'s.

WHAT IS HERE IS THE WORDING; WHAT IT IS ABOUT IS READ FROM WHERE THE FACTORY DECIDES IT: which
states are past the merge (`contracts/state.py`), which need a person and what a standing merge wait
is on (`runtime/temporal/vocabulary.py`), the board's stages in order and the ones a person may move
a card to (`adapters/board/columns.py`), the arms of the knowledge map's comparison and each one's
part in it (`knowledge/experiment.py`). The keys this module words — every state a job is reported
in, every kind of ask, every deploy outcome and merge-gate answer — are held to the code that
produces them by `tests/test_a_front_end_reads_the_words_the_server_owns.py`.

NO ENGINE IMPORT: the read built on this serves on an install without `temporalio` (#178).
"""

from __future__ import annotations

from beeverforge.adapters.board.columns import BEFORE_THE_FACTORY, BOARD_ORDER
from beeverforge.contracts.state import PAST_THE_MERGE
from beeverforge.knowledge.experiment import PARTS
from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES, ITS_TURN, merge_wait_note

#: The stations of the line, left to right: `(key, label, what happens there, two-stage only)`. A
#: project run by a single agent has no planner, so no `planning` station (ADR-0014).
STATIONS: tuple[tuple[str, str, str, bool], ...] = (
    ("spec_validation", "Spec", "Checks the card has an objective and acceptance criteria", False),
    ("preparing", "Prep", "Clones the repository into an isolated box and runs its setup", False),
    ("planning", "Plan", "A read-only planner drafts a short, testable plan (two-stage projects)",
     True),
    ("implementing", "Code", "The agent implements the change, tests first", False),
    ("validating", "Test", "The project's own gates run: lint, type, security, tests, migrations",
     False),
    ("reviewing", "Review", "An independent agent reviews the diff", False),
    ("pr_open", "PR", "The pull request is opened", False),
    ("merge", "Merge", "The pull request lands — by policy, or when you merge it", False),
)

#: Every state a job is reported in: `state -> (station, what it is doing now)`. The states of
#: `JobState`, and beside them the ones only the engine's row or a card's journal says. A station of
#: `""` is a state that says nothing about where on the line the job is.
STATES: dict[str, tuple[str, str]] = {
    "todo": ("", "Queued — waiting for pickup"),
    "blocked": ("", "Blocked — waiting on a dependency"),
    "on_hold": ("", "On hold — needs a person"),
    "paused": ("", "Paused on a usage limit — it retries by itself"),
    "spec_validation": ("spec_validation",
                        "Checking the card has an objective and acceptance criteria"),
    "needs_refinement": ("spec_validation", "Sent back — the card needs acceptance criteria"),
    "ready": ("", "Ready to start"),
    "preparing": ("preparing", "Cloning the repository and preparing the box"),
    "planning": ("planning", "Planning — drafting a short, testable plan"),
    "implementing": ("implementing", "Coding — writing the tests, then the change"),
    "validating": ("validating", "Running the project's gates"),
    "repairing": ("validating", "Repairing — fixing what a gate found"),
    "reviewing": ("reviewing", "An independent agent is reviewing the diff"),
    "pr_open": ("pr_open", "Pull request opened"),
    "documents_ready": ("merge", "The document is written and read — filing it into the "
                                 "product's documents"),
    "ci_waiting": ("merge", "Waiting for CI on the pull request"),
    "merged": ("merge", "Merged"),
    "staging_deploying": ("merge", "Deploying to staging"),
    "staging_verifying": ("merge", "Checking the staging deployment"),
    "awaiting_prod_approval": ("merge", "Waiting for your production approval"),
    "prod_releasing": ("merge", "Releasing to production"),
    "prod_verifying": ("merge", "Checking the production release"),
    "rolling_back": ("merge", "Rolling back to the last good release"),
    "done": ("merge", "Released"),
    "skipped": ("", "Skipped — the card went back to the backlog"),
    "failed": ("", "Stopped"),
    "split": ("", "Split into smaller cards"),
    "claimed_elsewhere": ("", "Claimed by another deployment — this one did not work it"),
    "needs_workflow_change": ("", "Needs a person to apply the workflow change"),
    # beside `JobState`: the engine's own row (`view._domain_state`) …
    "running": ("", "Running"),
    # … a standing pull-request wait, in the engine's own words for what it is on (#148) …
    "merging": ("merge", f"Merging — {merge_wait_note(True)}"),
    "awaiting_your_merge": ("merge", f"The pull request is ready — {merge_wait_note(False)}"),
    # … a job a person answered, which goes on at the next place free in its lane (ADR-0065) …
    ITS_TURN: ("", "Answered — it goes on at the next place free in the lane"),
    # … and the lines only a card's journal carries
    "sizing": ("spec_validation", "Sizing the card — is it one small, testable change?"),
    "splitting": ("spec_validation", "Splitting the card into smaller ones"),
    "closed": ("", "Closed — its ticket was closed"),
    "dismissed": ("", "Dismissed — a person closed the ended job"),
}

#: How a finished run is said to have ended, for the states that end one with a word of their own.
ENDED: dict[str, str] = {"merged": "merged", "done": "released", "skipped": "skipped",
                         "failed": "stopped"}

#: Every kind of ask a person can get (`floor.ladder.need_kind`), and its label.
NEEDS: dict[str, str] = {
    "decision": "Decision",
    "merge": "Pull request",
    "approval": "Release",
    "rate_limit": "Paused",
    "wedged": "Stuck",
    "impediment": "On hold",
}

#: What each of the board's stages means (`adapters/board/columns.py::BOARD_ORDER`).
BOARD_STAGES: dict[str, str] = {
    "backlog": "Cards nobody has queued yet",
    "todo": "The queue — pickup takes cards from here, in order",
    "in_progress": "The factory is working on it",
    "in_review": "Its pull request is open",
    "needs_review": "Its pull request waits for a person",
    "needs_action": "It stopped — its latest comment says why",
    "done": "Merged, and nothing follows it",
}

#: The deploy watch's outcomes, as a job's row carries them in `deploy` (`view._deploy_state`).
DEPLOYS: dict[str, str] = {
    "deploying": "deploying",
    "deployed": "deployed",
    "deploy_failed": "deploy failed",
    "deploy_timeout": "deploy timed out",
}

#: The answers a merge gate takes, each the name of its action: `(the button, while it is sent)`.
GATE_ANSWERS: dict[str, tuple[str, str]] = {
    "merge": ("Merge", "Merging"),
    "review": ("Re-review", "Re-reviewing"),
    "adjust": ("Adjust", "Sending back for a pass"),
    "address": ("Address comments", "Addressing the comments"),
    "discard": ("Discard", "Discarding"),
}

#: The arms the cost dashboard compares tickets by (`knowledge/experiment.py::PARTS`), in words for
#: whoever reads that page: `(label, what it says about the ticket)`.
KNOWLEDGE_ARMS: dict[str, tuple[str, str]] = {
    "injected": ("with map", "The agent was given the map of the project's code"),
    "off": ("without map", "The map was left out on purpose: the project turns it off, or the "
                           "experiment chose this ticket to run without it"),
    "unavailable": ("map unavailable", "The ticket was due the map and its agent ran without one, "
                                       "usually because none could be made or trusted for its "
                                       "code"),
    "pre_okf": ("not recorded", "Nothing recorded whether the agent had the map, as on tickets "
                                "from before this was recorded"),
}


def published() -> dict:
    """Everything here that does not depend on the deployment, in the shape the read answers."""
    return {
        "stations": [{"key": key, "label": label, "what": what, "two_stage_only": two_stage}
                     for key, label, what, two_stage in STATIONS],
        "states": [{"key": key, "station": station or None, "now": now,
                    "past_the_merge": key in PAST_THE_MERGE, "ended": ENDED.get(key)}
                   for key, (station, now) in STATES.items()],
        "needs": [{"key": key, "label": label} for key, label in NEEDS.items()],
        "board_stages": [{"key": key, "meaning": BOARD_STAGES[key],
                          "person_moves": key in BEFORE_THE_FACTORY} for key in BOARD_ORDER],
        "deploys": [{"key": key, "word": word} for key, word in DEPLOYS.items()],
        "gate_answers": [{"key": key, "label": label, "doing": doing}
                         for key, (label, doing) in GATE_ANSWERS.items()],
        "knowledge_arms": [{"key": key, "label": KNOWLEDGE_ARMS[key][0],
                            "what": KNOWLEDGE_ARMS[key][1], "part": part}
                           for part, keys in PARTS.items() for key in keys],
        "attention": sorted(ATTENTION_STATES),
        "merge_wait": {"auto": merge_wait_note(True), "human": merge_wait_note(False)},
    }
