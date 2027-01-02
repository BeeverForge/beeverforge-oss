"""`beeverforge box prove` — the box is proven before any agent runs (ADR-0037 D3).

The product owner asked whether there should be a per-client box pre-configuration before pulling
from TO-DO. There should be something stronger: **configuration is a declaration, a proof is a
fact.**

The box must satisfy the CLIENT's stack and the FRAMEWORK's harness at once, and it was the only
part of onboarding with no step of its own — it first appeared at the first ticket, which is the
worst moment to find it wrong, because by then an agent is running and money is being spent inside
an environment that cannot work.

WHAT A PROOF IS. Resolve the image's tag to a digest; check the image contract item by item; check
that the toolbox can even execute in that image; run the client's own `setup:` and then `validate:`
against untouched `main`; check the harness endpoint is reachable through whatever network the box
has. Green means *your tests passed inside the factory* — and it costs **no agent work**: nothing
here asks an agent to do anything. The one model call it makes is a one-word smoke (`_ONE_WORD`)
inside the box, on every box kind, to show the harness accepts the credential it has there (#740);
the same word is asked of the worker's own copy, which the judging passes run (#247).

ORDER MATTERS AND STOPPING MATTERS. An unpullable image would make the next six checks fail for the
same reason and report it six different ways; a `setup:` that fails makes `validate:` a second,
misleading error stacked on the real one. So the sequence stops at the first fault whose successors
depend on it, and every finding carries its own remedy — `doctor`'s standing bar: one cause, one
actionable line.

THE VARIANT CHECK IS THE ONE THAT PAYS FOR THE FEATURE. Measured on the shipped binary: `ldd
claude.exe` gives `ld-linux-<arch>.so.1`, i.e. glibc. An Alpine or musl-based client image cannot
execute it, and the failure is the dynamic loader's *no such file or directory* — which names the
wrong thing and sends somebody hunting a file that is sitting in front of them. Catching it here
turns an afternoon into a sentence.

PROBES ARE INJECTED, exactly as in `doctor.py`, so every branch is reachable in a test without
Docker, a network or a client repository. A prover that could only be exercised against a healthy
box is a prover nobody can show reports illness.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
import subprocess
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field, fields, replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from beeverforge import gitowner, namespace
from beeverforge.adapters.sandbox import box_ca
from beeverforge.adapters.sandbox.box_ca import TRUST_VARS
from beeverforge.adapters.sandbox.setup_credential import StillHeld, lent
from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.adapters.sandbox.timeouts import TIMEOUT_MARKER, timed_out
from beeverforge.contracts.manifest import Timeouts
from beeverforge.credentials import CredentialUnavailable
from beeverforge.locks import Lock, Waited, lock_for
from beeverforge.observability.job_record import record_one_pass
from beeverforge.orchestrator.validation import advisory_gates, gate_commands, gate_timeout
from beeverforge.project_options import BOX_PRIVILEGES, what_gives_the_privileges_back

if TYPE_CHECKING:
    from beeverforge.adapters.agent.base import DocumentFit
    from beeverforge.onboarding.dotnet_sdk import Wants
    from beeverforge.runtime.judging_harness import Answer

log = logging.getLogger("beeverforge.box_prove")

#: Where proofs are kept. Beside the registry, because a proof is deployment state with exactly the
#: same lifetime: it outlives the image and belongs to the installation, not to the client's repo.
#: The service's own directory — right for a worker in a container or on a server somebody
#: administers, and the value `PROOF_DIR` carries unless a deployment says otherwise.
_SERVICE_PROOFS = Path("/var/lib/beeverforge/proofs")

#: THE SMALLEST QUESTION A HARNESS CAN BE ASKED. It buys one fact — that the thing which will
#: write this project's code can log in and reply — for the cost of a few tokens, so a proof can
#: hold a pickup that would otherwise pay for a whole pass and die on the login line.
_ONE_WORD = ("Reply with the single word READY and nothing else. Do not read any file, "
             "run any command or use any tool.")

#: HOW LONG THE ONE QUESTION GETS, on every box kind and through every harness (#740). One word
#: with no tool call answers in seconds. Until this existed the question had the wall of a coding
#: pass: every adapter runs its CLI under `AGENT_TIMEOUT`, four hours, whatever the phase, and
#: `ask` takes no limit (measured 2026-12-02 on the four shipped adapters, `timeout=14400`). So a
#: harness that hung held the proof, and the proof's lock, for four hours. A hang is the shape a
#: trust-store fault takes: the harness does not exit on an empty extra-CA file, it sits there
#: (#122; `agent_answer.SMOKE_SECONDS` is the same number for the same reason), and the station
#: that reads that file runs after this one.
ONE_WORD_SECONDS = 120

#: How many of the harness's own lines a failed answer carries when its summary holds none.
_OWN_LINES = 6


class _OneQuestionBox:
    """The proof's box as the harness sees it for the one question: the same box, with every
    command it runs there stopped at `seconds`.

    THE WALL IS PUT WHERE THE COMMAND MEETS THE BOX, because that is the one place every harness
    passes through. An adapter hands `sandbox.run` its own `timeout=` and `ask` has no parameter
    for one, so a limit set in the four shipped adapters would leave an add-on's harness on four
    hours. Everything else is the box's own, by delegation: the workspace, the path it gives the
    harness, the channel it stages a prompt through. `min`, so a command the adapter already gave
    less keeps what it had (codex reads its last message back under 60s).

    `stopped` says whether a command was stopped at the wall, read from the box's own marker
    (`timeouts.timed_out`). The caller needs it to say how long the question waited: an adapter's
    sentence for a wall names the coding pass's hours (`wall_result`), which this question was
    never given."""

    def __init__(self, box, seconds: int) -> None:
        self._box, self._seconds, self.stopped = box, seconds, False

    def __getattr__(self, name: str):
        return getattr(self._box, name)

    def run(self, *, workspace, command: str, timeout: int, **more) -> tuple[int, str]:
        from beeverforge.adapters.sandbox.timeouts import timed_out

        rc, out = self._box.run(workspace=workspace, command=command,
                                timeout=min(timeout, self._seconds), **more)
        self.stopped = self.stopped or timed_out(rc, out)
        return rc, out


def _with_its_own_words(detail: str, raw: str | None) -> str:
    """`detail`, then what the harness printed outside its event stream when `detail` lacks it.

    AN ADAPTER'S SUMMARY IS NOT ALWAYS WHAT THE HARNESS SAID (#740). When the CLI exits before it
    writes a result event, the Claude adapter still reads the cause from the lines that are not
    events (`_pause_from`), and its summary describes the stream: "no result event in agent
    output. What the stream shows: no harness events were read". Measured 2026-12-02 through that
    adapter, with the two lines of #740 as plain output and exit 1: the proof failed for `auth`
    and quoted neither line. The lines that are not events are the CLI's own (`prose_only`), so
    the last few are added, each once and cut at 300 characters."""
    from beeverforge.adapters.agent.base import prose_only

    said = [line.strip()[:300] for line in prose_only(raw or "").splitlines()]
    said = [line for line in said if line and line not in detail]
    if len(said) > _OWN_LINES:
        said = [f"[... {len(said) - _OWN_LINES} earlier lines of its own are not shown]",
                *said[-_OWN_LINES:]]
    return "\n".join([detail, *said]).strip()


def what_one_answer_means(got) -> tuple[bool, str, str]:
    """One `AgentRunResult` from the proof's question, as `(answered, detail, cause)`.

    A MODULE-LEVEL FUNCTION AND NOT A BRANCH INSIDE THE CLOSURE, because two mutations proved the
    closure unreachable: every test injects a `harness_answers` double, so a cut in the mapping
    between `pause_reason` and the finding's sentence changed nothing any guard could see (review
    of #109, measured by running the plan). The mapping is the interesting half — it decides
    whether a proof is refused or merely un-taken — so it is a function with its own name.

    `cause` is "auth" only when the adapter says the credential is the problem: that is the one
    case where the next card really would die on the same line. "rate_limit" carries the window
    it lifts in when the harness reported one, because a remedy that says WHEN is a remedy
    somebody can follow. Everything else is the vendor or the network, named as such.

    A failed answer carries the harness's own words, also when the adapter's summary holds none of
    them (`_with_its_own_words`)."""
    detail = (got.summary or got.raw_output or "").strip()
    if got.ok:
        first = detail.splitlines()[0].strip() if detail else ""
        return True, first[:120], ""
    detail = _with_its_own_words(detail, got.raw_output)
    reason = got.pause_reason or ""
    if reason == "auth":
        return False, f"not signed in — {detail}", "auth"
    if reason == "rate_limit":
        when = f" (resets {got.retry_at})" if got.retry_at else ""
        return False, f"the harness is rate limited{when} — {detail}", "rate_limit"
    return False, detail or "no output", ""


#: The role this one pass is recorded under, so the cost dashboard can group it — the same shape
#: `onboarding/spend.py` gives the backfill's passes.
_PROVE_ROLE = "prove"


def _proof_dir() -> Path:
    """Where this deployment records its proofs.

    `/var/lib/beeverforge/proofs` is a SERVICE'S directory — right for a worker in a container or
    on a server somebody administers, and unwritable for a person who installed this platform on
    their own laptop (measured 2026-09-10: `box prove` produced a real proof and could not record
    it, so the very next pickup was held with "the box has never been proven"). Where the worker
    IS somebody's machine, the proofs live beside their registry and their board, under the
    directory this platform already keeps their things in. An explicit `BEEVERFORGE_PROOFS` wins
    over both: an explicit path is never second-guessed.
    """
    named = (os.environ.get("BEEVERFORGE_PROOFS") or "").strip()
    if named:
        return Path(named)
    # A REASSIGNED `PROOF_DIR` IS AN EXPLICIT PATH TOO. Tests and embedders point the module
    # constant at a temporary directory, and that is the same statement as the variable: somebody
    # said where. Only the untouched default gets the runtime's answer.
    if PROOF_DIR != _SERVICE_PROOFS:
        return PROOF_DIR
    from beeverforge import own_work

    if own_work.declared():
        from beeverforge import namespace

        return namespace.operator_path("proofs")
    return _SERVICE_PROOFS


#: KEPT AS A NAME because callers import it, and RESOLVED AT CALL TIME because a deployment's
#: answer depends on an environment this module must not read at import (the house has paid for
#: import-time side effects before). Every reader below asks `_proof_dir()`.
PROOF_DIR = Path(os.environ.get("BEEVERFORGE_PROOFS") or "/var/lib/beeverforge/proofs")


def _prove_slug(key: str) -> str:
    """The part of a proof's branch and lock file that is this key's and no other's.

    A REF CANNOT SPELL EVERY KEY: registry names are free text (`"acme web"`, `"ação"`), so the
    readable part keeps only what `git check-ref-format --branch` accepts. THE HASH IS WHAT KEEPS
    THEM APART: `"acme web"`, `"acme/web"` and `"acme-web"` slug alike, and a slug alone would put
    three projects back on one branch — the shared tree #745 measured (`A tree alive: False`).
    """
    readable = re.sub(r"[^A-Za-z0-9._-]+", "-", key).strip("-.").lower()
    # `..` is the one sequence of kept characters a ref refuses
    readable = re.sub(r"\.{2,}", ".", readable)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"{readable}-{digest}" if readable else digest


def proof_lock_path(key: str) -> Path:
    """The lock path that says a proof of `key` is running (through the lock port; the shared kind
    keys it across hosts).

    IN THE PROOFS DIRECTORY because that is the one directory the CLI and the worker must already
    share for the gate to read a proof at all, so a lock there is one inode for both processes. IN
    A SUBDIRECTORY because the readers that list proofs glob `*.json` at its top level."""
    return _proof_dir() / "locks" / f"{_prove_slug(key)}.lock"


class ProveBusy(RuntimeError):
    """A proof of `key` is already running on this machine, so this one was refused untouched.

    Every proof of one key asks its box for the same branch, tree and container name; a second one
    running beside it would remove the first one's box. `sentence` is what a door says."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.sentence = (f"a proof of {key} is already running on this machine "
                         f"(box prove, box answer or onboarding): run this again when it ends")
        super().__init__(self.sentence)


def _hold_the_proof_of(key: str) -> Lock | None:
    """Take the lock that says a proof of `key` is running here, or refuse with `ProveBusy`.

    `timeout=0`: a second proof is refused, never queued — the issue asks for a refusal, and a
    queued proof would hold its door open for as long as the first one runs. `None` when the lock
    file cannot be created (an unwritable proofs directory): the proof then runs unlocked, which
    is what every proof did before the lock existed, and the warning names the path."""
    lock = lock_for(proof_lock_path(key), key=f"box-proof:{key}")
    try:
        lock.acquire(timeout=0)
    except Waited:  # before OSError: `Waited` is a `TimeoutError`, so an `OSError` too
        raise ProveBusy(key) from None
    except OSError as exc:
        log.warning("the proof of %s runs without its lock, so a second proof of it at the same "
                    "time is not refused: %s could not be opened (%s)", key, lock.path, exc)
        return None
    return lock


def _let_go(lock: Lock | None) -> None:
    if lock is not None:
        lock.release()


