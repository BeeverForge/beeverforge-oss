"""`make e2e-journey CANDIDATE=<tag or commit>` — docs/long-journey.md. It SPENDS on a real model.

Exit 0 when every stage passed and the run's installation was taken down, 1 otherwise, 2 when it
could not start (nothing was touched)."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from tests.journey.long import pipeline, report
from tests.journey.long.core import (
    Invariant,
    Run,
    Stage,
    interruptible,
    play,
    uninterruptible,
)
from tests.journey.long.delivery import STAGES
from tests.journey.long.install import Installation, Refused
from tests.journey.long.invariants import INVARIANTS
from tests.journey.long.platform import Platform
from tests.journey.long.requester import SCENARIOS, PanelDoor
from tests.journey.long.stages import PROJECT
from tests.journey.long.world import World


def journey(candidate: str, *, environ: dict[str, str], world: World,
            stages: Sequence[Stage] = STAGES, invariants: Sequence[Invariant] = INVARIANTS) -> int:
    if not candidate.strip() or candidate.startswith("-"):
        raise Refused("name the candidate: make e2e-journey CANDIDATE=<tag or commit>")
    language = environ.get("JOURNEY_LANGUAGE") or "en"
    if language not in SCENARIOS:
        raise Refused(f"JOURNEY_LANGUAGE is one of {', '.join(SCENARIOS)}")
    runs = Path(environ.get("LONG_JOURNEY_RUNS")
                or Path(environ.get("HOME", ".")) / ".cache" / "beeverforge-journey")
    run = Run(world, candidate.strip())
    folder = runs / f"{run.started.replace(':', '')}-{os.urandom(3).hex()}"
    installation = Installation(run, folder, environ)
    try:
        folder.mkdir(parents=True)
    except OSError as exc:
        raise Refused(f"the run's folder cannot be made under {runs} ({exc.strerror}): set "
                      f"LONG_JOURNEY_RUNS to a folder you may write in") from exc
    run.state.update(installation=installation, scenario=SCENARIOS[language],
                     platform=Platform(run, installation),
                     door=PanelDoor(run, installation, PROJECT),
                     model=(environ.get("JOURNEY_MODEL") or "").strip())
    print(f"the run is in {folder}", flush=True)
    with interruptible():
        try:
            play(run, stages, invariants)
        finally:
            with uninterruptible():
                run.start_cleanup()
                _platform_costs(run)
                installation.down()
                # after the stack: the worker is joined to their networks
                pipeline.take_down(run)
                page = report.write(run, folder / "report")
                print(f"{'PASSED' if run.passed else 'FAILED'} — the report: {page}", flush=True)
    return 0 if run.passed else 1


#: seconds the clean-up gives the platform's own cost records
COSTS_WITHIN = 60


def _platform_costs(run: Run) -> None:
    """What the platform itself recorded spending, read before it is taken down. What cannot be
    read stays unknown."""
    platform: Platform = run.state["platform"]
    if "product" not in run.state:
        return
    try:
        run.deadline = run.world.now() + run.within(COSTS_WITHIN)
        for project in run.state["product"].repositories:
            for one in platform.get(f"/api/metrics?project={project}").get("runs") or []:
                run.cost("platform", one["cost_usd"] if one.get("cost_reported") else None)
    except Exception as exc:  # noqa: BLE001 — said on the page
        run.costs.pop("platform", None)
        run.cost("platform", None)
        run.notes.append(f"The platform's own cost records could not be read: {exc}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        return journey(argv[0] if len(argv) == 1 else "", environ=dict(os.environ), world=World())
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
