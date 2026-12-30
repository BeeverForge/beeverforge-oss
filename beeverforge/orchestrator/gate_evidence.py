"""What one run of a check left behind, said on its line of a pull request."""

from __future__ import annotations

from beeverforge.contracts.run import ValidationResult

#: How much of a check's command its line shows. The whole one is in the project's manifest, or in
#: the platform for its own scan, whose pattern alone took a fifth of what Azure Repos accepts.
COMMAND_SHOWN = 160


def command(result: ValidationResult) -> str:
    """The command as its line shows it: whole, or its beginning and an ellipsis."""
    if len(result.command) <= COMMAND_SHOWN:
        return result.command
    return result.command[:COMMAND_SHOWN].rstrip() + "…"


def said(result: ValidationResult) -> str:
    """The time it took, the limit it had and the tests it counted, to append to the gate's line.
    "" for a result that was not measured, so its line stays as it was."""
    if result.seconds is None:
        return ""
    limit = (f" of its {_time(result.limit_seconds, whole=True)}"
             if result.limit_seconds is not None else "")
    return f" · took {_time(result.seconds)}{limit} · {_counts(result)}"


def _time(seconds: float, *, whole: bool = False) -> str:
    """`47 s`, `12 min 04 s`; `whole` leaves out the seconds of a round number of minutes."""
    minutes, rest = divmod(round(seconds), 60)
    if not minutes:
        return f"{rest} s"
    return f"{minutes} min" if whole and not rest else f"{minutes} min {rest:02d} s"


def _counts(result: ValidationResult) -> str:
    tests = result.tests
    if tests is None:
        return "no test counts in its output"
    ended = ", ".join(f"{n} {word}" for n, word in (
        (tests.passed, "passed"), (tests.failed, "failed"), (tests.skipped, "skipped"),
        (tests.errors or None, "errors")) if n is not None)
    left_out = f" · {tests.deselected} deselected" if tests.deselected else ""
    if tests.collected is None:
        return f"{ended}{left_out}"
    said = f"{tests.collected} tests: {ended}" if ended else f"{tests.collected} tests"
    return f"{said}{left_out}"