@dataclass
class Finding:
    check: str
    ok: bool
    message: str
    #: Required whenever `ok` is False. A finding with no remedy is a symptom handed to the one
    #: person who does not yet know the system.
    remedy: str = ""
    #: A gate the PROJECT declared advisory. Not-ok and not a failure: recorded, rendered and
    #: reported, and deliberately unable to hold a pickup. See `Proof.failures`.
    advisory: bool = False
    #: `message` without the commands' output: one line per command that failed, saying what its
    #: output says first and how often (`_in_brief`). For a place with no room for the output.
    #: Not recorded: it is read while the proof is at hand, and the record keeps `message`.
    brief: str = ""

    @property
    def mark(self) -> str:
        """The three-state label every renderer uses, spelled once.

        Three renderers printed `ok if f.ok else FAIL`, and a fourth state added in one of them
        would have been three states in one place and two in the others — with `warn` rendered as
        `FAIL` on the surface a client actually reads."""
        return "ok" if self.ok else ("warn" if self.advisory else "FAIL")

    def to_dict(self) -> dict:
        return {
            "check": self.check,
            "ok": self.ok,
            "message": self.message,
            "remedy": self.remedy,
            "advisory": self.advisory,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Finding:
        if not isinstance(data, dict):
            return cls(check="unknown", ok=False, message=str(data))
        return cls(
            check=str(data.get("check", "") or ""),
            ok=bool(data.get("ok")),
            message=str(data.get("message", "") or ""),
            remedy=str(data.get("remedy", "") or ""),
            advisory=bool(data.get("advisory", False)),
        )


@dataclass
class Proof:
    """What was proven, and what it was proven AGAINST.

    The three `against` fields are the whole of D5: a proof is a fact about a world that can move,
    so it has to carry enough to notice when it has. A checkbox ages silently; this expires."""

    project: str
    image: str
    ok: bool = False
    digest: str = ""
    toolbox: str = ""
    commands_hash: str = ""
    #: WHAT THE BOX OFFERED THE CLIENT'S COMMANDS — the image's own `/etc/beeverforge-toolchain`
    #: line (python, node, git, gh, uv, the OS). It exists because a compose deployment BUILDS
    #: its image, so the digest above moves on every `--build` even when nothing a client's
    #: `setup:` depends on has changed. Empty = the image does not carry one (a client's own
    #: toolbox image), and then the digest is the only thing there is to compare.
    toolchain: str = ""
    #: THE HARNESS VERSIONS THE PROOF CHECKED: on a box that runs no image, the machine's harness
    #: line (the same fact as `toolchain`); on a box that runs an image, the toolbox's recorded
    #: harness packages (`runtime.toolbox.versions`). A moved harness re-checks only the harness
    #: stations instead of expiring the whole proof (#497). Empty = not recorded (an older proof
    #: or a toolbox with no package versions), and then today's comparison stands.
    harness: str = ""
    #: None means "not recorded" (written before findings were persisted). Distinguishable from []
    #: (proven with zero findings recorded).
    findings: list[Finding] | None = field(default_factory=list)
    at: str = ""
    #: WHY THIS PROOF NO LONGER DESCRIBES THE BOX, said by whoever changed it (#569): the project's
    #: `box.image` was set to another. Empty = nothing says so. A new proof is a new record, so it
    #: clears itself.
    stale: str = ""
    #: THE TESTS THAT ARE RED ON THE BASE, PER GATE, as `file::name` ids, measured at `red_commit`
    #: in the image `red_image` (#1144). The key is `base_red.gate_key` — the gate's name, its
    #: command and the directory it runs from — because a test id is relative to the gate's own
    #: directory: `tests/test_a.py::t` of `pytest` at the root is not the one of `cd services/api
    #: && pytest`, and one merged set would excuse a card for breaking the other's.
    #: None means "not measured" — a proof written before this existed, a run that failed or timed
    #: out, a blocking gate whose failures were not all named. It is NOT the same as {} or a gate
    #: holding [] (measured, and nothing was red), and a gate with no entry is rerun on the base.
    red_gates: dict[str, list[str]] | None = None
    #: The full commit `red_gates` was measured at. Empty exactly when `red_gates` is None.
    red_commit: str = ""
    #: The image identity (`digest`) the set was measured in: a set measured in another image says
    #: nothing about this one, so it is never read for it and never carried across it.
    red_image: str = ""

    def failures(self) -> list[Finding]:
        """What makes this proof not ok — and therefore what holds a pickup.

        ADVISORY FINDINGS ARE NOT IN HERE, AND THAT IS #11's SECOND HALF. `advisory` meant "the
        merge gate never consults it" and nothing else: `box prove` demanded rc==0 from every
        repo-wide gate, `proof.ok` went False, and `gate_reason` held every card on the project. A
        gate the client declared advisory had a decidedly non-advisory effect.

        The station twenty lines below this one already draws exactly this line for per-component
        gates — *"a per-component gate can be legitimately non-green on untouched main … and this
        proof is a PRECONDITION OF PICKUP, so demanding green here would stop a working deployment
        from picking up any work at all"*. An advisory gate is legitimately non-green by the
        project's own declaration. This is that principle, one station up.

        The proof does not IGNORE them: they are in `findings`, they render as `warn`, and
        `advisories()` returns them. Proving is a measurement; holding a pickup is an
        authorisation, and this codebase separates the two everywhere else."""
        return [f for f in (self.findings or []) if not f.ok and not f.advisory]

    def advisories(self) -> list[Finding]:
        """Gates that failed and were declared advisory. Reported, never blocking — a proof that
        hid a red gate would prove less, which is the objection this answers rather than dodges."""
        return [f for f in (self.findings or []) if not f.ok and f.advisory]



@dataclass
class Probes:
    """Everything `prove` needs to know about the world, as callables it can be handed."""

    #: The image's `sha256:` digest, or None when it cannot be pulled at all.
    resolve_digest: Callable[[str], str | None]
    #: `(os, arch, libc)` of the image — what has to EXECUTE the toolbox, which is not the worker.
    image_platform: Callable[[str], tuple[str, str, str]]
    #: The live toolbox's stamp: `{variant, harnesses}`, or `{}` when there is none.
    toolbox_stamp: Callable[[], dict]
    #: `{requirement: what is wrong}` for the image contract. Empty means satisfied.
    contract: Callable[[str], dict]
    #: Run one command inside the box: `(exit_code, output)`.
    run_in_box: Callable[[str], tuple[int, str]]
    #: `(reachable, detail)` for the harness endpoint, FROM INSIDE the box.
    harness_reachable: Callable[[], tuple[bool, str]]
    setup_commands: Callable[[], list[str]]
    validate_commands: Callable[[], dict[str, str]]
    harness_name: Callable[[], str]
    #: The route the configured harness will actually take — Anthropic direct, a client's own
    #: Bedrock account, a gateway fronting Foundry. Defaults to the Anthropic-direct route so an
    #: older `Probes` still builds.
    auth_route: Callable[[], object] = lambda: _default_route()
    #: `{name: value}` for the given names AS SEEN INSIDE THE BOX. Values never leave the box —
    #: only presence is ever read (see `AuthRoute.missing`), and only names are ever printed.
    #:
    #: None means "this Probes cannot see inside the box", which is NOT the same as "the variables
    #: are absent". Defaulting to `{}` would read every route as missing every credential and
    #: refuse pickup for deployments that are configured correctly.
    env_in_box: Callable[[tuple[str, ...]], dict[str, str] | None] = lambda _names: None
    #: The worker's own environment, which is where a provider variable the box withholds is set
    #: (#885). Only names are read from it; a default of nothing says nothing of the worker.
    worker_env: Callable[[], dict[str, str]] = dict
    #: For each trust-store variable SET inside the box, how many certificates the file it names
    #: actually contains: `-1` when the variable names a file that is not there, `None` (the value)
    #: when it could not be counted. `None` (the return) means this Probes cannot look inside.
    #:
    #: COUNTED INSIDE THE BOX AND ONLY THE COUNT COMES OUT, for the same reason `env_in_box`
    #: answers by presence: the value is a path into the client's image and the contents are their
    #: certificates. A name and a number are enough to say what is wrong.
    trust_files: Callable[[], dict[str, int | None] | None] = lambda: None
    #: `(all trusted, message, remedy)` of the deployment's extra root certificates in this box
    #: (`box_ca.said`), or None when the deployment names none or no box was started.
    extra_ca: Callable[[], tuple[bool, str, str] | None] = lambda: None
    #: The same, streaming each line to a callback as it arrives. `None` = this probe set cannot
    #: stream, which is the honest answer for every test double and the reason `prove` falls back
    #: explicitly instead of catching a signature error.
    #:
    #: Both live sandboxes already stream (`worktree.py`/`container.py` take `on_output`, and
    #: `test_the_box_transmits_while_it_runs.py` asserts it) — `box_prove` was simply the one
    #: caller that never passed the callback, so the one command that IS the factory coming alive
    #: was the one command that showed nothing while it ran.
    run_streaming: Callable[[str, Callable[[str], None]], tuple[int, str]] | None = None
    #: EVERY gate that could ever run, `{where it comes from: command}` — the per-component ones
    #: the repo-wide list cannot see (C-35). Defaults to nothing so an older Probes still builds.
    component_gate_commands: Callable[[], dict[str, str]] = dict
    #: Which repo-wide gates the project declared advisory. Defaults to none so an older `Probes`
    #: still builds — and so a caller that does not know about the flag proves exactly what it
    #: proved before rather than silently loosening.
    advisory_gates: Callable[[], frozenset[str]] = frozenset
    #: DOES THE BOX UNDER PROOF RUN THE PROJECT'S IMAGE (ADR-0049 D9)? The container box does, and
    #: everything the three image stations below check is about that image. A worktree box runs no
    #: image at all: proving one would be proving something the job never touches, and the three
    #: stations would fail for a reason the box does not have. True keeps every existing caller —
    #: and every test double — exactly as it was.
    honours_image: bool = True
    #: `(answered, detail, why)` — ONE REAL ANSWER from the harness, asked on every box (on a
    #: box that runs an image, only once its route's variables are present). The variable check
    #: above cannot see a login: it reads which variables exist, and `claude --version` answers
    #: without a session. So on a box that runs no image the proof said `harness auth: ok` while
    #: the harness could not log in, and the first card died at "Not logged in · Please run
    #: /login" with the pass already paid for — measured end to end on 2026-09-11, which is the
    #: exact failure this whole command exists to move earlier. Nor can it see a credential the
    #: harness refuses: in #740 the token arrived in the image's box, harness 2.1.309 rejected it
    #: under an organisation requirement, and the proof said the route was complete.
    #: None = an older Probes; the station is skipped rather than invented.
    #: An inner None = the harness has no read-only primitive to ask with, which is a gap to
    #: report and not a failure to pin on the client.
    #:
    #: `why` IS WHAT KEEPS A VENDOR'S BAD AFTERNOON OUT OF THE GATE (review of #109). Before this
    #: station nothing in the proof touched a model, so no vendor condition could fail one; asking
    #: a real question introduced the first way for a rate limit, a 529 or a dropped connection to
    #: replace a valid proof with an invalid one and hold every card on the project. Only `"auth"`
    #: is a fact about THIS DEPLOYMENT — the login is missing and the next pass dies on it. The
    #: rest are facts about the vendor, and a proof that cannot be taken is not a proof that
    #: failed. The adapters already draw this line (`pause_reason` ∈ {rate_limit, auth}); this
    #: reads it instead of flattening it.
    harness_answers: Callable[[], tuple[bool, str, str] | None] | None = None
    #: THE SAME QUESTION, ASKED OF THE OTHER COPY (#247): the passes that judge — the pre-flight's
    #: sizer first — run the worker's own CLI and not the box's, so a box that answers says nothing
    #: of them. One `judging_harness.Answer` per harness and model those roles run. None = an older
    #: Probes; the station is skipped rather than invented.
    judging_harnesses: Callable[[], list[Answer]] | None = None
    #: WHAT THIS MACHINE OFFERS THE CLIENT'S COMMANDS when the box runs no image: the harness's own
    #: version, which is what `toolchain` is for an image. It is the fact that can move underneath
    #: a host proof — an upgraded CLI is the same shape of change as a rebuilt image — and it is
    #: what `gate_reason` compares. "" when it cannot be read, which is an answer and not a verdict.
    machine_stamp: Callable[[], str] = lambda: ""
    #: The image's own toolchain line (`/etc/beeverforge-toolchain`), or "" when it carries none.
    #: Defaulted, like every probe below the required ones: an older `Probes` still builds, and a
    #: box that does not answer falls back to comparing digests.
    toolchain_stamp: Callable[[str], str] = lambda _img: ""
    #: Why the box could not be started, or "" when it was. `prove` does not need it — its stations
    #: see a missing box through `run_in_box`'s exit 1 and report it — but a caller that must not
    #: RUN anything in a missing box does: `box answer` read that exit 1 as the harness refusing,
    #: and recorded a spend for a call nobody made.
    box_start_error: Callable[[], str] = lambda: ""
    #: `(per_role_bytes, note, fit)` — how many BYTES each declared document role takes (after
    #: `_MAX_DOC_CHARS` truncation); on a box or harness that keeps the prompt on the command line,
    #: how the prompt a pass carries compares with the line it refuses at (#7, #418); and what the
    #: prompt budget makes of a blank card's documents (#364). None = an older Probes, or a
    #: checkout/manifest this call could not read; the station is skipped rather than invented.
    inlined_documents: (Callable[[], tuple[dict[str, int], str, DocumentFit | None] | None]
                        | None) = None
    #: The repo-wide gates AS DECLARED, `{name: gate}` — from the same source as
    #: `validate_commands` (`manifest.validation`), so the proof can read each gate's
    #: `timeout_minutes` the way a job does (#70). Defaults to nothing: an older `Probes` gives
    #: every gate the box's own limit, exactly as before.
    validation_gates: Callable[[], dict] = dict
    #: How long each step of the project is waited for (`Manifest.timeouts`), as a job waits.
    timeouts: Callable[[], Timeouts] = Timeouts
    #: Run ONE GATE inside the box with an explicit limit: `(command, timeout_s, on_line)`, where
    #: `on_line` is None when nobody is watching. None = an older probe set, which keeps running
    #: gates through `run_in_box`/`run_streaming` with the box's default. A separate entry rather
    #: than a widened `run_in_box`, so every single-argument test double stays valid.
    run_gate: Callable[[str, int, Callable[[str], None] | None], tuple[int, str]] | None = None
    #: What the box's start raised, whole, or None when it started: a repository that cannot be
    #: reached as its owner is reported by its own cause and remedy.
    box_start_exception: Callable[[], Exception | None] = lambda: None
    #: The commit the box's checkout is at, or "" when it cannot be said — what a stored red set
    #: is keyed by (#1144). Defaulted so an older `Probes` stores none.
    base_commit: Callable[[], str] = lambda: ""
    #: What the project's `setup:` starts from: "image" or "clean" (`clean_environment`).
    setup_environment: Callable[[], str] = lambda: "image"
    #: Make the clean environment and enter it: the exit code and words of what stopped it. None =
    #: an older probe set, which can make none.
    enter_clean: Callable[[], tuple[int, str]] | None = None
    #: The steps the forge runs on a pull request, held against what this box runs
    #: (`onboarding/forge_steps.Reading`); an inner None = they could not be read. None = an older
    #: probe set, and nothing is said.
    forge_steps: Callable[[], object | None] | None = None
    #: Which .NET SDK the repository asks for (`onboarding/dotnet_sdk.Wants`), or None when it holds
    #: no .NET project. Asked of the box only when a command of the project runs `dotnet`.
    dotnet_wants: Callable[[], Wants | None] = lambda: None
    #: The private package feeds the repository names, with what the box is handed for them; None =
    #: there is none to ask.
    package_feeds: Callable[[], FeedsToAsk | None] = lambda: None
    #: What `setup:` runs inside (`setup_credential.lent`, #570), as a job's does. Answers the name
    #: of the variable `setup:` was handed, or "". Defaulted so an older `Probes` hands nothing.
    setup_credential: Callable[[], AbstractContextManager[str]] = lambda: nullcontext("")


@dataclass(frozen=True)
class FeedsToAsk:
    """The private feeds of a repository, as the proof asks them from inside the box."""

    feeds: list
    #: `(exit code, output)` of a command run with what the box is handed for the feeds.
    run: Callable[[str], tuple[int, str]]
    #: Whether the registry names an identity for them (`box.feeds`).
    declared: bool = False
    #: What is wrong with that declaration, or that the identity did not answer, in a sentence.
    problem: str = ""


def component_gates(manifest) -> dict[str, str]:
    """`{label: command}` for every gate a diff could ever trigger BEYOND the repo-wide ones.

    WHY THIS EXISTS (C-35, #76 — found live on fx-mono#1, 2026-08-04). The proof ran
    `applicable_validations([])`: the repo-wide gates only, because untouched `main` touches no
    component. But `stack: python` opts a component into the platform's preset, whose lint /
    security / type gates fire the moment a diff reaches that component — and those tools were
    never proven to EXIST. The job ran, the agent worked, and 47 turns later `ruff: not found`
    (exit 127) failed the gates, at full agent price, looking exactly like an incompetent
    executor rather than a box missing a tool the project had declared all along.

    Keyed by ORIGIN rather than by gate name, deliberately: two components can both declare
    `test:` with different commands, and a dict keyed by `test` would prove one and silently drop
    the other — the same collapse `columns()` had to stop doing for two same-numbered cards."""
    from beeverforge.policy import load_preset

    repo_wide = dict(getattr(manifest, "validation", {}) or {})
    out: dict[str, str] = {}
    for comp_name, comp in (getattr(manifest, "components", {}) or {}).items():
        preset = load_preset(getattr(comp, "stack", "") or "").get("validate", {}) or {}
        # the same precedence `applicable_validations` applies for a real diff: a repo-wide value
        # overrides its preset, and the component's own overrides both. Proving a command the
        # ticket would never run is a false failure.
        effective = {**preset, **repo_wide, **(getattr(comp, "validation", {}) or {})}
        for gate, cmd in effective.items():
            if repo_wide.get(gate) == cmd:
                continue  # already proven by the repo-wide pass
            out[f"{comp_name}:{gate}"] = cmd
    return out


def _hash_commands(setup: list[str], validate: dict[str, str],
                   components: dict[str, str] | None = None, environment: str = "image") -> str:
    """A stable fingerprint of what the client asked to be run.

    Sorted, because a reordered `validate:` mapping is the same environment — and an unstable hash
    would expire every proof on every read, which is the same as having none.

    THE HASH COVERS EXACTLY WHAT THE PROOF COVERS. Adding the component gates to the proof without
    adding them here would leave a client free to declare a component needing a tool the box has
    never seen, with a proof that still reads valid — the very hole C-35 closes, reopened one
    level up.

    `environment` ENTERS ONLY WHEN IT IS NOT THE DEFAULT: a project that asks for the clean one has
    another box to prove, and every proof taken before the setting existed keeps its fingerprint."""
    payload = json.dumps({"setup": list(setup), "validate": dict(sorted(validate.items())),
                          "components": dict(sorted((components or {}).items())),
                          **({} if environment == "image" else {"environment": environment})},
                         sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


#: What a shell says when the binary is not there. `sh` and `bash` both exit 127 for it, but the
#: message is read too: a wrapper (`make lint`, `npm run lint`) exits with ITS own code while the
#: missing tool is only named in the output.
_NOT_FOUND_MARKERS = ("command not found", "not found", "no such file or directory",
                      "is not recognized as an internal or external command")
#: What `cmd.exe` says of one, which puts no colon before it and says it of nothing else.
_NOT_RECOGNISED = "is not recognized as an internal or external command"


def _cannot_run(rc: int, out: str) -> bool:
    """Whether this gate did not RUN, as opposed to running and failing.

    The distinction is the whole point of the component-gate check: a red test suite on untouched
    main is the project's business, while a missing binary is the box's — and only the second may
    hold up pickup."""
    if rc == 127:
        return True
    if rc == 0:
        return False
    # THE SHELL'S OWN SENTENCE ABOUT A COMMAND, NOT ITS WORDS ANYWHERE (#1581). The words were read
    # wherever they stood, and a tool that ran says them too: a test runner printed "environment
    # variable was not found, falling back to…" beside one failed test of 46, and the proof said
    # the runner was not in the box, kept no red test by name and sent the person to install what
    # had just run. What a shell says of a command it has not got has a form (the name, a colon,
    # the complaint), and `_missing_binary` reads it.
    return bool(_missing_binary(out)) or _NOT_RECOGNISED in (out or "").lower()


def _missing_binary(out: str) -> str:
    """The binary the SHELL said it could not find, read from the shell's own sentence.

    THE MARKERS ABOVE ALREADY KNEW THIS AND THE REMEDY DID NOT READ THEM. `_NOT_FOUND_MARKERS`
    says it two functions up — *"a wrapper (`make lint`, `npm run lint`) exits with ITS own code
    while the missing tool is only named in the output"* — and `_missing_tool_remedy` named
    `cmd.split()[0]` anyway. Measured 2026-09-12 on a real client repository: a gate declared as
    `npm run test:e2e` exited 127 because `playwright` was absent, and the proof reported

        `npm` does not exist in this image (…/beeverforge-sandbox:v0.2.0)

    about an image carrying npm 9.2.0 and node v20.19.2. Both remedies it then offered were wrong,
    and the expensive one was the plausible one: build a custom image for a toolchain already
    present. What was actually missing was a `setup:` line.

    Every shell puts the name immediately before the complaint, whatever it prefixes them with:

        sh: 1: playwright: not found
        bash: line 1: ruff: command not found
        make: uv: No such file or directory

    So the segment before the marker is the answer, and the marker set is the one already used to
    decide the gate could not run — one vocabulary, read twice, rather than two that can disagree.
    Returns "" when no line says it; the caller then keeps naming the head rather than inventing a
    binary, because a confident wrong name is what this function exists to stop."""
    for line in (out or "").splitlines():
        parts = line.split(":")
        for i in range(len(parts) - 1, 0, -1):
            if parts[i].strip().lower() not in _NOT_FOUND_MARKERS:
                continue
            name = parts[i - 1].strip()
            # `sh: 1: x: not found` and `bash: line 1: x: …` put a position where a name would be.
            if name and not name.isdigit() and not name.lower().startswith("line "):
                return name
    return ""


def _head_of(cmd: str) -> str:
    """The program a gate starts, past the variables it sets for it."""
    value = r"""(?:'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"])*"""
    bare = re.sub(rf"^(?:export [^\n]*\n|[A-Za-z_]\w*={value}\s+)+", "", cmd)
    return (bare.split() or ["?"])[0]


def _missing_tool_remedy(cmd: str, image: str, out: str = "", *, honours_image: bool) -> str:
    """The stack-agnostic sentence for a command whose binary the box does not carry.

    The platform CANNOT know the stack (the operator, pilot 2026-08-13: "there is no way
    for us to know what each client's stack will be") — so a bare `sh: 1: uv: not found` is the
    user blocked at the very start with a shell's vocabulary. The remedies below are the only
    ones that exist for ANY stack, and all are the client's to choose.

    THE NAME COMES FROM THE OUTPUT, and only falls back to the command's head (#113). See
    `_missing_binary`. When the two differ the command is a wrapper, and a third remedy becomes
    available that is usually the right one — the wrapper is there, its dependencies are not, and
    a `setup:` step installs them. Offering "build a custom image" alone, for a tool the image
    already carries, is how this sentence cost an afternoon.

    AND THERE ARE TWO PAIRS, because there are two boxes (ADR-0049 D9). On a box that runs no
    image, "declare an image that carries your toolchain" is advice about a thing that does not
    exist here — and it was the sentence a solo developer got on the very first `box prove` of
    the door that has no image, over the `semgrep` line OUR OWN scaffold had written into their
    manifest (measured 2026-09-11). The choice on that door is between installing the tool on
    this machine and declaring a command this machine can already run, and the second half of
    that is what `setup:` is for.

    THE TWO COMPOSE, and neither subsumes the other: `honours_image` decides WHICH pair of
    remedies is offered, `_missing_binary` decides WHAT is named as missing. A wrapper on the
    imageless box was wrong in both ways at once.

    NO DEFAULT ON `honours_image`, deliberately: every caller is inside `prove`, which is holding
    the probe set that knows the answer, and a default here would be a hedge that can only ever be
    wrong for one of the two boxes."""
    head = _head_of(cmd)
    binary = _missing_binary(out) or head
    through = f" — `{head}` ran and could not find it" if binary != head else ""
    setup_line = (f", or install it in `setup:` if your build fetches it (a wrapper like `{head}` "
                  f"finds nothing until its own install step has run)") if binary != head else ""
    if not honours_image:
        # No `setup_line` here: this pair already names `setup:` as the ordinary answer, so
        # appending it would say the same thing twice in one sentence.
        return (f"`{binary}` is not on your PATH, and this box runs your commands on THIS machine "
                f"— there is no image to carry it{through}. Install it here, the way you install "
                f"your other tools (a virtualenv your `setup:` creates is the usual answer, so "
                f"every box gets it), or change this command to one this machine can already run")
    return (f"`{binary}` does not exist in this image ({image}){through}. The platform cannot know "
            f"your stack — name it: declare an image that carries your toolchain (`box.image` in "
            f"the registry, then re-run the proof), or change this command to one the image "
            f"can run{setup_line}")


def _variant_remedy(variant: str, image: tuple[str, str, str]) -> str:
    """Which of os / arch / libc actually differs, and what to do about that one."""
    have = variant.split("-")
    want_os, want_arch, want_libc = image
    if len(have) != 3:
        return f"rebuild the worker's toolbox for {want_os}-{want_arch}-{want_libc}"
    have_os, have_arch, have_libc = have
    if have_libc != want_libc:
        # The example has to match the libc that is NEEDED, or the remedy sends somebody to the
        # wrong base image — which the first two versions of this message both managed to do.
        family = {"glibc": "debian, ubuntu", "musl": "alpine"}.get(have_libc, have_libc)
        return (
            f"a {want_libc} image cannot execute {have_libc}-linked binaries — the dynamic loader "
            "fails with 'no such file or directory', naming the wrong thing entirely. Use a "
            f"{have_libc} base image ({family}), or build the toolbox for {want_libc}"
        )
    if have_arch != want_arch:
        return (
            f"the toolbox is {have_arch} and the image is {want_arch}. Build the worker for "
            f"{want_arch} (`docker build --platform linux/{want_arch}`), or use a {have_arch} "
            "image — emulation would run, slowly, and only if qemu is installed"
        )
    return (
        f"the toolbox was built on {have_os} and the box runs {want_os}. Build the worker image "
        f"on {want_os} — a toolbox assembled on a developer's machine cannot be mounted into a "
        "Linux container"
    )


def _box_did_not_start(p: Probes, out: str) -> Finding:
    refused = p.box_start_exception()
    if isinstance(refused, gitowner.Refused):
        return Finding("box", False, refused.reason,
                       refused.remedy or "the words above are the whole reason; no remedy is known")
    return Finding(
        "box", False, _tail(out) or "the box did not start",
        "this is the container itself, before any of your commands ran — a name collision "
        "with a leftover container, an image that cannot keep alive, or a daemon that refused "
        "the run. `docker ps -a` and remove anything named beeverforge-<project>-*",
        brief=_in_brief("the box did not start", out),
    )


def _failing_test_ids(output: str) -> list[str]:
    """The `file::name` ids a gate's output names as failing — empty when it cannot say it named
    them all (the same reading a card's gate is held to, `machine._failing_tests`)."""
    from beeverforge.orchestrator.base_red import test_id
    from beeverforge.orchestrator.machine import _failing_tests

    return sorted(test_id(f, n) for f, n in _failing_tests(output))


def _failing_ids(command: str, output: str) -> list[str]:
    """What a red gate names: the tests that failed, or, for a dependency audit, its advisories — so
    an audit red on the base neither hides the red tests beside it nor keeps the project's hold up
    after it is cured."""
    from beeverforge.orchestrator import dotnet_tests
    from beeverforge.orchestrator.audit_on_base import advisories
    from beeverforge.policy.scanners import AUDIT, is_only

    if is_only(command, AUDIT):
        return sorted(advisories(output))
    if named := _failing_test_ids(output):
        return named
    dotnet = dotnet_tests.of_a_gate(command, output)
    return dotnet.names if dotnet is not None else []


def resolved_commit(said: str, run: Callable[..., tuple[int, str]]) -> str:
    """The full commit `said` names (HEAD when it says none), asked of the box's own git — or ""
    when that cannot be established, which is "not measured" and never a guess. Platform action:
    resolve the base commit (`git rev-parse` in the box); a failed or odd answer is unknown."""
    from beeverforge.orchestrator.base_red import normalised_commit

    target = (said or "").strip() or "HEAD"
    try:
        rc, out = run(f"git rev-parse --verify --quiet {shlex.quote(target)}^{{commit}}",
                      timeout=60)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        log.warning("could not resolve %s in the box (%s) — no red set kept", target,
                    str(exc)[:160])
        return ""
    lines = out.strip().splitlines() if rc == 0 else []
    return normalised_commit(lines[-1]) if lines else ""


#: The finding that names what the forge runs and the box does not, by the name the certificate
#: and the command read it under.
FORGE_STEPS = "forge steps"
_STEPS_NAMED = 12


def _what_only_the_forge_runs(p: Probes) -> Finding | None:
    """Every step of the project's pull-request pipelines that no gate of the box runs and the
    manifest does not declare, or None for a probe set that cannot look.

    TOLD, NEVER HELD (`advisory`): the project works today, and its cards run exactly as they did.
    The command and the certificate carry the warning and answer as the proof does. A step nobody
    could read is SAID as not read, whatever else is true."""
    if p.forge_steps is None:
        return None
    reading = p.forge_steps()
    if reading is None:
        return Finding(FORGE_STEPS, True,
                       "the pipelines of this repository could not be read, so nothing was "
                       "compared with what this box runs")
    missing, unread = reading.of("undeclared"), reading.of("unread")
    lines = []
    if maybe := reading.of("maybe"):  # nobody knows, so it is neither missing nor run
        lines.append("; ".join(s.words() for s in maybe[:_STEPS_NAMED]) + _and_more(maybe))
    if unread:
        lines.append(f"not read, so not compared: "
                     f"{'; '.join(s.words() for s in unread[:_STEPS_NAMED])}"
                     + _and_more(unread))
    if not reading.required_known and reading.files:
        lines.append("the forge did not say which builds it requires, so these were read: "
                     + ", ".join(reading.files))
    if reading.stale:
        lines.append("`forge_only:` names a step no pipeline has any more: "
                     + ", ".join(reading.stale))
    if not missing:
        head = ("no build runs on a pull request here" if not reading.files else
                f"{len(reading.of('covered'))} step(s) of the forge's build are run by this box, "
                f"{len(reading.of('declared'))} declared as the forge's alone")
        return Finding(FORGE_STEPS, True, "\n".join([head, *lines]))
    tools = ", ".join(sorted({s.tool() for s in missing}))
    return Finding(
        FORGE_STEPS, False,
        "\n".join([f"{len(missing)} step(s) the forge runs on a pull request are run by no gate of "
                   f"this box and are not declared: {tools}",
                   *(f"- {s.words()}" for s in missing[:_STEPS_NAMED]),
                   *([_and_more(missing).strip()] if _and_more(missing) else []), *lines]),
        "this does NOT hold pickup: cards run as before, and meet these after the review. Add each "
        "one a box can run to `validate:` (a dependency audit, a secret scan), and name the others "
        f"under `forge_only:` in `{namespace.MANIFEST}` with their reason",
        advisory=True)


def _and_more(steps: list) -> str:
    left = len(steps) - _STEPS_NAMED
    return f" and {left} more" if left > 0 else ""


#: How many of the packages an environment holds are named; the rest are counted.
_PACKAGES_NAMED = 8


def _what_setup_starts_from(p: Probes, setup: list[str]) -> Finding | None:
    """Whether the environment `setup:` runs in holds a package before it, or None when there is
    nothing to say: no `setup:` line installs into the image's Python, or the box has none.

    A PROJECT THAT ASKED FOR THE CLEAN ONE FAILS when it is not clean, because its `setup:` then
    proves something else. EVERY OTHER PROJECT IS TOLD, AND NOTHING IS HELD: it works today on what
    the image carries, and the box may not stop it for that."""
    from beeverforge.orchestrator import clean_environment as env

    clean = p.setup_environment() == env.CLEAN
    if not clean and not env.installs_into_the_images_python(setup):
        return None
    if clean:
        rc, out = p.enter_clean() if p.enter_clean else (1, "this box cannot make one")
        if rc != 0:
            return Finding("environment", False,
                           f"the clean environment could not be made (exit {rc})\n{_tail(out)}",
                           env.REMEDY)
    held = env.packages(*p.run_in_box(env.LIST))
    if held is None:
        return None if not clean else Finding(
            "environment", False, "what the clean environment holds could not be read", env.REMEDY)
    if not held:
        return Finding("environment", True, "`setup:` starts from an environment that holds no "
                                            "package")
    more = f" and {len(held) - _PACKAGES_NAMED} more" if len(held) > _PACKAGES_NAMED else ""
    said = (f"the environment `setup:` installs into already holds {len(held)} package(s): "
            f"{', '.join(held[:_PACKAGES_NAMED])}{more}")
    if clean:
        return Finding("environment", False, said,
                       "this box does not run its commands in the environment made for them — the "
                       "box adapter must prefix every command with its `prologue`")
    return Finding("environment", False, said,
                   "this does NOT hold pickup. An install keeps these versions where a requirement "
                   "allows them, and your pipeline installs the newest, so a gate can disagree "
                   "with the forge about correct code. `setup_environment: clean` in "
                   f"`{namespace.MANIFEST}` starts `setup:` from nothing, and a lock file makes "
                   "both sides install the same versions", advisory=True)


def _the_sdk(p: Probes, commands: list[str]) -> Finding | None:
    """Whether the box has the .NET SDK the repository asks for, or None when no command of the
    project runs `dotnet`, or the repository asks for none.

    AFTER `setup:`, WHICH MAY INSTALL IT. The tool's own refusal fails the proof; what is read from
    the files alone is told and holds nothing (`dotnet_sdk`)."""
    from beeverforge.onboarding import dotnet_sdk

    asked = p.dotnet_wants()
    # SAID WHETHER OR NOT A COMMAND RUNS `dotnet`: a box that compiled nothing proves nothing
    if (windows := dotnet_sdk.windows_only(asked)) is not None:
        return Finding(".NET Framework", False, windows.message, windows.remedy, advisory=True)
    if not dotnet_sdk.uses_dotnet(commands) or asked is None:
        return None
    got = dotnet_sdk.ask(asked, p.run_in_box, image=p.honours_image)
    return Finding(".NET SDK", got.ok, got.message, got.remedy,
                   advisory=not got.ok and not got.refused)


#: Who reads a feed is set on the feed; the two facts a person needs to find the setting.
_READER = ("make the identity a Reader of that feed (the feed's settings, Permissions) and a user "
           "of its organisation, then re-run this")


#: Azure Artifacts answers 404 to a feed that is not there, to an identity that may not see it, AND
#: to a Reader of a feed inside a project who cannot see that project: measured, every address of
#: the feed answered 404 until the identity could see the project, and 200 after.
_READER_OR_NAME = ("a 404 is a wrong feed name in the address, or an identity that may not see "
                   "the feed or the project it lives in: check the name in the address; make the "
                   "identity a Reader of that feed (the feed's settings, Permissions) and a user "
                   "of its organisation; and, for a feed inside a project, let it see that "
                   "project too (a group of the project whose one right is to view it is enough: "
                   "a Reader that cannot see the project is answered 404 as well), then re-run "
                   "this")


def _the_feeds(p: Probes, *, setup_failed: bool = False) -> list[Finding]:
    """What each private feed the repository names answers to this box, BY NAME: one that refused
    who asked is given a permission, and one nobody reached is the box's network.

    ASKED BEFORE `setup:` when the registry names an identity for them, whose token is what the
    restore will carry. A project that names none is asked only once its `setup:` failed: it may
    hold a credential of its own this cannot see, and a box that works is told nothing."""
    from beeverforge.adapters.credential import package_feeds as pf

    ask = p.package_feeds()
    if ask is None or ask.declared is setup_failed:
        return []
    if ask.problem:
        return [Finding("package feeds", False, ask.problem,
                        "`box.feeds` in the registry is `{identity: workload}`, with the "
                        "`identity_client_id` of an identity of its own that only reads the "
                        "feeds (docs/setup/azure-devops.md)")]
    found: list[Finding] = []
    answered: list[str] = []
    for feed in ask.feeds:
        if ask.declared and not feed.carries:
            found.append(Finding(
                "package feeds", False,
                f"the feed {feed.name} cannot be handed a credential: the package manager reads it "
                f"from a variable named after the feed, and a shell drops a variable whose name "
                f"holds anything but letters, digits and `_`",
                f"rename its `key` in `{feed.file}` (the address stays the same), for example to "
                f"`{re.sub(r'[^A-Za-z0-9_]', '_', feed.name)}`"))
            continue
        what, words = pf.answer(*ask.run(pf.question(feed)))
        if what == pf.ANSWERS:
            answered.append(feed.name)
        elif what == pf.REFUSED:
            who = "this identity" if ask.declared else "this box, which holds no credential for it"
            found.append(Finding(
                "package feeds", False, f"the feed {feed.name} refused {who} ({words})",
                _READER if ask.declared else
                "name who may read it in the registry: `box.feeds: {identity: workload}`, or a "
                "credential of the feed's in `box.env`", advisory=not ask.declared))
        elif what == pf.UNREACHED:
            found.append(Finding(
                "package feeds", False,
                f"the feed {feed.name} could not be reached from inside the box: {words}",
                "no credential changes this: check the box's network (`box.network`), its proxy "
                "and that its image trusts your certificates", advisory=not ask.declared))
        else:
            found.append(Finding(
                "package feeds", False,
                f"the feed {feed.name} answered {words} at the address `{feed.file}` gives it",
                (_READER_OR_NAME if words == "HTTP 404" else
                 "check that the address is the feed's, and that the feed still exists"),
                advisory=not ask.declared))
    if answered and ask.declared:
        found.append(Finding("package feeds", True, f"{', '.join(answered)} answered this box"))
    return found


def _record_the_red_set(proof: Proof, p: Probes, gates: dict[str, list[str]]) -> None:
    """Store `gates` on `proof` with the FULL commit they were measured at — or nothing when the
    commit cannot be said, because a set with no commit can never be matched to a base."""
    from beeverforge.orchestrator.base_red import normalised_commit

    try:
        commit = normalised_commit(p.base_commit())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        # unknown commit is "not measured", never a crash
        log.warning("could not read the commit the proof ran at (%s) — no red set kept",
                    str(exc)[:160])
        return
    if commit:
        proof.red_gates, proof.red_commit, proof.red_image = gates, commit, proof.digest


#: How NuGet names a source it could not read (`Strings.resx` of NuGet.Protocol:
#: `Log_FailedToReadServiceIndex`, `Log_FailedToRetrievePackage`), and how .NET says, on the line
#: after it, that the source answered and refused.
_A_FEED = re.compile(r"(?:service index for source |from remote source ')(https?://[^\s']+?)'?\.?"
                     r"(?=\s|$)")
_IT_REFUSED = re.compile(r"does not indicate success: (40[13])\b")
#: A source the restore went on without: NuGet says it in the same sentence, as a warning (NU1801),
#: and what failed the command is something else.
_WENT_ON = re.compile(r"\bwarning(?:\s+NU\d+)?\s*:", re.IGNORECASE)


def _unread_feeds(out: str) -> dict[str, str]:
    """The package feeds that FAILED a restore, each with the status it refused with ("" when it
    gave none). Without what a source's address may carry before its host."""
    feeds: dict[str, str] = {}
    last = ""
    for line in (out or "").splitlines():
        if _WENT_ON.search(line):
            continue
        if named := _A_FEED.search(line):
            last = re.sub(r"//[^/@]*@", "//", named.group(1))
            feeds.setdefault(last, "")
        elif last and (refused := _IT_REFUSED.search(line)):
            feeds[last] = refused.group(1)
    return feeds


def _feeds_said(feeds: dict[str, str]) -> tuple[str, str]:
    """What happened with each feed, and what to do about it (#1289)."""
    said = "; ".join(f"the feed {feed} refused the box ({status})" if status
                     else f"the box could not read the feed {feed}"
                     for feed, status in feeds.items())
    remedy = []
    if any(feeds.values()):
        remedy.append("a feed that refuses wants a credential, and the box is handed none of this "
                      "deployment's by itself: name one scoped to reading that feed in the "
                      "project's `box.env`, or have `setup:` alone handed the machine's identity "
                      "with `box.setup_identity_env`, and have `setup:` hand it to the tool "
                      "(docs/setup/azure-devops.md)")
    if not all(feeds.values()):
        remedy.append("a feed the box could not read has to answer from the box's own network: "
                      "check its address, the proxy, the DNS and the certificates there, or take "
                      "the source out of the configuration when the build does not need it")
    return said, "; ".join(remedy)


def _setup_station(setup: list[str], image: str, run: Callable[..., tuple[int, str]], *,
                   honours_image: bool, wall: int | None = None) -> Finding:
    """The client's `setup:` in the box, up to the first command that fails. One station, asked by
    the proof and by `restore`, so the two never say the same failure in two ways. `wall` is the
    seconds each may take where the project gives them another time than the box's."""
    for cmd in setup:
        rc, out = run(cmd, label=f"setup: {cmd}", timeout=wall)
        if rc == 0:
            continue
        said = f"`{cmd}` exited {rc}"
        # A FEED BEFORE A MISSING BINARY: one that answers `404 (Not Found)` carries the words a
        # shell says of a command it has not got
        feeds = _unread_feeds(out) if rc != 127 else {}
        if feeds:
            what, remedy = _feeds_said(feeds)
            said = f"{said}: {what}"
        elif _cannot_run(rc, out):
            # A MISSING BINARY IS THE BOX'S BUSINESS, and its remedy is different in kind from
            # a command that ran and failed: the second is the client's build, the first is a
            # stack the image does not speak — and the platform cannot know the stack, so the
            # remedy has to name the choice instead of leaking the shell's "not found"
            remedy = _missing_tool_remedy(cmd, image, out, honours_image=honours_image)
        else:
            # ONE CAUSE WAS ASSERTED WHERE THREE ARE COMMON. This read "a private feed needing
            # credentials is the usual cause" for EVERY setup failure — and the pilot's failure
            # was a command that runs in a subdirectory of the client's own repository, whose
            # output says so in the tool's own words. A remedy that names the wrong cause with
            # confidence is worse than one that names the candidates (2026-08-14).
            remedy = ("this is your `setup:` running in your image, from the repository ROOT. "
                      "Three usual causes, and the output above says which: a command that "
                      "expects a different working directory (your CI may `cd` first — give it "
                      "the path, or declare that directory as a component); a file it needs "
                      "that is not in the repository; or a private feed needing credentials, "
                      "whose environment variables go in the registry's `box.env`")
            # a box that runs the image is a container; whether the registry already gave the
            # privileges back is not known here, and the sentence says what the switch does
            few = BOX_PRIVILEGES[0] if honours_image else None
            remedy = ". Otherwise, ".join(filter(None, (
                what_gives_the_privileges_back(out, privileges=few), remedy)))
        return Finding("setup", False, f"{said}\n{_tail(out)}", remedy, brief=_in_brief(said, out))
    return Finding("setup", True, f"{len(setup)} command(s)")


def _setup_with_its_credential(p: Probes, setup: list[str], image: str,
                               run: Callable[..., tuple[int, str]], *,
                               wall: int | None = None) -> list[Finding]:
    """The setup station INSIDE WHAT A JOB'S `setup:` RUNS INSIDE (#570): the credential the project
    turned on, if any, is handed to these commands alone and shown to be gone before anything else
    runs in the box. Asked by the proof and by `restore`, so neither answers for a `setup:` the job
    would run another way."""
    ran: Finding | None = None
    try:
        with p.setup_credential() if setup else nullcontext("") as handed:
            ran = _setup_station(setup, image, run, honours_image=p.honours_image, wall=wall)
    except (StillHeld, CredentialUnavailable) as exc:
        held = Finding(
            "setup credential", False, str(exc),
            "a job stops here too, before its agent starts. The finding says what `setup:` has to "
            "remove or end; for an identity that does not answer, see the forge line of "
            "`beeverforge doctor`")
        return [held] if ran is None or ran.ok else [held, ran]
    if not handed:
        return [ran]
    return [Finding("setup credential", True, f"`setup:` was handed a token minted from this "
                    f"machine's identity as `${handed}`, and nothing in the box was found to hold "
                    f"it afterwards"), ran]


#: The checks a harness-only re-check runs (and keeps old results for the rest).
_HARNESS_CHECKS = frozenset({"harness", "harness auth", "harness answer", "network"})


def harness_version(stamp: object) -> str:
    """The toolbox's recorded harness package versions, or "" when none can be read."""
    from beeverforge.runtime.toolbox import versions

    return versions(stamp) if isinstance(stamp, dict) else ""


def _one_harness_line(text: str) -> str:
    """A harness version line made one line for a log/hold sentence; never empty."""
    return " · ".join((text or "").splitlines()) or "unreadable"


def recheck_harness(proof: Proof, p: Probes, *, at: str | None = None) -> Proof | None:
    """Re-run ONLY the harness stations of a proof (`harness`, `harness auth`, `harness answer`,
    `network`) after a harness-only change (#497), preserving every finding the box, setup,
    validate and component-gate stations recorded.

    Returns the refreshed proof (ok=True when every harness station passes; ok=False carrying the
    failing station's finding and remedy when one fails), or None when the re-check cannot run —
    the box cannot start or a probe it needs cannot be read. None is never a fabricated pass."""
    try:
        if p.box_start_error() or p.box_start_exception() is not None:
            return None
    except Exception as exc:  # noqa: BLE001 — cannot say is not a pass
        log.info("could not ask whether the box for the harness re-check starts (%s)",
                 str(exc)[:120])
        return None
    try:
        new_harness = (harness_version(p.toolbox_stamp()) if proof.image
                       else (p.machine_stamp() or "").strip())
    except Exception as exc:  # noqa: BLE001 — unreadable harness version is not a verdict
        log.info("could not read the harness version while re-checking %s (%s)",
                 proof.project, str(exc)[:120])
        return None
    if not new_harness:
        return None
    updated = Proof(**{f.name: getattr(proof, f.name) for f in fields(Proof)})
    kept = [f for f in (proof.findings or []) if f.check not in _HARNESS_CHECKS]
    updated.findings = kept
    try:
        route = _harness_and_auth_findings(updated, p)
        _network_finding(updated, p, route)
    except Exception as exc:  # noqa: BLE001 — a probe that failed to run did not pass
        log.info("the harness re-check of %s could not run (%s) — leaving today's answer",
                 proof.project, str(exc)[:160])
        return None
    started = any(f.check == "harness" and not f.ok
                  and "the box could not be started" in f.message
                  for f in updated.findings if f not in kept)
    if started:
        return None
    updated.ok = not updated.failures()
    updated.at = at or _now()
    old_harness = proof.harness if proof.image else proof.toolchain
    if proof.image:
        updated.harness = new_harness
    else:
        updated.toolchain = new_harness
        updated.harness = new_harness
    if updated.ok:
        log.info("the harness of %s changed (%s → %s) — only its stations were re-checked and "
                 "passed", proof.project, _one_harness_line(old_harness),
                 _one_harness_line(new_harness))
    return updated


def _harness_and_auth_findings(proof: Proof, p: Probes):
    """Append the `harness`, `harness auth` and `harness answer` findings; return the route."""
    # ── the harness: present, and reachable ─────────────────────────────────────────────────────
    name = p.harness_name()
    rc, out = p.run_in_box(f"{name} --version")
    if rc != 0:
        proof.findings.append(Finding(
            "harness", False, f"`{name} --version` exited {rc} inside the box\n{_tail(out)}",
            # THE REMEDY IS ABOUT THE BOX THIS IS (ADR-0049 D9). A container box gets the harness
            # from the toolbox volume, and "check the mount" is the right sentence there. A box
            # that runs no image gets it from this machine's PATH, where a mount is not a thing
            # that exists — sending somebody to check one is sending them to look at nothing.
            ("the toolbox is mounted read-only at /opt/beeverforge-toolbox; check the box's "
             "mount and that the entry is executable") if p.honours_image else
            (f"this box runs your commands on this machine, so `{name}` has to be on YOUR PATH "
             f"and signed in — install it the way you normally would, run `{name} --version` "
             f"yourself, and re-run this"),
        ))
    else:
        proof.findings.append(Finding("harness", True, f"{name} {out.strip()[:40]}"))

    # ── the auth route: does the harness's credential actually ARRIVE inside the box ─────────────
    #
    # A worker that holds `ANTHROPIC_BASE_URL` while `box.env` does not carry it is invisible from
    # the worker's own environment — the route looks configured and the box runs without it. This
    # is the only place that difference can be seen, and it costs nothing to look.
    route = p.auth_route()
    worker = p.worker_env()
    present = p.env_in_box(_route_names(route) + _withheld_set_on(worker, route))
    missing = route.missing(present) if present is not None else []
    # A PROVIDER SWITCH IS NOT A TOKEN VARIABLE (#472). The route is read from this machine's
    # environment, and a box that runs no image hands the harness a switch only when the project's
    # `box.env` names it (`worktree._scrubbed_env`). So the route can be one the box does not
    # take, and the login sentence below is false of a switch: one IS set, and the harness in the
    # box does not use it. Measured through the real worktree box on 2026-12-02, with
    # `CLAUDE_CODE_USE_BEDROCK=1` on the machine and an empty `box.env`: the station passed with
    # "no CLAUDE_CODE_USE_BEDROCK inside the box, and this box needs none".
    withheld = (([], []) if p.honours_image or present is None
                else _withheld_not_in(route, present, worker))
    needed, others = withheld
    if present is None:
        proof.findings.append(Finding(
            "harness auth", True, f"the {route.name} route was not checked inside this box"))
    elif _token_not_handed(route, present):
        # THE PROJECT CHOSE AN IDENTITY AND THE BOX HOLDS NO TOKEN OF IT (#1236): the worker mints
        # the value when it hands the box its environment, so an empty box means nothing answered.
        # Said here, with its cause: the harness would run with no credential at all and answer
        # with a sentence about a deployment name.
        proof.findings.append(Finding(
            "harness auth", False,
            f"the project names {_TOKEN} in `box.env`, so the worker mints an Entra ID token for "
            f"the box, and the box holds none: neither the identity this machine was given nor an "
            f"`az` login answered for it",
            _MINT_REMEDY))
    elif needed or others:
        # SAID, AND NOT A FAILURE, BECAUSE THE PROOF CANNOT TELL WHOSE SWITCH IT IS. On a person's
        # own machine it is theirs, and their jobs leave the route they chose. On a machine that
        # serves several projects it is another project's, this project is right not to name it,
        # and a failure here would refuse its pickup: the case the scrub was changed for. So both
        # readings are given, and the station below asks the harness itself.
        said, remedy = _withheld_sentences(route, needed, others)
        proof.findings.append(Finding(
            "harness auth", False, said, remedy, advisory=True))
    elif missing and not p.honours_image:
        # THE LOGIN IS THE CREDENTIAL WHERE THE BOX RUNS NO IMAGE (ADR-0049 D9, and the same
        # reading `doctor` was taught in slice 4d). A token variable exists because a CLI has to
        # authenticate INSIDE a container with no human at a browser; this box runs the harness on
        # this machine, as the person who started it, with the login they already use — so
        # demanding the variable here refuses a proof on a deployment where nothing is wrong. It
        # was measured end to end: `claude --version` answered from inside the box, the endpoint
        # answered, and the proof failed anyway for a variable nothing would have read.
        proof.findings.append(Finding(
            "harness auth", True,
            f"no {' or '.join(missing)} inside the box, and this box needs none: the harness "
            f"signs in with the login on this machine — a variable is what an isolating box "
            f"needs, and if one IS set the harness uses it"))
    elif missing:
        proof.findings.append(Finding(
            "harness auth", False,
            f"the {route.name} route is missing {', '.join(missing)} INSIDE the box",
            route.remedy or "name the variable in the project's `box.env` — the registry names "
                            "variables, the worker holds their values",
        ))
    else:
        proof.findings.append(Finding(
            "harness auth", True, f"the {route.name} route is complete{_credential_said(route)}"))

    # ── and does the harness actually ANSWER ─────────────────────────────────────────────────────
    #
    # ON EVERY BOX, because a credential's presence is not its acceptance. Where the box runs no
    # image the credential is a session in somebody's home directory, which no variable reveals
    # and `--version` does not touch. Where it runs one, the variable arrives and the harness can
    # still refuse it: measured in #740, harness 2.1.309 in the image rejected a `claude
    # setup-token` token under an organisation requirement from its own settings, the proof said
    # "the anthropic route is complete", and the first job parked as `agent auth failed`. One
    # word, the cheapest call this platform makes, against the pass it saves. A container route
    # already shown missing is not asked: that finding names the cause, and there is nothing to ask
    # with.
    if _asks_the_harness(p, missing):
        asked = p.harness_answers()
        if asked is None:
            proof.findings.append(Finding(
                "harness answer", True,
                "not asked — this harness has no read-only primitive to ask with"))
        elif asked[0]:
            proof.findings.append(Finding(
                "harness answer", True,
                f"the harness answered from inside the box"
                f"{f' — {asked[1]}' if asked[1] else ''}"))
        elif asked[2] == "auth":
            # THE ONE CAUSE THAT IS ABOUT THIS DEPLOYMENT, and the only one where the next
            # sentence is true.
            sign_in = _answer_auth_remedy(p, route, asked[1])
            if needed:
                # THE SWITCH BEFORE THE LOGIN (#472). Where this machine's own harness answers
                # through the switch, "run it yourself and sign in" sends the person to a login
                # that is not what is missing: run by hand it answers, and the box still does not.
                # Only what the route needs: a variable only the worker sets is not why the
                # harness here takes another route (review of CORE!990).
                need = _all_of(needed)
                sign_in = (f"this box does not hold {need}, which the {route.name} route this "
                           f"machine selects needs, so the harness here does not take that route. "
                           f"If `{p.harness_name()}` answers you on this machine through it, name "
                           f"{need} in the project's `box.env` and re-run this. Otherwise: "
                           f"{sign_in}")
            proof.findings.append(Finding(
                "harness answer", False,
                f"the harness did not answer: {_tail(asked[1])}", sign_in))
        else:
            # A VENDOR CONDITION IS NOT A VERDICT ON THIS BOX, and must not overwrite a proof that
            # was green (review of #109). ADVISORY is this module's own word for exactly that: the
            # finding is recorded, it renders as a warning, `advisories()` returns it — and
            # `failures()` does not, so `proof.ok` stands and no card is held for something
            # nobody here can fix. A rate limit even resumes by itself: `AgentRunResult` carries
            # `retry_at` and the durable path waits on it.
            proof.findings.append(Finding(
                "harness answer", False,
                f"the harness could not be asked: {_tail(asked[1])}"
                + (" — that is a limit at the vendor, not a fault in this box"
                   if asked[2] == "rate_limit" else " — that is the vendor or the network, not "
                                                     "this box"),
                ("wait for the window to reset and re-run this if you want the answer; a card "
                 "picked up now would pause on the same limit and resume by itself"
                 if asked[2] == "rate_limit" else
                 "re-run this when the harness answers again; nothing about this box changed, "
                 "and everything else here was proven"),
                advisory=True))

    return route


def _network_finding(proof: Proof, p: Probes, route) -> None:
    """Append the `network` finding for `route`."""
    # ── and can the box REACH it ─────────────────────────────────────────────────────────────────
    if not route.endpoint:
        # An honest gap, said out loud rather than probed against a guessed host: a wrong guess
        # here REFUSES pickup for a deployment that works, which is the same damage as the bug
        # this replaced, wearing a helmet.
        proof.findings.append(Finding(
            "network", True,
            f"not proven — no endpoint known for the {route.name} route"
            + (f" ({', '.join(route.unresolved)} is unset)" if route.unresolved else ""),
        ))
    else:
        reachable, detail = p.harness_reachable()
        if not reachable:
            proof.findings.append(Finding(
                "network", False,
                f"the {route.name} endpoint {route.endpoint} is not reachable from inside the "
                f"box: {detail}",
                "`--version` opens no connection, so a proxy, an intercepting CA or an egress "
                "policy passes a smoke test and kills the first real agent call. Set the box's "
                "network (`box.network`) and make sure your image trusts your CA",
            ))
        else:
            # SAY WHAT IT WAS PROVEN WITH. "api.anthropic.com answers" reads as "the agent can
            # talk to the API", and it is not that claim: the probe is `curl`, on the system trust
            # store, and the harness is a different runtime with a different one. On the
            # deployment where #122 shipped this line was green while no agent call could
            # complete, and three people read it as proof that the network was fine.
            proof.findings.append(Finding(
                "network", True,
                f"{route.endpoint} answers ({route.name}) — to curl, from inside the box; the "
                f"harness has its own runtime and is not proven to connect by this"))


def prove(project: str, image: str, p: Probes, *,
          on_stage: Callable[[str, str], None] | None = None) -> Proof:
    """Prove this box can build and test this project. No agent is given work: the harness is
    asked one read-only, one-word question (the `harness answer` station), the worker's own copy of
    it is asked the same (`judging harness`), and nothing else here reaches a model.

    `on_stage(kind, text)` REPORTS WHILE IT HAPPENS, and it is not decoration. This command pulls
    an image, installs a client's dependencies and runs their whole test suite — up to 1800s per
    command — and until this existed it printed NOTHING until every station had finished. The
    scene it is built for is a room of the client's developers watching their factory come up for
    the first time; a terminal that sits blank for four minutes is indistinguishable from one that
    has hung, and somebody reaches for Ctrl-C. `_in_box` streams the command's own output through
    the same callback, so what the room sees is their build, live, not a spinner.

    `None` keeps the old behaviour exactly, so every existing caller and every test is unchanged.

      kind      meaning
      ────────  ──────────────────────────────────────────────────────────────────────────
      `start`   a station has begun; `text` names it
      `line`    one line of output from inside the box
      `done`    a station finished; `text` is its one-line result
    """
    def _say(kind: str, text: str) -> None:
        """Never let the reporting break the proof — a screen is not a result."""
        if on_stage is None:
            return
        try:
            on_stage(kind, text)
        except Exception:  # noqa: BLE001 — a broken renderer must not fail a good box
            log.debug("the box-prove reporter raised on %s", kind, exc_info=True)

    setup, validate = p.setup_commands(), p.validate_commands()
    # ONLY WHERE THE PROJECT GIVES ITS PREPARATION ANOTHER TIME: the default is the box's own
    wait = p.timeouts().setup_minutes
    setup_wall = None if wait == Timeouts().setup_minutes else wait * 60
    per_component = p.component_gate_commands()
    proof = Proof(project=project, image=image, at=_now(),
                  commands_hash=_hash_commands(setup, validate, per_component,
                                               p.setup_environment()))

    # EVERY STATION REPORTS, AND NOBODY HAS TO REMEMBER TO MAKE IT. Instrumenting the fourteen
    # `findings.append` sites by hand would have worked today and rotted at the fifteenth: a new
    # station would land silent, and silence is the failure this whole change is about. The list
    # itself announces, so a station cannot be added without being visible.
    class _Reporting(list):
        def append(self, finding):  # type: ignore[override]
            super().append(finding)
            mark = getattr(finding, "mark", "ok" if getattr(finding, "ok", False) else "FAIL")
            _say("done", f"{mark}  {getattr(finding, 'check', '?')}  "
                         f"{getattr(finding, 'message', '')}")

    proof.findings = _Reporting(proof.findings)

    # ── how many bytes the project's documents would inline (#7) ─────────────────────────────────
    #
    # FIRST, so it is in the output even when a station below stops the proof — the size is a fact
    # about the manifest and the checkout, not about whether the box works. ok=True but in one
    # case: a note, never a refusal (#360 already refuses an undeliverable prompt by name at pass
    # time). It says nothing when the checkout could not be read (`None`) rather than inventing a
    # zero. The one failure is an `BEEVERFORGE_PROMPT_BUDGET` nobody can read (#364): every job
    # would hold on it before a pass, so a proof that passed over it would be proving nothing.
    from beeverforge.orchestrator.context import (
        PromptBudgetError,
        inlined_document_summary,
        prompt_budget,
    )

    try:
        prompt_budget()
    except PromptBudgetError as exc:
        proof.findings.append(Finding("documents", False, str(exc)))
        measured = None
    else:
        measured = p.inlined_documents() if p.inlined_documents else None
    if measured is not None:
        per_role, note, fit = measured
        message = inlined_document_summary(per_role, fit)
        proof.findings.append(Finding(
            "documents", True, message + (f"\n{note}" if note else "")))

    behind = _what_only_the_forge_runs(p)  # files alone, so said even when a station below stops it
    if behind is not None:
        proof.findings.append(behind)

    def _run(command: str, *, label: str, timeout: int | None = None) -> tuple[int, str]:
        """One command inside the box, streamed when there is somebody watching.

        The fallback is EXPLICIT rather than a `TypeError` handler around a wider call: a probe
        set that cannot stream is an ordinary, correct thing (every test double is one), and
        catching the exception a wrong signature would raise is how a real defect gets to look
        like a supported configuration.

        `timeout` is given to gates and to a preparation with a time of its own, and only reaches a
        probe set that can take one (`run_gate`); everything else keeps the box's own limit
        (#70)."""
        _say("start", label)
        watched = on_stage is not None and p.run_streaming is not None
        if timeout is not None and p.run_gate is not None:
            relay = (lambda line: _say("line", line)) if watched else None
            return p.run_gate(command, timeout, relay)
        if on_stage is not None and p.run_streaming is not None:
            return p.run_streaming(command, lambda line: _say("line", line))
        return p.run_in_box(command)

    # ── the box that runs NO image (ADR-0049 D9) ────────────────────────────────────────────────
    #
    # THREE STATIONS BELOW ARE ABOUT AN IMAGE: pulling it, whether the harness toolbox can execute
    # in it, and whether it meets the box contract. A worktree box has none — it runs the client's
    # commands in a git worktree on this machine, with the harness the person installed — so those
    # three prove nothing here and would fail for a reason this box does not have. What CAN be
    # proven is everything that follows: the client's own `setup:` and `validate:`, and one real
    # answer from the harness. The proof says which box it is about, and says out loud that it is
    # the weaker of the two.
    if not p.honours_image:
        proof.image = ""
        proof.digest = ""
        proof.toolchain = (p.machine_stamp() or "").strip()
        proof.harness = proof.toolchain
        proof.findings.append(Finding(
            "image", True,
            f"this box runs no image — the proof is about THIS MACHINE"
            f"{f' ({proof.toolchain})' if proof.toolchain else ''}. It is the weaker of the two: "
            f"a container proof pins a toolchain everybody shares, and this one pins yours"))
    else:
        _say("start", f"pulling {image}")
        digest = p.resolve_digest(image)
        if not digest:
            proof.findings.append(Finding(
                "image", False,
                f"the image {image!r} could not be pulled, so nothing below could be checked",
                "check the reference and whether this deployment can authenticate to that "
                "registry — "
                "the pull happens on the WORKER's daemon, not on your machine, so a `docker "
                "login` you "
                "did locally does not carry",
            ))
            return proof  # everything after this would fail for one reason and say it six ways
        proof.digest = digest
        # Recorded beside the digest, never instead of it: this is what makes a REBUILD of the same
        # image distinguishable from a CHANGE to it (see `Proof.toolchain` and `gate_reason`).
        try:
            proof.toolchain = (p.toolchain_stamp(image) or "").strip()
        except Exception as exc:  # noqa: BLE001 — a stamp is an optimisation, never a reason to fail
            log.info("could not read %s's toolchain line (%s) — the proof pins its digest alone",
                     image, str(exc)[:120])
        proof.findings.append(Finding("image", True, f"{image} → {digest[:19]}…"))

        # ── can the toolbox even run in it ───────────────────────────────────────────────────────
        stamp = p.toolbox_stamp()
        proof.harness = harness_version(stamp)
        variant = stamp.get("variant") or ""
        proof.toolbox = variant
        img_os, img_arch, img_libc = p.image_platform(image)
        wanted = f"{img_os}-{img_arch}-{img_libc}"
        if not variant:
            proof.findings.append(Finding(
                "toolbox", False,
                "this worker has no harness toolbox, so the box would start with no agent CLI "
                "in it",
                "the toolbox is baked by the worker image's `toolbox` build stage and copied to "
                "its "
                "volume on boot — rebuild the worker, or check the boot log for why populate() "
                "found "
                "nothing",
            ))
        elif variant != wanted:
            # NAME THE DIMENSION THAT DIFFERS. The first version of this templated the libc sentence
            # onto every mismatch and produced "a glibc image cannot run glibc-linked binaries",
            # which is nonsense and exactly the kind of remedy that sends somebody the wrong way.
            proof.findings.append(Finding(
                "toolbox", False,
                f"the toolbox is built for {variant} and this image is {wanted} — the harness "
                "binaries cannot execute in it",
                _variant_remedy(variant, (img_os, img_arch, img_libc)),
            ))
        else:
            harnesses = ", ".join(stamp.get("harnesses") or []) or "nothing"
            # THE VERSIONS THE BOXES RUN (#246): what the toolbox copied, so a reader can tell a
            # bumped harness from the old one without running anything in the box.
            from beeverforge.runtime.toolbox import versions

            recorded = versions(stamp) or "versions not recorded"
            proof.findings.append(Finding("toolbox", True,
                                          f"{variant} — {harnesses} ({recorded})"))

        # ── the image contract ───────────────────────────────────────────────────────────────────
        broken = p.contract(image)
        if broken:
            proof.findings.append(Finding(
                "contract", False,
                "the image cannot host a box: "
                + "; ".join(f"{k} ({v})" for k, v in sorted(broken.items())),
                "a box needs a POSIX shell at /bin/sh, a keep-alive, git, a writable HOME and a "
                "writable /workspace. A distroless or scratch image has neither a shell nor a "
                "keep-alive and cannot be used; for the rest, install the missing tool in your "
                "image",
            ))
        else:
            proof.findings.append(Finding("contract", True, "shell, git and a writable workspace"))

        if proof.failures():
            return proof  # running commands in a box that cannot host one proves nothing

    # ── does the box actually START ─────────────────────────────────────────────────────────────
    # Asked before anything is blamed on the client's commands. A leftover container from a crashed
    # run reported itself as a failing `setup:`, with a remedy about private package feeds.
    rc, out = p.run_in_box("true")
    if rc != 0:
        proof.findings.append(_box_did_not_start(p, out))
        return proof
    proof.findings.append(Finding("box", True, "the box starts and runs commands"))

    # ── the client's own setup, then their own gates ────────────────────────────────────────────
    held = _what_setup_starts_from(p, setup)
    if held is not None:
        proof.findings.append(held)
        if proof.failures():
            return proof  # `setup:` would run in an environment the project did not ask for
    commands = [*setup, *validate.values(), *per_component.values()]
    for feed in _the_feeds(p):
        proof.findings.append(feed)
    if proof.failures():
        return proof  # a restore would fail for this one reason and say it in the tool's words
    ran = _setup_with_its_credential(p, setup, image, _run, wall=setup_wall)
    if any(f.check == "setup" and not f.ok for f in ran):
        for feed in _the_feeds(p, setup_failed=True):
            proof.findings.append(feed)
        if (sdk := _the_sdk(p, commands)) is not None and not sdk.ok:
            proof.findings.append(sdk)
            if not sdk.advisory:  # `dotnet` is there: what is missing is the version asked for
                ran = [f if f.ok or f.check != "setup" else replace(
                    f, remedy="the `.NET SDK` finding above says what is missing and what adds it")
                    for f in ran]
    for finding in ran:  # one at a time: only `append` announces (`_Reporting`)
        proof.findings.append(finding)
    if not all(f.ok for f in ran):
        return proof  # validating a broken environment stacks a second, misleading error
    if (sdk := _the_sdk(p, commands)) is not None:
        proof.findings.append(sdk)
        if proof.failures():
            return proof  # no gate that runs `dotnet` could start

    advisory = p.advisory_gates()
    failed_gates: list[str] = []
    advisory_gates_failed: list[str] = []
    #: (command, output) — the OUTPUT rides along because the remedy reads the binary's name out
    #: of it; carrying the command alone is what forced `_missing_tool_remedy` to guess.
    cannot_run: list[tuple[str, str]] = []
    #: BLOCKING gates the box stopped at their limit: they did not fail, they ran out of time
    stopped: list[str] = []
    briefs: dict[str, str] = {}  # each line above, with its output said in brief
    # EACH GATE GETS THE LIMIT A JOB GIVES IT (#70): its `timeout_minutes`, else the job's own
    # default — one formula, `gate_timeout`, shared with `machine`. A name the probe set did not
    # declare a gate for keeps the box's limit, as an older probe set always did.
    from beeverforge.orchestrator.base_red import gate_key

    gates = p.validation_gates()
    #: THE RED SET IS KNOWN ONLY WHEN EVERY GATE RAN TO THE END AND NAMED EVERY TEST IT FAILED
    #: (#1144): a gate stopped at its limit, one the box cannot run, or one whose output names
    #: fewer tests than it counts says nothing about which tests are red, and a guess stored as a
    #: fact would be read as one by every card on this commit.
    #: ONLY A BLOCKING GATE DECIDES (as `_failing_gates` does for a card): an advisory gate that
    #: fails without naming tests (mypy, a scanner) says nothing about the tests a card will be
    #: compared on, and must not stop the blocking gates' sets being kept.
    red: dict[str, list[str]] = {}
    red_known = True
    for name, cmd in sorted(validate.items()):
        limit = gate_timeout(gates[name], p.timeouts().gate_minutes * 60) if name in gates else None
        rc, out = _run(cmd, label=f"{name}: {cmd}", timeout=limit)
        blocking = name not in advisory  # an advisory gate never decides, run or not
        if rc == 0:
            if blocking:
                red[gate_key(name, cmd)] = []
            continue
        named = _failing_ids(cmd, out) if not (timed_out(rc, out) or _cannot_run(rc, out)) else ()
        if blocking:
            if named:
                red[gate_key(name, cmd)] = list(named)
            else:
                red_known = False
        line = f"{name}: `{cmd}` exited {rc}\n{_tail(out)}"
        if _cannot_run(rc, out) and not timed_out(rc, out):
            # #690: SAID AS WHAT IT IS. A gate whose command is not in the box did not fail, it did
            # not run — the scanner's own verdict was never read, so "FAIL … exited 127" blamed the
            # wrong party. The name is the one the shell said, as the remedy below reads it.
            missing = _missing_binary(out) or _head_of(cmd)
            line = (f"{name}: could not run: {missing} is not in the box; install it in the box "
                    f"or remove the gate\n{_tail(out)}")
        if timed_out(rc, out):
            # THE LIMIT IS NAMED IN THE LINE, because the box writes it at the HEAD of the output
            # and `_tail` keeps the end: a long suite stopped at its limit read as a plain
            # `exited 124` (review of #434). A gate no declaration covers has no setting to raise.
            stopped_at = limit if limit is not None else _killed_after(out)
            raise_it = (f"raise validate.{name}.timeout_minutes" if limit is not None else
                        "no gate is declared for it, so it ran with the box's own limit")
            line = (f"{name}: `{cmd}` was stopped at its limit of {stopped_at}s "
                    f"(exit {rc}); {raise_it}\n{_tail(out)}")
        briefs[line] = _in_brief(line, out)
        # A COMMAND THE BOX CANNOT EXECUTE IS NOT ADVISORY, whatever the project declared. The
        # flag says "a finding here should not stop the work"; it cannot say "this image has the
        # tool" when the shell just said it does not. That is the same asymmetry the per-component
        # station below draws, and it is what keeps `advisory: true` from becoming a way to prove
        # a box that cannot run its own gates. Since #690 the failure SAYS so (`could not run`,
        # with its remedy), and the scaffold writes no gate the shipped box cannot run.
        if name in advisory and not _cannot_run(rc, out):
            advisory_gates_failed.append(line)
            continue
        failed_gates.append(line)
        if timed_out(rc, out):
            # counted only HERE, among the blocking failures: an advisory gate that ran out of
            # time is the advisory finding's, not a reason to re-word the blocking one's remedy
            stopped.append(name)
        if _cannot_run(rc, out):
            cannot_run.append((cmd, out))
    if red_known and validate:
        _record_the_red_set(proof, p, red)
    if advisory_gates_failed:
        # RECORDED BEFORE THE BLOCKING ONES, so a proof that stops below still carries it. This is
        # the half of #11 that answers "a proof that ignores a red gate proves less": it is not
        # ignored, it is reported — it simply does not authorise a halt.
        proof.findings.append(Finding(
            "validate", False, "\n".join(advisory_gates_failed),
            "declared `advisory: true`, so this does NOT hold pickup and does NOT block a merge — "
            "it is debt this project has chosen to carry visibly. Fix it or drop the gate; leaving "
            "it is a decision, not an oversight",
            advisory=True, brief="\n".join(briefs[said] for said in advisory_gates_failed)))
    if failed_gates:
        remedy = ("these are YOUR gates, on untouched `main`, inside the box. Failing here "
                  "means the box cannot reproduce your build — fix that before a ticket does "
                  "it for you")
        # A GATE THAT RAN OUT OF TIME IS NOT A BUILD THE BOX CANNOT REPRODUCE, and the generic
        # remedy sent the reader looking for a broken build that was never there.
        timeout_remedy = ("a gate stopped at its limit did not fail, it ran out of time; if it "
                          "passes in your CI given longer, give that gate a longer "
                          "`timeout_minutes` under `validate:` — a job gives the gate the same "
                          "limit")
        if stopped and len(stopped) == len(failed_gates):
            remedy = timeout_remedy
        elif stopped:
            remedy = f"{remedy}. And {timeout_remedy}"
        if cannot_run:
            remedy = _missing_tool_remedy(cannot_run[0][0], image, cannot_run[0][1],
                                          honours_image=p.honours_image)
        proof.findings.append(Finding(
            "validate", False, "\n".join(failed_gates), remedy,
            brief="\n".join(briefs[said] for said in failed_gates)))
        return proof
    # THE COUNT SAYS WHAT WAS ACTUALLY GREEN, never the total. Reporting "12 gate(s) green" when
    # one of them failed advisorily is the sentence a reader trusts and should not.
    green = len(validate) - len(advisory_gates_failed)
    proof.findings.append(Finding(
        "validate", True, f"{green} gate(s) green on untouched main"
        + (f"; {len(advisory_gates_failed)} advisory gate(s) failed and did not hold it"
           if advisory_gates_failed else "")))

    # ── the gates a DIFF would reach, which untouched main never does (C-35) ────────────────────
    #
    # EXECUTABILITY ONLY, and the asymmetry is deliberate. A per-component gate can be legitimately
    # non-green on untouched main — `pytest -q services/api` exits 5 when that component has no
    # tests yet — and this proof is a PRECONDITION OF PICKUP, so demanding green here would stop a
    # working deployment from picking up any work at all. What is never legitimate is a command the
    # box cannot execute: that is a tool the project declared and the image does not have, and it
    # is the exact failure this check was written for.
    missing = []
    for label, cmd in sorted(per_component.items()):
        rc, out = _run(cmd, label=f"{label}: {cmd}")
        if _cannot_run(rc, out):
            missing.append(f"{label}: `{cmd}` exited {rc}\n{_tail(out)}")
            briefs[missing[-1]] = _in_brief(missing[-1], out)
    if missing:
        proof.findings.append(Finding(
            "component gates", False, "\n".join(missing),
            "these gates run the moment a diff reaches that component — they never run on "
            "untouched main, so nothing had ever checked the tools existed. Install them in "
            "`setup:` (a `stack:` opts the component into that stack's preset gates, tools "
            "included) or drop the gate from the component",
            brief="\n".join(briefs[said] for said in missing),
        ))
        return proof
    proof.findings.append(Finding(
        "component gates", True,
        f"{len(per_component)} per-component gate(s) can run in this box"
        if per_component else "none declared beyond the repo-wide gates"))

    route = _harness_and_auth_findings(proof, p)

    # ── and the OTHER copy: the one the judging passes run, on the worker ─────────────────────────
    #
    # THE BOX'S HARNESS IS NOT THE SIZER'S (#247). Everything above is about the copy a job is
    # given; the pre-flight sizes a card on the worker's own. Measured 2026-10-23: the proof passed,
    # the worker's copy was too old for the model, and 23 of 23 cards went unsized.
    #
    # ADVISORY, WHATEVER IT SAID. A pickup is held by what a job needs, and the box just proved it
    # can build and test. Where the sizer cannot run, the door before the lane already decides
    # whether a card waits or starts unsized; holding every card here too would stop a deployment
    # that works today, for a pass no job makes.
    for asked in (p.judging_harnesses() if p.judging_harnesses is not None else []):
        who = f"{asked.where}, which the worker runs for: {', '.join(asked.roles)}"
        if asked.answered:
            proof.findings.append(Finding("judging harness", True, f"{who} — answered"))
            continue
        proof.findings.append(Finding(
            "judging harness", False, f"{who} — did not answer: {_tail(asked.detail)}",
            ("wait for the window to reset and re-run this if you want the answer; those passes "
             "pause on the same limit until then"
             if asked.cause == "rate_limit" else
             "this is the worker's own copy of the CLI, not the one the box runs: update it or "
             "sign it in on the worker, or give the role a model it can run (`beeverforge project "
             "set-model <project> <model> --role <role>`). Until it answers, those passes fail the "
             "same way: the tech lead's is the one that sizes a card"),
            advisory=True))

    # ── the trust store the harness will actually load ───────────────────────────────────────────
    #
    # THE ONE THAT SHIPPED. `v0.2.0` set `NODE_EXTRA_CA_CERTS` to a file the build created EMPTY,
    # and on the published images no agent call could reach the API at all (#122). Every station
    # above stayed green, and so did the one below: `curl` reads the system trust store and never
    # looks at that variable, while the harness ships its own runtime, does, and refuses an empty
    # PEM outright. Measured against the real endpoint with the exact broken file:
    #
    #     NODE_EXTRA_CA_CERTS=<empty file> curl … → http_code=405 ssl_verify=0
    #                                      curl … → http_code=405 ssl_verify=0
    #
    # Byte-identical. So the probe and the thing it is a proxy for do not share a trust store, and
    # nothing here had ever READ the file a runtime is being told to load. This does — it is the
    # difference between a variable that is set and a variable that is usable, and it still costs
    # zero tokens.
    if (extra := p.extra_ca()) is not None:
        trusted, message, remedy = extra
        proof.findings.append(Finding("extra CA", trusted, message, remedy, advisory=not trusted))

    counted = p.trust_files()
    if counted is None:
        pass                                  # this probe set cannot look inside; say nothing
    elif not counted:
        proof.findings.append(Finding(
            "trust store", True, "no trust-store variable is set inside the box"))
    else:
        broken = {n: c for n, c in counted.items() if c is not None and c < 1}
        unknown = [n for n, c in counted.items() if c is None]
        if broken:
            proof.findings.append(Finding(
                "trust store", False,
                ", ".join(f"{n} names {'no file' if c < 0 else 'a file with no certificate in it'}"
                          for n, c in sorted(broken.items())),
                "a runtime told to load extra roots from that file will refuse to make ANY "
                "connection — and `curl` will not, because it reads the system store and ignores "
                "these variables, so the network check below passes while every agent call dies. "
                "Point the variable at a file that holds certificates, or unset it: an empty value "
                "is dropped exactly as an unset one, so it must be unset where the box's "
                "environment is built, not blanked",
            ))
        else:
            detail = ", ".join(f"{n}: {c if c is not None else 'uncounted'}"
                               for n, c in sorted(counted.items()))
            proof.findings.append(Finding("trust store", True, f"{detail} certificate(s)"))
        for n in unknown:
            log.info("could not count the certificates in %s inside the box", n)

    _network_finding(proof, p, route)

    proof.ok = not proof.failures()
    return proof


def _default_route():
    """The route for a `Probes` that did not supply one — resolved from the environment exactly
    as the real probe does, so an older caller keeps the behaviour it had."""
    from beeverforge.adapters.agent.routes import resolve_route

    return resolve_route(None)


def presence_script(names: tuple[str, ...]) -> str:
    """A shell line that echoes the NAME of each variable that is set, and never its value.

    The proof is written to a file, logged, and rendered in the panel. A probe that echoed `$VAR`
    instead of `VAR` would put a live credential in all three, from the one component whose whole
    purpose is to be safe to run before anything else does."""
    return "; ".join(f'[ -n "${n}" ] && echo {n}' for n in names) + "; true"


def trust_script(names: tuple[str, ...] = TRUST_VARS) -> str:
    """A shell script that prints `NAME <count>` for each of these variables that is SET, and
    NEITHER the path it holds NOR a byte of the file.

    `-1` means the variable names a file that is not there; an empty count means the file could not
    be read. The counted thing is `BEGIN CERTIFICATE`, because that marker is the floor every PEM
    parser agrees on — a file with none of them is one no TLS stack will load, which is the whole
    finding. Reading the FILE and not the variable is the point: `NODE_EXTRA_CA_CERTS` being set
    was never in doubt on the deployment where this shipped."""
    lines = []
    for n in names:
        lines.append(
            f'if [ -n "${n}" ]; then\n'
            f'  if [ -f "${n}" ]; then\n'
            f'    echo "{n} $(grep -c \'BEGIN CERTIFICATE\' "${n}" 2>/dev/null || true)"\n'
            f'  else echo "{n} -1"; fi\n'
            f'fi'
        )
    return "\n".join(lines) + "\ntrue"


def _route_names(route) -> tuple[str, ...]:
    """Every variable name the route would accept — asked about by NAME, answered by presence."""
    names = [name for group in route.requires for name in group]
    # the names the route carries and demands of nobody: Foundry's key and model ids (#1235)
    names.extend(route.optional)
    # the gateway is chosen by its URL, which no requirement lists, and the box withholds it (#885).
    # `taken`, because under `declared` the route is still the gateway, and the box that does not
    # hold its URL calls Anthropic with the gateway's key (#1235)
    if route.taken == "gateway":
        names.insert(0, "ANTHROPIC_BASE_URL")
    return tuple(dict.fromkeys(names))


def _provider_vars() -> tuple[str, ...]:
    """Every provider variable the worktree box withholds unless `box.env` names it (#472, #885)."""
    from beeverforge.adapters.sandbox.worktree import _PROVIDER_ROUTE_VARS, _PROVIDER_SWITCH_VARS

    return tuple(dict.fromkeys(_PROVIDER_SWITCH_VARS + tuple(_PROVIDER_ROUTE_VARS)))


def _withheld_set_on(worker: dict[str, str], route) -> tuple[str, ...]:
    """The provider variables set on the worker, to be asked about inside the box."""
    return tuple(n for n in _provider_vars() if (worker.get(n) or "").strip()
                 and n not in _route_names(route))


def _withheld_not_in(route, present: dict[str, str],
                     worker: dict[str, str]) -> tuple[list[tuple[str, ...]], list[str]]:
    """The provider variables the box withholds, named so the operator can put them in `box.env`.

    Both readings are limited to the worktree box's own lists (`worktree._PROVIDER_SWITCH_VARS`
    and `_PROVIDER_ROUTE_VARS`, #885), so this names what that box withholds and nothing else:

    - `needed`, the route's requirement groups the box does not satisfy and that hold a withheld
      name. A group is kept whole, because any one of its names will do;
    - `others`, every other provider variable that IS set on the worker and is not set inside the
      box. The route does not need it, so it is said of the machine, never of the route (review of
      CORE!990, where `AWS_REGION` on the anthropic route was said to select it).

    Both come in the lists' own order, never a set's, so the sentence reads the same every run."""
    withheld = _provider_vars()
    held = {name for name, value in present.items() if (value or "").strip()}
    wanted = [group for group in route.requires if not held.intersection(group)]
    if route.taken == "gateway" and "ANTHROPIC_BASE_URL" not in held:
        wanted.insert(0, ("ANTHROPIC_BASE_URL",))
    needed = [group for group in wanted if any(name in withheld for name in group)]
    asked = {name for group in needed for name in group}
    others = [n for n in withheld
              if (worker.get(n) or "").strip() and n not in held and n not in asked]
    return needed, others


def _either(group: tuple[str, ...]) -> str:
    """One requirement group: any of its names will do, as `AuthRoute.missing` reads it."""
    return group[0] if len(group) == 1 else "either " + " or ".join(group)


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _all_of(needed: list[tuple[str, ...]]) -> str:
    return _and([_either(group) for group in needed])


def _withheld_sentences(route, needed: list[tuple[str, ...]],
                        others: list[str]) -> tuple[str, str]:
    """The `harness auth` advisory: a cause and a remedy for what the route needs, and a cause and
    a remedy for what only this machine sets."""
    said: list[str] = []
    remedies: list[str] = []
    if needed:
        need = _all_of(needed)
        said.append(
            f"this machine's environment selects the {route.name} route, and this box does not "
            f"hold {need}: it hands the harness a provider variable only when the project's "
            f"`box.env` names it, so the harness in this box does not take the {route.name} route "
            f"as this machine does")
        remedies.append(
            f"if this project reaches its model through {route.name}, name {need} in its "
            f"`box.env` and run this again. If the switch is set for another project on this "
            f"machine, change nothing: the harness in this box signs in with the login on this "
            f"machine, or with a token variable that reaches it")
    if others:
        one = len(others) == 1
        said.append(
            f"this machine sets {_and(others)} and this box does not hold {'it' if one else 'them'}"
            f": the box hands a provider variable over only when the project's `box.env` names it")
        remedies.append(
            f"if this project uses {others[0]}, name it in its `box.env` and run this again; if it "
            f"is set for another project or for this machine's own tools, change nothing" if one
            else f"name in the project's `box.env` each of {_and(others)} that this project uses "
                 f"and run this again; one set for another project or for this machine's own tools "
                 f"needs nothing")
    return "; ".join(said), ". ".join(r[0].upper() + r[1:] if i else r
                                     for i, r in enumerate(remedies))


def _asks_the_harness(p: Probes, missing) -> bool:
    """Whether `prove` asks the harness its one question (#740).

    Every box is asked; a box that runs an image is not asked when the route check already found
    variables missing, because that finding names the cause and there is nothing to ask with."""
    return p.harness_answers is not None and (not p.honours_image or not missing)


#: The variable a Foundry project names to be handed an Entra ID token the worker mints (#1236).
_TOKEN = "ANTHROPIC_FOUNDRY_AUTH_TOKEN"

_MINT_REMEDY = (
    "give the machine the worker runs on a managed identity (or `az login` where it runs), and "
    "give that identity the Foundry User role (formerly Azure AI User) or Cognitive Services User "
    "on the Foundry resource; `beeverforge doctor` says which source answered and for how long — "
    "docs/setup/foundry.md §1. Or name ANTHROPIC_FOUNDRY_API_KEY instead of the token")


def _credential_said(route) -> str:
    """` — with …` naming the credential a Foundry route takes, and nothing for a route that has
    one way in. What was proven, said as what it is: "complete" reads the same over a key and over
    an identity, and the two are repaired in different places (#1236)."""
    return {
        "key": " — it signs in with an API key (ANTHROPIC_FOUNDRY_API_KEY)",
        "entra": f" — it signs in with an Entra ID token the worker mints from its own identity "
                 f"({_TOKEN})",
        "ambient": " — it signs in with the Entra ID credentials the box itself holds: `box.env` "
                   "names neither a key nor the token",
    }.get(getattr(route, "credential", ""), "")


def _token_not_handed(route, present: dict[str, str]) -> bool:
    """Whether `route` is a project's choice of the minted token and the box holds none."""
    return (getattr(route, "credential", "") == "entra"
            and not (present.get(_TOKEN) or "").strip())


def _foundry_refusal(route, detail: str) -> str:
    """The remedy for a Foundry refusal, by what Foundry said and by the credential in use.

    A 401 AND A 403 ARE TWO REPAIRS (#1236). The token was not accepted (missing, expired, for
    another audience) or it was and the identity has no role on the resource, and the second is the
    one an operator who just disabled key access meets first: a key's refusal says nothing of
    roles, and sending a key project to assign one is sending it to repair what is not broken."""
    said = (detail or "").lower()
    if route.credential == "key":
        return ("the resource refused ANTHROPIC_FOUNDRY_API_KEY: check it is the resource's "
                "current key, and that local authentication has not been disabled on the resource, "
                "which answers every key with a 401 (docs/setup/foundry.md §3). A deployment "
                "with key access off runs on an Entra ID token instead")
    if route.credential != "entra":
        return ""
    if any(word in said for word in ("403", "forbidden", "permission denied", "permissiondenied",
                                     "authorization failed", "authorizationfailed")):
        return ("the token was accepted and the identity it was minted for has no role on the "
                "Foundry resource: assign it Foundry User (formerly Azure AI User) or Cognitive "
                "Services User on the resource, wait up to five minutes for the assignment to "
                "apply, and run this again — `beeverforge doctor` names the source that answered; "
                "docs/setup/foundry.md §1")
    return ("the token was refused: it must be for https://ai.azure.com and unexpired (a pass is "
            "bounded by the life its token has left, and an `az` login's lives about an hour); "
            "`beeverforge doctor` says whether the worker can mint one and from what — "
            "docs/setup/foundry.md")


def _answer_auth_remedy(p: Probes, route, detail: str = "") -> str:
    """The remedy when the harness refused the credential, chosen by the kind of box — and, on a
    Foundry route, by what Foundry said (#1236)."""
    if remedy := _foundry_refusal(route, detail):
        return remedy
    if p.honours_image:
        return _image_auth_remedy(route.name)
    return (f"this box runs the harness as you, with the login on this machine — run "
            f"`{p.harness_name()}` yourself and sign in, then re-run this. A card picked up "
            f"now would spend a pass and die on the same line.")


def _image_auth_remedy(route: str) -> str:
    """The remedy when the harness inside a box that runs an image cannot authenticate (#740).

    There is no login on this machine to sign in with: the box carries the credential the worker
    hands it. TWO THINGS CAN BE WRONG, AND IN #740 IT WAS THE SECOND. The token was valid: harness
    2.1.326 accepted it under the same organisation requirement, and 2.1.309, the version in the
    worker image's toolbox, refused it. A remedy that named the credential alone would have sent
    the reporter to replace a token that worked. So both are named.

    It does not say the credential arrived. The route station above says what it saw, and it
    passes without having seen a variable when the route names none or the box did not answer the
    presence probe; the question is asked then too."""
    return (f"the harness could not authenticate inside the box with the credential the {route} "
            f"route gives it there. Either the credential is not one this harness accepts — "
            f"replace it in the worker's environment, or name another variable in the project's "
            f"`box.env` — or this version of the harness refuses one that a newer version "
            f"accepts, and the box's harness comes with the worker image. Then re-run this. A "
            f"card picked up now would spend a pass and die on the same line.")


def _tail(out: str, lines: int = 20) -> str:
    return "\n".join((out or "").splitlines()[-lines:])


#: The words the usual tools say a failure with; and a count of none (`0 Error(s)`), no failure.
_A_FAILURE = re.compile(r"\b(?:error|errors|failed|failure|fatal|exception|denied|refused|cannot|"
                        r"could not|unable to|not found|no such)\b", re.I)
_NO_FAILURE = re.compile(r"\b0 (?:errors?|failed|failures?)\b|\b(?:errors?|failed|failures?): 0\b",
                         re.I)
#: What is kept of one line of a command's output, and of the command itself, in a finding's brief.
_BRIEF_LINE = 240


def _what_failed(line: str) -> str:
    """The part of a failing line two projects of one solution share: from the word that says the
    failure on, without MSBuild's trailing `[project]`. The path before it is each project's own."""
    said = _A_FAILURE.search(line)
    return re.sub(r"\s*\[[^\]]*\]$", "", line[said.start():] if said else line)


def _in_brief(line: str, out: str) -> str:
    """A finding's `line` with the command's output, which it ends with, said in one line: the first
    line of the WHOLE output that says a failure, how many lines repeat it, and how many say
    another. A restore that cannot reach its source says the same thing once per project, and the
    twenty lines `message` keeps are twenty copies of it."""
    def short(text: str) -> str:
        text = " ".join(text.split()).replace("`", "'")
        return text if len(text) <= _BRIEF_LINE else text[:_BRIEF_LINE - 1] + "…"

    head = " ".join(line.removesuffix("\n" + _tail(out)).split())
    head = head if len(head) <= 2 * _BRIEF_LINE else head[:2 * _BRIEF_LINE - 1] + "…"
    printed = [row for row in (out or "").splitlines() if row.strip()]
    if not printed:
        return f"{head}. It printed nothing"
    failing = [row for row in printed if _A_FAILURE.search(row) and not _NO_FAILURE.search(row)]
    if not failing:
        return f"{head}. The last line it printed: `{short(printed[-1])}`"
    said = [_what_failed(row) for row in failing]
    same = said.count(said[0]) - 1
    others = len(said) - 1 - same
    more = [f"{same} more line{'' if same == 1 else 's'} say{'s' if same == 1 else ''} the same"
            ] * bool(same) + [f"{others} other line{'' if others == 1 else 's'} "
                              f"say{'s' if others == 1 else ''} a failure"] * bool(others)
    return (f"{head}. The first failure it printed: `{short(failing[0])}`"
            + (f" ({', and '.join(more)})" if more else ""))


def _killed_after(out: str) -> str:
    """The seconds the box's own timeout line says it stopped a command at, else `?`."""
    found = re.search(rf"{re.escape(TIMEOUT_MARKER)} killed after (\d+)s", out or "")
    return found.group(1) if found else "?"


def is_valid(proof: Proof, *, digest: str, toolbox: str, commands_hash: str) -> bool:
    """Whether a recorded proof still describes the world (ADR-0037 D5).

    Three things can move underneath it: the client republishes their image, we pin a new harness,
    they edit `setup:` or `validate:`. Any of them and the proof is about a box that no longer
    exists. That expiry is what separates an invariant from an onboarding checkbox."""
    return bool(
        proof.ok
        and proof.digest == digest
        and proof.toolbox == toolbox
        and proof.commands_hash == commands_hash
    )


def _red_set_of(data: dict) -> tuple[dict[str, list[str]] | None, str, str]:
    """The stored red sets, their commit and image out of a proof document: ALL or NOTHING. A file
    written before #1144 has none of it, and a damaged one (not a map of lists of strings, no
    commit, no image) is read as the same absence — never as an empty set, which would say the base
    was green."""
    gates, commit, image = data.get("red_gates"), data.get("red_commit"), data.get("red_image")
    if (isinstance(gates, dict)
            and all(isinstance(k, str) and isinstance(v, list)
                    and all(isinstance(i, str) for i in v) for k, v in gates.items())
            and isinstance(commit, str) and commit and isinstance(image, str)):
        return {k: list(v) for k, v in gates.items()}, commit, image
    return None, "", ""


def _stored_red_set(path: Path) -> tuple[dict[str, list[str]] | None, str, str]:
    """What the record at `path` holds as red sets, or (None, "", "") when it holds none or cannot
    be read."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None, "", ""
    return _red_set_of(data) if isinstance(data, dict) else (None, "", "")


def current_image(proof: Proof) -> str:
    """The image identity the box would run now, in the terms `Proof.red_image` is kept in: the
    digest a local read gives (never a pull), the proof's own when that cannot be read, and "" for
    a box that runs no image."""
    return (_current_digest(proof.image) or proof.digest) if proof.image else ""


def save(proof: Proof, *, root: Path | None = None) -> Path | None:
    """Record a proof where the poller can find it. `None` when it could not be written.

    NEVER RAISES, AND NOW NEVER LIES EITHER. An unwritable proof directory must not fail a proof
    that succeeded — that reasoning was right and stays. What was wrong is that it returned the
    path REGARDLESS, so the caller printed *"PROVEN — … (recorded at "
                                            "/var/lib/beeverforge/proofs/p.json)"*
    about a file that does not exist. The `log.warning` below is invisible from the CLI, which
    configures no logging at all.

    THAT ONE LINE EXPLAINS A DISAGREEMENT THAT LOOKED LIKE THREE SEPARATE BUGS. An audit measured
    `beeverforge doctor` saying *"OK — can run a "
                                 "ticket"*, `box_prove.gate_reason` saying *"the box has
    never been proven"*, and the poller holding pickup — all at the same instant on the same
    project. The proof HAD succeeded and nothing was recorded, so the gate was right and the
    operator had been told otherwise.

    And it is the exact scene this platform is sold into: the BeeverForge tech-lead running this
    beside the client's developers, reading PROVEN, and the first ticket then sitting still."""
    path = (root or _proof_dir()) / f"{proof.project}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict[str, object] = {
            "project": proof.project, "image": proof.image, "ok": proof.ok,
            "digest": proof.digest, "toolbox": proof.toolbox,
            "commands_hash": proof.commands_hash, "at": proof.at,
            "toolchain": proof.toolchain, "harness": proof.harness, "stale": proof.stale,
        }
        if proof.findings is not None:
            doc["findings"] = [f.to_dict() for f in proof.findings]
        # A RUN THAT MEASURED NO RED SET LEAVES THE EARLIER ONE AS IT WAS (#1144): it is keyed by
        # its commit, so it can never be read for another base, and a failed run is no reason to
        # forget what an earlier one did measure — but only one measured in THIS proof's image: a
        # set from another image describes another box and is dropped, not carried across.
        red_gates, red_commit, red_image = proof.red_gates, proof.red_commit, proof.red_image
        if red_gates is None:
            red_gates, red_commit, red_image = _stored_red_set(path)
            if red_image != proof.digest:
                red_gates, red_commit, red_image = None, "", ""
        if red_gates is not None:
            doc["red_gates"], doc["red_commit"], doc["red_image"] = (
                red_gates, red_commit, red_image)
        # written whole to a file of its own and moved into place, so a reader never meets half
        # of it and a crash leaves the earlier record
        partial = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            partial.write_text(json.dumps(doc, indent=2, sort_keys=True))
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not record the proof for %s at %s (%s)", proof.project, path, exc)
        return None
    return path


def load(project: str, *, root: Path | None = None) -> Proof | None:
    """The recorded proof, or None. A malformed record is no proof — never a crash.

    THREE-STATE DISCIPLINE FOR FINDINGS: a proof saved before findings were persisted carries no
    'findings' key, which loads as `findings = None` (not recorded) — NEVER as `[]`. Collapsing the
    two would make every legacy proof falsely claim it had zero advisory findings."""
    path = (root or _proof_dir()) / f"{project}.json"
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("the proof for %s at %s is unreadable (%s) — treating it as absent",
                    project, path, exc)
        return None
    if not isinstance(data, dict):
        return None
    raw_findings = data.get("findings")
    findings = (
        [Finding.from_dict(f) for f in raw_findings if isinstance(f, dict)]
        if raw_findings is not None and isinstance(raw_findings, list)
        else None
    )
    red_gates, red_commit, red_image = _red_set_of(data)
    return Proof(project=data.get("project", project), image=data.get("image", ""),
                 ok=bool(data.get("ok")), digest=data.get("digest", ""),
                 toolbox=data.get("toolbox", ""),
                 commands_hash=data.get("commands_hash", ""), at=data.get("at", ""),
                 toolchain=data.get("toolchain", ""), harness=data.get("harness", ""),
                 findings=findings,
                 stale=str(data.get("stale", "") or ""), red_gates=red_gates, red_commit=red_commit,
                 red_image=red_image)


def mark_stale(project: str, why: str, *, root: Path | None = None) -> int:
    """Say, on every recorded proof of `project` (its own and each foreign repository's), that it
    no longer describes the box — so the gate holds with `why` and the worker proves again (#569).

    NEVER RAISES, and counts the proofs it marked: the image is already written when this runs, and
    an unwritable proofs directory must not turn a saved setting into a refusal. `save` says why a
    proof could not be written."""
    folder = root or _proof_dir()
    try:
        names = [project] + sorted(p.stem for p in folder.glob(f"{project}--*.json"))
    except OSError as exc:
        log.warning("could not list the proofs of %s to mark them stale (%s)", project, exc)
        return 0
    marked = 0
    for name in names:
        proof = load(name, root=root)
        if proof is None or proof.stale == why:
            continue
        proof.stale = why
        marked += 1 if save(proof, root=root) else 0
    return marked


# ── one project's proof, asked: the `box_prove` row's work (#237, ADR-0039) ─────────────────────
#
# WHAT `beeverforge box prove` DID, IN ONE PLACE. The command resolved the repository's view, the
# box and the image, took the key before a `--ref` checkout, proved and recorded — inside the CLI,
# so nothing else could ask for a proof. This is that body, called by the row for the shell's own
# `box prove` and by the worker's activity for everybody else; the command renders what it answers.

#: How a proof that was asked for stands. `RUNNING` is the worker's: the row answered its handle.
PROVEN, NOT_PROVEN, RUNNING = "proven", "not_proven", "running"

#: One proof on the worker: the image pulled, the client's `setup:` and every gate, each gate
#: bounded by its own limit (`gate_timeout`). The flight is the workflow's, strictly longer.
PROOF_CEILING = timedelta(hours=2)
PROOF_HEARTBEAT = timedelta(minutes=2)

#: How often the watcher over an abandoned proof looks whether the proof has ended on its own.
_WATCH_SLICE = 1.0
PROOF_FLIGHT = PROOF_CEILING + timedelta(minutes=15)

#: Who hears a proof while it runs: `(kind, text)`, kind one of `said` (a line of the answer's own,
#: before it), `start` and `line` (`prove`'s `on_stage`). A context variable rather than a
#: parameter, because the proof is asked through the action layer, whose values are what a JSON
#: caller could send: the shell sets it around the row and `asyncio.to_thread` carries it over.
_LISTENER: ContextVar[Callable[[str, str], None] | None] = ContextVar("box_prove_listener",
                                                                      default=None)


@contextmanager
def watching(listener: Callable[[str, str], None]):
    """Hear every proof asked in this context while it runs — the terminal's live half."""
    token = _LISTENER.set(listener)
    try:
        yield
    finally:
        _LISTENER.reset(token)


@dataclass(frozen=True)
class Here:
    """The shell's own `box prove`, proving in its process: the project it resolved, and how it
    records what it proved — where THIS process's poller and doctor read."""

    project: object
    record: Callable[[Proof], Path | None]
    #: The name the command was given — the registry's key, which is not always `project.name`.
    name: str = ""


#: Set only by `beeverforge box prove`, around the row. WHERE A PROOF RUNS IS NOT A TRANSPORT'S
#: NAME: `via == "cli"` is also `beeverforge act` on an operator's laptop, whose proof would be
#: recorded in a PROOF_DIR no worker reads. A context variable, because a JSON caller cannot send
#: one — no transport can ask to be proven in the request.
_HERE: ContextVar[Here | None] = ContextVar("box_prove_here", default=None)


@contextmanager
def proving_here(project, *, record: Callable[[Proof], Path | None], name: str = ""):
    """Every `box_prove` asked in this context is proven in this process, of `project` — asked
    under `name`, the registry key the command was given (the project's own name when omitted)."""
    token = _HERE.set(Here(project=project, record=record,
                           name=name or getattr(project, "name", "")))
    try:
        yield
    finally:
        _HERE.reset(token)


def here() -> Here | None:
    """The shell proving in its own process, or None: the proof belongs on the worker."""
    return _HERE.get()


def _tell(kind: str, text: str) -> None:
    """A line for whoever is watching. A listener that fails is logged, never the proof's."""
    listener = _LISTENER.get()
    if listener is None:
        return
    try:
        listener(kind, text)
    except Exception as exc:  # a status line is worth less than the proof it describes
        log.warning("a proof's progress could not be told (%s)", exc)


def workflow_id(key: str, ref: str = "", image: str = "", sandbox: str = "") -> str:
    """The id one proof runs under on the worker: one flight per key, ref, image and box, so a
    second ask for the same thing while it runs joins it — and an ask for another image or box
    never joins a proof that measures something else. HASHED, never truncated or spelled: a ref is
    a branch somebody typed."""
    return "box-prove-" + hashlib.sha256(
        f"{key}\n{ref}\n{image}\n{sandbox}".encode()).hexdigest()


def document(proof: Proof) -> dict:
    """The proof as an answer: what passed, what failed, and every finding by its name."""
    findings = list(proof.findings or [])
    return {"project": proof.project, "image": proof.image, "ok": proof.ok,
            "digest": proof.digest, "at": proof.at,
            "passed": [f.check for f in findings if f.ok],
            "failed": [f.check for f in proof.failures()],
            "advisory": [f.check for f in proof.advisories()],
            "findings": [f.to_dict() for f in findings]}


@dataclass(frozen=True)
class Run:
    """One proof asked of a project, as it ended. `refused` is the sentence when nothing was
    measured — `busy` when it is because a proof of the same key is running here."""

    key: str
    ref: str = ""
    proof: Proof | None = None
    recorded_at: Path | None = None
    refused: str = ""
    busy: bool = False

    @property
    def state(self) -> str:
        return PROVEN if self.proof is not None and self.proof.ok else NOT_PROVEN

    def sentence(self) -> str:
        if self.refused:
            return self.refused
        verdict = "PROVEN" if self.state == PROVEN else "NOT PROVEN"
        if self.ref:
            return f"{verdict} — {self.key} measured on {self.ref!r}; nothing was recorded"
        if self.recorded_at is None:
            return f"{verdict} — {self.key}, and the proof could NOT be recorded"
        return f"{verdict} — {self.key} (recorded at {self.recorded_at})"


def _the_cause(exc: Exception) -> str:
    """Why a `ref`'s manifest could not be read, for the one sentence a proof refuses with.

    REDACTED, THEN CUT: a failed clone's text carries its URL, token and all, and this sentence
    reaches whoever asked — through the panel's route too. A REFUSAL WHOLE (#733): its remedy is
    at the end, and the local path it names holds no token."""
    from beeverforge.runtime.boxed_job import redact

    cause = redact(str(exc))
    return cause if isinstance(exc, gitowner.Refused) else cause[:200]


def _the_open_proposal(view) -> str | None:
    """The URL of the open pull request that brings the manifest of `view`'s repository, `""` for
    none, `None` when the forge could not be asked. Never raises."""
    try:
        from beeverforge.adapters.forge.registry import build_forge
        from beeverforge.credentials import deployment_forge_token, forge_token_for
        from beeverforge.onboarding.propose_manifest import already_proposed
        from beeverforge.runtime.card_repo import _default_repo

        token = forge_token_for(view) or deployment_forge_token(view)
        return already_proposed(build_forge(view, token=token), _default_repo(view))
    except Exception as exc:  # noqa: BLE001 — the sentence is told without it
        log.info("could not ask the forge for the open manifest proposal (%s)",
                 type(exc).__name__)
        return None


def _nothing_to_prove_yet(key: str, view, exc: FileNotFoundError) -> str:
    """The sentence for a repository whose main line has no manifest: the state it is in, that it
    is no fault of the platform, and either the pull request that brings it or how one is made."""
    said = f"{key} has no manifest on its main line yet, so there is nothing to prove"
    if proposal := _the_open_proposal(view):
        return (f"{said}. The pull request that brings it is still open: {proposal} — merge it "
                f"and prove again. This is no fault of the platform.")
    return f"{said}. {exc} This is no fault of the platform."


def prove_the_box(project, *, repo: str = "", ref: str = "", image: str = "",
                  sandbox: str = "", record: Callable[[Proof], Path | None] | None = None,
                  abandoned: threading.Event | None = None) -> Run:
    """Prove `project`'s box — another of its repositories with `repo`, a branch's manifest with
    `ref` — and record the proof with `record` (`save` by default) unless it was a `ref`'s. Never
    raises for what a person can fix: a `ref` whose manifest cannot be read, or a proof of the key
    already running, is `refused`.

    A REF PROOF IS A MEASUREMENT, NOT AN AUTHORISATION. `save` writes where the POLLER looks; a
    branch recorded there would satisfy the gate that holds pickup on the BASE branch, unlocking
    work against a manifest nobody merged.

    `abandoned` is the worker's: set when the engine gave the activity up (its ceiling passed, or
    it was cancelled). A thread cannot be killed, so the body stops itself — no command is started
    after it, the key's lock is let go, and nothing is recorded for a proof nobody is waiting on."""
    import re as _re

    record = save if record is None else record

    from beeverforge.adapters.sandbox.registry import installed_box_traits
    from beeverforge.factory import resolve_box_image, resolve_repo_path
    from beeverforge.loader import load_manifest
    from beeverforge.runtime.temporal.io import default_sandbox

    key, view = project.name, project
    if repo:
        # C-18: the card's-eye view of the project — forge/ci swapped to that repository, the
        # checkout and the proof keyed so two repos never share either. THE KEY COMES FROM THE
        # VIEW, never recomputed from the raw flag: a bare name resolves to the DEFAULT repository
        from beeverforge.runtime.card_repo import repository_view

        view, key = repository_view(project, repo)
        if key == project.name:
            _tell("said", f"· --repo {repo} names the project's default repository — proving it "
                          f"under its own key")
    box_kind = (sandbox or "").strip().lower() or default_sandbox()
    resolved = resolve_box_image(view, explicit=image or None, sandbox=box_kind)
    # NAME THE BOX, not only the image (ADR-0049 D9): a worktree proof has no image at all
    runs_an_image = installed_box_traits(box_kind).honours_image
    _tell("said", f"proving {key} in the {box_kind} box"
          + (f" on {resolved}…\n" if runs_an_image and resolved else "…\n"))

    ref_root, ref_manifest, held = None, None, None
    if ref:
        # THE KEY BEFORE THE `ref` CHECKOUT (engineering lessons §12): `resolve_repo_path` removes
        # and re-adds `<cache>/worktrees/<key>@<ref>`, the tree a running proof of this key reads.
        # The lock is re-entrant for this thread, so `box_probes` takes it again at depth 2.
        try:
            held = _hold_the_proof_of(key)
        except ProveBusy as exc:
            return Run(key=key, ref=ref, refused=exc.sentence, busy=True)
        # A KEY OF ITS OWN: syncing a branch under the default key would REPLACE the base
        # branch's checkout with it, and the next proof would measure a branch reporting the base
        safe = _re.sub(r"[^A-Za-z0-9._-]", "-", ref)
        try:
            ref_root = resolve_repo_path(view, cache_key=f"{key}@{safe}", ref=ref)
            ref_manifest = load_manifest(view, repo_root=ref_root)
        except Exception as exc:  # one sentence, the cause, never a traceback
            cause = _the_cause(exc)
            log.warning("the manifest of %s on %r could not be read (%s)", key, ref, cause)
            _let_go(held)
            return Run(key=key, ref=ref,
                       refused=f"could not read {namespace.MANIFEST} on {ref!r} "
                               f"({cause}) — check that the branch exists on the forge "
                               f"and carries the file. Nothing was changed.")
    try:
        with box_probes(view, resolved, key=key, sandbox=box_kind,
                        repo_path=ref_root, manifest=ref_manifest, start_from=ref,
                        **({} if abandoned is None else {"abandoned": abandoned})) as probes:
            proof = prove(key, resolved, probes, on_stage=_tell)
    except ProveBusy as exc:
        # BEFORE `save`: a refused proof measured nothing, and recording it as failed would hold
        # the pickup the running proof is about to decide
        return Run(key=key, ref=ref, refused=exc.sentence, busy=True)
    except FileNotFoundError as exc:
        # NO MANIFEST ON THE MAIN LINE IS A STATE: the onboarding's pull request is not merged yet.
        # It is said, and nothing is recorded: no proof was taken, so none is held against it.
        log.info("%s has no manifest to prove: %s", key, exc)
        return Run(key=key, ref=ref, refused=_nothing_to_prove_yet(key, view, exc))
    finally:
        _let_go(held)
    if abandoned is not None and abandoned.is_set():
        # THE FAILED WORKFLOW'S PROOF, MEASURED PARTLY OR NOT AT ALL: recording it would replace a
        # real proof with one whose commands were refused, or a late one with an older manifest's
        return Run(key=key, ref=ref, refused=f"the proof of {key} was abandoned — nothing was "
                                             f"recorded")
    where = None if ref else record(proof)
    if not ref:
        _re_check_the_hold(key, proof)
    return Run(key=key, ref=ref, proof=proof, recorded_at=where)


def restore(project) -> Finding | None:
    """Run `project`'s `setup:` in its box now, and say how it went: the first half of a proof,
    for whoever asks whether the feeds still answer (#1289). None when the manifest declares no
    `setup:`. NOTHING IS RECORDED: the proof on record is what pickup reads, and this ran no gate.
    Raises `ProveBusy` while a proof of the project runs, whose box it would take."""
    from beeverforge.factory import resolve_box_image
    from beeverforge.runtime.temporal.io import default_sandbox

    box_kind = default_sandbox()
    image = resolve_box_image(project, sandbox=box_kind)
    with box_probes(project, image, key=project.name, sandbox=box_kind) as p:
        setup = p.setup_commands()
        if not setup:
            return None
        rc, out = p.run_in_box("true")
        if rc != 0:
            return _box_did_not_start(p, out)
        held = _what_setup_starts_from(p, setup)
        if held is not None and not held.ok and not held.advisory:
            return held
        ran = _setup_with_its_credential(
            p, setup, image, lambda cmd, label, timeout=None: p.run_in_box(cmd))
        return next((f for f in ran if not f.ok), ran[-1])


def _re_check_the_hold(key: str, proof: Proof) -> None:
    """A proof of the base takes off the project's red-base hold the tests it measured green
    (#1145). Never raises: a hold that cannot be re-checked stays up."""
    try:
        from beeverforge.orchestrator import base_red_hold

        base_red_hold.reconcile(key, proof)
    except Exception as exc:  # the proof stands; the hold stays as it was
        log.warning("could not re-check the base-red hold of %s (%s) — it stays up", key,
                    str(exc)[:160])


# ── the real probes ─────────────────────────────────────────────────────────────────────────────

def _the_forge_to_read_the_base_from(project, repo_path: Path | None) -> str | None:
    """The forge's URL when the project is registered by one, as a job passes it (`push_remote`),
    so the proof's box reads the base from the forge and not from the cache, which holds the
    registry's base branch or the default branch alone. None for a local path, or a proof of a
    checkout that is not the project's own: the base is then read from that repository."""
    from beeverforge.factory import looks_like_a_clone_url

    raw = (getattr(project, "repo_path", "") or "").strip()
    if repo_path is not None or not looks_like_a_clone_url(raw):
        return None
    try:
        from beeverforge.adapters.forge.registry import build_forge
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        token = forge_token_for(project) or deployment_forge_token(project)
        return build_forge(project, token=token).push_remote() or raw
    except (ValueError, RuntimeError, OSError) as exc:
        # No forge to build or mint for: the proof reads the clone, as before.
        log.info("no forge to read the proof's base from (%s)", type(exc).__name__)
        return None


@contextmanager
def box_probes(project, image: str, *, repo_path: Path | None = None, manifest=None,
               key: str | None = None, sandbox: str | None = None,
               abandoned: threading.Event | None = None, start_from: str = ""):
    """The live probes, over a REAL box — the same `ContainerSandbox` a job gets.

    ONE CONTAINER FOR THE WHOLE PROOF, and the first real run is why this is stated. The first
    version issued a separate `docker run --rm` per command, so `pip install pytest` installed into
    a container that then exited and `pytest` ran in a fresh one without it: setup was useless by
    construction and the proof failed for a reason it had itself created.

    Reusing `ContainerSandbox` rather than approximating it is the stronger form of the same point.
    A proof taken in a lookalike proves the lookalike — this way the mounts, the network, the
    limits, the container naming and the toolbox mount are the ones the job will have, because
    they are produced by the same code.

    `start_from` is the branch a `--ref` proof was cut from: the checkout holds that branch, not the
    manifest's `base_branch`, which may be a main line nobody has fetched into it.

    `repo_path` / `manifest` / `key` exist for C-18: one product, N repositories, and each
    repository's box must be provable on ITS OWN manifest against ITS OWN checkout (a proof
    taken on the API repo says nothing about the web repo's toolchain). Absent, all three derive
    exactly as they always did — the single-repo path is byte-for-byte unchanged. `key` also
    names the proof container, so two repos' proofs cannot collide on one docker name.

    The key (the project's name when `key` is absent) also names the proof's BRANCH, and with it
    the worktree box's directory, so two projects never share a tree. And one key is proven once
    at a time on this machine: a second proof of a key already being proven, from this process
    or another (the CLI beside the worker), raises `ProveBusy` before the checkout is synced or a
    box is built, rather than removing the first one's box. The lock is re-entrant for the THREAD
    that holds it (`util/filelock.py`), so a nested proof of one key on one thread is not refused;
    no door nests them.

    `abandoned`, when set, ends the proof's commands: the box runs nothing more (each answers one
    sentence at once, so `prove` runs out of commands), and the lock is let go as the box is cleaned
    up. It is how a proof the engine has given up on stops holding the key.
    """
    import subprocess

    from beeverforge.adapters.credential import package_feeds
    from beeverforge.adapters.sandbox.registry import build_sandbox, installed_box_traits
    from beeverforge.factory import resolve_repo_path
    from beeverforge.loader import load_manifest
    from beeverforge.onboarding.dotnet_sdk import wants as dotnet_wants
    from beeverforge.runtime import toolbox as tb
    from beeverforge.runtime.temporal.io import default_sandbox

    def _sh(args: list[str], timeout: int = 300) -> tuple[int, str]:
        try:
            p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return p.returncode, (p.stdout or "") + (p.stderr or "")
        except FileNotFoundError:
            return 127, "docker is not installed in this environment"
        except subprocess.SubprocessError as exc:
            return 1, str(exc)

    def _resolve_digest(img: str) -> str | None:
        """What this deployment would actually run, pinned.

        PULL FIRST, because `docker run` passes no `--pull` and proving a tag without pinning what
        it pointed at proves nothing about what runs later. But a failed pull is NOT the answer:
        the first real run of this command failed on `beeverforge-python:latest`, an image built
        locally
        by our own compose file and therefore in no registry at all — which is also every adopter
        who builds their own. The question is "can this deployment obtain the image", and already
        having it is a yes.

        WITH THE PROJECT'S PULL CREDENTIAL when its registry entry names one (#742): resolved
        through the credential store for this pull, in a configuration of its own, so the proof
        obtains the image the way a job will, and the login is kept by nobody afterwards."""
        from beeverforge.adapters.sandbox.pull import pull, pull_credential_of

        credential = pull_credential_of(getattr(project, "box", None))
        if credential is not None:
            try:
                pulled = pull(img, credential)[0]
            except subprocess.TimeoutExpired:
                pulled = False
        else:
            pulled = _sh(["docker", "pull", "--quiet", img], timeout=900)[0] == 0
        if not pulled and _sh(["docker", "image", "inspect", img])[0] != 0:
            return None
        rc, out = _sh(["docker", "image", "inspect", "--format",
                       "{{index .RepoDigests 0}}", img])
        if rc == 0 and "@sha256:" in out:
            return out.strip().split("@", 1)[1]
        # A locally-built image has no RepoDigest. Its content id still pins WHAT was proven.
        rc, out = _sh(["docker", "image", "inspect", "--format", "{{.Id}}", img])
        return out.strip() if rc == 0 and out.strip().startswith("sha256:") else None

    def _platform(img: str) -> tuple[str, str, str]:
        rc, out = _sh(["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", img])
        os_, _, arch = (out.strip() if rc == 0 else "linux/unknown").partition("/")
        # libc is a property of the FILESYSTEM, not of the manifest, so it has to be looked at.
        rc, _ = _sh(["docker", "run", "--rm", "--entrypoint", "sh", img, "-c",
                     "ls /lib/ld-musl-* >/dev/null 2>&1"])
        return os_ or "linux", arch or "unknown", ("musl" if rc == 0 else "glibc")

    def _contract(img: str) -> dict:
        """Each requirement asked separately, so the answer names which one is missing."""
        checks = {
            "sh": "command -v sh",
            "git": "command -v git",
            "keep-alive": "command -v sleep || command -v tail",
            "workspace-writable":
                "mkdir -p /workspace && touch /workspace/.p && rm -f /workspace/.p",
            "home-writable":
                "touch ${HOME:-/root}/.p && rm -f ${HOME:-/root}/.p",
        }
        broken: dict[str, str] = {}
        for name, probe in checks.items():
            rc, out = _sh(["docker", "run", "--rm", "--entrypoint", "sh", img, "-c", probe])
            if rc != 0:
                broken[name] = (out.strip().splitlines() or ["not available"])[-1][:120]
        return broken

    # ONE PROOF OF A KEY AT A TIME, decided before anything is touched (engineering lessons §12).
    # Every proof of a key asks its box for the same branch, tree and container name, and a second
    # `prepare` takes the first proof's for debris: on the worktree box it removed the tree the
    # first proof was running in (`A tree alive: False`, git 2.43.0, 2026-10-18), on the container
    # box `docker rm -f` removes its container. So the lock is taken before the checkout is synced
    # and held until the box is cleaned up; the refused proof raises `ProveBusy` untouched.
    subject = key or project.name
    held = _hold_the_proof_of(subject)
    try:
        # RESOLVED, exactly as `build_runner` does — a proof taken against a path the job would
        # not use proves nothing. This was left as the raw `repo_path` when #65 landed, so on the
        # compose worker it was still a URL: the clone failed silently and the proof ran against
        # an empty workspace, reporting the client's own gates as broken.
        #
        # `cache_key=key`: a `--repo` proof resolves into ITS OWN cache slot. Without it the foreign
        # repository synced into the DEFAULT repo's shared checkout — the tree a live worker may be
        # reading — which is the exact cross-repo contamination `_checkout_key` exists to prevent
        # (adversarial review, 2026-08-13). `key=None` keeps the default slot, byte for byte.
        repo = repo_path if repo_path is not None else resolve_repo_path(project, cache_key=key)
        manifest = manifest if manifest is not None else load_manifest(project, repo_root=repo)
        start_error, start_exception = "", None
        # THE REGISTRY'S `box:` KNOBS ARE FORWARDED, from the one function `build_runner` uses
        # (`factory.box_knobs`, #191). This call once passed none of them, so the proof box had the
        # default network, no cache volume, no `box.env` (measured by the onboard fact-finding pass,
        # 2026-08-13); then its own copy of the list fell one knob behind, the image's pull
        # credential (#742). Asking the same function is what keeps the two boxes the same box.
        from beeverforge.factory import box_knobs

        knobs = box_knobs(project)
        # THE BOX THIS DEPLOYMENT RUNS, not always the container one (ADR-0049 D9). A proof taken
        # in a box the job will not use proves the box nobody runs — the same reasoning that made
        # this reuse `ContainerSandbox` rather than approximate it, one axis further out.
        kind = (sandbox or default_sandbox()).strip().lower()
        traits = installed_box_traits(kind)
        box = build_sandbox(kind, image=image, project=f"{key or project.name}-prove", **knobs)
        workspace = None
    except BaseException:
        _let_go(held)
        raise

    def _machine_stamp() -> str:
        """What THIS machine offers the client's commands: the harness's own version.

        It is the `toolchain` line's analogue for a box that runs no image — the fact that can
        move underneath a host proof. THE BARE NAME, deliberately and on both sides: this box runs
        the harness on this machine, off this PATH, and `gate_reason` compares the string this
        function produced. The `harness_name` probe below goes through `box.harness_path` because
        it is asking a different question — what the RUN issues inside the box."""
        import subprocess as _sp

        binary = _harness_binary(project)
        try:
            got = _sp.run([binary, "--version"], capture_output=True, text=True, timeout=30,
                          check=False)
        except (OSError, _sp.SubprocessError) as exc:
            log.info("could not ask %s for its version (%s) — the proof pins the commands alone",
                     binary, str(exc)[:120])
            return ""
        first = ((got.stdout or "") + (got.stderr or "")).strip().splitlines()
        return f"{binary} {first[0].strip()}"[:200] if first else ""

    def _in_box(command: str, on_line: Callable[[str], None] | None = None,
                timeout: int = 1800) -> tuple[int, str]:
        if abandoned is not None and abandoned.is_set():
            return 1, "the proof was abandoned by the worker — no command was run"
        if workspace is None:
            # SAY WHY. This used to return a bare "the box was never started", which `prove`
            # reported as a SETUP failure with a remedy about private package feeds — while the
            # real cause was a leftover container from a crashed run. One cause, one actionable
            # line, and the line has to be the true one.
            return 1, f"the box could not be started: {start_error or 'unknown reason'}"
        # `on_output` IS WHAT THE ROOM SEES. Both sandboxes have taken it since C-39 and this
        # caller passed None, so `beeverforge box prove` — a command that installs a client's
        # dependencies and runs their whole suite, up to 1800s per command — printed nothing
        # until each station had already finished.
        # 1800 IS FOR A CLIENT'S TEST SUITE, and a caller asking one question needs its own
        # wall — see `agent_answer.SMOKE_SECONDS`. Hardcoding it here meant every caller
        # inherited the longest wall in the system whether it wanted it or not.
        # the proof's own commands, as a job's: the one question to the harness goes by another way
        with package_feeds.handed_to(box):
            return box.run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_line)

    def _feeds_to_ask() -> FeedsToAsk | None:
        feeds = package_feeds.feeds_of(repo, package_feeds.environment_of(box))
        reader = getattr(box, "feeds", None)
        token = reader.token() if reader is not None else None
        problem = reader.problem if reader is not None else ""      # as the token left it
        if not feeds and not problem:
            return None
        if reader is not None and not problem and not token:
            problem = (f"`box.feeds` names the identity of this worker's machine, and it did not "
                       f"answer, so no credential was made for the feeds "
                       f"{', '.join(f.name for f in feeds)}")
        return FeedsToAsk(feeds, lambda command: _in_box(command, timeout=60),
                          declared=reader is not None, problem=problem)

    def _enter_clean() -> tuple[int, str]:
        """The clean environment, made by the function a job makes it with, in this proof's box."""
        from beeverforge.orchestrator import clean_environment

        return (_in_box("true") if workspace is None or box is None
                else clean_environment.enter(box, workspace))

    def _checkout_commit() -> str:
        """The FULL commit the box's checkout is at — what the red set is measured at (#1144). The
        commit the box cut the job from when it says one, else what `HEAD` names, either resolved
        by `git rev-parse` so a short id and a full one of one commit are stored as the same;
        "" when it cannot be read, and then no red set is kept."""
        said = getattr(workspace, "base_commit", None)
        return resolved_commit(said if isinstance(said, str) else "", _in_box)

    def _reachable() -> tuple[bool, str]:
        """A TLS HANDSHAKE from inside the box, and still zero tokens. `--version` opens no
        connection at all, so a proxy, an intercepting CA or an egress policy passes a smoke test
        and then kills the first real agent call.

        THE HOST IS THE ROUTE'S, not Anthropic's. It was hardcoded here, which meant a client
        running the harness against their own Bedrock account was proven against a host their
        box never contacts — refused pickup when that host is blocked, waved through when their
        real endpoint is."""
        url = _route().endpoint
        if not url:
            return True, "no endpoint to probe"
        rc, out = _in_box(
            f"curl -sS --max-time 20 -o /dev/null -w '%{{http_code}}' {shlex.quote(url)} || true"
        )
        if rc != 0:
            return False, _tail(out, 5) or "the probe could not run"
        code = (out or "").strip().splitlines()[-1] if out.strip() else ""
        # Any HTTP status means TLS completed and something answered — 401 is a fine answer here,
        # because we deliberately send no credential.
        return (bool(code and code.isdigit()),
                f"no HTTP response ({_tail(out, 3)})" if not code.isdigit() else code)

    def _route():
        from beeverforge.adapters.agent.routes import resolve_route

        return resolve_route(project)

    def _answers() -> tuple[bool, str, str] | None:
        """ONE READ-ONLY QUESTION, asked through the harness the run will actually use.

        Everything else on this axis asks ABOUT the credential — which variables are set, whether
        the endpoint completes a handshake, what `--version` prints. None of that touches a
        session in a home directory, and on a box that runs no image the session IS the
        credential: the proof said `harness auth: ok` on a machine where `claude` was signed out,
        the card was picked up, and the first executor pass died on `Not logged in`. The pass was
        already spent. The whole point of this command is to move that failure before the pickup.
        On a box that runs an image it is asked too (#740): the token arrived and the harness
        inside refused it, which no presence check can see.

        The cheapest call the platform makes: read-only tools, one word back, on the planner
        tier (every shipped adapter's `ask` runs `planner_model`, the smaller of the two tiers a
        deployment sets), and stopped after `ONE_WORD_SECONDS` on both box kinds. Returns None
        when the harness has no `ask` at all — a gap the station reports rather than blames.

        THE THIRD VALUE IS THE CAUSE, and it is the difference between a finding about this
        deployment and one about a vendor's afternoon. `""` means the harness could not be reached
        at all; `"auth"` is the adapter saying the credential is the problem — the only case where
        "a card picked up now would die on the same line" is true."""
        if workspace is None:
            return False, f"the box could not be started: {start_error or 'unknown reason'}", ""
        from beeverforge.adapters.agent.registry import build_prover

        try:
            agent = build_prover(project)
        except Exception as exc:  # noqa: BLE001 — a harness that will not build IS the finding
            return False, f"the harness could not be built: {str(exc)[:160]}", ""
        ask = getattr(agent, "ask", None)
        if ask is None:
            return None
        walled = _OneQuestionBox(box, ONE_WORD_SECONDS)
        try:
            got = ask(sandbox=walled, workspace=workspace, prompt=_ONE_WORD, phase="prove")
        except Exception as exc:  # noqa: BLE001 — same: the failure is what we came to measure
            return False, str(exc)[:300], ""
        # WHAT IT COST, WHERE EVERY OTHER SPEND IS RECORDED. This is the one call in `box prove`
        # that reaches a model, and the rule this platform holds is that no money leaves unseen —
        # `deployment_metrics_sink` exists so a second spender cannot keep its own books. Recorded
        # whether or not the answer was usable: a pass that failed was still paid for.
        record_one_pass(project=project.name, ticket=f"prove:{project.name}",
                        role=_PROVE_ROLE, result=got)
        if walled.stopped and not got.ok:
            # IN THE PROOF'S OWN WORDS, WITH THE SECONDS IT WAITED. The adapter's sentence for a
            # stopped run is `wall_result`'s, which names the coding pass's four hours. No cause:
            # not answering in time is not a refused credential, so it is advisory.
            return False, (f"the harness did not answer within {ONE_WORD_SECONDS}s and was "
                           f"stopped"), ""
        return what_one_answer_means(got)

    def _judges() -> list[Answer]:
        """The worker's own harness, asked for each group of roles that judge on it (#247) — and
        not for a proof the worker gave up on: this question does not go through `_in_box`."""
        from beeverforge.runtime import judging_harness

        if abandoned is not None and abandoned.is_set():
            return []
        return [judging_harness.ask(project, roles)
                for roles in judging_harness.roles_on_this_worker(project)]

    def _trust_files() -> dict[str, int | None] | None:
        """Ask the box to count, and parse `NAME <count>` lines. Anything it did not print is a
        variable that is not set there — which is the correct answer, not a missing one."""
        rc, out = _in_box(trust_script())
        if rc != 0:
            return None
        found: dict[str, int | None] = {}
        for line in (out or "").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[0] in TRUST_VARS:
                found[parts[0]] = int(parts[1]) if parts[1].lstrip("-").isdigit() else None
            elif len(parts) == 1 and parts[0] in TRUST_VARS:
                found[parts[0]] = None
        return found

    def _extra_ca() -> tuple[bool, str, str] | None:
        if not box_ca.configured() or workspace is None:
            return None
        return box_ca.said(getattr(box, "trust", None))

    def _env_in_box(names: tuple[str, ...]) -> dict[str, str] | None:
        """Which of these names are SET inside the box. Presence only — the probe prints the name
        of every variable it found non-empty and never its value, so a credential cannot reach a
        log, a proof file or the panel through this path."""
        if not names:
            return {}
        rc, out = _in_box(f"sh -lc {shlex.quote(presence_script(names))}")
        if rc != 0:
            return None  # the box could not answer — not the same as "nothing is set"
        found = {line.strip() for line in (out or "").splitlines() if line.strip() in names}
        return {n: "1" for n in found}

    def _inlined_documents() -> tuple[dict[str, int], str, DocumentFit | None] | None:
        """Per-role inlined bytes, when this box keeps the prompt on argv the note (#7), and what
        the prompt budget makes of a blank card's documents in THIS box (#364).

        MEASURED ON THE SAME CHECKOUT AND MANIFEST the proof runs against, so the number is the one
        the job will pay. Whether the box stages input is read off the real box instance the way
        `stage_prompt` reads it — `stage_input` is an optional capability — and the harness is this
        project's executor, the one whose pass a large corpus would kill. Never raises: a diagnostic
        that crashes on a doc it could not read is worse than one that says nothing about it."""
        from beeverforge.adapters.agent.registry import harness_kind
        from beeverforge.orchestrator.context import (
            blank_card_fit,
            inlined_document_bytes,
            inlined_document_overflow,
            prompt_floor_bytes,
        )
        from beeverforge.orchestrator.operator_guidelines import gather, guidelines_root
        from beeverforge.policy.profiles import resolve_profile
        from beeverforge.runtime.product_material import records_at_rest

        try:
            # THE PROFILE THE JOB WILL RUN UNDER, resolved the way the executor resolves it
            # (`machine.py:906`) — a profile waives, replaces or extends the baseline and the
            # operator tier, so sizing without it measures a corpus no pass will ever inline.
            # `ProfileError` is caught by the same `except` below: unmeasurable, not a number.
            profile = resolve_profile(manifest.profile, project_dir=repo)
            # the design records where they live, as a run is handed them
            records = records_at_rest(project)
            per_role = inlined_document_bytes(manifest, repo, profile=profile, records=records)
            # THE PROMPT A PASS CARRIES, NOT THE DOCUMENTS ALONE (#418) — what `stage_prompt` will
            # measure, so the note cannot call fitting a project the pass refuses at pickup.
            floor = prompt_floor_bytes(manifest, repo, profile=profile, records=records)
            # where THIS box opens the operator's guidelines, as the job asks it (#364)
            fit = blank_card_fit(manifest, repo, profile=profile,
                                 operator_root=guidelines_root(box, gather()), records=records)
        except Exception as exc:  # a diagnostic never breaks on a doc it can't read
            log.info("could not measure %s's inlined documents (%s)",
                     getattr(project, "name", "?"), str(exc)[:120])
            return None
        stages = callable(getattr(box, "stage_input", None))
        note = inlined_document_overflow(sum(per_role.values()), prompt_bytes=floor,
                                         stages_input=stages,
                                         harness=harness_kind(project, "executor"))
        return per_role, note, fit

    finished = threading.Event()
    # THE PROOF'S BOX GETS A STOP BEFORE ITS FIRST COMMAND, so its commands run in a group the stop
    # can end (`own_group`/`adopted`) — only when the worker may abandon the proof.
    stop = Stop() if abandoned is not None else None
    if stop is not None:
        box.stop = stop
    try:
        try:
            # A BRANCH OF THIS KEY'S OWN: `prepare` names the worktree box's directory after the
            # branch, under one root for every project, and the container after it too. On one
            # shared `box-prove` branch a second project's proof either failed on git's "already
            # exists" or removed the first one's live tree (`A tree alive: False`, git 2.43.0,
            # 2026-10-18). Nothing is pushed and no commit happens, so the base stays untouched;
            # the lock above is what keeps a second proof of THIS key off this branch.
            workspace = box.prepare(
                repo_path=repo, base_branch=start_from or manifest.base_branch,
                branch=f"{namespace.BRANCH_PREFIX}/box-prove-{_prove_slug(subject)}",
                remote_url=None if start_from else _the_forge_to_read_the_base_from(
                    project, repo_path))
        except Exception as exc:  # noqa: BLE001 — an unstartable box IS the finding, not a crash
            start_error, start_exception = str(exc)[:300], exc
            log.info("the box could not be started for the proof (%s)", start_error)

        # A COMMAND ALREADY RUNNING WHEN THE ENGINE GAVE UP is ended by the box's own stop, then
        # its box is taken away: the gate in flight returns and the lock goes with the cleanup
        # below, instead of being kept until that gate's own `timeout_minutes`. The stop is what
        # kills the process on every box — the worktree box's cleanup removes the tree and kills
        # nothing. Polled in slices so the watcher ends with the proof.
        def _end_the_run_in_flight(gave_up: threading.Event) -> None:
            while not finished.is_set():
                if gave_up.wait(_WATCH_SLICE):
                    try:
                        if stop is not None:
                            stop.request("the proof was abandoned by the worker")
                    except Exception as exc:  # noqa: BLE001 — the cleanup below still runs
                        log.warning("the abandoned proof's run could not be stopped (%s)",
                                    str(exc)[:160])
                    try:
                        box.cleanup(workspace=workspace)
                    except Exception as exc:  # noqa: BLE001 — the cleanup below reports it again
                        log.warning("the abandoned proof's box could not be removed (%s)",
                                    str(exc)[:160])
                    return

        if abandoned is not None and workspace is not None:
            threading.Thread(target=_end_the_run_in_flight, args=(abandoned,), daemon=True,
                             name=f"prove-watch-{subject}").start()

        yield Probes(
            honours_image=traits.honours_image,
            machine_stamp=_machine_stamp,
            resolve_digest=_resolve_digest,
            image_platform=_platform,
            toolbox_stamp=lambda: tb.read_stamp(),
            contract=_contract,
            run_in_box=_in_box,
            toolchain_stamp=_toolchain_of,
            # The SAME closure, bound to a line sink. Two entries rather than one widened field
            # so `prove` never has to guess whether the probe set it was handed can stream.
            run_streaming=lambda cmd, on_line: _in_box(cmd, on_line),
            harness_reachable=_reachable,
            harness_answers=_answers,
            judging_harnesses=_judges,
            setup_commands=lambda: list(manifest.setup),
            setup_environment=lambda: getattr(manifest, "setup_environment", "image"),
            enter_clean=_enter_clean,
            forge_steps=lambda: _forge_steps(project, repo, manifest),
            validate_commands=lambda: gate_commands(manifest.validation),
            advisory_gates=lambda: advisory_gates(manifest.validation),
            validation_gates=lambda: dict(manifest.validation),
            timeouts=lambda: getattr(manifest, "timeouts", None) or Timeouts(),
            run_gate=lambda cmd, timeout, on_line: _in_box(cmd, on_line, timeout=timeout),
            component_gate_commands=lambda: component_gates(manifest),
            # THROUGH THE BOX'S OWN SEAM, exactly as the executor does. `harness_path` (ADR-0037
            # D2a) exists because `PATH` cannot be relied on inside a CLIENT's image, and this
            # proof asked for the bare name instead — so it smoke-tested a command the real run
            # never issues. On the framework's own image both happen to work; on `node:22` the
            # bare name is `claude: not found` (found live on fx-jira, 2026-08-05) and the gate
            # refused a box that would have run perfectly. A false negative here BLOCKS PICKUP.
            harness_name=lambda: (box.harness_path(_harness_binary(project))
                                  if box is not None else _harness_binary(project)),
            auth_route=_route,
            env_in_box=_env_in_box,
            worker_env=lambda: dict(os.environ),
            trust_files=_trust_files,
            extra_ca=_extra_ca,
            # WHY IT DID NOT START, for a caller that must not run anything in it. Every other
            # probe here answers through `_in_box`, which reports a missing box as exit 1 — right
            # for `prove`, and read as the harness refusing by `box answer`.
            box_start_error=lambda: (start_error or "unknown reason") if workspace is None else "",
            inlined_documents=_inlined_documents,
            box_start_exception=lambda: start_exception,
            base_commit=_checkout_commit,
            dotnet_wants=lambda: dotnet_wants(repo),
            package_feeds=_feeds_to_ask,
            setup_credential=lambda: lent(box, workspace),
        )
    finally:
        finished.set()
        try:
            if workspace is not None:
                box.cleanup(workspace=workspace)
        except Exception as exc:  # noqa: BLE001 — a leaked container is a warning, not a failure
            log.warning("the proof's box could not be cleaned up (%s)", str(exc)[:160])
        finally:
            # after the cleanup: the lock covers the whole life of the tree, removal included
            _let_go(held)


