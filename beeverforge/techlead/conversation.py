"""The tech-lead answering a question about a project — the capability, with no channel in it.

WHY THIS MOVED (C-24). This code was written inside `runtime/slack/bot.py`, and it never had a
line of Slack in it: it reads Temporal, cross-references the forge and the board, clones the
repository, and runs the read-only chat agent. An application living inside one provider is the
layer model upside down — and this one *acts*, so the deployment that does not buy Slack had no
tech-lead at all rather than a quieter one.

The same disease `roles.py::ask()` cured on the harness axis: the capability is neutral, and the
channel *delivers* it.

WHAT THE CHANNEL STILL OWNS. Where to post, who is allowed to act, how long a staged suggestion
lives, and how wide a message may be. `answer()` takes a cap because renderers differ; it does
not know what a thread is.

AND NO VENDOR EITHER (#91). Taking Slack out left the other half of the same disease untouched:
every read here was `gh`. The issue index shelled out to `gh issue list`, the checkout built
`https://…@github.com/<repo>.git`, and both carried the FORGE's credential to whatever host the
TRACKER lives on. On the Azure Boards + Azure Repos deployment that exists as of today that is not
an error — `answer()` never raises, deliberately — it is a tech-lead that cannot see the tickets or
the code and says something thinner instead. A poorer answer is the failure shape nobody reports.

So the tickets are read through `TrackerAdapter`, the checkout URL through
`forge.registry.clone_url_for`, and the board through `BoardAdapter`, which it already did. What
each read CANNOT do is now said out loud in the snapshot rather than rendered as an absence: an
unreadable ticket is not an open one, and an unreadable board is not a board with no columns.

AND THE COMMENT HISTORY IS BACK (#97). One capability did not survive that migration: this module
used to read the last three comments on every parked ticket, through `gh issue view`, and the port
had no read side to move it to — so it was deleted and replaced with a sentence telling the model
the history *"is NOT available to you"*. That sentence was honest for as long as it was true, and
it cost the tech-lead the only question worth asking before proposing anything: has somebody
already tried this? `TrackerAdapter.comments()` exists now, on every vendor, so the sentence is
gone and the thread is here — with WHO wrote each comment and WHEN, because the whole job is
telling a human's instruction from the platform's own earlier note, and a wall of undifferentiated
text cannot. When the read fails the model is told THAT, in those words: `None` from the port is
"I could not look", never "nobody has commented".

THE SUGGESTION IS RETURNED, NOT SMUGGLED. The agent is asked to end with a hidden
`[[SUGGEST resume #NN]]` tag, because a free-text model has no other way to hand back a structured
decision. That tag is a wire format between this module and the model — it must never reach a
reader, and it must never be re-parsed downstream. `Answer.suggestion` is the parsed decision, so
a caller that caps or reformats the prose cannot amputate it. The previous arrangement returned
one string carrying both, and capping it either cut the approvable action off the end (the prose
still said "responda ok" and the ok found nothing staged) or sliced a tag in half and posted the
remainder.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from beeverforge import gitpin
from beeverforge.adapters.forge.registry import repo_of
from beeverforge.adapters.tracker.base import TicketComment
from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT as _MERGE_WAIT
from beeverforge.techlead import pack
from beeverforge.util import scratch
from beeverforge.util.cut import at_a_word
from beeverforge.util.room import chars_within, each_of, elastic, past_bytes, room_left, size

log = logging.getLogger("beeverforge.techlead")

#: The verbs a suggestion may name when the caller did not say which the asker may perform.
#:
#: THE OLD PAIR, KEPT AS THE FLOOR. `answer()` is reachable from a test, a script and any future
#: front end, and a default of "everything" would let a caller that never thought about authority
#: stage a merge. Two read-mostly verbs is the safe direction for a forgotten parameter — the same
#: reasoning `ActionSpec.needs_admin` defaults True for.
_DEFAULT_PROPOSABLE = ("resume", "skip")


def _suggest_re(can: tuple[str, ...]) -> re.Pattern[str]:
    """The hidden marker the agent ends with when it proposes one concrete action.

    THE VERBS ARE THE ASKER'S, NOT THIS MODULE'S (#121). `(resume|skip)` was hardcoded here while
    the guidance told the model *"never suggest prod/merge actions"* — a rule written before the
    catalogue had a merge row. #120 added one, gated, reachable from this very chat, and both the
    prompt and the parser went on pretending it did not exist. Now `actions.proposable` decides,
    from the catalogue and the asker's own credential, and this pattern is built from the answer:
    a verb the asker could not perform cannot be parsed out of the model's message, so it is
    stripped as malformed instead of staged and then refused.

    THE REF IS THE PROVIDER'S (C-05). `#?(\\d+)` sat here, so on a tracker that does not number its
    tickets the tag never matched, the suggestion was silently swept as malformed, and the one
    feature that turns an answer into an act was missing with nothing logged about a ticket. The
    character class is bounded by the closing `]]`, so widening it cannot run away into prose.
    """
    verbs = "|".join(re.escape(v) for v in (can or _DEFAULT_PROPOSABLE))
    return re.compile(
        r"\[\[\s*SUGGEST\s+(" + verbs + r")\s+#?([A-Za-z0-9][A-Za-z0-9._-]*)\s*\]\]",
        re.IGNORECASE)

#: Anything else `[[…]]`-shaped. A malformed tag is a LOST SUGGESTION, not channel plumbing — it
#: is stripped and logged rather than posted to whoever asked.
#:
#: MULTILINE-TOLERANT SINCE #170, and the reason is the instruction. `[^\n]` made this
#: single-line BY CONSTRUCTION, which was fine while a tag was one verb and one ticket; now a tag
#: can carry a sentence somebody typed, and a sentence with a newline in it produced a tag the
#: parser refused AND the sweeper could not see — so the raw `[[SUGGEST …]]` plumbing went to a
#: human as prose. Bounded to a few lines rather than unbounded: `[\s\S]*` across a whole answer
#: would swallow the prose between two bracketed things a model wrote for other reasons.
_ANY_TAG_RE = re.compile(r"\[\[(?:(?!\]\])[^\n]|\n(?!\n)){0,600}\]\]")

#: At most this many questions answered at once. Each one spawns a repo clone plus an agent
#: process on the same box that runs the factory's activities; extra questions queue here, and
#: their acknowledgement has already gone out, so the answer simply arrives a little later.
_ANSWER_SEM = threading.Semaphore(2)

#: States that mean a job is waiting on a person rather than working.
_PARKED_STATES = ("failed", "on_hold", "needs_refinement", "blocked")

#: `action.kind` while a pull request waits — the one `view.MERGE_WAIT` produces, and since #178
#: the SAME OBJECT rather than a second spelling. It was spelled here because importing
#: `runtime.temporal.view` costs `temporalio`, which this module is careful never to need at
#: import time (the panel serves without the runtime extra); the word now lives in `vocabulary`,
#: which costs nothing, so the copy a guard had to pin to the original is simply the original.
_MERGE_WAIT_KIND = _MERGE_WAIT

#: `action.kind` → what the job is waiting on, in words a person reads.
#:
#: A KIND WITH NO ENTRY RENDERS ITS OWN NAME. That is the whole design of this table: the previous
#: version of this snapshot did not render `action` at all, so a job parked at the merge gate — the
#: single most human-dependent state this platform has — was indistinguishable from one that was
#: working. A new park kind added upstream must arrive here as thin prose, never as silence.
_WAITING_ON = {
    _MERGE_WAIT_KIND: "a person to merge or discard the pull request",
    "impediment": "a person's decision",
    "rate_limit": "a usage limit to clear (it resumes on its own)",
    "self_healing": "the factory's own retry",
}

#: Every key a job row can carry, and what the snapshot does with it (#121).
#:
#: THE GUARD THAT WALKS THIS IS THE POINT. `action` and `deploy` were computed on every panel
#: refresh, handed to this module, and dropped on the floor — for months, silently, because nothing
#: anywhere related "what a row carries" to "what the tech-lead is shown". A field is either in
#: `_RENDERED` or it is in `_NOT_RENDERED` with a reason somebody wrote down; a field in neither
#: fails the suite. The reason column is not documentation, it is the deliberate half of the
#: decision — dropping `run_id` is correct and dropping `action` was not, and only a sentence can
#: tell those apart.
_RENDERED = frozenset({
    "issue", "title", "state", "attention", "action", "deploy",
    "board", "board_unread", "ticket_state", "ticket_unread",
    "verdict", "verdict_unread", "wedged", "unread", "refused",
    # #448 slice 3: the requester's "that's it" at a merge gate a person is asked — asked "can I
    # merge this?", the one fact a reader of the diff cannot see is that its requester tried it
    "accepted",
})

_NOT_RENDERED: dict[str, str] = {
    "workflow_id": "the ticket ref identifies the job to a person; an engine id does not",
    "run_id": "an attempt's identity inside the engine — nothing an operator acts on",
    "project": "every job in this snapshot belongs to the project being asked about",
    "status": "the RAW Temporal status, which disagrees with `state` by design (a merge and a "
              "needs-refinement are both COMPLETED). `state` is the domain answer and showing "
              "both invites the model to average two readings of the same job",
    "start_time": "an ISO timestamp invites date arithmetic the model gets wrong; the scheduled "
                  "round is what watches ages, and it computes them",
    "close_time": "same reason as start_time",
    "temporal_url": "the guidance tells the tech-lead to read what a HUMAN sees, not the engine",
    "comments": "rendered by `comment_digest` as its own section, with authors and times — a "
                "thread flattened onto one line loses exactly what makes it worth reading",
    "can_address": "whether the panel shows the `address` button (#330). The tech-lead proposes "
                   "rows from their own `choose_when`, and `address` refuses by name where the "
                   "forge keeps no comments, so a proposal never reaches an agent on a guess",
    "need": "a screen's one word for the ask (#783), read from `state`, `wedged` and `action`, "
            "which are shown",
    "options": "the buttons a screen draws (#783). The tech-lead proposes rows from their own "
               "`choose_when`, as with `can_address`",
    "place": "who holds a place in the lane is said of the lane as a whole (`lanes.told_lines`, in "
             "`holds.md`): who works, who was answered and goes next, who waits for a person",
}


@dataclass(frozen=True)
class Answer:
    """What the tech-lead worked out. `text` is for a reader; `suggestion` is for the machine."""

    text: str
    #: `(action, ticket ref)` the tech-lead proposes and a human could approve — or None. The ref
    #: is the tracker's own string, never coerced to a number.
    suggestion: tuple[str, str] | None = None
    #: WHAT THE ANSWER COST, and it was thrown away (#167). `AgentRunResult` has carried
    #: `cost_usd`/`num_turns`/tokens all along; this call site read `text` off it and dropped the
    #: rest, so the one role the operator talks to most was the one pass nobody could price —
    #: while `MetricRecord.role` has listed `chat` as a valid value since it was written. A number
    #: nobody records is a number nobody can tighten a budget against.
    spend: dict[str, object] | None = None
    #: WHY THE TEXT IS NOT AN ANSWER: `"agent"` (the run failed) or `"empty"` (it wrote nothing).
    #: `text` is then an apology for a person in a chat, never an answer for a card: a caller that
    #: posts the text where an answer belongs reads this first.
    failed: str = ""


def _spent(res) -> dict[str, object]:
    """The pass's own numbers, as the adapter reported them. Absent fields stay absent — a zero
    would read as "this was free", which is the one thing it never is."""
    fields = ("cost_usd", "num_turns", "input_tokens", "output_tokens", "cache_read_tokens",
              "cache_creation_tokens", "model", "harness")
    return {f: getattr(res, f, None) for f in fields if getattr(res, f, None) is not None}


def _record_chat_spend(project, spend: dict[str, object]) -> None:
    """One `agent_run` row with `role="chat"` — the value `MetricRecord` has documented since it
    was written and nothing has ever produced.

    BEST EFFORT AND SILENT ON FAILURE, like every other write on this path: a telemetry row that
    will not land must not cost the asker their answer.
    """
    if not spend:
        return
    try:
        from datetime import UTC, datetime

        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        deployment_metrics_sink().record(MetricRecord(
            project=getattr(project, "name", "") or "", ticket="chat",
            ts=datetime.now(UTC).isoformat(), kind="agent_run", role="chat",
            model=str(spend.get("model") or ""), harness=str(spend.get("harness") or ""),
            cost_usd=spend.get("cost_usd"), num_turns=spend.get("num_turns"),
            input_tokens=spend.get("input_tokens"), output_tokens=spend.get("output_tokens"),
            cache_read_tokens=spend.get("cache_read_tokens"),
            cache_creation_tokens=spend.get("cache_creation_tokens")))
    except Exception as exc:  # noqa: BLE001 — a lost row is a bad day, a lost answer is worse
        log.warning("could not record what the tech-lead's answer cost (%s)", str(exc)[:160])


def answer(project, question: str, *, cap: int | None = None,
           can: tuple[str, ...] = (), thread: str = "",
           in_its_own_room: bool = False, about_card: str = "",
           language: str | None = None, whole: bool = False,
           factory: Factory | None = None) -> Answer:
    """The tech-lead's read-only answer about THIS project.

    Gathers a live factory-state snapshot from Temporal plus a shallow checkout of the repository
    (so the agent can verify claims against the code), then runs the read-only chat agent. Both
    context sources are best-effort: if either is unavailable the agent is TOLD so and answers
    from what it has, rather than asserting an idle factory it cannot see.

    NEVER RAISES. Any trouble degrades to a sentence the asker can read. A tech-lead that answers
    a question with a traceback has not answered it.

    `cap` bounds the prose only. The suggestion rides back in its own field precisely so that
    bounding the prose cannot lose it.

    `can` is what the ASKER may perform — `actions.proposable(by)`, decided at the door where the
    actor came through, never re-derived here. This module has no idea who is asking and must not
    acquire one: authority resolved down here would be authority invented down here, which is the
    rule `_floor_say_as_an_intent` states for the same seam. Empty falls back to resume/skip.

    `in_its_own_room` is for a caller that bounds its own answers at one time
    (`techlead/comments._ROOM`): it does not stand in the chat's line, nor the chat in its.

    `about_card` is for an answer about ONE card (a comment on it): the facts the model is handed
    hold that card, the cards it waits for, and nothing else of the factory — a card asked about
    was answered with the failed deliveries of the cards beside it, which nobody asked about.

    `language` is the language of the person being answered, when the caller knows it (a comment
    read as Portuguese on an English project): every line the platform says under the answer to
    that person follows it. What is written for the operators keeps its own. Without it, the
    project's.

    `whole` is for a caller that began under the rule that a person's comment is read whole while
    the prompt has room: each comment of a parked card is handed up to its share of what
    the prompt's budget leaves, not cut at `_COMMENT_BODY_CHARS`.

    `factory` is for a caller that had to know how much of the prompt the factory takes before it
    wrote its question (`factory_read`, `bytes_around`): the same reading, not a second one.
    """
    if in_its_own_room:
        return _answer(project, question, cap=cap, can=tuple(can), thread=thread,
                       about_card=about_card, language=language, whole=whole, factory=factory)
    with _ANSWER_SEM:
        return _answer(project, question, cap=cap, can=tuple(can), thread=thread,
                       about_card=about_card, language=language, whole=whole, factory=factory)


def _answer(project, question: str, *, cap: int | None, can: tuple[str, ...] = (),
            thread: str = "", about_card: str = "", language: str | None = None,
            whole: bool = False, factory: Factory | None = None) -> Answer:

    from beeverforge.adapters.agent import build_techlead
    from beeverforge.adapters.agent.base import as_it_can_deliver
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree

    factory = factory or _as_told(project, jobs_read(project), about_card)
    read, jobs, snapshot = factory.read, factory.jobs, factory.snapshot
    # SILENCE IS NOT EVIDENCE OF SILENCE, and this is where that used to be an apology. The last
    # few comments on each parked ticket were read here — through `gh`, so on one provider only —
    # and reading them is how the tech-lead explained a re-scope, a hand-off, or a fix somebody
    # already tried and watched fail. The port had no read side, so the capability was replaced by
    # a sentence saying so; it has one now (#97), and `comment_digest` renders the real thing,
    # INCLUDING the case where the tracker would not answer.
    #
    # RENDERED OUTSIDE THE TRY THAT GUARDS THE AGENT, exactly like the snapshot, and total for the
    # same reason: `answer()` never raises, so anything on this path must be a text function over
    # dicts. Every provider call it could have made was already made and already caught, inside
    # `gather_jobs`.
    room = _comment_room(jobs, question, snapshot, thread, can) if whole else None

    tmp, cloned = clone_repo(project)
    # THE THREAD FIRST, AND AS EVIDENCE RATHER THAN INSTRUCTION (#168). Every question used
    # to be turn one — the store was written on both halves of every exchange and read by
    # nobody — so the tech-lead could not know what it had already said, already been
    # corrected on, or already been told was impossible. It goes ABOVE the snapshot because
    # it is the only part of this prompt the person on the other side can check.
    # THE FACTS AS FILES (#169). The prompt used to carry every comment thread and every verdict
    # whether the question was about them or not — ~20-25k characters, capped at 30 tickets / 8
    # threads / 8 verdicts, with the caps LOGGED and invisible to the model. Written into the
    # workspace they become tools on all four harnesses (every judging role here is a read-only
    # loop over the checkout), the prompt shrinks to the index the question is chosen from, and
    # the model pays only for what it opens.
    #
    # ONLY IF THE PACK LANDED. A shrunk prompt plus an unwritten pack is a tech-lead answering
    # from nothing while believing it has files to open — absence reading as compliance, which is
    # the failure this codebase names by memory.
    #
    # AND THE KNOWLEDGE BUNDLE, WHICH LIVES IN A REPOSITORY THIS CLONE IS NOT. `clone_repo` fetches
    # the SOURCE; the concepts are published into the project's CONTEXT repository, so reaching
    # them costs a second shallow clone — of a documents repository, on a path that already clones
    # the client's entire source history. Only when there will be a pack at all: with no checkout
    # there is nowhere to put it and nothing that would read it.
    bundle, bundle_gaps = _bundle_for(project, source=tmp) if cloned else (None, [])
    # THE WHOLE FACTORY AND THE PRODUCT'S RECORD (#1026): the queue with each card's start
    # verdict, what waits for what, what each stop holds, and what the product recorded. Each is a
    # file in the pack or a named gap in its manifest; none can cost the answer.
    sees, record, sight_gaps = (_whole_factory(project, jobs, every=read)
                                if cloned and not about_card else ({}, None, []))
    try:
        facts = pack.write_pack(tmp, floor=snapshot, board=_board_block(jobs), thread=thread,
                                comments=_comment_files(jobs, room=room),
                                verdicts=_verdict_files(jobs), diffs=_diff_files(jobs),
                                gaps=_gaps(jobs) + bundle_gaps + sight_gaps,
                                bundle=bundle, extras=sees, record=record) if cloned else None
    finally:
        from beeverforge.techlead import sight

        sight.discard_record(record)
        # `write_pack` COPIED the bundle into the pack; what is left here is the temp checkout it
        # arrived in, and one of those per question fills the worker's disk.
        from beeverforge.knowledge.pipeline import discard_fetched_bundle

        discard_fetched_bundle(bundle)
    if facts is not None:
        context = _guidance(can) + (
            "Current jobs (Temporal × what each is waiting on × the factory's own review and "
            "gates × the tracker's real ticket state × board column × title):\n") + snapshot + (
            "\n\n") + (facts / "README.md").read_text(encoding="utf-8") + (
            "\n\nThe repository is checked out at the workspace root — open files to verify.")
    else:
        asked = _asked_past(jobs)
        context = elastic(lambda most: (
            (thread + "\n\n") if thread else "") + _guidance(can) + (
            "Current jobs (Temporal × what each is waiting on × the factory's own review and "
            "gates × the tracker's real ticket state × board column × title):\n") + snapshot + (
            "\n\n") + comment_digest(jobs, room=(
                room if room is None or most is None else min(room, each_of(most, asked)))) + (
            "\n\nThe repository is checked out at the workspace root — open files to verify."
            if cloned else "\n\n(The repo could not be checked out — reason from the state above.)"
        ))
    try:
        techlead = build_techlead(project)
        res = techlead.chat(
            sandbox=judging_worktree(project, root=tmp),
            workspace=Workspace(path=tmp, branch="main", base_branch="main"),
            question=as_it_can_deliver(techlead, question),
            context=as_it_can_deliver(techlead, context),
        )
        text = answer_text(res).strip()
        spend = _spent(res)
        _record_chat_spend(project, spend)
    except Exception as exc:  # noqa: BLE001 — the tech-lead must always reply, agent trouble or not
        log.exception("the tech-lead could not answer a question about %s",
                      getattr(project, "name", "?"))
        return Answer(f"Sorry — I couldn't work that out just now ({str(exc)[:120]}).",
                      failed="agent")
    finally:
        # Every question clones the repository into a fresh tmp dir. Without this, each one leaks a
        # full checkout on the worker's finite disk until the task dies of a full volume.
        #
        # `scratch.discard`, NOT a bare rmtree: `clone_repo` is a seam, and a seam that hands back
        # a path this line will recursively delete has no floor. Three tests stubbed it with the
        # string "/tmp", so the suite ran `rmtree("/tmp")` — invisible on macOS, and on Linux it
        # deleted pytest's own temp root and failed 898 later tests (2026-08-21). See util/scratch.
        scratch.discard(tmp)

    if not text:
        return Answer("Sorry — I couldn't produce an answer for that one.", spend=spend,
                      failed="empty")
    # WHAT ONLY THE OPERATORS CAN FIX IS TOLD TO THEM, before any other tag is read: the sweep in
    # `extract_suggestion` takes every tag it does not know
    text, told = tell_the_operators(project, text, question=question, thread=thread,
                                    language=language)
    # …AND WHAT SOMEBODY OUTSIDE HAS TO DO IS WRITTEN DOWN, with the text to send them
    text, outside = write_what_is_outside(project, text, language=language)
    told = [*told, *outside]
    # …AND THE EVIDENCE OF A CARD'S TESTS, read and written by the platform under the answer
    text, evidence, run = with_the_test_evidence(project, text, can=can, language=language)
    prose, suggestion = extract_suggestion(text, can=can)
    suggestion = suggestion or run
    if cap is not None and len(prose) > cap:
        prose = prose[:cap].rstrip() + " …(truncated)"
    if told or evidence:
        prose = "\n\n".join(x for x in (prose.strip(), *evidence, *told) if x)
    return Answer(prose, suggestion, spend=spend)


#: THE TECH LEAD'S TAG for the evidence of a card's tests: the platform reads the runs and writes
#: what they hold under the answer (`runtime/test_evidence.py`), as it does for the product owner.
_TEST_EVIDENCE_RE = re.compile(r"\[\[\s*TEST_EVIDENCE:\s*(?P<cards>(?:(?!\]\]|\[\[)[^\n])+?)\s*"
                               r"\]\]", re.IGNORECASE)
#: The act that runs the project's pipeline for it (`actions/catalog.py`).
_RUN_TESTS = "run_card_tests"


def with_the_test_evidence(project, text: str, *, can: tuple[str, ...] = (),
                           language: str | None = None
                           ) -> tuple[str, list[str], tuple[str, str] | None]:
    """`(text without its evidence tags, the evidence of each card they name, the run to propose)`
    — the run only for an asker who may start it (`can`), and for the first card whose results no
    run holds."""
    from beeverforge.contracts.refs import refs_written
    from beeverforge.product.role import TESTS_PER_REPLY
    from beeverforge.runtime import test_evidence

    cards = list(dict.fromkeys(c for m in _TEST_EVIDENCE_RE.finditer(text or "")
                               for c in refs_written(m.group("cards"))))[:TESTS_PER_REPLY]
    if not cards:
        return text, [], None
    language = language or getattr(project, "language", None)
    may_run = _RUN_TESTS in can
    found = [test_evidence.of_card(project, card) for card in cards]
    run = next((one.card for one in found if one.offers), "") if may_run else ""
    return (_TEST_EVIDENCE_RE.sub("", text).strip(),
            [test_evidence.told(one, language=language, may_run=may_run) for one in found],
            (_RUN_TESTS, run) if run else None)


#: A NOTICE-SHAPED TAG no reader took — what is left of `[[AVISO_OPERADORES` after the product
#: owner's own lenient reader (`role.taken_notices`) took every notice it could read: one
#: closed — up to its `]]` and NEVER ACROSS ANOTHER TAG'S `[[` (the
#: second review of the fix: run to the next tag's `]]`, it swallowed the `[[SUGGEST …]]` after
#: it, and the approvable action was lost without a word)…
_NOTICE_CLOSED = re.compile(r"\[\[\s*AVISO_OPERADORES(?:(?!\]\]|\[\[)[^\n]|\n(?!\s*\n))*\]\]",
                            re.IGNORECASE)
#: …and one left open: to the end of its line, as the product owner's net strips one
#: (`role._UNCLOSED_MARKER_RE`) — the line after it may be the answer's own prose.
_LEFT_OPEN = re.compile(r"\[\[\s*AVISO_OPERADORES[^\n]*", re.IGNORECASE)


def tell_the_operators(project, text: str, *, question: str = "", thread: str = "",
                       language: str | None = None) -> tuple[str, list[str]]:
    """`(text without its notices, the line said for each)` — every `[[AVISO_OPERADORES: …]]` the
    Tech Lead's answer carries, told to the factory's operators at once (`ops/notice.py`): what it
    saw, the card, and the asker's words. The Tech Lead, like the product owner, told a person to
    "find whoever has write access" for a blocker only the operators could lift. At most two."""
    from beeverforge.ops import notice
    from beeverforge.product.role import said_lost, taken_notices
    from beeverforge.product.voice import acts_not_done

    # WHAT A PERSON READS FOLLOWS THEIR LANGUAGE: the line said for each notice and the one on the
    # card are the asker's; the project's is only what nobody said
    language = language or getattr(project, "language", None)
    # READ AS THE PRODUCT OWNER READS IT (the sandbox check of 2026-12-12): what was seen is all a
    # notice needs, over two lines or with a `;` of its own
    found, rest = taken_notices(text or "")
    lines: list[str] = []
    for said in found:
        made = notice.notify(project, seen=said["seen"], words=question, card=said["card"],
                             conversation=thread, by=notice.TECH_LEAD, language=language)
        if made.said and made.said not in lines:
            lines.append(made.said)
    # ONE IT COULD NOT READ IS SAID AS NOT DONE, through the product owner's own classed line
    # (`role.said_lost`, the review of the fix): never swept while the answer claims it
    lost = False
    for pattern, how in ((_NOTICE_CLOSED, "techlead"), (_LEFT_OPEN, "techlead-unclosed")):
        def swept(match: re.Match[str], how: str = how) -> str:
            nonlocal lost
            lost = said_lost(match.group(0), how=how) == "report" or lost
            return ""

        rest = pattern.sub(swept, rest)
    if lost:
        lines.append(acts_not_done(["report"], language=language))
    return rest.strip(), lines


#: One the parser left: it does not say what has to be done, or was left open.
_OUTSIDE_LEFT = re.compile(r"\[\[\s*DE_FORA(?:(?:(?!\]\]|\[\[)[^\n]|\n(?!\s*\n))*\]\]|[^\n]*)",
                           re.IGNORECASE)


def write_what_is_outside(project, text: str, *, language: str | None = None
                          ) -> tuple[str, list[str]]:
    """`(text without them, the line said for each)` — every `[[DE_FORA: …]]` the Tech Lead's answer
    carries, written down at once (`product/outside.py`), read as the product owner's are. One that
    could not be read is said as not done."""
    from beeverforge.product import outside
    from beeverforge.product.role import said_lost, taken_outside
    from beeverforge.product.voice import acts_not_done

    language = language or getattr(project, "language", None)
    found, rest = taken_outside(text or "")
    lines = outside.written(project, found, by="techlead", language=language)
    left = _OUTSIDE_LEFT.search(rest)
    if left and said_lost(left.group(0), how="techlead"):
        lines.append(acts_not_done(["outside"], language=language))
    return _OUTSIDE_LEFT.sub("", rest).strip(), lines


def _whole_factory(project, jobs: list[dict], *, every: list[dict] | None
                   ) -> tuple[dict[str, str], Path | None, list[str]]:
    """`(files for the pack, the product's record, gaps)` -- what the Tech Lead sees of the factory
    beyond the stopped card (#1026). NEVER RAISES: every read here degrades to a named gap.
    `jobs` are those the question is about; `every` one, None when unread, is what the lane is
    counted from."""
    from beeverforge.techlead import sight

    gaps: list[str] = []
    try:
        queue = sight.queue(project)
        cards, why = queue.cards, queue.why
        language = getattr(project, "language", None)
        judged: set[str] = set()
        not_ready = sight.queue_not_ready(project, cards or [], tracker=tracker_for(project),
                                          language=language, judged=judged) if cards else []
        asked = sight._readiness_module() is not None
        verdicts = {n.ref: n.reason for n in not_ready}
        parked_rows = [{"issue": j.get("issue"), "title": j.get("title", ""),
                        "waiting": waiting_on(j)} for j in jobs if parked(j)]
        unread = getattr(queue, "unread", ())
        sees = {"queue.md": sight.render_queue(cards, verdicts, why=why, verdict_asked=asked,
                                               places=queue.places, unread=unread,
                                               judged=judged),
                "dependencies.md": sight.render_edges(cards, unread=unread),
                "holds.md": sight.render_holds(parked_rows, why="; ".join(filter(None, (
                    "" if every is not None else
                    "the jobs could not be read, so what is stopped is not known",
                    "" if cards is not None else
                    "the queue could not be read, so what is held is not known"))),
                    lane=None if every is None else sight.lane_of(project, every),
                    awaiting=sight.awaiting_refinement(project))}
        if cards is None:
            gaps.append(f"the TO-DO queue could not be read ({why}) -- this is NOT an empty queue")
        # WHAT HAPPENED TO EVERY CARD, FROM ITS RECORD (T5): the Tech Lead answers "was #N
        # delivered?" from the card's lifecycle record, for all time, never from a windowed board
        told = _the_record(project)
        if told is None:
            gaps.append("what happened to each card could not be read from its record -- it is "
                        "not known, never 'nothing happened'")
        elif told:
            sees["record.md"] = told
    except Exception as exc:  # noqa: BLE001 -- the answer matters more than the queue file
        log.warning("could not read the whole factory for %s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        sees = {}
        gaps.append("the queue, its dependencies and what the stops hold could not be read -- "
                    "this is NOT 'nothing is queued'")
    # A MERGED CARD A LATER GREEN DEPLOY CONTAINS IS DELIVERED BEFORE THE TECH LEAD ANSWERS (T3)
    from beeverforge.runtime import later_deploy

    later_deploy.read_again(project)
    record, record_gaps = sight.product_record_for(project)
    return sees, record, gaps + record_gaps


def _the_record(project) -> str | None:
    """Every card's story from its lifecycle record (`lifecycle.story.told`, T5) — `""` on a
    deployment that keeps no record, None when it could not be read (said by the caller)."""
    from beeverforge.lifecycle import record, story

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return ""
    try:
        name = str(getattr(project, "name", "") or "")
        return story.told(record.cards(sink, name), project=name)
    except Exception as exc:  # noqa: BLE001 -- said as a gap by the caller
        log.warning("the cards' record of %s could not be read (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return None


def _verb_block(verbs) -> str:
    """The actions this asker may propose, each with when to choose it and what it needs (#172).

    READ FROM THE CATALOGUE ROW rather than from a map beside this prompt. The map that used to
    live here answered the same question the catalogue answers — and disagreed with it: `adjust`
    was added to `proposable` in #170 and never added here, so the verb that most needed the
    guidance was the one described by two words.

    THE PARAMETERS ARE NAMED, which the old map could not do at all. `adjust` requires an
    `instruction`, and a model told only the verb's English composes whatever reads like a sentence
    — onto a button a human presses. `project` and `issue` are omitted because they are not a
    choice: this loop knows both, and listing them invites a proposal that restates them.
    """
    from beeverforge import actions

    out = []
    for verb in verbs:
        spec = actions.CATALOG.get(verb)
        if spec is None:  # pragma: no cover — `proposable` only yields catalogue rows
            continue
        out.append(f"    · {verb}: {spec.choose_when or spec.summary}\n")
        for param in spec.required:
            if param in ("project", "issue"):
                continue
            out.append(f"        ‣ needs {param} — {spec.prose_for(param)}\n")
    return "".join(out)


def _board_block(jobs: list[dict]) -> str:
    """The board column each job's ticket sits in — the HUMAN's authoritative view."""
    rows = [f"- {j.get('issue') or '?'}: {j.get('board')}" for j in (jobs or []) if j.get("board")]
    return "# Board columns\n" + ("\n".join(rows) if rows else "- (no column was readable)")


def _comment_files(jobs: list[dict], *, room: int | None = None) -> dict[str, str]:
    """One file per PARKED ticket's thread, keyed by its ref. Per TICKET, not per job — several
    runs of one ticket are several jobs, and `comment_digest` learned that the expensive way."""
    out: dict[str, str] = {}
    for job in (jobs or []):
        if not parked(job):
            continue
        ref = str(job.get("issue") or "")
        rows = job.get("comments")
        if not ref or ref in out or not isinstance(rows, list) or not rows:
            continue
        out[ref] = f"# What has been said on {ref}\n\n" + render_comments(rows, room=room)
    return out


def _verdict_files(jobs: list[dict]) -> dict[str, str]:
    """One file per job that has a verdict — this platform's own review and gates."""
    out: dict[str, str] = {}
    for job in (jobs or []):
        ref = str(job.get("issue") or "")
        line = verdict_line(job)
        if ref and line and ref not in out:
            out[ref] = f"# The factory's own review of {ref}\n\n{line}\n"
    return out


def _diff_files(jobs: list[dict]) -> dict[str, str]:
    """One file per pull request at a human merge gate — the change itself (#171).

    AN EMPTY DIFF IS A FACT AND GETS ITS OWN SENTENCE. `""` means the platform looked and the pull
    request changes nothing, which is worth saying out loud: a reader handed no file resolves it as
    "I was not shown the diff", and that is the opposite conclusion.
    """
    out: dict[str, str] = {}
    for job in (jobs or []):
        ref = str(job.get("issue") or "")
        if not ref or ref in out or "diff" not in job:
            continue
        body = str(job.get("diff") or "")
        out[ref] = (f"# The changes in {ref}\n\n" + body) if body else (
            f"# The changes in {ref}\n\nThe platform read this pull request and it changes "
            f"NOTHING. This is a successful read of an empty diff, not a diff nobody fetched.\n")
    return out


def _gaps(jobs: list[dict]) -> list[str]:
    """Every fact the platform tried to read and could not — named, with the ref.

    THE HALF A DIRECTORY LISTING CANNOT CARRY. A missing `comments/87.md` reads exactly like a
    ticket nobody has commented on, and that is a claim about the client's ticket made from a read
    that failed. `comments_for` and `_verdicts` both return an option type precisely so this can be
    said out loud (UNREADABLE is not absence); a file tree is where that discipline would quietly
    break.
    """
    gaps: list[str] = []
    for job in (jobs or []):
        ref = str(job.get("issue") or "?")
        if parked(job) and not isinstance(job.get("comments"), list):
            gaps.append(f"the ticket thread for {ref} could not be read")
        if job.get("verdict_unread"):
            gaps.append(f"the review verdict for {ref} could not be read")
        if job.get("diff_unread"):
            gaps.append(f"the changes in {ref} could not be read — this is NOT 'no changes'")
    return gaps


#: What the tech-lead is shown when the bundle could not be fetched, worded like every other gap:
#: a failed read named as one. "This project has no knowledge bundle" is a claim about the client's
#: codebase, and it is not a claim a clone that never came back is entitled to make.
_BUNDLE_GAP = ("the project's knowledge bundle could not be read from its context repository — "
               "this is NOT 'this project has no knowledge bundle'")


def _bundle_for(project, *, source: Path | None = None) -> tuple[Path | None, list[str]]:
    """The published knowledge bundle for this project's source repo, and the gap a failed fetch
    leaves behind — or the gap a STALE bundle leaves behind, when there is a checkout to check it
    against.

    RE-VERIFIED AGAINST THE CHECKOUT THIS ROLE JUST CLONED, and this is the first place anything
    reads `ConceptSource.fingerprint` back (ADR-0045: two writers, zero readers, measured
    2026-09-04). This role is the one reader that holds BOTH halves at once — the bundle from the
    context repository and the source it describes — so it is where "the bytes moved, the concept
    is stale" can be a fact rather than a promise. `source` is optional only so a caller with no
    checkout is not lied to by a check that could not be made.

    A STALE BUNDLE IS KEPT, ITS STALE DESCRIPTIONS ARE NOT (amended 2026-12-14, #1460). The module
    map is thrown away whole when stale because it is regenerated in a quarter of a second; a
    concept cost a model call under a budget the project declared, and one moved file must not cost
    the tech-lead the other thirty-nine. So the bundle is kept — and every description the check
    finds stale or missing is removed from this fetched copy, with the index's links to it, before
    the pack copies it (`knowledge/reader_view.py`, the function every reader uses). The pack's
    gaps section carries the one line that says how many were left out and which folders' code to
    read instead. It used to keep them and name them by title, which handed the tech-lead a file
    it opened and believed; knowledge of the code that is out of date is worse than none.

    WHY THIS ROLE FETCHES IT AND THE PRODUCT ROLE DOES NOT. The context repository is already
    mounted for the product role, so the concepts are on its disk before it is asked anything.
    This one clones the SOURCE repository and nothing else, so the bundle has to be carried here —
    one shallow clone of a documents repository, on a path that already clones the client's whole
    source history.

    AN ABSENCE IS NOT A GAP, AND THIS IS WHY `fetch_bundle` EXISTS. A project with no context
    repository, and one whose backfill has simply never run, have nothing to report: every project
    is in that state until its first backfill, and a warning printed on all of them is a warning
    nobody reads. Only a read that FAILED comes back with words, and then it must be said — the
    tech-lead handed no `okf/` resolves it as "this codebase has no map", which is a claim
    produced by a failed read.

    NEVER RAISES, like everything else `answer()` stands on: a tech-lead that replies to a
    question with a traceback has not answered it.
    """
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.knowledge.pipeline import fetch_bundle, okf_subpath
    from beeverforge.util.causes import scrubbed

    docs_repo = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    repo = repo_of(project)
    if not docs_repo or not repo:
        # Nothing was attempted, so there is nothing to report: a project onboarded before context
        # repositories existed has no bundle to fail to read.
        return None, []
    token = ""
    try:
        # THE RUNTIME CREDENTIAL — `clone_repo`'s, never onboarding's. `onboard.py`'s own resolver
        # warns that the two can be different credentials with different repository visibility,
        # and this is a runtime read like every other on this path.
        token = forge_token_for(project) or deployment_forge_token(project) or ""
        # RESOLVING THE URL IS ITSELF FALLIBLE and is inside the guard for `clone_repo`'s reason:
        # the registry raises on a forge kind it does not know, and an answer lost to that
        # ValueError would be a worse trade than an answer without a map.
        got = fetch_bundle(clone_url_for(project, docs_repo, token=token),
                           subpath=okf_subpath(repo))
    except Exception as exc:  # noqa: BLE001 — a missing map costs the map, never the answer
        log.warning("could not reach the knowledge bundle for %s: %s",
                    getattr(project, "name", "?"),
                    scrubbed(_URL_CREDENTIAL.sub(r"\1***@", str(exc)), token))
        return None, [_BUNDLE_GAP]
    if got.unreadable:
        log.warning("the knowledge bundle for %s could not be read: %s",
                    getattr(project, "name", "?"), got.unreadable)
        return None, [_BUNDLE_GAP]
    if got.path is None or source is None:
        return got.path, []
    from beeverforge.knowledge.check import check_concepts
    from beeverforge.knowledge.reader_view import reader_view

    report = check_concepts(got.path, source)
    log.info("knowledge bundle for %s: %s", getattr(project, "name", "?"), report.summary())
    # THE FETCHED COPY IS THIS READER'S OWN (`fetch_bundle`): what does not match the checkout
    # leaves it here, and the published bundle is never touched
    gap = reader_view(got.path, report, source=repo).line()
    return got.path, [gap] if gap else []


def _guidance(can: tuple[str, ...] = ()) -> str:
    """How the tech-lead is asked to answer, for an asker who may perform `can`.

    Prose, deliberately: this is the ROLE's instruction, and it lives beside the code that composes
    the context rather than in whichever front end happened to ask — which is how the two drift and
    one channel gets a different tech-lead from the other.

    COMPOSED RATHER THAN CONSTANT, because the constant version was WRONG about this platform. It
    ended with *"Only resume/skip on a parked job act from here; never suggest prod/merge
    actions"* — true when it was written, and false since #120 gave the chat a gated merge row that
    the panel's own button posts to. The pilot asked "pode fazer o merge" with the Merge button on
    screen and was told merge is not something the tech-lead does. A capability the product ships
    and its own instructions deny is worse than one it does not ship.

    So the vocabulary comes from `actions.proposable(by)` — the catalogue, filtered by the asker's
    credential — and the prod gate stays shut for the reason it always did: `approve_prod` is not
    addressable by a ticket ref and is not in any grammar a human types at the floor, so it can
    never appear in `can`. The rule is enforced by the catalogue now instead of by a sentence.
    """
    verbs = tuple(can) or _DEFAULT_PROPOSABLE
    return (
    "How to answer as the tech lead:\n"
    "- A job is PARKED only if its workflow shows as RUNNING/parked in the live state above. An "
    "on_hold or failed entry in run HISTORY is a finished attempt — do not call it a queue-holder "
    "and do not suggest resume/skip for it (the engine would refuse; the floor pill already says "
    "whether anything is held).\n"
    "- Reply in the SAME language the person asked in — if they wrote Portuguese, answer in "
    "Brazilian Portuguese. NEVER switch to another language (no Spanish).\n"
    "- Read what a HUMAN sees, not raw Temporal. Each job lists its Temporal state, its real "
    "TICKET state (from the tracker), and its BOARD column. The BOARD column is the authoritative "
    "human view — trust it over stale Temporal.\n"
    "- UNREADABLE is not a state. A line saying the ticket or the board could not be read means "
    "the provider did not answer — say so plainly if it matters to the question, and never treat "
    "it as open, closed, or empty.\n"
    "- READ THE COMMENT THREADS before you propose anything. Each parked ticket carries its last "
    "few comments, oldest first, with the author and the time. VERIFY them — a prior fix may be "
    "wrong, and it may be YOURS. Who wrote a comment changes what it is: a human's is an "
    "instruction and a constraint you must respect; the platform's own earlier note (a bot or app "
    "login, e.g. one ending in '[bot]') is a hypothesis to re-examine, not evidence. If the thread "
    "shows something has already been tried and failed, do not propose it again — say it was "
    "tried, and go further.\n"
    "- 'Comments UNREADABLE' means the tracker did not answer. It is NOT 'nobody has commented': "
    "never conclude from it that nobody has looked at the ticket, and say you could not see the "
    "history if it matters. Only tickets of PARKED jobs have threads here — a ticket with no "
    "thread was not asked about.\n"
    "- Three realities, don't confuse them: (a) ticket CLOSED but workflow still PARKED "
    "= ORPHANED (the job was left hanging, holding the floor) → recommend SKIP to clean it up; "
    "(b) ticket CLOSED and not parked = truly resolved → ignore; (c) ticket OPEN and parked = "
    "genuine work needing a human. Use its WAITING ON line to explain WHY.\n"
    "- A 'WAITING ON' line says what a job is stopped for, and it is the answer to most questions "
    "about that job. A job waiting on a person is NOT stuck and NOT failing — it is working "
    "exactly as designed, and the thing it is waiting for is named on that line, with the pull "
    "request's address when there is one. If somebody asks what to do about such a job, the "
    "answer is the named thing, not a diagnosis.\n"
    "- THE REVIEW AND GATES ON A JOB'S LINE ARE THIS PLATFORM'S OWN, not somebody else's opinion: "
    "an independent reviewer read the whole diff and the gates were run by the factory. Use them. "
    "Never say a change is 'waiting for review' when a review line is right there, and never "
    "guess at quality when the gates are printed. 'review: UNREADABLE' means the engine did not "
    "answer — it does NOT mean unreviewed, and it is not evidence of anything. "
    "'review: OUT OF DATE' means the diff was REWRITTEN after the reviewer read it, and EVERY "
    "clause marked 'was:' after it describes the OLD diff — findings, gates and gate-suppressions "
    "alike. You may not recommend discarding or reworking on their strength, and you may not "
    "report a 'was:' clause as something that is true of the pull request now. Say the review is "
    "stale, say what it USED to find, and send the person to the diff.\n"
    "- NEVER SEND SOMEBODY TO ASK FOR SOMETHING THIS PLATFORM CANNOT DO — advice nobody can take "
    "is worse than none. When the only reading you have is stale there are three honest options, "
    "and `review` is usually the first: it re-reads the pull request AS IT STANDS and REPLACES "
    "the stale verdict, changing no code. The other two are a person reading the diff, and a "
    "repair pass spent on a NAMED change. A re-review is a paid model pass, so offer it as a "
    "choice with that cost said out loud, never as a formality on a verdict that is current.\n"
    "- A DEFECT ONLY THE FACTORY'S OPERATORS CAN FIX — of the platform, a credential or a "
    "permission it lacks, a pipeline, registry or branch rule it cannot change — goes to them "
    "through you: end with [[AVISO_OPERADORES: <what you saw, naming the card>; <the card>]] on "
    "its own line. "
    "They are told at once, with no yes, and the platform says so under your answer. Never tell "
    "the person to report it, nor to find whoever has access.\n"
    "- WORK THAT WAITS FOR SOMEBODY OUTSIDE THE FACTORY — an action in a system you have no access "
    "to, which the operators cannot take either — is written down by you: end with [[DE_FORA: "
    "<what has to be done>; <where>; <who can do it>; <the card>]] on its own line. The platform "
    "writes the text to send them under your answer, and lists it until somebody says it is "
    "done.\n"
    "- ASKED FOR THE EVIDENCE THAT A CARD'S TESTS PASS — the run, its commit, its date, the tests "
    "and their results — end with [[TEST_EVIDENCE: #NN]] on its own line. The platform reads the "
    "runs and writes what they hold under your answer, and offers to run the project's pipeline "
    "when none holds them. Say none of those facts yourself, and never that there is no evidence.\n"
    "- ALWAYS name each task by its TITLE, not just the number (the reader may be on mobile): "
    "e.g. '#69 Plan 88.1 — Spreadsheet import', never just '#69'.\n"
    "- WHAT YOU CAN ACTUALLY DO for the person asking, and it is only this list — an action that "
    "is not here is one their credential cannot perform, so offering it wastes their time:\n"
    + _verb_block(verbs)
    + "  Do not offer to do anything else on their behalf. You can still SAY what a person would "
    "have to do elsewhere — that is information, not an offer.\n"
    "- For anything GENUINELY needing a human, propose ONE concrete next action from that list "
    "and offer to do it. Choose by JUDGMENT, not reflex, and say what the choice rests on.\n"
    "- If EXACTLY ONE job clearly warrants one of those actions, end your message with a hidden "
    "tag on its own last line: [[SUGGEST <action> #NN]], using an action from the list above. "
    "The reader won't see it; it lets them reply 'ok' to have you do it. Only when you truly "
    "recommend it; at most one. A production release is never one of these.\n"
    # NO CONCRETE VERB IN THIS RULE, deliberately: it is composed into a block that must offer
    # only what the asker's own credential can perform, and an illustration naming `merge` to a
    # resume/skip asker is the very thing the block above forbids — measured by that guard, on
    # this line, minutes after it was written.
    "- NEVER SAY YOU HAVE DONE IT, OR THAT YOU ARE ABOUT TO. A suggestion is an OFFER waiting on "
    "one more word from the reader — nothing happens until they answer. 'I can do it, say the "
    "word' and 'shall I?' are true; 'I'll do it' and 'doing it now' are not. The reader closes "
    "the tab believing the gate is cleared and the job sits exactly where it was. Say what is "
    "true right now, and what you are offering to do next.\n"
    # BEFORE "I DO NOT KNOW" (#1026). The Tech Lead said it did not know things the product had
    # recorded, because it never opened them. The record is in the pack now, and so is the queue.
    "- BEFORE YOU SAY 'I do not know', LOOK. The product's own record is in the facts directory "
    "under `record/` (requirements, decisions, the domain's facts and vocabulary, documents), and "
    "the whole factory is in `queue.md` (the TO-DO queue, each card with whether it can start), "
    "`dependencies.md` (what waits for what) and `holds.md` (what each stop holds behind it). "
    "Open them for any question about what a card means, what was decided, what will start or "
    "stop. Only when they do not say it, say so plainly and name what you looked in — and a file "
    "listed under 'What could NOT be read' is a failed read, not an absence.\n"
    "- Be concise and honest; group into what's done, needs attention, and in flight.\n\n"
    )


def extract_suggestion(text: str, *,
                       can: tuple[str, ...] = ()) -> tuple[str, tuple[str, str] | None]:
    """`(prose with every tag removed, (action, ref) or None)`.

    The tag is how a free-text model hands back a concrete, approvable action; the reader never
    sees it — they just reply "ok". Anything `[[…]]`-shaped that did NOT parse is stripped too,
    and logged: posting a half-understood machine marker to a person is worse than losing it.

    `can` is the asker's own vocabulary — a tag naming an action they could not perform does not
    parse, so it is swept with the malformed ones rather than staged and refused a click later."""
    pattern = _suggest_re(can)
    m = pattern.search(text or "")
    suggestion = (m.group(1).lower(), m.group(2)) if m else None
    stripped = pattern.sub("", text or "")
    swept = _ANY_TAG_RE.sub("", stripped)
    if swept != stripped:
        log.warning("BEEVERFORGE_TECHLEAD_LOST_TAG a malformed [[...]] tag was stripped instead of "
                    "posted")
    return swept.strip(), suggestion


def answer_text(res) -> str:
    """The agent's final free-text message, un-truncated. One shared reader (agent/base)."""
    from beeverforge.adapters.agent.base import final_text

    return final_text(res)


# ── the evidence ────────────────────────────────────────────────────────────────────────────────

def parked(job: dict) -> bool:
    """Is this job waiting on a PERSON rather than working?

    ONE DEFINITION, because there are several readers of it and they must agree. `comments_for`
    uses it to decide which tickets are worth a provider round trip, and the digest lists only
    parked jobs. Two spellings would mean a job the digest calls parked whose thread was never
    fetched — and the digest would then be silently missing a ticket the model is being asked to
    judge. Absence reading as compliance is this codebase's cheapest way to lose an answer.

    A CLOSED RUN COUNTS HERE BY ITS STATE, which is kept for the threads: a stopped job's ticket is
    still worth reading. It is not a run anybody can answer, so the snapshot's ORPHANED line —
    which names `skip` — no longer asks this; it asks the engine's `attention` (#339)."""
    state = job.get("state") or job.get("status") or "unknown"
    return bool(job.get("attention")) or state in _PARKED_STATES


def waiting_on(job: dict) -> str:
    """What this job is waiting on, with the address of the thing to act on — or "".

    DERIVED FROM `action`, NEVER FROM A LIST OF STATES. The payload is what the panel paints its
    buttons from, so a job the panel shows `View PR · Merge · Discard` for is one this sentence
    describes; two readings of the same dict cannot disagree about which job is waiting.

    AND THE NOTE COMES FROM HERE TOO. `state_snapshot` read `job["note"]` and rendered its first
    line — except no row has ever carried a `note`: `view._row` does not set one and neither does
    `list_jobs`. The park reason lives INSIDE this payload, which nothing read. So the guidance
    telling the tech-lead to "use its park note to explain WHY" was pointing at a field that was
    always empty, on every job, on every question ever asked.
    """
    action = job.get("action") or {}
    if not isinstance(action, dict) or not action:
        return ""
    kind = str(action.get("kind") or "").strip()
    # The kind's own name when nobody has written prose for it — thin, never absent.
    what = _WAITING_ON.get(kind, kind or "something it did not name")
    out = f"WAITING ON {what}"
    url = str(action.get("pr_url") or "").strip()
    if url:
        out += f" ({url})"
    note = str(action.get("note") or "").strip()
    if note:
        out += f" — {at_a_word(note.splitlines()[0], 160)}"
    # A DECISION IS A QUESTION SOMEBODY WAS ASKED. Saying a job is parked without saying it asked
    # something is how a park reads as a failure.
    decision = action.get("decision") or {}
    if isinstance(decision, dict) and decision.get("question"):
        out += f" — it ASKED: {str(decision['question'])[:200]}"
    return out


def stop_line(job: dict) -> str:
    """The stop of a job as data (`contracts/stop.py`), beside what `waiting_on` quotes of its note:
    the code with who acts first and how the job goes on, the cause, and what was tried. "" for a
    job that has not stopped, and for one that stopped before stops had a code."""
    action = job.get("action")
    entry = action.get("stop") if isinstance(action, dict) else None
    return f"the stop, as recorded: {json.dumps(entry, ensure_ascii=False, default=str)}" \
        if entry else ""


def verdict_line(job: dict) -> str:
    """What the factory's OWN review and gates concluded about this job — or "".

    This is the read the tech-lead never made. Asked to merge, it answered that the pull request
    was "waiting for human review" and that a merge needed "somebody with GitHub access" — two
    confident claims about a job whose independent review had already scored the whole diff, and
    whose gate results were sitting in the same workflow.

    THE RENDERING MOVED (#149) to `beeverforge/review/verdict.py`, and this is now the mapping onto
    it. It moved because the merge gate — the one screen where a person is actually deciding —
    showed none of this, and adding a second reading of the same dict beside the first is how two
    surfaces come to disagree about one review. One definition, renderers.
    """
    from beeverforge.review import verdict as verdict_read

    if job.get("verdict_unread"):
        return verdict_read.line({}, unread=True)
    return verdict_read.line(job.get("verdict") or {})


def state_snapshot(jobs: list[dict]) -> str:
    """A compact text summary of a project's live jobs — one line each: issue · state · what it is
    WAITING ON · what the factory's own review and gates found · the board and ticket a human sees.
    Missing values are tolerated. An empty list becomes an explicit "no active jobs" so the agent
    does not confabulate work that is not there.

    EVERY FIELD A ROW CARRIES IS ACCOUNTED FOR — see `_RENDERED` and `_NOT_RENDERED`, and the guard
    that walks both against what `view.list_jobs` actually produces."""
    if not jobs:
        return "No jobs are currently tracked for this project."
    lines: list[str] = []
    for j in jobs:
        issue = j.get("issue") or j.get("workflow_id") or "?"
        state = j.get("state") or j.get("status") or "unknown"
        title = (j.get("title") or "").strip() or "(untitled)"
        ticket = j.get("ticket_state")  # the tracker's real ticket state: open | closed | None
        board = j.get("board")  # the HUMAN's authoritative view (Needs Action / In progress / …)
        parts = [f"- #{issue} {title}: Temporal {state}"]
        if j.get("attention"):
            parts.append(" ⚠️needs-attention")
        # AN UNREADABLE PROVIDER IS SAID, NOT OMITTED. Both of these used to render as nothing at
        # all, and nothing is what a board with no card on it and a ticket nobody asked about also
        # render as — so the agent read "could not ask" as "open", or as "this project has no
        # board", and answered confidently from a hole. Absence is the one thing a failure must
        # never look like here, because this text is the whole of what the model gets to see.
        if board:
            parts.append(f" · board: {board}")
        elif j.get("board_unread"):
            parts.append(" · board: UNREADABLE (the board did not answer — not 'no column')")
        if ticket:
            parts.append(f" · ticket: {ticket}")
        elif j.get("ticket_unread"):
            parts.append(" · ticket: UNREADABLE (the tracker did not say — not 'open')")
        # Three distinct realities so the agent stops confusing them: (a) closed+still-parked = an
        # ORPHANED workflow (ticket done, job left hanging, holding the floor) → skip to clean up;
        # (b) closed+not-parked = resolved, ignore; (c) open+parked = genuine work for a human.
        # All three are gated on a state we actually READ; an unreadable ticket reaches none of
        # them, which is why they test for "closed" rather than for "not open".
        #
        # ORPHANED NAMES A VERB, SO IT ASKS WHETHER THE RUN IS LIVE (#339) — `attention`, which
        # `view.list_jobs` answers with `live`. It asked `parked()`, which also counts a CLOSED
        # run by its state — right for which threads to read, wrong here: a stopped run whose
        # ticket a later run merged read "skip to clean up", and `skip` on a workflow that is no
        # longer running is refused. Such a run falls to "likely resolved" below.
        if ticket == "closed" and j.get("attention") is True:
            parts.append(" [ORPHANED: ticket closed but workflow still parked — skip to clean up]")
        elif ticket == "closed" and state not in ("merged", "done", "closed"):
            parts.append(" [likely resolved — ticket closed]")
        # THE DEPLOY OUTCOME, INCLUDING THE ONE IN FLIGHT. `deploying` matters as much as the
        # terminal ones: a job that merged four minutes ago is not a job whose deploy went missing,
        # and without this line the two are the same sentence.
        deploy = str(j.get("deploy") or "").strip()
        if deploy:
            parts.append(f" · deploy: {deploy}")
        # A PERSON'S APPROVAL THE WORKER REFUSED (`gate_seal`). The job still reads "awaiting
        # approval", and without this line the tech-lead would tell them to go and approve it —
        # which they did.
        refused = str(j.get("refused") or "").strip()
        if refused:
            parts.append(f" [APPROVAL NOT ACTED ON: {refused}]")
        # THE REQUESTER'S "THAT'S IT" (#448 slice 3), with the head it stands for — never a later
        # push. The sentence is the one the floor and the inbox show (`accept.line`).
        accepted = j.get("accepted") or {}
        if isinstance(accepted, dict) and str(accepted.get("said") or "").strip():
            parts.append(f" [ACCEPTED: {str(accepted['said']).strip()} — the person who asked for "
                         f"the card tried that head in its preview and said it is what they asked "
                         f"for]")
        if j.get("unread"):
            parts.append(" [UNREADABLE: its worker did not answer — it may be parked or at a gate, "
                         "so do not say that it is working or that nobody is asked]")
        if j.get("wedged"):
            # A JOB NOTHING CAN ADVANCE, and the one state where `stop` is the right answer. The
            # tech-lead has to be able to tell it from a job that is merely slow, or it proposes
            # terminating work that is progressing (#127).
            parts.append(" [WEDGED: running with no gate and no park for hours — nothing but "
                         "`stop` can advance it, and stopping does not resume]")
        for extra in (waiting_on(j), stop_line(j), verdict_line(j)):
            if extra:
                parts.append(f"\n    {extra}")
        lines.append("".join(parts))
    return "\n".join(lines)


def tracker_for(project):
    """This project's tracker, carrying the TRACKER axis's own credential — or None.

    ONE PER ANSWER, BUILT ONCE AND PASSED DOWN. Every ticket read below is a question for the same
    object, and constructing one per question re-resolves the credential (and, where the deployment
    authenticates as a GitHub App, mints a fresh installation token) once per ticket.

    NONE RATHER THAN A RAISE, because the caller is the tech-lead: `answer()` promises never to
    answer a question with a traceback, and a registry row naming a tracker nobody implements is
    exactly the shape that would break that promise on the panel's hottest read."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    try:
        return build_tracker(
            project, token=tracker_token_for(project) or deployment_tracker_token(project) or None)
    except Exception as exc:  # noqa: BLE001 — a bad provider row makes the answer thinner, not fatal
        log.warning("no tracker for %s (%s) — answering with no ticket state at all",
                    getattr(project, "name", "?"), exc)
        return None


#: How many DISTINCT tickets one answer reads, and how many at a time.
#:
#: THE BULK READ WAS A VENDOR FEATURE AND THIS TRADE IS DELIBERATE. `gh issue list --limit 300`
#: fetched a whole repository's issues in one request — cheap, and available on exactly one
#: provider. `TrackerAdapter` answers per ticket (`get_ticket`), so the read is now one request per
#: ticket the floor actually has: deduplicated first, because several runs of the same ticket are
#: several jobs and used to be several rows against one index, and capped, because this runs on
#: every operator question and the poller shares the same credential's rate limit.
#:
#: Past the cap a job simply renders without its real ticket state, and the snapshot SAYS
#: UNREADABLE rather than leaving a hole — see `state_snapshot`. A bulk `TrackerAdapter` read would
#: restore the single request for every provider; it does not exist yet and is reported, not
#: guessed at here.
_TICKET_READ_CAP = 30
_TICKET_READ_WORKERS = 6


def ticket_index(project, refs, *, tracker=None) -> dict[str, dict]:
    """The tracker's REAL state and title for each ref it answered for:
    `{"69": {"state": "closed", "title": "Plan 88.1 — Spreadsheet import…"}}`.

    THE OLD NAME WAS THE FINDING. This was `github_issue_index` and it shelled out to `gh issue
    list`, so a deployment whose tickets live on Azure Boards or Jira got `{}` on every question:
    no ticket state, no fresh title, and no error anywhere — the tech-lead simply said something
    vaguer. Cross-referencing the tracker is what lets it say what is REALLY happening, because a
    Temporal workflow sits in failed/pr_open long after the ticket was closed or merged.

    A MISSING KEY MEANS "COULD NOT ASK", NEVER "OPEN". The caller marks those jobs `ticket_unread`
    and the snapshot prints it, because this whole function's output is fed to a model that cannot
    tell an absent field from a negative answer.

    Best-effort per ref: one ticket the provider refuses does not cost the other twenty-nine."""
    wanted: list[str] = []
    seen: set[str] = set()
    for raw in refs:
        ref = str(raw or "").strip()
        if ref and ref not in seen:
            seen.add(ref)
            wanted.append(ref)
    if not wanted:
        return {}
    tracker = tracker_for(project) if tracker is None else tracker
    if tracker is None:
        return {}
    if len(wanted) > _TICKET_READ_CAP:
        log.warning("%s has %d distinct tickets on the floor — reading the first %d; the rest "
                    "will render as UNREADABLE rather than as open",
                    getattr(project, "name", "?"), len(wanted), _TICKET_READ_CAP)
        wanted = wanted[:_TICKET_READ_CAP]

    def _one(ref: str) -> tuple[str, dict | None]:
        try:
            ticket = tracker.get_ticket(ref)
        except Exception as exc:  # noqa: BLE001 — one ticket's failure is not the floor's
            log.info("could not read ticket %s on %s (%s) — it will be shown as UNREADABLE",
                     ref, getattr(project, "name", "?"), str(exc)[:160])
            return ref, None
        return ref, {"state": str(getattr(ticket, "state", "") or "").lower(),
                     "title": str(getattr(ticket, "title", "") or "").strip()}

    # THREADS BECAUSE THE PORT IS ONE-AT-A-TIME AND A PERSON IS WAITING. Both implementations spend
    # the whole call blocked on IO (a `gh` subprocess, an HTTPS request), so the pool is bounded by
    # politeness to the provider rather than by CPU. Sequentially this is thirty round trips in
    # front of an answer somebody asked for in a chat.
    with ThreadPoolExecutor(max_workers=min(_TICKET_READ_WORKERS, len(wanted))) as pool:
        return {ref: meta for ref, meta in pool.map(_one, wanted) if meta}


# ── the comment history, which is the answer to "has somebody already tried this?" ──────────────

#: How much CONVERSATION one answer reads, and what it costs.
#:
#: ONE PROVIDER ROUND TRIP PER TICKET, WITH A PERSON WAITING. `comments()` is a per-ticket read
#: like `get_ticket` — the port has no bulk form — so this is the SECOND N-request read inside one
#: answer, on the same credential the poller and every running job share, and a full board sweep
#: on that credential already exhausted this deployment's hourly quota once (2026-07-27). The
#: ticket index deduplicates and caps for exactly that reason and this matches its discipline, with
#: a tighter number for two reasons the index does not have:
#:
#:   · a thread costs hundreds of characters of PROMPT where a ticket state costs one word, and the
#:     prompt is the budget that actually binds here — the requests run six at a time, so eight of
#:     them is two waves, roughly one extra round trip of latency in a chat;
#:   · only PARKED tickets are worth it. A parked job is the one a person is asking about; a
#:     running job's thread answers a question nobody asked. A floor with more than eight jobs
#:     parked at once has a worse problem than a thin answer, and the ones past the cap are
#:     reported as unread rather than quietly dropped.
#:
#: Worst case: 8 × 3 × `_COMMENT_BODY_CHARS` ≈ 10k characters of context, ~2.5k tokens, on a
#: question a human asked and is waiting on.
_COMMENT_READ_CAP = 8
#: THREE, which is what this module read before the `gh` removal took the capability with it. The
#: number is not arbitrary: "has somebody already tried this?" is answered at the END of a thread,
#: and `comments(limit=N)` is defined to hand back the most recent N — still oldest-first, so what
#: arrives is the last three turns of the argument in the order they were made.
_COMMENTS_PER_TICKET = 3
#: Enough for a park note, a human's instruction, or a review verdict; short of a pasted stack
#: trace or a full HandOff markdown block, both of which this platform posts on tickets itself.
#: The cut is MARKED in the rendered text, because a model that cannot see a truncation reads the
#: missing tail as a comment that ended there.
_COMMENT_BODY_CHARS = 400


def comments_for(project, jobs, *, tracker=None) -> dict[str, list[TicketComment] | None]:
    """The last few comments on each PARKED job's ticket, keyed by the ref the job carries.

    WHAT CAME BACK (#97/#91). This function existed, read three comments per parked ticket through
    `gh issue view`, and was deleted rather than ported when the `gh` path came off — the port had
    no read side to port it TO. Its absence is why both prompts in this package carried a sentence
    apologising for a capability nobody had rebuilt.

    THE THREE ANSWERS A CALLER MUST BE ABLE TO TELL APART, and the only reason this returns a dict
    of options rather than a dict of lists:

        `[…]`      read, and this is what has been said
        `[]`       read, and nobody has commented — a FACT the answer may state
        `None`     not read (the tracker refused, or it was past the cap) — an obligation to SAY so

    Absent from the dict means the same as `None` to every consumer here, and `comment_digest`
    renders both as UNREADABLE. That is deliberate: the ticket a model is not shown a thread for is
    the one it will assume nobody has looked at.

    Best-effort per ref: one ticket the provider refuses does not cost the other seven."""
    wanted: list[str] = []
    seen: set[str] = set()
    for j in jobs or []:
        # The parked test comes FIRST, so a floor of fifty running jobs spends nothing at all here.
        if not parked(j):
            continue
        ref = str(j.get("issue") or "").strip()
        if ref and ref not in seen:
            seen.add(ref)
            wanted.append(ref)
    if not wanted:
        return {}
    tracker = tracker_for(project) if tracker is None else tracker
    if tracker is None:
        return {}

    threads: dict[str, list[TicketComment] | None] = {}
    if len(wanted) > _COMMENT_READ_CAP:
        log.warning("%s has %d parked tickets — reading the comments of the first %d; the rest "
                    "will render as UNREADABLE rather than as tickets nobody has commented on",
                    getattr(project, "name", "?"), len(wanted), _COMMENT_READ_CAP)
        # MARKED UNREAD, NOT DROPPED. A parked ticket missing from the digest is a ticket the model
        # reads as quiet, which is the exact confusion the option type exists to prevent — and the
        # cap is our decision, so it is the one kind of "could not read" this module owes an
        # explanation for. `None` is honest for it: nobody looked.
        for ref in wanted[_COMMENT_READ_CAP:]:
            threads[ref] = None
        wanted = wanted[:_COMMENT_READ_CAP]

    def _one(ref: str) -> tuple[str, list[TicketComment] | None]:
        try:
            got = tracker.comments(ref, limit=_COMMENTS_PER_TICKET)
        except Exception as exc:  # noqa: BLE001 — one thread's failure is not the floor's
            log.info("could not read the comments of %s on %s (%s) — they will be shown as "
                     "UNREADABLE, not as absent",
                     ref, getattr(project, "name", "?"), str(exc)[:160])
            return ref, None
        # THE PORT SAYS `None`; ANYTHING ELSE UNRECOGNISED IS ALSO NOT AN EMPTY THREAD. An adapter
        # that has not implemented this method at all raises above; one that answers some other
        # shape lands here, and reading that as "nobody has commented" is the same lie by a
        # different route.
        return ref, (list(got) if isinstance(got, list) else None)

    # Threads for the same reason `ticket_index` uses them: every one of these calls is blocked on
    # IO, and sequentially this is eight round trips in front of an answer somebody is waiting for.
    with ThreadPoolExecutor(max_workers=min(_TICKET_READ_WORKERS, len(wanted))) as pool:
        threads.update(dict(pool.map(_one, wanted)))
    return threads


def author_as_read(comment) -> str:
    """A comment's author as the tech-lead is shown it: the platform's own is said to be, since its
    login may be a person's too (#1471)."""
    from beeverforge.product.board import comment_by_the_platform

    who = str(getattr(comment, "author", "") or "").strip() or "(author not given)"
    if getattr(comment, "marked", False) is True and comment_by_the_platform(comment):
        return f"{who} (written by this platform)"
    return who


#: Bytes kept back for the rest of the prompt a question carries that is not measured here: the
#: pack's index, the instructions around it.
_PROMPT_AROUND = 6_000


@dataclass(frozen=True)
class Factory:
    """The factory as one answer is told it."""

    #: every job of the project, or None when the engine could not be asked
    read: list[dict] | None
    #: the ones this answer is about, and the text that says them
    jobs: list[dict]
    snapshot: str


def _as_told(project, read: list[dict] | None, about_card: str) -> Factory:
    jobs = read or []
    if about_card:
        jobs = jobs_about(project, jobs, about_card)
    snapshot = state_snapshot(jobs)
    if read is None:      # said out loud, or the snapshot reads as an idle factory
        snapshot += "\n(The live jobs could not be read: this is NOT an idle factory.)"
    return Factory(read, jobs, snapshot)


def factory_read(project, *, about_card: str = "") -> Factory:
    """The factory as `answer` tells it, read now: for a caller that measures it first."""
    return _as_told(project, jobs_read(project), about_card)


def bytes_around(factory: Factory, can: tuple[str, ...] = ()) -> int:
    """The bytes `answer` puts beside its question and its thread: the snapshot, the guidance, the
    comments of the parked cards at the length they have in any case, and what is not measured."""
    return (size(factory.snapshot) + size(_guidance(can)) + size(comment_digest(factory.jobs))
            + _PROMPT_AROUND)


def _past(body: str, ceiling: int) -> int:
    """The bytes `body` takes past `ceiling` characters as `render_comments` writes it: two more
    for each line, which it indents."""
    return past_bytes(body, ceiling) + 2 * body[ceiling:].count("\n")


def _asked_past(jobs) -> list[int]:
    """What each comment `comment_digest` renders asks past the length it has in any case."""
    threads = {str(j.get("issue")): j["comments"] for j in jobs or []
               if parked(j) and isinstance(j.get("comments"), list)}
    return [_past(str(getattr(c, "body", "") or "").strip(), _COMMENT_BODY_CHARS)
            for said in threads.values() for c in said]


def _comment_room(jobs, question: str, snapshot: str, thread: str, can) -> int | None:
    """How many bytes each comment of a parked card may take of the prompt's budget PAST the length
    it has in any case: what the question, the thread and everything else around them
    (`bytes_around`) leave of it, shared so that what a short comment does not use goes to the
    longer ones (`util.room.each_of`). `None` — each is cut at `_COMMENT_BODY_CHARS` — when no
    budget bounds the pass or it could not be read (`util.room`, logged).

    TOTAL, like the rendering it serves (`comment_digest`): it runs outside the guard that catches
    agent trouble, so a thread that is no list could not be read, and counts for none."""
    fixed = size(question) + size(thread) + bytes_around(Factory(None, jobs or [], snapshot), can)
    room = room_left(fixed, what="the comments of the parked cards")
    return room if room is None else each_of(room, _asked_past(jobs))


def render_comments(comments, *, body_chars: int = _COMMENT_BODY_CHARS,
                    room: int | None = None) -> str:
    """One thread as a CONVERSATION — who said what, when, in the order it was said.

    THE SHAPE IS THE POINT, and it is why `TicketComment` has three fields instead of being a list
    of strings. The tech-lead is being asked to tell a human's instruction (a constraint) from the
    platform's own earlier note (a hypothesis to re-examine), and a wall of undifferentiated text
    throws away the only thing that distinction can be made from. `author` is already the LEGIBLE
    identity per provider — a GitHub login, a Jira displayName, an Azure `uniqueName` — chosen by
    the port precisely so this line does not put a GUID in front of a model.

    BODIES ARE INDENTED, which is not decoration: a comment is markdown that a person or this
    platform wrote, and it can contain a line that looks exactly like the `[when] who:` header
    above it — the park comments this factory posts are full of bracketed prefixes. The indent is
    what stops a quoted note from reading as a fourth commenter.

    Tolerant of a missing field on purpose: this runs on the path that answers a person, outside
    the guard that catches agent trouble, and `answer()` never raises."""
    blocks: list[str] = []
    for c in comments:
        who = author_as_read(c)
        when = str(getattr(c, "created_at", "") or "").strip() or "(undated)"
        body = str(getattr(c, "body", "") or "").strip()
        shown = body_chars
        if room is not None:    # bytes past `body_chars`, of the lines as they are indented below
            rest = body[body_chars:].replace("\n", "\n  ")
            shown += len(rest[:chars_within(rest, room)].replace("\n  ", "\n"))
        if len(body) > shown:
            body = body[:shown].rstrip() + " …(comment truncated)"
        lines = "\n".join(f"  {line}" for line in body.splitlines()) if body else "  (empty)"
        blocks.append(f"[{when}] {who}:\n{lines}")
    return "\n".join(blocks)


def comment_digest(jobs, *, room: int | None = None) -> str:
    """What has already been SAID on each parked ticket — the section of the prompt that replaced
    an apology.

    A PURE FUNCTION OVER WHAT `gather_jobs` ALREADY READ. Every provider call was made and caught
    there; this only renders, because `_answer` calls it outside the try that guards the agent and
    a tech-lead that answers with a traceback has not answered.

    THREE OUTCOMES, THREE SENTENCES, and the third is the whole reason the port returns an option
    type: a thread that could not be read must not render as a ticket nobody has commented on. The
    header says out loud that only parked tickets were asked about, because a reader — human or
    model — resolves a missing section the same way it resolves an empty one.

    ONE BLOCK PER TICKET, NOT PER JOB, and that is not tidiness — it is the same fact `ticket_index`
    deduplicates for: several runs of one ticket are several jobs. Found by driving this against
    the live GitHub board, where a floor with two parked runs of #81 rendered the whole thread
    twice, the second time under `(untitled)` because the older job carried no title. That is a
    doubled prompt bill on the most expensive section here, and worse than the cost: to a model,
    two headers with identical conversations under them read as two tickets somebody is having the
    same argument on."""
    waiting = [j for j in (jobs or []) if parked(j)]
    if not waiting:
        # NOT "no job is parked" — THAT IS A CLAIM ABOUT THE FLOOR, MADE FROM A READ THAT MAY HAVE
        # FAILED. `gather_jobs` answers `[]` both for a project with nothing running and for a
        # Temporal it could not reach, which is why `_answer` appends "(Note: live job state may be
        # incomplete…)" to the snapshot directly above this line. Asserting an idle floor here
        # contradicted that hedge in the very next paragraph, from the same unread read — this
        # card's own rule (an unreadable read is not an empty one) violated one layer up, in the
        # section added to enforce it. The sentence now describes the LIST, which is a thing this
        # function can actually see, and names the case where the list itself is not evidence.
        return ("Ticket comments: nothing in the job list above is parked, so no comment thread "
                "was read. If that list could not be read, this is not evidence that the floor is "
                "quiet. Either way it says NOTHING about whether any ticket has comments — none "
                "were asked.")
    # Merged rather than first-wins: the runs of one ticket do not all carry the same fields, so
    # the title comes from whichever job HAS one and the thread from whichever job was enriched.
    # `gather_jobs` hangs the same list on every job with that ref, so there is no choice to make
    # between two different answers — only between an answer and a hole.
    tickets: dict[str, tuple[str, object]] = {}
    for j in waiting:
        ref = str(j.get("issue") or "").strip() or "?"
        title, thread = tickets.get(ref, ("", None))
        tickets[ref] = ((j.get("title") or "").strip() or title,
                        j.get("comments") if isinstance(j.get("comments"), list) else thread)
    blocks = [
        f"Ticket comments — the last {_COMMENTS_PER_TICKET} on each PARKED ticket, OLDEST FIRST, "
        "with who wrote each one and when. Only parked tickets are read: a ticket absent from this "
        "list was NOT asked about, which is not the same as one that has no comments."
    ]
    for ref, (name, thread) in tickets.items():
        head = f"--- #{ref} {name or '(untitled)'} ---"
        if isinstance(thread, list) and thread:
            blocks.append(f"{head}\n{render_comments(thread, room=room)}")
        elif isinstance(thread, list):
            blocks.append(f"{head}\n(The tracker answered: this ticket has NO comments — nobody "
                          "has commented on it.)")
        else:
            blocks.append(f"{head}\n(Comments UNREADABLE — the tracker did not answer, or was not "
                          "asked. This is NOT 'nobody has commented': conclude nothing about "
                          "whether anyone has looked at this ticket, and say you could not see the "
                          "history if it bears on the question.)")
    return "\n\n".join(blocks)


def board_index(project) -> dict[str, str] | None:
    """The BOARD column of every issue, keyed by ref: `{"416": "Needs Action"}`.

    The board is the HUMAN's authoritative view of state and priority — more trustworthy than raw
    Temporal, which goes stale.

    ONE PAGINATED QUERY, not one request per card. This runs on every operator question, and it
    used to shell out to `gh project item-list`, which the CLI implements as a request PER CARD:
    303 GraphQL points on a 256-card board, measured 2026-07-28. Three separate doors read this
    board — the poller, the product role and this one — and this was the third, found by the cost
    guard rather than by looking.

    `None` = COULD NOT READ, `{}` = this project has no board (a supported shape) or the board is
    genuinely empty. `BoardAdapter.columns()` draws that line and its own docstring names the three
    bugs that came from collapsing it; this function then collapsed it again, one layer up, and
    said in a comment that *"the caller renders 'board unknown'"* — which the caller did not do,
    because it was handed `{}` and had nothing left to tell it apart from an empty board."""
    from beeverforge.adapters.board import build_board

    # THE BOARD IS A TRACKER OBJECT, so it takes the TRACKER's credential — this read the forge's,
    # which happened to work only while one vendor filled both axes. On an Azure Boards + GitHub
    # Repos deployment (the split ADR-0001 exists to allow) it sends a github.com token to
    # dev.azure.com and reads a 401 that looks like a revoked credential.
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    try:
        board = build_board(project,
                            token=tracker_token_for(project)
                            or deployment_tracker_token(project) or None)
    except ValueError as exc:
        # A registry row naming a board nobody implements is unreadable, not absent.
        log.warning("board misconfigured for %s: %s", getattr(project, "name", "?"), exc)
        return None
    if board is None:
        return {}  # no board configured — a supported deployment shape, not a failure
    columns = board.columns()
    if columns is None:
        log.warning("could not read the board for %s — every job will say so rather than "
                    "silently losing its column", getattr(project, "name", "?"))
        return None
    return {str(n): col for n, col in columns.items() if col}


#: At most this many jobs are asked what their review and gates found. Each is one query RPC, and
#: a CLOSED workflow answers it by replaying its history on a worker — real cost, per question.
#: Bounded here, and `_verdicts` LOGS when the bound bites, because a cap nobody can see reads as
#: "we looked at everything" (`the-dropped-findings-hide-blockers`).
_VERDICT_READ_CAP = 8


def _worth_a_verdict(job: dict) -> int:
    """How much this job's own verdict changes what somebody does — higher is asked first.

    The ordering IS the cap's policy: a floor with twenty jobs spends its eight reads on the ones
    a person is deciding about, not on the twenty-first thing that merged last week."""
    kind = (job.get("action") or {}).get("kind") if isinstance(job.get("action"), dict) else None
    if kind == _MERGE_WAIT_KIND:
        return 3  # somebody is deciding whether to land this RIGHT NOW
    if parked(job):
        return 2  # it stopped, and the gates are usually why
    if (job.get("state") or "") in ("pr_open", "merged"):
        return 1
    return 0


async def _verdicts(client, jobs: list[dict]) -> dict[str, dict]:
    """`ref → verdict` for the jobs worth asking — `{}` for one that measured nothing, and the
    ref ABSENT when it was not asked at all (#121).

    A FAILED READ IS ITS OWN ANSWER and the caller renders it as UNREADABLE. This module's whole
    posture is that a provider that did not answer must never look like a provider that said "no":
    the ticket read pays for that lesson, the board read pays for it, and a verdict is the one
    somebody will act on hardest — telling a person the review found nothing when the query simply
    failed is how a rejected pull request gets merged on our own advice.
    """
    from beeverforge.runtime.temporal.view import review_verdicts

    ranked = sorted(((_worth_a_verdict(j), i, j) for i, j in enumerate(jobs)),
                    key=lambda t: (-t[0], t[1]))
    wanted = [j for score, _i, j in ranked if score > 0][:_VERDICT_READ_CAP]
    dropped = len([1 for score, _i, _j in ranked if score > 0]) - len(wanted)
    if dropped:
        log.info("%d job(s) past the verdict-read cap of %d were not asked what their review "
                 "found — the answer is thinner for them", dropped, _VERDICT_READ_CAP)

    # THE READ IS THE ENGINE MODULE'S, AND IT IS BOUNDED THERE. This asked each workflow itself,
    # raw, so a job whose worker was gone held the question for the SDK's own 30 s (measured
    # 2026-09-19: 29.0 s for four such jobs) — ten times the deadline every other engine read on
    # this path keeps, on a loop that has none of its own (#147), with one of `_ANSWER_SEM`'s two
    # slots held meanwhile. `review_verdicts` asks them together inside ONE read deadline and
    # answers `None` for a job that did not say, so the jobs that did answer keep their verdicts.
    wanted = [j for j in wanted if j.get("workflow_id")]
    read = await review_verdicts(client, wanted)
    out: dict[str, dict] = {}
    for job in wanted:
        ref = str(job.get("issue") or "").strip()
        if not ref:
            continue
        got = read.get(str(job["workflow_id"]))
        # `None` travels as the UNREADABLE marker; the caller turns it into a job field, because
        # a dict cannot hold both "asked and empty" and "could not ask" under one key.
        out[ref] = got if got is not None else {"__unread__": True}
    return out


def jobs_about(project, jobs: list[dict], card: str) -> list[dict]:
    """The jobs of `card` and of the cards it waits for, out of `jobs`: what an answer about one
    card is told of the factory. The card's waits are read from the tracker; a read that fails
    leaves the card's own job alone, said in the log, and never every job."""
    from beeverforge.contracts.refs import canonical_ref

    wanted = {canonical_ref(card)}
    try:
        from beeverforge.runtime.waits import waits_of

        wanted |= {canonical_ref(w) for w in waits_of(tracker_for(project).get_ticket(f"#{card}"))}
    except Exception as exc:  # noqa: BLE001 — the card's own job is still said
        log.info("the waits of #%s could not be read for an answer about it (%s)", card,
                 str(exc)[:120])
    return [j for j in jobs if canonical_ref(str(j.get("issue") or "")) in wanted]


def gather_jobs(project) -> list[dict]:
    """This project's live jobs, each ENRICHED with what a human sees: the ticket's real state and
    title from the TRACKER, its BOARD column, and what the factory's own review and gates found.

    Reuses `temporal/view.list_jobs`, the same read the panel does. Returns `[]` when Temporal is
    unreachable; a caller that must not present an empty floor as a quiet one asks `jobs_read`."""
    return jobs_read(project) or []


def jobs_read(project) -> list[dict] | None:
    """`gather_jobs`, with None when the engine could not be asked: `[]` is a floor with no job."""
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def _run() -> tuple[list[dict], dict[str, dict]]:
        from beeverforge.runtime.temporal.connection import namespace
        from beeverforge.runtime.temporal.view import connect, list_jobs

        client = await connect()
        rows = await list_jobs(client, namespace(), limit=50)
        mine = [r for r in rows if r.get("project") == project.name]
        # ONE CONNECTION FOR BOTH READS. The verdict query needs the same client the listing used,
        # so it happens here rather than in a second `asyncio.run` that would re-resolve the
        # engine's address and re-authenticate once per question.
        try:
            return mine, await _verdicts(client, mine)
        except Exception as exc:  # noqa: BLE001 — the listing is worth having without the verdicts
            log.warning("could not read what the reviews found for %s (%s) — the jobs answer "
                        "without them", getattr(project, "name", "?"), exc)
            return mine, {}

    # …AND ONE CONNECTION FOR EVERY QUESTION (#147). This was `asyncio.run(_run())`: a loop per
    # question, and `connect()` pools its client by the loop that made it, so a client per
    # question — which nothing can close. Measured on a dev server, the worker's connections to
    # the engine after each of six questions: 1, 2, 3, 4, 5, 6. On the process's one standing
    # loop the pool's key is the same every time: 1, 1, 1, 1, 1, 1.
    try:
        jobs, verdicts = from_a_thread(_run)
    except Exception as exc:  # noqa: BLE001 — a Temporal hiccup must not sink the answer
        log.warning("could not read job state for %s: %s", getattr(project, "name", "?"), exc)
        return None

    # A JOB AT A MERGE THAT HAPPENED IS A MERGED CARD (`card_state.read_now`): the reading the
    # product owner role and the board are handed
    from beeverforge.runtime import card_state

    jobs = card_state.read_now(project, jobs)

    # THE TWO READS ARE INSIDE A GUARD AND THE TEMPORAL READ IS ITS OWN. `answer()` calls this
    # OUTSIDE the try that catches agent trouble, so anything escaping here answers a person's
    # question with a traceback. Each read below already degrades on its own; this is the net that
    # keeps the module's headline promise true by construction rather than by the sum of three
    # other functions continuing to behave.
    #
    # AND THE NET ITSELF USED TO OPEN A HOLE, WHICH IS WHY THE MARKING LOOP IS OUTSIDE IT. The loop
    # lived inside this try, so anything escaping either read skipped it — and every job then
    # rendered with no `ticket:` and no `board:` segment at all, which is precisely the absence this
    # module was rewritten to stop producing, restored one layer above the two functions that were
    # carefully taught not to produce it. Reachable rather than theoretical: `board_index` converts
    # only ValueError, deliberately, so a `build_board` that raises anything else (a credential
    # provider, a client constructor) landed exactly there — the tech-lead answering from a hole,
    # confidently, with the only evidence in a log line no model reads.
    #
    # So the two reads are SEEDED with this module's own words for "could not read" — `{}` from
    # `ticket_index`, `None` from `board_index` — and the loop runs unconditionally, which turns
    # both into an UNREADABLE line. It touches no IO and reads only the dicts above, so putting it
    # outside the guard costs nothing it was protecting.
    refs = [str(j.get("issue")).strip() for j in jobs if j.get("issue")]
    index: dict[str, dict] = {}
    board: dict[str, str] | None = None
    threads: dict[str, list[TicketComment] | None] = {}
    try:
        tracker = tracker_for(project)
        # ORDER MATTERS TO THE FAILURE, not just to the reads: `index` is already bound when the
        # board read runs, so a board that explodes costs the COLUMN and not the ticket states that
        # were read successfully a line earlier. The comment read comes last for the same reason
        # and one more: it is the most expensive of the three per line of answer it buys, so it is
        # the one that should be paying for itself rather than costing the other two.
        #
        # THE SAME TRACKER OBJECT, built once above and handed to both reads. Constructing a second
        # one re-resolves the credential and, on a GitHub App deployment, mints a fresh
        # installation token — per answer, for nothing.
        index = ticket_index(project, refs, tracker=tracker)
        board = board_index(project)
        threads = comments_for(project, jobs, tracker=tracker)
    except Exception as exc:  # noqa: BLE001 — un-enriched jobs beat no answer at all
        log.warning("could not enrich %s's jobs with tracker/board state (%s) — answering from "
                    "Temporal alone, with every job marked UNREADABLE rather than rendered as a "
                    "job that has no ticket and no column", getattr(project, "name", "?"), exc)
    for j in jobs:
        num = str(j.get("issue") or "").strip()
        meta = index.get(num)
        if meta and meta["state"]:
            j["ticket_state"] = meta["state"]
        elif num:
            # NOT "open". The snapshot prints this; see `state_snapshot`.
            #
            # A TICKET THAT CAME BACK WITHOUT A STATE LANDS HERE TOO. `Ticket.state` is
            # `str | None` and the contract says None means the provider was not asked — the
            # three trackers that exist all fill it, so `if meta:` alone would have been right
            # today and silently wrong for the fourth. Written this way because the field's own
            # docstring records what the last version of this mistake cost: a `getattr(ticket,
            # "state", "open")` that answered "open" for ever.
            j["ticket_unread"] = True
        if meta and meta["title"]:
            j["title"] = meta["title"]
        if board is None:
            j["board_unread"] = True
        elif num in board:
            j["board"] = board[num]
        # ONLY A LIST IS CARRIED FORWARD. `None` (refused, or past the cap) and a ref that was
        # never asked about are both left ABSENT, and `comment_digest` renders absence on a parked
        # job as UNREADABLE — so the failure mode of this line is "the model is told we did not
        # look", never "the model is shown a quiet ticket". `[]` is a list and does travel: it is
        # the tracker saying nobody has commented, which is a fact worth having.
        thread = threads.get(num)
        if isinstance(thread, list):
            j["comments"] = thread
        # THREE ANSWERS AGAIN — asked and told, asked and could not read, never asked. Only the
        # first two produce a line; a job nobody asked about says nothing, which is honest.
        got = verdicts.get(num)
        if got is not None:
            if got.get("__unread__"):
                j["verdict_unread"] = True
            elif got:
                j["verdict"] = got
    # THE REQUESTER'S ACCEPTANCE AT EACH GATE A PERSON IS ASKED (#448 slice 3), from the platform's
    # own store — the same read the floor and the inbox make (`accept.at_the_gates`), which never
    # raises: an unread store is a gate shown as it was, and the reader logs why
    from beeverforge.product.accept import at_the_gates

    for j, said in zip(jobs, at_the_gates(jobs), strict=True):
        if said:
            j["accepted"] = said
    _attach_diffs(project, jobs)
    return jobs


#: How much of a pull request's own changes travels. A large diff dwarfs every other fact in the
#: pack — and this is the one read that is bounded by somebody else's habits, not ours.
_DIFF_CHARS = 60000


def _attach_diffs(project, jobs: list[dict]) -> None:
    """The changes of every job sitting at a HUMAN merge gate (#171).

    AT THE GATE ONLY, because that is the question this is for: "can I merge this?" asked about a
    change the tech-lead has never seen. Fetching for every job would be one provider call per job
    per question, on a credential this deployment has exhausted before.

    THREE ANSWERS AGAIN, like every read in this module. `None` from the port is "I could not
    look"; `""` is "there is nothing there"; a string is the change. They are recorded separately
    because a reader resolves a missing diff and an empty one the same way, and one of those two
    readings is a claim about somebody's pull request made from a read that failed.
    """
    at_the_gate = [j for j in (jobs or [])
                   if (j.get("action") or {}).get("kind") == _MERGE_WAIT_KIND
                   and (j.get("action") or {}).get("pr_url")]
    if not at_the_gate:
        return
    try:
        from beeverforge.adapters.forge.registry import build_forge
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        # THE FORGE AXIS'S OWN CREDENTIAL, exactly as `tracker_for` does one function up — and
        # this line is here because the first version omitted it and every read on the pilot came
        # back None. The option type was doing its job (it said "could not look" rather than
        # claiming an empty diff), which is the only reason the mistake was visible at all: a
        # collapsed answer would have reported every pull request as changing nothing.
        forge = build_forge(project,
                            token=forge_token_for(project)
                            or deployment_forge_token(project) or None)
    except Exception as exc:  # noqa: BLE001 — no forge is a poorer answer, never a failed one
        log.warning("no forge to read pull requests with for %s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        for job in at_the_gate:
            job["diff_unread"] = True
        return
    for job in at_the_gate:
        pr_url = str((job.get("action") or {}).get("pr_url") or "")
        try:
            got = forge.pr_diff(pr=pr_url, max_chars=_DIFF_CHARS)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read the diff of %s (%s)", pr_url, str(exc)[:160])
            got = None
        if got is None:
            job["diff_unread"] = True
        else:
            job["diff"] = got


#: The `user:secret@` half of an authenticated HTTPS URL. Same expression the forge adapters and
#: the knowledge pipeline already carry, and it is here for the reason THEY have it: the credential
#: in a clone URL is not always one this module chose. `clone_url_for` lets the ADAPTER's own token
#: win over the caller's — deliberately, because every call site hands the forge axis a GitHub
#: credential and the Azure row refuses it — so the string that comes back may carry a secret this
#: function has never seen and could not pass to `scrubbed()`.
_URL_CREDENTIAL = re.compile(r"(https://)[^@/\s]+@")
#: The most of a failed clone's sentence the log keeps (#733): git names the path or the URL
#: before its reason, and 120 characters cut the reason off.
_CLONE_FAILURE_MOST = 800


def clone_repo(project) -> tuple[Path, bool]:
    """Shallow-clone the project repo into a fresh tmp dir so the agent can Read/Grep/Glob real
    code when the question needs it. Best-effort: returns `(tmp_dir, cloned?)` — on any failure
    `cloned` is False and the agent reasons from the state snapshot alone, never crashing.

    THE URL COMES FROM THE FORGE REGISTRY, not from this file. It used to be an f-string ending in
    `@github.com/<repo>.git`, which on an Azure Repos project is a 404 for a repository that exists
    — and 404 sends whoever reads the log looking for a permissions problem. Azure DevOps also
    nests one level deeper (`/{project}/_git/`), so there is no host swap that would have fixed it:
    the shape of a clone URL is knowledge only the adapter has."""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.techlead.diagnosis import _clone
    from beeverforge.util.causes import scrubbed

    tmp = Path(tempfile.mkdtemp(prefix="beeverforge-techlead-"))
    repo = repo_of(project)
    if not repo:
        return tmp, False
    # PER PROJECT: one deployment hosts N projects and they no longer share a forge, so the
    # process-wide `forge_token()` handed an Azure project the deployment's GitHub PAT.
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    try:
        # RESOLVING THE URL IS ITSELF FALLIBLE, and inside the guard for that reason: the registry
        # RAISES on a forge kind it does not know, correctly, and a tech-lead that answered a
        # question with that ValueError would have traded a thin answer for no answer.
        url = clone_url_for(project, repo, token=token)
        # ONE CLONE FOR BOTH OF THE TECH LEAD'S DOORS (#733): served by the owner where the
        # repository is a person's, and git's own words when it fails
        _clone(url, tmp)
        # SCRUB THE CREDENTIAL: the clone URL (with the token) is persisted in .git/config, and
        # the read-only chat agent CAN read that file — a prompt-injected question could exfiltrate
        # a live token into whatever channel asked. The checkout never pushes or fetches again, so
        # rewrite the remote to the tokenless URL. Derived from the URL we actually used rather
        # than rebuilt: asking the registry for a second, token-free URL would not give one — the
        # Azure row mints its credential from a provider, so `token=None` still comes back signed.
        subprocess.run(gitpin.argv(["-C", str(tmp), "remote", "set-url", "--", "origin",
                                    _URL_CREDENTIAL.sub(r"\1", url)]),
                       capture_output=True, timeout=15)
        return tmp, True
    except Exception as exc:  # noqa: BLE001 — degrade to reasoning without the checkout
        # REDACT, THEN TRUNCATE. A CalledProcessError embeds the whole tokened clone URL and the
        # secret sits well inside the first 120 characters. The regex goes first because it catches
        # a credential the adapter minted and we never held; `scrubbed` then also covers the one we
        # passed, in case a provider spells its URL in some shape the pattern misses.
        log.warning("could not clone %s for %s: %s", repo, getattr(project, "name", "?"),
                    scrubbed(_URL_CREDENTIAL.sub(r"\1***@", gitpin.without_pin(str(exc))), token,
                             limit=_CLONE_FAILURE_MOST))
        return tmp, False
