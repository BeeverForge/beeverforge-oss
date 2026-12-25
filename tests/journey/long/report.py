"""THE ONE PAGE OF A RUN, and the files beside it. EVERYTHING WRITTEN PASSES `redact`: the values
the run holds as secrets, then the platform's own withholding of credentials by shape and name."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from beeverforge.product.model import scrub_credentials
from tests.journey.long.core import PASSED, Run

#: what a run that names no model was played on
THE_DEFAULT = "the harness's default"


def redact(text: str, secrets: set[str]) -> str:
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "[withheld]")
    return scrub_credentials(text)


def money(calls: list[float | None]) -> str:
    """A total only when every call said its cost: a partial sum reads as the whole."""
    known = [c for c in calls if c is not None]
    if len(known) == len(calls):
        return f"${sum(known):.4f} over {len(calls)} calls"
    return (f"unknown ({len(calls) - len(known)} of {len(calls)} calls said no cost; the others "
            f"sum to ${sum(known):.4f})")


def write(run: Run, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    clean = lambda value: redact(str(value), run.secrets)  # noqa: E731
    e = lambda value: html.escape(clean(value))  # noqa: E731
    dumped = lambda value: clean(json.dumps(value, indent=2, ensure_ascii=False, default=str))  # noqa: E731
    verdict = "PASSED" if run.passed else "FAILED"
    costs = {source: money(calls) for source, calls in sorted(run.costs.items())}
    parts = [
        "<!doctype html><meta charset='utf-8'><title>Long journey</title>",
        "<style>body{font:14px/1.5 sans-serif;max-width:70em;margin:2em auto;padding:0 1em}"
        "pre{white-space:pre-wrap;background:#f4f4f4;padding:.7em}table{border-collapse:collapse}"
        "td,th{border:1px solid #ccc;padding:.2em .6em;text-align:left;vertical-align:top}"
        ".failed{color:#b00}.passed{color:#070}</style>",
        f"<h1>Long journey: <span class='{verdict.lower()}'>{verdict}</span></h1>",
        f"<p>Candidate <code>{e(run.candidate)}</code>, started {e(run.started)}, model "
        f"{e(run.state.get('model') or THE_DEFAULT)}.</p>",
        "<p>The requester drove the panel's API with their own credential, <b>not a browser</b>: "
        "what the panel draws was not looked at, and there are no screenshots.</p>",
        *(f"<p>{e(note)}</p>" for note in run.notes),
    ]
    if run.interrupted:
        parts.append("<p class='failed'>The run was interrupted.</p>")
    if run.left_behind:
        parts.append("<h2 class='failed'>Left behind</h2><pre>"
                     + e("\n".join(run.left_behind)) + "</pre>")
    parts.append("<h2>Timeline</h2><table><tr><th>stage<th>started<th>seconds<th>verdict<th>why")
    for s in run.stages:
        parts.append(f"<tr><td>{e(s.key)} {e(s.title)}<td>{e(s.started)}<td>{s.seconds:.0f}"
                     f"<td class='{'passed' if s.verdict == PASSED else 'failed'}'>{s.verdict}"
                     f"<td>{e(s.why)}")
    parts.append("</table><h2>Checks</h2><table><tr><th>stage<th>check<th>holds<th>detail")
    for s in run.stages:
        for c in s.checks:
            parts.append(f"<tr><td>{e(s.key)}<td>{e(c.name)}<td>{'yes' if c.ok else 'NO'}"
                         f"<td>{e(c.detail[:600])}")
    parts.append("</table><h2>Cost of the model</h2><table>")
    parts += [f"<tr><th>{e(source)}<td>{e(said)}" for source, said in costs.items()]
    parts.append("</table>" if costs else "<tr><td>unknown: no call was recorded</table>")
    parts.append("<h2>Transcript</h2>")
    parts += [f"<p><b>{e(who)}</b></p><pre>{e(text)}</pre>" for who, text in run.transcript]
    parts.append("<h2>Judge</h2>")
    parts += [f"<pre>{html.escape(dumped(v))}</pre>" for v in run.verdicts]
    parts.append("<h2>Records</h2>")
    parts += [f"<details><summary>{e(name)}</summary><pre>{html.escape(dumped(value))}</pre>"
              f"</details>" for name, value in run.records.items()]
    parts.append("<h2>Logs</h2><ul>")
    logs = folder / "logs"
    logs.mkdir(exist_ok=True)
    for name, text in {**run.logs, "commands": "\n".join(run.commands)}.items():
        file = re.sub(r"[^A-Za-z0-9._-]+", "-", name) + ".txt"
        (logs / file).write_text(clean(text), encoding="utf-8")
        parts.append(f"<li><a href='logs/{file}'>{e(name)}</a>")
    parts.append("</ul>")
    page = folder / "index.html"
    page.write_text("\n".join(parts), encoding="utf-8")
    (folder / "result.json").write_text(dumped({
        "candidate": run.candidate, "started": run.started,
        "model": run.state.get("model") or THE_DEFAULT, "passed": run.passed,
        "interrupted": run.interrupted, "left_behind": run.left_behind, "cost": costs,
        "stages": [{"key": s.key, "verdict": s.verdict, "seconds": round(s.seconds),
                    "why": s.why} for s in run.stages]}), encoding="utf-8")
    return page