def _forge_steps(project, repo: Path, manifest):
    """The steps the forge runs, read in the checkout this proof is about."""
    from beeverforge.onboarding import forge_steps

    return forge_steps.of_project(project, repo, manifest)


def _harness_binary(project) -> str:
    """The CLI the executor role will actually invoke, so the smoke test smokes the right one."""
    from beeverforge.adapters.agent.registry import harness_binary, harness_kind

    return harness_binary(harness_kind(project, "executor"))


def image_in_effect(project, *, sandbox: str, proof: Proof | None, held: bool) -> dict:
    """The image this project's next job runs, for a read (#665): the reference, its digest when
    one is known, and the sentence that says which. A digest is known when the reference names one,
    or when the proof that lets the project be picked up read one for this very reference — never
    from a proof that no longer holds, whose tag may point elsewhere by now."""
    from beeverforge.adapters.sandbox.registry import box_traits
    from beeverforge.factory import resolve_box_image

    if not box_traits(sandbox).honours_image:
        return {"image_in_effect": "", "digest_in_effect": "", "image_said": ""}
    image = resolve_box_image(project, sandbox=sandbox)
    _name, _at, digest = image.partition("@")
    if digest:
        said = f"the box image in effect is {image}, named by digest"
    elif (not held and proof is not None and proof.image == image
          and proof.digest.startswith("sha256:")):
        digest = proof.digest
        said = f"the box image in effect is {image} at {digest}, the digest its box proof read"
    else:
        said = f"the box image in effect is {image}, named only by a tag: its digest is not known"
    return {"image_in_effect": image, "digest_in_effect": digest, "image_said": said}


