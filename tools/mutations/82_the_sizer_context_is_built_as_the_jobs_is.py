"""#82, proven by breaking it — the pre-flight sizer's context is built as the job's is.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/82_the_sizer_context_is_built_as_the_jobs_is.py

THE CLAIMS, each held by a row:
  1. **The sizer gets the project's profile**: a baseline it waives never reaches the sizer.
  2. **The sizer gets the operator root `deployment_root` answers** for the box kind, not pinned.
  3. **With no profile and no operator directory the context is the one it always was.**
"""

TEST = "tests/test_the_sizer_context_is_built_as_the_jobs_is.py"

ACT = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("M1 the sizer's context is built with no profile", ACT,
     "                            profile=resolve_profile(manifest.profile, "
     "project_dir=context_root),\n",
     "                            profile=None,\n"),
    ("M2 the sizer's context pins the operator tier", ACT,
     "                            operator_root=deployment_root(default_sandbox()))\n",
     "                            operator_root=None)\n"),
    ("M3 the sizer's context names an operator root nobody configured", ACT,
     "                            operator_root=deployment_root(default_sandbox()))\n",
     "                            operator_root=deployment_root(default_sandbox()) "
     "or \"/operator\")\n"),
]
