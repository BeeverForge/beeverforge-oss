"""An onboarding as a job: where it is, kept where it can be read while it runs and after (#215).

An onboarding of many repositories runs for hours, and how far it had got was lines on the terminal
that started it. The journal keeps what happened; this keeps how it STANDS: one small file for each
run, rewritten whole as the run goes, so a reader asks one question and does not replay a history.

A RUN THAT DIED SAYS SO TO WHOEVER READS IT. Its process cannot write that it was killed, so a run
holds a lock for as long as it lives, and a record that says `running` whose lock is free is of a
run that stopped. The kernel lets the lock go when the process ends; where the deployment's locks
are `shared` between hosts it goes with its lease, under a minute later (`adapters/lock/`).

TELEMETRY, NEVER THE ONBOARDING'S FAILURE: a record that cannot be written is logged once.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Iterator
from pathlib import Path

from beeverforge.adapters.lock.base import Lock
from beeverforge.util.filelock import lock_beside, replace_atomically

log = logging.getLogger("beeverforge.onboarding.job")

#: How a run, a repository of it and a step stand. A step that ended keeps its own word, which
#: says more than `done` (`actions.base`: already, skipped). `STOPPED` is a run's that ended without
#: getting to its end, and what it was at then.
WAITING, RUNNING, DONE, FAILED, STOPPED = "waiting", "running", "done", "failed", "stopped"

#: How many runs of a project are kept. A run in course is never removed.
KEPT = 20


def _folder(project) -> Path:
    from beeverforge.paths import project_log_dir

    return project_log_dir(project) / "onboardings"


def _now() -> str:
    from beeverforge.observability.events import now_iso

    return now_iso()


class Job:
    """One run's record, written by the run. `steps` are the names of a repository's steps, in the
    order they run; `context` whether the run ends with the context repository."""

    def __init__(self, project, run: str, *, repos: list[str], steps: tuple[str, ...],
                 context: bool) -> None:
        def waiting(repo: str, names: tuple[str, ...]) -> dict:
            return {"repo": repo, "state": WAITING, "pr": "",
                    "steps": [{"step": s, "state": WAITING, "said": ""} for s in names]}

        now = _now()
        docs = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
        self.said: dict = {
            "id": run, "project": project.name, "state": RUNNING, "started": now, "updated": now,
            "ended": "", "doing": "", "repos": [waiting(r, steps) for r in repos],
            "context": waiting(docs, ()) if context else None, "detail": "",
            # the agent passes that ended, how many said what they cost, and the sum of those
            "spend": {"passes": 0, "priced": 0, "cost_usd": 0.0}, "expected": None}
        self.path = _folder(project) / f"{run}.json"
        self._lost = False
        self._kept = True

    @contextlib.contextmanager
    def running(self) -> Iterator[Job]:
        """The run's whole life. One that leaves this without an end of its own raised, and the
        record says what before the exception goes on: a defect is a failed run, and anything else
        (Ctrl-C, a process told to end) one that was stopped."""
        lock: Lock | None = lock_beside(self.path)
        try:
            lock.acquire(timeout=0)
        except OSError as exc:  # `Waited` too: nobody else has this run's own lock
            # NO RECORD RATHER THAN A FALSE ONE: without the lock it would be read as stopped
            log.warning("the onboarding %s has no record: its lock could not be taken (%s)",
                        self.said["id"], exc)
            lock = None
            self._kept = False
        try:
            self._write()
            _forget_the_oldest(self.path.parent)
            yield self
        except BaseException as exc:
            if not self.said["ended"]:
                self.end(FAILED if isinstance(exc, Exception) else STOPPED,
                         f"it ended on {type(exc).__name__}, at: "
                         f"{self.said['doing'] or 'its start'}")
            raise
        finally:
            if lock is not None:
                lock.release()

    def doing(self, text: str) -> None:
        self.said["doing"] = text
        self._write()

    def expects(self, said: dict) -> None:
        """What its agent passes may cost, and who approved that, before the first one."""
        self.said["expected"] = said
        self._write()

    def spent(self, cost_usd: float | None) -> None:
        """One agent pass ended, for `cost_usd`, or None when the harness said no cost."""
        spend = self.said["spend"]
        spend["passes"] += 1
        if cost_usd is not None:
            spend["priced"] += 1
            spend["cost_usd"] = round(spend["cost_usd"] + cost_usd, 6)
        self._write()

    def at(self, repo: str, step: str, *, ran: list[dict] | None = None) -> None:
        """`repo` is at `step`: what came before it in the repository has run, and came to what
        `ran` says where the caller already knows."""
        row = self._row(repo)
        row["state"] = RUNNING
        known = {s["step"]: s for s in ran or []}
        for one in row["steps"]:
            if one["step"] == step:
                one["state"] = RUNNING
                break
            over = known.get(one["step"], {"state": DONE, "said": ""})
            one.update(state=over["state"], said=over["said"])
        self._write()

    def ended(self, repo: str, *, ok: bool, steps: list[dict], pr: str = "") -> None:
        self._row(repo).update(
            state=DONE if ok else FAILED, pr=pr,
            steps=[{"step": s["step"], "state": s["state"], "said": s["said"]} for s in steps])
        self._write()

    def context(self, *, repo: str = "", state: str, pr: str = "") -> None:
        row = self.said["context"]
        row.update(state=state, repo=repo or row["repo"], pr=pr)
        self._write()

    def end(self, state: str, detail: str) -> None:
        _over(self.said, state)
        self.said.update(detail=detail, doing="", ended=_now())
        self._write()

    def _row(self, repo: str) -> dict:
        return next(r for r in self.said["repos"] if r["repo"] == repo)

    def _write(self) -> None:
        if not self._kept:
            return
        self.said["updated"] = _now()
        try:
            replace_atomically(self.path, json.dumps(self.said, ensure_ascii=False))
        except OSError as exc:
            if not self._lost:
                log.warning("the record of the onboarding %s could not be written (%s)",
                            self.said["id"], exc)
            self._lost = True


def _over(said: dict, state: str) -> None:
    """The run ended in `state`, and so did whatever was still running in it."""
    said["state"] = state
    for row in [*said["repos"], *([said["context"]] if said["context"] else [])]:
        for one in [row, *row["steps"]]:
            if one["state"] == RUNNING:
                one["state"] = state


def _alive(path: Path) -> bool:
    """Whether the run of this record still holds its lock."""
    lock = lock_beside(path)
    if lock.held_here():
        return True
    try:
        lock.acquire(timeout=0)
    except OSError:  # `Waited`: the run has it. Any other: nobody can tell, and the record stands
        return True
    lock.release()
    return False


def _read(path: Path) -> dict | None:
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("the onboarding record %s could not be read (%s)", path, exc)
        return None
    if said.get("state") == RUNNING and not _alive(path):
        _over(said, STOPPED)
        said.update(ended=said["updated"], detail=(
            f"the process that ran it ended before the onboarding did, at: "
            f"{said['doing'] or 'its start'}. Ask for the onboarding again to go on, "
            f"with `resume` to skip what has its pull request open."))
    said["elapsed_s"] = _seconds(said["started"], said["ended"] or _now())
    return said


def _seconds(start: str, end: str) -> int:
    from datetime import datetime

    return max(0, int((datetime.fromisoformat(end) - datetime.fromisoformat(start))
                      .total_seconds()))


def _files(folder: Path) -> list[Path]:
    """The records in `folder`, the newest first."""
    found = []
    for path in folder.glob("*.json"):
        with contextlib.suppress(OSError):  # removed since it was listed
            found.append((path.stat().st_mtime_ns, path))
    return [path for _, path in sorted(found, reverse=True)]


def _forget_the_oldest(folder: Path) -> None:
    """One that cannot be removed stays, and is said: no onboarding fails over an old record."""
    for path in _files(folder)[KEPT:]:
        if _alive(path):
            continue
        try:
            path.unlink(missing_ok=True)
            Path(lock_beside(path).path).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("the old onboarding record %s could not be removed (%s)", path, exc)


def read_record(project, run: str = "") -> dict | None:
    """How the run `run` stands, or the latest one's, or None when there is no such record."""
    for path in _files(_folder(project)):
        if not run or path.stem == run:
            return _read(path)
    return None