# ── the gate (ADR-0037 D5) ──────────────────────────────────────────────────────────────────────

def _current_digest(image: str) -> str:
    """The digest the box would run RIGHT NOW, for comparison against the proof.

    A local read only — this is on the poller's tick, so it must not pull. An image that has
    changed in the registry without being pulled still reads as unchanged here, and that is
    correct: the box would launch the cached one too."""
    import subprocess

    for fmt in ("{{index .RepoDigests 0}}", "{{.Id}}"):
        try:
            p = subprocess.run(["docker", "image", "inspect", "--format", fmt, image],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
        out = (p.stdout or "").strip()
        if p.returncode == 0 and out:
            return out.split("@", 1)[1] if "@sha256:" in out else out
    return ""


#: Where the box image writes what it offers a client's commands (see `docker/sandbox.Dockerfile`).
TOOLCHAIN_FILE = "/etc/beeverforge-toolchain"


def _toolchain_of(image: str) -> str:
    """What that image offers the client's commands, or "" when it does not say.

    ONE `docker run`, AND ONLY WHEN THE DIGEST HAS ALREADY MOVED — so on a steady deployment this
    never executes, and after an update it runs once per project instead of holding the floor.
    An image without the file (a client's own toolbox) answers "", which is not a verdict: the
    caller falls back to comparing digests, which is what it did before this existed."""
    import subprocess

    try:
        p = subprocess.run(
            ["docker", "run", "--rm", "--entrypoint", "sh", image, "-c", f"cat {TOOLCHAIN_FILE}"],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("could not ask %s what toolchain it carries (%s)", image, str(exc)[:120])
        return ""
    return (p.stdout or "").strip() if p.returncode == 0 else ""


class Expired(str):
    """A hold sentence that says a PASSING proof no longer describes the world (#614).

    A `str` so every reader of a hold — the announcement, the panel, the log — takes it as the
    sentence it is; a class so the worker can tell this hold from the others without parsing prose.
    Only an expiry is something a proof can clear: a box never proven, a proof that FAILED and a
    manifest not yet merged each need a person, and proving again would measure the same fault."""


def _harness_recheck_file(project: str) -> Path:
    """Where the harness-only re-check records the harness version it was attempted for."""
    return _proof_dir() / f"{project}.harness-recheck"


def _harness_recheck_attempted(proof: Proof, version: str) -> bool:
    """Whether this new harness version was already re-checked (at most once per version)."""
    if getattr(proof, "_harness_recheck_version", "") == version:
        return True
    try:
        recorded = json.loads(_harness_recheck_file(proof.project).read_text())
        return recorded.get("harness") == version
    except (OSError, ValueError, AttributeError):
        return False


def _note_harness_recheck(proof: Proof, version: str) -> None:
    """Record that the harness-only re-check was attempted for `version` — before it runs, so a
    re-check that cannot start is not retried on every tick."""
    try:
        proof._harness_recheck_version = version
    except Exception as exc:  # noqa: BLE001 — a proof double may refuse attributes; the file says
        log.info("could not remember the harness re-check on the proof object of %s (%s)",
                 proof.project, str(exc)[:120])
    path = _harness_recheck_file(proof.project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"harness": version}))
    except OSError as exc:
        log.info("could not record the harness re-check of %s (%s) — it may be tried again",
                 proof.project, str(exc)[:120])


