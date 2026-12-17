"""#82, proven by breaking it — the pre-flight sizer's context is built as the job's is.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/82_the_sizer_context_is_built_as_the_jobs_is.py

THE CLAIMS, each held by a row:
  1. **The sizer gets the project's profile**: a baseline it waives is not in the sizer's PROMPT.
  2. **The profile resolves against the synced checkout**, so a text-only size finds a profile
     the project keeps in its repository; the registry's `repo_path` is no checkout.
  3. **The operator root is the sizer's OWN box's answer** (the host worktree it runs in), not the
     job's box kind's, and not pinned.
  4. **With no profile and no operator directory the context is the one it always was.**
"""

TEST = "tests/test_the_sizer_context_is_built_as_the_jobs_is.py"

#: RE-PINNED 2026-12-11 (ready-before-the-lane): the pre-flight's model call moved into
#: `runtime/rehearsal.py::ask`, which builds the same context; the claims did not move.
ACT = "beeverforge/runtime/rehearsal.py"

MUTATIONS = [
    ("M1 the sizer's context is built with no profile", ACT,
     "                        profile=resolve_profile(manifest.profile, project_dir=checkout),\n",
     "                        profile=None,\n"),
    ("M2 the profile is looked for in the registry's repo_path, which is no checkout", ACT,
     "                        profile=resolve_profile(manifest.profile, project_dir=checkout),\n",
     "                        profile=resolve_profile(manifest.profile,\n"
     "                                                project_dir=Path(project.repo_path)),\n"),
    ("M3 the sizer's context pins the operator tier", ACT,
     "                        operator_root=operator_guidelines.guidelines_root(\n"
     "                            sandbox, operator_guidelines.gather()),\n",
     "                        operator_root=None,\n"),
    ("M4 the operator root is the job's box kind's answer, not the sizer's own box's", ACT,
     "                        operator_root=operator_guidelines.guidelines_root(\n"
     "                            sandbox, operator_guidelines.gather()),\n",
     "                        operator_root=operator_guidelines.deployment_root(\n"
     "                            \"container\"),\n"),
    ("M5 the sizer's context names an operator root nobody configured", ACT,
     "                        operator_root=operator_guidelines.guidelines_root(\n"
     "                            sandbox, operator_guidelines.gather()),\n",
     "                        operator_root=operator_guidelines.guidelines_root(\n"
     "                            sandbox, operator_guidelines.gather()) or \"/operator\",\n"),
]