def sentence(said: dict) -> str:
    """Where the run of a record stands, in one line."""
    minutes = said["elapsed_s"] // 60
    long = f"{minutes // 60}h {minutes % 60:02}m" if minutes >= 60 else f"{minutes} min"
    run = f"the onboarding {said['id']} of {said['project']}"
    if said["state"] != RUNNING:
        how = {DONE: "is done", FAILED: "failed", STOPPED: "stopped"}[said["state"]]
        return f"{run} {how}, after {long}: {said['detail']}"
    over = sum(r["state"] in (DONE, FAILED) for r in said["repos"])
    return (f"{run} is running, {long} so far, {over} of {len(said['repos'])} repositories ended. "
            f"Now: {said['doing'] or 'its start'}")


def lines(said: dict) -> list[str]:
    """The same record for a terminal: that line, each repository, and what the passes cost."""
    from beeverforge.onboarding.spend import summed

    out = [sentence(said)]
    context = said["context"]
    for row in [*said["repos"], *([context] if context else [])]:
        what = f"{row['repo'] or 'a repository to create'} (context)" if row is context else (
            row["repo"])
        at = next((s for s in row["steps"] if s["state"] == row["state"]), None)
        after = row["pr"] or (f"{at['step']}{': ' if at['said'] else ''}{at['said']}" if at and (
            row["state"] not in (WAITING, DONE)) else "")
        out.append(f"  {what:<40} {row['state']:<8} {after}".rstrip())
    spend = said.get("spend")  # a record written before the passes were counted has none
    if spend and spend["passes"]:
        out.append(f"  {summed(spend)}")
    if said.get("expected"):
        out.append(f"  expected before the first: {said['expected']['said']}")
    return out