def _forget_the_harness_recheck(proof: Proof) -> None:
    """Take back the note of an attempt that did not happen: a proof of the box was running, so the
    re-check was never made, and the next tick is to try it (#497)."""
    try:
        proof._harness_recheck_version = ""
    except Exception as exc:  # noqa: BLE001 — see `_note_harness_recheck`
        log.info("could not clear the harness re-check on the proof object of %s (%s)",
                 proof.project, str(exc)[:120])
    try:
        _harness_recheck_file(proof.project).unlink(missing_ok=True)
    except OSError as exc:
        log.info("could not take back the harness re-check of %s (%s) — it stays noted",
                 proof.project, str(exc)[:120])


def _copy_the_proof(proof: Proof, updated: Proof) -> None:
    """Refresh `proof` IN PLACE from the harness-only re-check's answer."""
    proof.ok = updated.ok
    proof.findings = updated.findings
    proof.at = updated.at
    proof.toolchain = updated.toolchain
    proof.harness = updated.harness


def _freshness_reason(proof: Proof, *, digest: str, variant: str, commands: str | None,
                      run_it: str, machine: str = "", harness: str = "",
                      recheck: Callable[[Proof], Proof | None] | None = None) -> str | None:
    """Whether the recorded proof still describes the world, and which fact moved if not.

    ITS OWN FUNCTION because it is the whole of D5 and every branch is a judgement somebody has
    to be able to exercise without a docker daemon, a toolbox volume and a client checkout.

    A HARNESS-ONLY CHANGE (#497) is re-checked, not re-proven: when the only fact that moved is
    the harness (the host proof's `toolchain` line, or the image proof's recorded toolbox harness
    versions), `recheck` runs only the harness stations; passing refreshes the proof in place,
    failing expires it naming the station and its remedy. Any other moved fact expires the whole
    proof, unchanged. With no `recheck` (or one that cannot start a box) this returns today's
    expiry, never a fabricated pass.
    """
    # WHICH HARNESS FACT MOVED, IF ANY. Empty on either side is "cannot say", which is not a
    # verdict — every other freshness check below still applies. A host proof pins this machine's
    # harness in `toolchain` (ADR-0049 D9); an image proof pins the toolbox's harness packages in
    # `harness`, recorded since #497.
    harness_moved, old_harness, new_harness = False, "", ""
    if proof.image:
        if proof.harness and harness and proof.harness != harness:
            harness_moved, old_harness, new_harness = True, proof.harness, harness
    elif proof.toolchain and machine and proof.toolchain != machine:
        harness_moved, old_harness, new_harness = True, proof.toolchain, machine

    # THE TOOLBOX IS AN IMAGE-SIDE FACT, and a proof taken against no image never recorded one
    # (review of #105). Reading the worker's stamp against an empty field made a host proof report
    # a toolbox change on every tick — and `box prove`, the remedy in that very sentence, wrote the
    # same empty field again: a hold whose remedy can never clear it, which is the one shape this
    # module's own comments keep warning about. Reachable wherever a gating process has a populated
    # volume AND the declaration is set, which a compose worker that says so by hand is.
    if proof.image and variant and proof.toolbox != variant:
        return Expired(f"the harness toolbox changed ({proof.toolbox or 'none'} → {variant}), "
                       f"so the box is no longer the one that was proven — {run_it}")
    if proof.image and not variant and proof.toolbox:
        # I CANNOT READ MY OWN TOOLBOX ≠ THE TOOLBOX CHANGED. The three-state rule this codebase
        # keeps paying for, one seam further in. The PANEL runs without the toolbox volume
        # mounted — it starts no boxes, so it has no reason to carry one — and read an empty
        # stamp as `none`, then announced the floor as HELD with a remedy to run: the operator
        # saw "podbeam is held — the toolbox changed (linux-arm64-glibc → none)" while the
        # WORKER, the process that actually picks cards up, read the stamp correctly and would
        # have held nothing (pilot, 2026-08-14).
        #
        # An unreadable stamp says nothing about the box. Every other freshness check above
        # still applies, so a genuinely stale proof is still caught — by the facts this process
        # CAN measure.
        log.info("the toolbox stamp is unreadable here (proof recorded %r) — not judging the "
                 "toolbox from a measurement this process cannot make", proof.toolbox)
    if commands is None:
        # I COULD NOT READ THE MANIFEST ≠ THE COMMANDS ARE THE ONES PROVED (#252) — the same
        # three-state rule as the toolbox stamp above and for the same reason: the caller
        # degrades on an unreachable checkout ON PURPOSE, and a fabricated agreement is how that
        # decision became invisible. Everything the process CAN measure still gates below.
        log.info("the manifest could not be read here (the proof recorded %r) — not judging "
                 "`setup:`/`validate:` from a measurement this process could not make",
                 proof.commands_hash)
    elif proof.commands_hash != commands:
        return Expired(f"this project's `setup:` or `validate:` changed since the box was proven "
                       f"— {run_it}")
    if proof.digest != digest:
        # A REBUILD IS NOT A CHANGE, and on the free deployment it is the common case. A compose
        # install BUILDS its box image, so it has no registry digest and this compares the content
        # id — which moves on every `--build`, including the ones that carry only a new version of
        # our own package. The pilot updated eight times in three days and got eight "the image
        # changed — run box prove" alarms, with his tickets held between each (2026-08-15).
        #
        # What a client's `setup:` and `validate:` depend on is the TOOLCHAIN, and the image
        # writes it down (`/etc/beeverforge-toolchain`). Same toolchain → the proof still
        # describes the world, and the digest it was pinned to is refreshed so the question is
        # asked once rather than every tick. Different, or unreadable on either side → today's
        # answer, because then this process genuinely cannot say the box is the one that was
        # proven.
        #
        # ASKED BEFORE THE HARNESS (#497): a harness change on a rebuilt image whose toolchain did
        # not move is a harness-only change, and is re-checked below like any other.
        now = ""
        try:
            now = (_toolchain_of(proof.image) or "").strip()
        except Exception as exc:  # noqa: BLE001 — an unreadable stamp is not a verdict
            log.info("could not read %s's toolchain line (%s)", proof.image, str(exc)[:120])
        if now and proof.toolchain and now == proof.toolchain:
            log.info("%s was rebuilt (%s… → %s…) with the same toolchain — the proof stands",
                     proof.image, proof.digest[:19], digest[:19])
            proof.digest = digest
            save(proof)
        elif harness_moved:
            # A HARNESS CHANGE TOGETHER WITH ANY OTHER MOVED FACT EXPIRES THE WHOLE PROOF (#497).
            return Expired(
                f"the harness changed ({_one_harness_line(old_harness)} → "
                f"{_one_harness_line(new_harness)}) and the image {proof.image} changed "
                f"({proof.digest[:19]}… → {digest[:19]}…) — {run_it}")
        else:
            return Expired(f"the image {proof.image} changed ({proof.digest[:19]}… → "
                           f"{digest[:19]}…) — {run_it}")
    if not harness_moved:
        return None
    old_said, new_said = _one_harness_line(old_harness), _one_harness_line(new_harness)
    today = Expired(f"the harness changed ({old_said} → {new_said}), so the box is no longer "
                    f"the one that was proven — {run_it}")
    if _harness_recheck_attempted(proof, new_harness):
        log.info("the harness of %s already re-checked %s — keeping today's answer",
                 proof.project, new_said)
        return today
    if recheck is None:
        # A READER'S ANSWER: the re-check is the poller's. A reader (`box status`, `doctor`, the
        # panel, `env check`) starts no box, so it says what will happen, and not only that the
        # whole box is to be proven
        return Expired(f"the harness changed ({old_said} → {new_said}) and its stations have not "
                       f"been re-checked yet: the factory does it the next time it looks for "
                       f"work, and the proof stands if they pass — {run_it} proves the whole box "
                       f"now")
    _note_harness_recheck(proof, new_harness)
    try:
        updated = recheck(proof)
    except ProveBusy:
        # A PROOF OF THIS BOX IS RUNNING, so nothing was asked: not an attempt, or this version
        # would never be re-checked, and the proof that is running may be one that saves nothing
        # (`box answer`, an onboarding)
        _forget_the_harness_recheck(proof)
        log.info("a proof of %s is running, so its harness is not re-checked now — trying again "
                 "next tick", proof.project)
        return today
    except Exception as exc:  # noqa: BLE001 — cannot run is today's answer, never a pass
        log.info("the harness re-check of %s could not run (%s) — leaving today's answer",
                 proof.project, str(exc)[:160])
        return today
    if updated is None:
        log.info("the harness re-check of %s could not start a box — leaving today's answer: %s",
                 proof.project, today)
        return today
    if not updated.ok:
        # NOT RECORDED: a proof saved as failed is held for a person, and the hold of a harness
        # change is an expiry, which the worker proves again by itself — as it does today. The
        # recorded proof stays as it was, and the next tick says the plain expiry.
        failed = _the_failure_said(updated, run_it).removeprefix("the last box proof FAILED — ")
        return Expired(f"the harness changed ({old_said} → {new_said}) and its re-check failed — "
                       f"{failed}")
    _copy_the_proof(proof, updated)
    save(proof)
    log.info("the harness of %s changed (%s → %s) — only its stations were re-checked and passed; "
             "the proof is refreshed in place", proof.project, old_said, new_said)
    return None


