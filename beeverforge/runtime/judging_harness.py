"""The harness the JUDGING passes run on: the worker's own CLI, asked before a card needs it (#247).

TWO COPIES OF ONE CLI. A job's passes run the copy its box is given, and `box prove` asks that one
(the `harness answer` station). The passes that JUDGE — the pre-flight's sizer, the tech lead's
diagnosis and chat, the product role, the judge of the product's cards — run on the worker itself,
in a host worktree (`judging_worktree`), on the copy its `PATH` names. The two are upgraded apart.
Measured 2026-10-23: the toolbox's copy had been upgraded and the worker's was still 2.1.219, which
refuses the project's model (`API Error: 400 Claude Code 2.1.219 does not support this model`). The
proof passed, and 23 of 23 cards went unsized.

SO THAT COPY IS ASKED TOO, THE WAY THOSE PASSES RUN IT: the same sandbox, the same adapter built for
the same role, its version, and one word on the model the role runs. Two callers, one answer:

  - `box prove`, before any card: the `judging harness` station;
  - the pre-flight, when a sizing failed: a harness that cannot run fails every card, and one that
    answers here failed on THAT card (the turn cap, a prompt too large), which is no impediment.
"""

from __future__ import annotations

import logging
import shlex
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("beeverforge.judging_harness")

#: The role whose harness sizes a card (`rehearsal.ask` → `build_techlead`).
SIZER = "techlead"

#: How long `--version` gets. It opens no connection; a CLI that does not print it in this long is
#: one whose question below will say more.
VERSION_SECONDS = 15


@dataclass(frozen=True)
class Answer:
    """What the worker's own harness said when it was asked, for the roles that judge on it."""

    roles: tuple[str, ...]
    #: the harness, the path this worker runs it from and its version, as far as they could be read
    where: str
    answered: bool
    #: the word it answered, or why it did not, in its own words
    detail: str
    #: `auth`, `rate_limit` or "" — `box_prove.what_one_answer_means`
    cause: str = ""


def roles_on_this_worker(project) -> list[tuple[str, ...]]:
    """The roles that judge on this worker, grouped by the harness and the model they run: one
    question answers for every role of a group. The product role, and what sums up its
    conversations (which runs as the reviewer, `product/cards.py::JUDGE_ROLE`), only where the
    project has a product."""
    from beeverforge.adapters.agent.registry import harness_kind, model_for

    judging = [SIZER]
    if getattr(project, "product", None) is not None:
        judging += ["product", "reviewer"]
    groups: dict[tuple[str, str | None], list[str]] = {}
    for role in judging:
        groups.setdefault((harness_kind(project, role), model_for(project, role)), []).append(role)
    return [tuple(roles) for roles in groups.values()]


def ask(project, roles: tuple[str, ...] = (SIZER,)) -> Answer:
    """Ask the harness of `roles` (one group of `roles_on_this_worker`) for its version and one
    word. NEVER RAISES: a harness that cannot be built or started is the answer, not a crash of the
    proof or of the pre-flight that asked."""
    where = "the worker's harness"
    try:
        from beeverforge.adapters.agent.registry import build_asker, harness_binary, harness_kind
        from beeverforge.adapters.sandbox.base import Workspace
        from beeverforge.adapters.sandbox.registry import judging_worktree
        from beeverforge.box_prove import (
            _ONE_WORD,
            ONE_WORD_SECONDS,
            _OneQuestionBox,
            what_one_answer_means,
        )
        from beeverforge.observability.job_record import record_one_pass

        kind = harness_kind(project, roles[0])
        # AN EMPTY ROOM: the question is about the harness, and a checkout's own settings file
        # would answer for the repository instead
        with tempfile.TemporaryDirectory(prefix="beeverforge-judging-") as room:
            box = judging_worktree(project, root=Path(room))
            workspace = Workspace(path=Path(room), branch="", base_branch="")
            where = _where(box, workspace, kind, box.harness_path(harness_binary(kind)))
            walled = _OneQuestionBox(box, ONE_WORD_SECONDS)
            got = build_asker(project, role=roles[0]).ask(
                sandbox=walled, workspace=workspace, prompt=_ONE_WORD, phase="prove")
        # WHERE THE PROOF'S OTHER QUESTION IS RECORDED: no call to a model leaves unseen
        record_one_pass(project=project.name, ticket=f"prove:{project.name}", role="prove",
                        result=got)
        if walled.stopped and not got.ok:
            return Answer(roles, where, False,
                          f"it did not answer within {ONE_WORD_SECONDS}s and was stopped")
        return Answer(roles, where, *what_one_answer_means(got))
    except Exception as exc:  # noqa: BLE001 — see the docstring: the failure is what was asked for
        log.warning("the judging harness of %s could not be asked (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return Answer(roles, where, False, str(exc)[:300] or type(exc).__name__)


def _where(box, workspace, kind: str, binary: str) -> str:
    """`claude_code at /usr/local/bin/claude (2.1.219 (Claude Code))`.

    READ THROUGH THE BOX THE PASS RUNS IN, never from this process's own `PATH`: the command below
    resolves the name as the pass's command line does, so the path named is the one that ran."""
    name = shlex.quote(binary)
    _rc, out = box.run(workspace=workspace, command=f"command -v {name} && {name} --version",
                       timeout=VERSION_SECONDS)
    said = [line.strip()[:120] for line in (out or "").splitlines() if line.strip()]
    if not said:
        return f"{kind}: no `{binary}` on this worker's PATH"
    return f"{kind} at {said[0]}" + (f" ({said[1]})" if len(said) > 1 else "")
