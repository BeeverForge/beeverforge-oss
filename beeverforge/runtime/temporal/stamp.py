"""What every door that starts a job writes on its `JobParams` (#1435, #1467).

Four doors build one: the poller's `start_jobs`, the panel's `scan`, `start --durable` and the
starter. A field one of them left out was a job that failed, so what they share is written here.
APPLICATION SIDE ONLY: it reads the entry points, which a workflow body may not.
"""

from __future__ import annotations

from beeverforge.adapters.sandbox.registry import installed_box_traits


def stamped_at_the_start(project, sandbox: str) -> dict[str, object]:
    """The box's traits and the project's language, as keywords of `JobParams`. The workflow may
    ask only the built-in table and may not read the registry, so both travel as data."""
    return {"box": installed_box_traits(sandbox),
            "language": str(getattr(project, "language", "") or "")}


def image_the_registry_names(project) -> str:
    """The image a door OTHER THAN THE WORKER'S writes on the job: the project's own `box.image`,
    else `""`, which the worker's first pass resolves (`activities._image_of_the_pass`). The panel
    is not given the worker's `BEEVERFORGE_SANDBOX_IMAGE`, so what it would answer for the
    deployment's default is another image."""
    return str(getattr(getattr(project, "box", None), "image", None) or "").strip()