def _machine_version(project) -> str:
    """This machine's harness, spelled exactly as `box_probes._machine_stamp` spells it.

    ONE SPELLING, TWO READERS: the proof records it and the gate compares it, and a second way of
    asking would make every host proof look stale on the tick after it was taken."""
    import subprocess

    # THE SAME EXPRESSION UNDER ITS OWN NAME. This re-derived `harness_binary(harness_kind(...))`
    # three hundred lines below the helper that IS that expression: they agreed, and nothing made
    # them agree tomorrow — which is what the docstring above promises not to do (review of #105).
    binary = _harness_binary(project)
    try:
        got = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30,
                             check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("could not ask %s for its version while gating (%s)", binary, str(exc)[:120])
        return ""
    first = ((got.stdout or "") + (got.stderr or "")).strip().splitlines()
    return f"{binary} {first[0].strip()}"[:200] if first else ""


def foreign_proofs_recorded(project: str, *, root: Path | None = None) -> bool:
    """Does any FOREIGN repository of this project have a proof on disk (C-18)?

    THE POLLER'S SECOND QUESTION, and it lives here because two callers now ask it. With the
    default repo's gate holding, `activities.py::scan_todo` still READS THE BOARD when some
    other repo of the project is proven — a proven foreign repo must not wait on the default's
    paperwork — and skips the read entirely when none is. `doctor` asks the same thing to decide
    whether an unreadable API budget is a safety net anybody needs yet, and one condition written
    in two places is a disagreement waiting to happen — this module has already watched the
    doctor say "OK — can run a ticket" while the gate said "never proven" and the poller held
    pickup, on one project, at one instant (`save`).

    THE NAME SHAPE IS `card_repo.py::_checkout_key`'s: a foreign repo is recorded as
    `<project>--<owner>--<repo>.json`, while the default repo keeps `<project>.json` — so the
    default's own proof never matches this glob, which is the whole point of asking.

    A PROOF FILED WITH A CREDENTIAL IN ITS NAME, by a release before #206, is no card's any more:
    the key is made without it, and counting the file would have the board read for nothing.

    NEVER RAISES: it runs on the poller's tick, and an unreadable proof directory must answer
    "none recorded" rather than stop the tick for every other project.
    """
    from beeverforge.runtime.card_repo import _without_userinfo

    def is_a_key(proof: Path) -> bool:
        repo = proof.stem.removeprefix(f"{project}--").replace("--", "/")
        return _without_userinfo(repo) == repo

    try:
        return any(map(is_a_key, (root or _proof_dir()).glob(f"{project}--*.json")))
    except OSError as exc:
        log.warning("could not list the proof directory for %s (%s)", project, exc)
        return False


