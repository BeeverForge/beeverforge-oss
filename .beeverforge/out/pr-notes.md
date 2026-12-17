What the change does now: every pass that pushes (first pass, gate repair, review repair, CI repair, adjust) rewrites the `## Change notes` section of the pull request body whole, from the file `.beeverforge/out/pr-notes.md` the pass leaves in its workspace. The file is never committed. A pull request opened before this change gets the section inserted above `## What the agent says it did`; a pass that leaves no file keeps the section and marks it `Not updated by <pass>`. The notes are bounded by the forge's description ceiling and cut with a line giving both lengths, and credentials in them are withheld before the read cut.

Platform actions and reads this change relies on, and how each failure is handled:

| Action | Changed by this PR | On failure |
| --- | --- | --- |
| Read `.beeverforge/out/pr-notes.md` from the workspace | New: `_read_pr_notes` | No file, an empty one, a symlink, a non-file or an OSError returns None and never fails the pass; `_with_notes` keeps the section and marks it `Not updated by`. |
| Withhold credentials in the notes | New: `_read_pr_notes` calls `_without_credentials` before the read cut | A credential the cut would split is withheld whole first, so no head is left. |
| `git add` in the commit | Changed: `_add_leaving_out` always excludes the notes file | The file stays on disk for the pass to read and is never in the commit. |
| Read the PR body (`forge.pr_body`) | Reused: `_republish_review` now also carries the notes | A body that cannot be read returns False and writes nothing, so nothing is published over it. |
| Open the PR with its body (`forge.open_pr`) | Changed: `_pr_body` writes the section from the first pass's notes | Unchanged: no notes means no section, and the PR opens as before. |
| Rewrite the PR body (`forge.set_pr_body`) | Changed: `_republish_review` writes the section whole | On a refusal it returns False and logs BEEVERFORGE_PR_BODY_REFUSED; `_republish_review` emits "the change notes were not published" on the card and the job goes on. |
| Fit the body to the forge's description ceiling | Changed: `_fit_to_forge` gives the notes up last | The notes are cut with a line giving both lengths; the review and the `Cost:` line are kept. |
| A pass stopped halfway | Reused: the publish runs only after the push | Nothing is published; the next pass rewrites the section from its own file. |
