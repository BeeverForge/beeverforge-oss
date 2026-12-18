## Platform actions this change relies on, and how each failure is handled

- **Forge: list checks** (`gh pr checks`, as before). Unreadable → the read raises, the merge watch treats it as pending and says so (unchanged).
- **Forge: list PR comments and the head commit** (`gh pr view --json headRefOid,comments`, new, only for a check the project declares under `checks:`). A failed or malformed read raises inside the findings read; the table then has no evidence and asks a person with the note "the forge could not be read for its findings (…)". Nothing is repaired blind.
- **Forge: push** — unchanged. A repair stopped halfway leaves the branch exactly as `repair_ci` does today; the next read starts from the checks.
- **Tracker: comment on the card** — unchanged. The park note now names the cause for each case: no comment starts with the marker, the marked comment names an older head, the comment was deleted between the watch's read and the repair's own read, or the forge read failed.
- **Worker: sync the repository's checkout to read the manifest's `checks:`** (only on a forge that can read findings). An unreadable manifest degrades to reading the checks as before and is logged.

Azure DevOps and the local forge answer `""` for a declared check; the decision stays an ask. A project with no `checks:` is never asked for comments and decides byte for byte as before (test).

Noted, not changed: the existing "re-run when a log names no changed file" move is skipped for findings (they name what to change). `bounded_evidence` cuts a long findings comment the way it cuts a log, keeping its last lines.

Repair pass: the half-stopped test now runs `repair_ci` with an agent that stops (origin's branch tip unchanged, next read is a repair again); the upgrade replay reads a history recorded on a blind `check` park, stored in `tests/fixtures/histories/` (`workflow.py` is untouched); the test fake's gate runs without a shell and its comments carry `updatedAt`, as `gh` answers. The type gate shows no error on a changed line and bandit shows no medium or high finding in the diff.