def _the_failure_said(proof: Proof, run_it: str) -> str:
    """The hold of a proof that FAILED, in the proof's own words: the first thing it found wrong,
    with that finding's remedy (#614). The worker proves an expired box itself, so the person who
    reads this did not run the proof and has nothing else to go on — "run it again" would send them
    to measure what the worker just measured.

    ONE LINE, REDACTED: a finding's message may carry the tail of the client's own output, and this
    sentence goes to a channel."""
    from beeverforge.runtime.boxed_job import redact

    def line(text: str) -> str:
        first = (text or "").strip().splitlines()
        return redact(first[0].strip())[:200] if first else ""

    failures = proof.failures()
    if not failures:
        return f"the last box proof FAILED — {run_it}"
    first = failures[0]
    what = f"{first.check}: {line(first.message)}" if line(first.message) else first.check
    more = f" (and {len(failures) - 1} more)" if len(failures) > 1 else ""
    return f"the last box proof FAILED — {what}{more} — {line(first.remedy) or run_it}"


def _a_failed_proofs_commands_moved(proof: Proof, commands: str) -> bool:
    """Whether a FAILED proof's own `setup:`/`validate:` differ from `commands` (#614, L): one
    place for this one comparison, asked both where `commands` is freshly read (`gate_reason`,
    through `_failed_proof_also_expired`) and where a caller already holds it (`status`)."""
    return proof.commands_hash != commands


def _failed_proof_also_expired(project, repo: str, key: str, name: str, proof: Proof) -> bool:
    """Whether a FAILED proof's `setup:`/`validate:` no longer match the manifest (#614, L): the
    project's commands moved since the proof measured them, so proving again would NOT measure
    the same fault.

    BEST-EFFORT AND SEPARATE FROM THE FRESHNESS PATH BELOW: an unreadable manifest here answers
    False — the proof's own failure already needs a person, and nothing here changes that; the OK
    path's own "manifest not on the base branch yet" wording does not apply to a box that failed."""
    from beeverforge.loader import load_manifest

    try:
        if repo and key != name:
            from beeverforge.factory import resolve_repo_path
            from beeverforge.runtime.card_repo import repository_view

            view, view_key = repository_view(project, repo)
            manifest = load_manifest(view, repo_root=resolve_repo_path(view, cache_key=view_key))
        else:
            manifest = load_manifest(project)
        commands = _hash_commands(list(manifest.setup), gate_commands(manifest.validation),
                                  component_gates(manifest),
                                  getattr(manifest, "setup_environment", "image"))
    except Exception as exc:  # noqa: BLE001 — unreadable is not "changed"; the failure stands
        log.info("could not read %s's manifest to say whether a FAILED proof also expired (%s)",
                 key, str(exc)[:160])
        return False
    return _a_failed_proofs_commands_moved(proof, commands)


#: `gate_reason`'s `proof` when the caller has not read it.
_UNREAD = object()


def _recheck_in_a_box(project, view, *, key: str, sandbox: str, proof: Proof) -> Proof | None:
    """Open the proof's box and run ONLY its harness stations (#497). None when the box cannot
    start, which `_freshness_reason` answers with today's expiry. `ProveBusy` is raised, not
    answered: a proof of this box is running, and nothing was asked.

    THE PROOF'S LOCK IS HELD while the stations run, and the proof on record is read again under
    it: a `box prove` that finished after this tick read the proof recorded a newer one, and the
    answer here, which is about the older, is not to be saved over it (None, and the next tick
    reads the newer)."""
    from beeverforge.factory import resolve_box_image
    from beeverforge.runtime.temporal.io import default_sandbox

    kind = (sandbox or "").strip().lower() or default_sandbox()
    try:
        image = resolve_box_image(view, explicit=proof.image or None, sandbox=kind)
        with box_probes(view, image, key=key, sandbox=kind) as probes:
            recorded = load(key)
            if recorded is None or recorded.at != proof.at:
                log.info("the proof of %s was recorded again while its harness was being "
                         "re-checked — the newer one stands", key)
                return None
            return recheck_harness(proof, probes)
    except ProveBusy:
        raise
    except Exception as exc:  # noqa: BLE001 — cannot start is today's answer, never a pass
        log.info("the harness re-check of %s could not run in a box (%s)",
                 key, str(exc)[:160])
        return None


