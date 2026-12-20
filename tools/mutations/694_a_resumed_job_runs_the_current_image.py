r"""A resumed job runs in the image the deployment uses now and says so: proven by forgetting it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/694_a_resumed_job_runs_the_current_image.py

Three claims (#694). WHICH: a pass after a wait asks again, the launch's own pass does not, and what
a launch refuses a resume refuses. WHO KNOWS: the job's loop tells the activity that it waited,
and a later change of the card counts as a wait. SAID: each pass writes the image it runs in once,
naming both when they differ, and a box that runs no image claims none.
"""

TEST = "tests/test_a_resumed_job_runs_the_current_image.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
FACTORY = "beeverforge/factory.py"
MACHINE = "beeverforge/orchestrator/machine.py"

ASKS = "    return _resolved_image(project, sandbox=inp.sandbox) if inp.resumed else inp.image\n"

MUTATIONS = [
    # ── which image ───────────────────────────────────────────────────────────────────────────
    ("a resumed pass keeps the image of the launch", ACTIVITIES,
     ASKS, "    return inp.image\n"),
    ("the launch's own pass asks again too", ACTIVITIES,
     ASKS, "    return _resolved_image(project, sandbox=inp.sandbox)\n"),
    ("an image the box cannot honour is tried again and again", ACTIVITIES,
     ASKS,
     "    return resolve_box_image(project, sandbox=inp.sandbox) if inp.resumed else inp.image\n"),

    # ── who knows the job waited ──────────────────────────────────────────────────────────────
    ("the job forgets that it waited", WORKFLOW,
     "        self._waited = True\n", ""),
    ("a later change of the card keeps the image of the first", WORKFLOW,
     "                resumed=self._waited or params.change > 0,\n",
     "                resumed=self._waited,\n"),
    ("every pass is told the job waited", WORKFLOW,
     "                resumed=self._waited or params.change > 0,\n",
     "                resumed=True,\n"),

    # ── the line ──────────────────────────────────────────────────────────────────────────────
    ("the runner is not told the image of the launch", ACTIVITIES,
     "    runner.launched_with = inp.image\n", ""),
    ("the runner is not told its image", FACTORY,
     "        box_image=image if installed_box_traits(sandbox).honours_image else \"\",\n",
     "        box_image=\"\",\n"),
    ("a box that runs no image claims one", FACTORY,
     "        box_image=image if installed_box_traits(sandbox).honours_image else \"\",\n",
     "        box_image=image,\n"),
    ("a run does not name its box", MACHINE,
     "        self._set_state(ticket, JobState.PREPARING)\n        self._names_its_box(ticket)\n",
     "        self._set_state(ticket, JobState.PREPARING)\n"),
    ("a repair does not name its box", MACHINE,
     "        self._set_state(ticket, JobState.REPAIRING)\n        self._names_its_box(ticket)\n",
     "        self._set_state(ticket, JobState.REPAIRING)\n"),
    ("a review read again does not name its box", MACHINE,
     "        self._names_its_box(ticket)\n        # A REVIEW READ AGAIN",
     "        # A REVIEW READ AGAIN"),
    ("an image that changed is not said to have", MACHINE,
     "        if self.launched_with in (\"\", self.box_image):\n",
     "        if True:\n"),
    ("an image that did not change is said to have", MACHINE,
     "        if self.launched_with in (\"\", self.box_image):\n",
     "        if self.launched_with == \"\":\n"),
    ("a pass with no image names an empty one", MACHINE,
     "        if not self.box_image:\n            return\n",
     ""),
]