def gate_reason(project, *, sandbox: str, repo: str = "", may_recheck: bool = False,
                proof: object = _UNREAD) -> str | None:
    """Why this project may NOT be picked up, or None when it may (ADR-0037 D5).

    Configuration is a declaration; a proof is a fact — and a fact about a world that moves. Three
    things can move underneath it, and each gets named rather than collapsed into "expired": a
    reason with no cause is a wall, and somebody has to know whether to re-prove, rebuild the
    worker, or look at what they just edited.

    ONLY WHERE THERE IS SOMETHING TO PROVE. A `worktree` box has no image and no toolbox; a
    `fargate` job runs inside a task whose image is baked into the task definition. Gating either
    would block a deployment on a proof it cannot take — and both live deployments are fargate, so
    this is what keeps them untouched by D5.

    NEVER RAISES. It runs on the poller's tick; an unreadable proof directory must degrade to
    "unproven", which is a stated reason, rather than stopping the tick for every other project.

    `repo` IS C-18'S HALF (2026-08-13). One product may span N repositories, and a proof taken
    against the API repo says nothing about the web repo's toolchain — yet the gate consulted
    ONE proof, keyed by project name, for every card. A qualified card was admitted on the
    strength of a proof about a different codebase, which is the gate looking closed while
    standing open. The key is `_checkout_key(project, repo)` — the default repo keeps today's
    filename byte for byte, so no existing deployment re-proves anything.

    `may_recheck` IS THE POLLER'S ALONE (#497). A harness-only change is re-checked by opening the
    proof's box and asking the harness, once per new version of it: the doctor, `box status`, the
    panel and `env check` ask this too and start no box, so they say what the poller will do. A
    reader that re-checked would spend the one attempt, from a process with no toolbox or no
    harness to ask, and leave the worker to prove the whole box.
    """
    from beeverforge import own_work
    from beeverforge.adapters.sandbox.registry import box_traits
    from beeverforge.runtime import toolbox as tb

    try:
        if not box_traits((sandbox or "").strip().lower()).honours_image:
            # A BOX WITH NO IMAGE HAS SOMETHING TO PROVE AFTER ALL (ADR-0049 D9). This exempted
            # every such box because the two that existed were unprovable here: a cloud task's
            # image is baked into its task definition, and a worktree ran on a worker nobody was
            # supposed to be sitting at. On the runtime where the worker IS somebody's machine —
            # the one that says so with `BEEVERFORGE_OWN_WORK` — the client's `setup:` and
            # `validate:` and the harness's own answer are exactly the two things that burn an
            # agent pass, and they can be proven here. So that runtime is gated like any other,
            # and every other deployment keeps the exemption byte for byte.
            if not own_work.declared():
                return None
    except ValueError:
        return None  # an unknown box is the registry's error to report, not a silent pickup halt

    from beeverforge.runtime.card_repo import _checkout_key, _without_userinfo, repository_view

    name = getattr(project, "name", "?")
    key = _checkout_key(project, repo) if repo else name
    view = project
    # THE REASON GOES TO THE LOG AND TO A CHANNEL, so it names the address as the key does: without
    # the credential somebody may have typed in it (#206). The command proves the same box
    said = _without_userinfo(repo)
    run_it = (f"run `beeverforge box prove {name} --repo {said}`" if repo and key != name
              else f"run `beeverforge box prove {name}`")
    # A CALLER THAT HAS JUST READ THIS PROOF HANDS IT IN (`health`): one read per answer, not two
    proof = load(key) if proof is _UNREAD else proof
    if proof is None:
        subject = f"the box for {said}" if repo and key != name else "the box"
        return f"{subject} has never been proven — {run_it}"
    if not proof.ok:
        if _failed_proof_also_expired(project, repo, key, name, proof):
            # A PLAIN str, NEVER `Expired`: a proof that FAILED still needs a person to run it
            # again (`Expired`'s own docstring), whatever moved in the manifest meanwhile — this
            # names the fact, and never lets the worker start a proof by itself over it.
            return (f"the last box proof FAILED, and this project's `setup:` or `validate:` "
                    f"changed since — EXPIRED, not just failed; {run_it}")
        return _the_failure_said(proof, run_it)
    if proof.stale:
        return Expired(f"{proof.stale} — {run_it}")

    try:
        from beeverforge.loader import load_manifest

        if repo and key != name:
            # THE FOREIGN REPO'S OWN MANIFEST — its setup:/validate: are what the proof hashed,
            # and hashing the default repo's here would expire the wrong proof (or worse, keep
            # a stale one fresh). `repository_view` swaps the axes to the card's repo; the resolve
            # syncs the same cache the job will use.
            from beeverforge.factory import resolve_repo_path

            view, view_key = repository_view(project, repo)
            manifest = load_manifest(
                view, repo_root=resolve_repo_path(view, cache_key=view_key))
        else:
            manifest = load_manifest(project)
        commands = _hash_commands(list(manifest.setup), gate_commands(manifest.validation),
                                  component_gates(manifest),
                                  getattr(manifest, "setup_environment", "image"))
    except namespace.RetiredNamespace as exc:
        # A REPOSITORY STILL ON THE DIRECTORY'S RETIRED NAME. The arm below REWRITES the
        # message — "not on the base branch yet" — and for this repository that is a false
        # cause: the manifest IS on the base branch, under a directory the platform does not
        # read, and the sentence saying what to rename was the one thing dropped (review,
        # 2026-08-25). The gate holds, and it holds with the rename in the reason.
        return str(exc)
    except FileNotFoundError:
        # NOT a question we cannot ask — the ANSWER: the manifest is not on the base branch.
        # Onboarding deliberately mints this state (proof saved while the manifest rides an
        # un-merged PR), and degrading to the proof's own hash admitted the card into a job
        # whose first act is to fail loading this exact file (adversarial review, 2026-08-13).
        subject = f"{said}'s manifest" if repo and key != name else "the manifest"
        return (f"{subject} is not on the base branch yet — the box is proven, and pickup "
                f"starts when the pull request declaring it merges")
    except Exception as exc:  # noqa: BLE001 — an unreadable manifest is a state, not a crash
        # NOT COMPARED — NOT "UNCHANGED" (#252). This answered the freshness question with the
        # PROOF'S OWN HASH ("do not block on a question we cannot ask"), which makes the
        # comparison in `_freshness_reason` false BY CONSTRUCTION. The dimension was structurally
        # incapable of disagreeing, and nothing downstream — not the reason, not the log, not the
        # hold — could ever say it had gone unasked.
        #
        # THE DECISION IT DEGRADES ON IS KEPT, deliberately. `test_a_foreign_repo_with_its_own_
        # proof_passes` pins it and the reason is real: an unreachable checkout must not hold the
        # gate, or a flaky forge parks every card on every foreign repository. What changes is
        # that the question is recorded as UNASKED rather than answered — this module's own
        # three-state rule, said in full about the toolbox stamp: unknown is not changed.
        log.info("could not read %s's manifest for the box gate (%s) — the commands the proof "
                 "recorded are not being compared", key, str(exc)[:160])
        commands = None
    stamp = tb.read_stamp() or {}
    variant = stamp.get("variant", "")
    digest = _current_digest(proof.image) or proof.digest
    # ONLY WHERE THERE IS NO IMAGE TO ASK ABOUT. On a container deployment the toolchain line is
    # the image's and this would compare a harness version against it — two different facts under
    # one field name, which is the shape this module keeps paying for.
    machine = _machine_version(project) if not proof.image else ""
    harness = harness_version(stamp) if proof.image else ""
    return _freshness_reason(
        proof, digest=digest, variant=variant, commands=commands, run_it=run_it,
        machine=machine, harness=harness,
        recheck=(lambda current: _recheck_in_a_box(
            project, view, key=key, sandbox=sandbox, proof=current)) if may_recheck else None)


def _announced_file(project: str, root: Path | None = None) -> Path:
    return (root or _proof_dir()) / f"{project}.gate"


def _hold_key(reason: str) -> str:
    """The KIND of hold, so the same one is announced once rather than once per rebuild.

    "Say it once" was already the rule, and it compared the whole sentence — which carries the
    detail that changed: `the image … changed (sha256:a… → sha256:b…)`. Every `docker compose up
    --build` produced a new sentence, so the pilot's tech-lead channel collected eight identical
    alarms in three days, each one a fresh interruption for a client to read (2026-08-15).

    The detail belongs IN the message — an operator needs to know which digest moved — and not in
    the question "have I already said this?". So the parenthetical is dropped from the key and
    kept in the text."""
    import re as _re

    return _re.sub(r"\s+", " ", _re.sub(r"\([^)]*\)", "", reason)).strip()


def _say_to_the_channel(project: str, registry_name: str, phrase: str, level: str,
                        **fields: str) -> None:
    """One gate sentence to the project's channel. Best-effort: a channel is an ADD-ON, so a push
    that fails is logged and never holds the gate."""
    try:
        from beeverforge.factory import notifier_for_project
        from beeverforge.registry import ProjectRegistry

        # `notify`, NOT `send`. This read `.send(...)` from the day it shipped, and NO notifier
        # has ever had that method — `Notifier` is a Protocol with exactly one member
        # (`adapters/notify/base.py:17`). Every call raised `AttributeError` into the catch-all
        # below and was logged at DEBUG, so the commit that introduced this gate claimed "the gate
        # speaks" while the channel half had never once run: the 18th instance of this
        # repository's signature defect, in the change whose entire point was that a wait must be
        # a question rather than a state.
        from beeverforge.techlead import voice as tl_voice

        row = ProjectRegistry().get(registry_name or project)
        notifier_for_project(row).notify(
            message=tl_voice.say(tl_voice.NARRATION, phrase,
                                 str(getattr(row, "language", "") or ""),
                                 project=project, **fields),
            level=level)
    except Exception as exc:  # a channel is an ADD-ON; the log is the record
        # WARNING, not DEBUG. A channel push is best-effort and must never hold the gate, but
        # "best-effort" is the reason to log it, not the reason to hide it — DEBUG is what let a
        # method that does not exist go unnoticed through two deployments.
        log.warning("could not push the box gate for %s to a channel (%s) — the log line is "
                    "the only record", project, str(exc)[:120])


def announce_gate(project: str, reason: str, *, root: Path | None = None,
                  registry_name: str = "") -> bool:
    """Say why pickup is held, ONCE per reason. Returns whether it spoke.

    A gate that blocks and does not speak is the platform's headline failure wearing new clothes:
    the card sits in TO-DO looking merely unstarted, which is indistinguishable from a quiet
    factory (ADR-0038 D2 — a wait is a question, never a state).

    Once, though. The poller ticks every few minutes, and an alarm on every tick is an alarm
    somebody learns to filter — the same cost a false alarm has anywhere else here.

    `registry_name` is the PROJECT the notifier belongs to, when `project` is a per-repo
    checkout key (`dsk--acme--web`): the registry cannot resolve a composite key, so without
    the split every foreign-repo hold KeyError'd into the catch-all and the channel was never
    told — the gate's own headline failure, one level down (adversarial review, 2026-08-13)."""
    path = _announced_file(project, root)
    key = _hold_key(reason)
    try:
        if path.read_text() == key:
            return False
    except OSError:
        pass

    log.warning("%s: pickup is held — %s", project, reason)
    _say_to_the_channel(project, registry_name, "gate.pickup-held", "warning", reason=reason)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # THE KEY, NOT THE SENTENCE — the same thing the read above compares. Writing the full
        # reason here while reading the key meant the marker never matched, so the dedup this
        # function exists for was off for every hold whose detail moves.
        path.write_text(key)
    except OSError as exc:
        # Not fatal, but say it: without the marker every tick announces again.
        log.warning("could not record the gate announcement for %s (%s) — it will repeat",
                    project, exc)
    return True


def clear_gate_announcement(project: str, *, root: Path | None = None) -> None:
    """Forget what was said, so the NEXT breakage speaks rather than staying quiet because
    something similar was announced once."""
    _announced_file(project, root).unlink(missing_ok=True)


# ── the worker proves an expired box itself (#614) ────────────────────────────────────────────────

#: The words that turn the worker's own re-proof off. Anything else, or nothing, leaves it on.
_REPROVE_OFF = frozenset({"off", "0", "false", "no"})


def reprove_enabled() -> bool:
    """Whether the worker proves an EXPIRED box itself. On unless the deployment says
    `BEEVERFORGE_BOX_REPROVE=off` (`0`, `false` and `no` say the same), and then a person proves by
    hand with `beeverforge box prove`, as before."""
    return (os.environ.get("BEEVERFORGE_BOX_REPROVE") or "").strip().lower() not in _REPROVE_OFF


def proof_running(key: str) -> bool:
    """Whether a proof of `key` is running on this machine right now: its lock is held.

    A probe, not a claim: the lock is taken for no time and let go. Another holder is a proof (the
    shell's, the worker's, onboarding's); the same thread holding it would not be, so this is asked
    from the tick, which proves nothing itself. A lock that cannot be opened says no, as
    `_hold_the_proof_of` runs unlocked then."""
    lock = lock_for(proof_lock_path(key), key=f"box-proof:{key}")
    try:
        lock.acquire(timeout=0)
    except Waited:
        return True
    except OSError as exc:
        log.warning("could not tell whether a proof of %s is running (%s)", key, exc)
        return False
    lock.release()
    return False


def _reproved_file(key: str, root: Path | None = None) -> Path:
    return (root or _proof_dir()) / f"{key}.reprove"


def reprove_due(key: str, reason: str, *, root: Path | None = None) -> bool:
    """Whether the worker has not yet proved this hold: ONCE PER HOLD REASON, keyed as
    `announce_gate` keys it (`_hold_key`), so a rebuild that moves only the digest in the sentence
    is the same hold. A marker that cannot be read is not a start that happened — it is due."""
    try:
        return json.loads(_reproved_file(key, root).read_text()).get("hold") != _hold_key(reason)
    except (OSError, ValueError, AttributeError):
        return True


def note_reprove_started(key: str, reason: str, *, root: Path | None = None) -> None:
    """Record that the worker started the proof for this hold, and why — what the channel is told
    when the hold clears. Not fatal when it cannot be written, but said: without it the next tick
    starts the proof again."""
    path = _reproved_file(key, root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"hold": _hold_key(reason), "reason": reason}))
    except OSError as exc:
        log.warning("could not record that the proof of %s was started (%s) — the next tick "
                    "will start it again", key, exc)


def announce_reproven(key: str, *, root: Path | None = None, registry_name: str = "") -> bool:
    """Tell the channel, once, that a box the worker proved again is open — and why it had to be.
    Returns whether it spoke. Nothing to say when the worker started no proof for this key. The
    marker goes either way, so a channel that is down is not retried for ever."""
    path = _reproved_file(key, root)
    try:
        reason = str(json.loads(path.read_text()).get("reason") or "")
    except (OSError, ValueError, AttributeError):
        return False
    log.warning("%s: the box was proven again — pickup resumes (it was held: %s)", key, reason)
    _say_to_the_channel(key, registry_name, "gate.box-reproven", "info", reason=reason)
    path.unlink(missing_ok=True)
    return True


# ── the box, as a HUMAN-READABLE verdict ──────────────────────────────────────────────────────
#
# MOVED OUT OF `api/app.py` (#144). It was a private helper of the web layer, and the floor's
# ladder, the CLI and any channel need the same answer — a second copy is how two surfaces come
# to disagree about whether a factory will take a card. The web layer keeps a thin alias.
def health(project) -> dict:
    """Whether this project's box is proven, and — when it is not — the sentence and the remedy.

    THE BOX WAS INVISIBLE, and that is the whole reason this exists. `box prove` writes a proof,
    `gate_reason` reads it and silently returns `[]` from the poller, and NO human surface showed
    either: measured on the panel of the time, all 41 occurrences of "box" were CSS (`box-shadow`,
    `border-box`). So the state that decides whether a factory picks up work at all had a file, a
    gate and no window — which for a product built on unattended runs is the one thing a client
    wants to see. The product owner: *"without the BOXes showing a healthy, visible status, this
    is not good."*

    NEVER RAISES AND NEVER GUESSES. This is rendered next to every project on a page an operator
    opens when something is already wrong; an unreadable proof directory must degrade to
    "unknown", which is a stated answer, rather than taking the whole list down. `unknown` is not
    `unproven`: one is a fact about the client's box, the other about our ability to read it.
    """
    from beeverforge.runtime.temporal.io import default_sandbox

    try:
        sandbox = default_sandbox()
        proof = load(project.name)
        held = gate_reason(project, sandbox=sandbox, proof=proof)
    except Exception as exc:  # noqa: BLE001 — one bad project must not empty the whole page
        log.warning("could not read the box health of %s (%s)", project.name, str(exc)[:160])
        return {"state": "unknown", "detail": "the proof could not be read from here",
                "gate": "", "image": "", "at": ""}

    try:
        in_effect = image_in_effect(project, sandbox=sandbox, proof=proof, held=bool(held))
    except Exception as exc:  # noqa: BLE001 — the gate's own sentence says what is wrong
        log.info("could not name the box image of %s (%s)", project.name, type(exc).__name__)
        in_effect = {"image_in_effect": "", "digest_in_effect": "", "image_said": ""}
    return {
        **in_effect,
        # `held` is what the POLLER acts on, so it is what decides the badge — not the proof's own
        # `ok`. A proof that succeeded against an image that has since moved is `ok` and expired,
        # and showing green there would be the panel disagreeing with the factory.
        "state": "proven" if not held else ("unproven" if proof is None else "expired"),
        "gate": held or "",
        "sandbox": sandbox,
        "image": getattr(proof, "image", "") if proof else "",
        "at": getattr(proof, "at", "") if proof else "",
        "detail": "" if not held else held,
    }


# ── the proof of ONE repository, as a status and as a document (#356) ─────────────────────────
#
# MOVED OUT OF `cli.py`'s `box status`, which assembled this inline and printed it. `box status
# --json` and `beeverforge certify` need the same answer, and a third copy of "is this proof still
# good" is the disagreement this module's comments keep recording the price of (`_freshness_reason`
# exists because `box status` once judged freshness by its own rules).

#: The shape `box status --json` emits. MOVES WHEN THE SHAPE MOVES — a reader that cannot tell
#: version 1 from version 2 half-understands a document it believes it understands (the rule
#: `preflight.SCHEMA` and `doctor.SCHEMA` state).
STATUS_SCHEMA = "beeverforge.box-status/1"

#: What one repository's proof can be. `valid` is the only state that lets the gate open:
#: `expired` is a proof that succeeded against a world that has since moved, `failed` is a proof
#: whose last run went red, `unproven` is no proof recorded at all.
VALIDITY = ("valid", "expired", "failed", "unproven")


@dataclass
class BoxStatus:
    """Whether one (project, repository) box has a valid proof — and, when not, which fact moved.

    `repository` is what was ASKED (`--repo`), `""` for the project's default; `key` is where the
    proof is recorded (`card_repo._checkout_key`'s shape), which is what the text report names."""

    project: str
    repository: str
    key: str
    state: str
    #: Why it is not valid, in `_freshness_reason`'s words — `""` when it is.
    reason: str = ""
    #: The command that re-proves it.
    command: str = ""
    proof: Proof | None = None

    @property
    def valid(self) -> bool:
        return self.state == "valid"

    def lines(self) -> list[str]:
        """The human report, line by line — what `box status` prints, byte for byte."""
        key, proof = self.key, self.proof
        if proof is None:
            return [f"{key}: no proof — run `{self.command}`"]
        if self.valid:
            out = [f"{key}: proven at {proof.at} on {proof.image} ({proof.digest[:19]}…)"]
            # WHAT IT IS PINNED TO, because that is what decides whether the next rebuild
            # expires it — and an operator who cannot see it cannot tell a proof that will
            # survive an update from one that will not.
            if proof.toolchain:
                out.append("  toolchain " + " · ".join(proof.toolchain.split("\n")))
                out.append("  a rebuild that leaves these unchanged does NOT expire this proof")
            else:
                # THE BOX IMAGE IS NOT A SERVICE OF THE STACK (ADR-0043 §2: `sandbox-image` sits
                # behind `profiles: ["build"]`), so `pull` and `up -d --build` without the profile
                # never touch it (review of #787): an installation pulls it by name, a checkout
                # builds it with the profile (`make build`)
                out.append(f"  this image carries no toolchain line, so any rebuild expires the "
                           f"proof — to get one, an installation from published images pulls a "
                           f"newer box image (`docker pull {proof.image}`), a checkout rebuilds it "
                           f"from its own source (`make build`, which runs `docker compose "
                           f"--env-file .env.compose --profile build up -d --build`), and an "
                           f"image of your own carries one only when it is built on the box's "
                           f"base image")
            if proof.findings is None:
                out.append("  advisory findings were not recorded for this proof — "
                           "re-prove to record them")
            else:
                out.extend(f"  warn  {adv.check}  {adv.message}" for adv in proof.advisories())
            return out
        out = [f"{key}: the proof has EXPIRED — "
               f"{'the last proof FAILED' if self.state == 'failed' else self.reason}"]
        if self.state == "failed":
            out.append(f"  run `{self.command}`")
        return out

    def as_document(self) -> dict:
        """`box status --json`. The proof's DIGEST, the TOOLCHAIN it is pinned to (one pin per
        line of the image's `/etc/beeverforge-toolchain`) and its VALIDITY, for this repository.

        `advisories` keeps `Proof.findings`' three states: `null` when nothing was recorded (no
        proof, or one taken before findings were persisted), `[]` when the proof recorded none."""
        proof = self.proof
        recorded = proof is not None and proof.findings is not None
        return {
            "schema": STATUS_SCHEMA,
            "project": self.project,
            "repository": self.repository,
            "key": self.key,
            "valid": self.valid,
            "state": self.state,
            "reason": self.reason,
            "remedy": "" if self.valid else f"run `{self.command}`",
            "image": proof.image if proof else "",
            "digest": proof.digest if proof else "",
            "toolchain": [pin for pin in (proof.toolchain if proof else "").split("\n") if pin],
            "proven_at": proof.at if proof else "",
            "advisories": ([{"check": a.check, "message": a.message}
                            for a in proof.advisories()] if recorded else None),
        }


def status(project, *, repo: str = "") -> BoxStatus:
    """The proof of this project's box — or of `repo`, another of its repositories — judged by
    THE SAME FUNCTION THE POLLER ASKS (`_freshness_reason`), never by a second opinion.

    BOTH HALVES OF FRESHNESS, the two bugs `box status` shipped with (found by the onboard
    fact-finding pass, 2026-08-13): it hashed WITHOUT the per-component gates — so a component
    gaining a gate never expired the proof there while `gate_reason` held pickup, two answers for
    one question — and it compared the proof's digest AGAINST ITSELF, which can never detect an
    image change (firstrun.py had already named it "cli.py's bug").

    A MANIFEST THAT CANNOT BE READ RAISES, as `box status` always has: the caller decides whether
    that is a traceback (the command) or a stated unknown (`certify`)."""
    from beeverforge.loader import load_manifest
    from beeverforge.runtime import toolbox as tb

    name = getattr(project, "name", "?")
    proof_key, view = name, project
    if repo:
        # the key comes from the view — box prove's rule, for the same bare-name reason
        from beeverforge.runtime.card_repo import repository_view

        view, proof_key = repository_view(project, repo)
    command = f"beeverforge box prove {name}" + (f" --repo {repo}" if repo else "")
    proof = load(proof_key)
    if proof is None:
        return BoxStatus(name, repo, proof_key, "unproven", "the box has never been proven",
                         command)
    if repo:
        from beeverforge.factory import resolve_repo_path

        manifest = load_manifest(view, repo_root=resolve_repo_path(view, cache_key=proof_key))
    else:
        manifest = load_manifest(view)
    current = _hash_commands(list(manifest.setup), gate_commands(manifest.validation),
                               component_gates(manifest),
                               getattr(manifest, "setup_environment", "image"))
    stamp = tb.read_stamp() or {}
    variant = stamp.get("variant", "")
    live_digest = _current_digest(proof.image) or proof.digest
    if not proof.ok:
        if _a_failed_proofs_commands_moved(proof, current):
            # L: the commands that failed are not the commands this manifest declares NOW —
            # proving again would not measure the same fault, so `box status` says so plainly,
            # though a FAILED proof still needs a PERSON to run it again (never the worker alone)
            return BoxStatus(name, repo, proof_key, "expired",
                             f"the last proof FAILED, and this project's `setup:` or `validate:` "
                             f"changed since — run `{command}`", command, proof)
        return BoxStatus(name, repo, proof_key, "failed", "the last proof FAILED", command,
                         proof)
    # THE SAME FUNCTION THE POLLER ASKS. `box status` used to reproduce the freshness rules — and
    # the moment the gate learned that a REBUILD with the same toolchain is not a change, the two
    # would have disagreed: `box status` saying EXPIRED about a proof the factory was happily
    # picking cards up on (2026-08-15).
    why = _freshness_reason(proof, digest=live_digest, variant=variant, commands=current,
                            run_it=f"run `{command}`",
                            machine=_machine_version(project) if not proof.image else "",
                            harness=harness_version(stamp) if proof.image else "")
    if why is None:
        return BoxStatus(name, repo, proof_key, "valid", "", command, proof)
    return BoxStatus(name, repo, proof_key, "expired", why, command, proof)


def status_json(st: BoxStatus) -> str:
    """Stable key order, so two runs of one deployment diff cleanly."""
    return json.dumps(st.as_document(), indent=2, sort_keys=True)
