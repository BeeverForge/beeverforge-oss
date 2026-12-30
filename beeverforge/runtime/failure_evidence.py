"""What a failure says when the factory has READ it: what failed, where, the telling lines, whose it
is, and what a person has to do (the lot of 2026-12-15).

THE DEFECT. A failed deploy was read (its stage, its link, the end of its log) and told ONCE to the
operators; the card's record kept the stage and the link, and the list of what is stopped said "the
people who run the factory have to look at that deploy". The product owner and the tech lead, asked
why, could not say. A CI park carried four lines of a log, the first four, and a failed preparation
carried the class of the failure and no number. A person must sometimes act; the factory must have
read the failure and say it, in plain words, to whoever asks.

ONE STRUCTURE, `Evidence`, and the places that say a failure take their words from it: the card's
record (`facts["deploy"]`: `stage`, `run_url`, `excerpt`, `whose`), the list item, the facts the
roles are handed (`lifecycle/story.py`), the CI park's note, the park of a failed preparation.

THE TELLING LINES OF A LOG are the ones that match an error pattern (the pipeline's own marker,
"error", "failed", "fatal", "exception", "no space left on device", "denied", "timed out", a
non-zero exit), each with the line before it, bounded in lines and in characters. NEVER THE
HEAD OR THE TAIL BLINDLY: a log of two hundred lines with the one that says why in the middle
had it cut off. A log with no such line is its last lines, said to be what they are.

SECRETS STAY OUT: every line passes the platform's credential scrub
(`product.model.scrub_credentials`) before it is kept anywhere, so what the record holds, the
list shows and a model reads has none.

PURE, but for the scrub's read of this process's own secrets.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

#: What stands for a text that could not be scrubbed.
UNREAD = "[withheld]"

#: The most lines, and the most characters, the telling lines of one log keep.
MOST_LINES = 12
MOST_CHARS = 1500
#: The most a shown line keeps: a minified bundle's one line is not evidence.
LINE_CHARS = 240

#: A LINE THAT SAYS SOMETHING WENT WRONG. The pipeline's own marker, the words a tool uses for a
#: failure, and the few that are the commonest causes of one nobody wrote code for.
_ERROR = re.compile(
    r"##\[error\]|\berrors?\b|\bfail(?:ed|ure|s)?\b|\bfatal\b|\bexception\b|\btraceback\b|"
    r"no space left on device|\bdenied\b|timed? ?out|\bcannot\b|\bunable to\b|out of memory|"
    r"\bkilled\b|exit(?:ed)?(?: with)?(?: status| code)?\W{0,3}[1-9]\d*\b|non-?zero|"
    r"\bunauthori[sz]ed\b|\bforbidden\b|\brefused\b", re.IGNORECASE)
#: THE ONES THAT NAME A CAUSE, not only a failure: the line to say first when there are several.
_CAUSE = re.compile(
    r"no space left on device|\bdenied\b|timed? ?out|out of memory|cannot allocate|\bfatal\b|"
    r"\bunauthori[sz]ed\b|\bforbidden\b|could not resolve|connection (?:refused|reset)|"
    r"##\[error\]", re.IGNORECASE)
_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s*")
GAP = "[...]"
#: Stands for the middle of a line longer than `LINE_CHARS`.
_SHORTENED = " [...] "
#: How the line that says an excerpt is a choice from its log begins.
_CHOSEN = "[... chosen:"
#: The most that line takes, its line break included.
_CHOSEN_CHARS = 120
#: `user:secret@host/…`, typed with no scheme: the platform's scrub reads an address by its scheme.
#: A user alone is left (`git@host:owner/name`), and so is an image's `name:tag@sha256:…`.
_NO_SCHEME = re.compile(
    r"(?<![^\s'\"(\[=,])[^\s/@:'\"(\[=,]+:[^\s/]+@(?=[^\s/@:]+(?::\d+)?/)")


def clean(line: str, *, scrub: bool = True) -> str:
    """One log line as a person reads it: without the `<job>\\t<step>\\t<timestamp>` gh puts before
    it, without the stamp, cut to `LINE_CHARS`, with no credential in it (`scrub`)."""
    parts = line.split("\t")
    if len(parts) >= 3:
        line = "\t".join(parts[2:])
    line = _STAMP.sub("", line).strip()
    line = scrubbed(line) if scrub else line
    if len(line) <= LINE_CHARS:
        return line
    # BOTH ENDS: a tool says what it was doing first and why it failed last
    head = LINE_CHARS // 2
    return f"{line[:head]}{_SHORTENED}{line[head + len(_SHORTENED) - LINE_CHARS:]}"


def scrubbed(text: str, *, userinfo: str = "") -> str:
    """`text` with every credential withheld (`product.model.scrub_credentials`, whose `userinfo`
    this is). A scrub that cannot run withholds the whole text: a log is never shown on a guess
    that it is clean."""
    from beeverforge.product.model import scrub_credentials

    try:
        return scrub_credentials(text, userinfo=userinfo)
    except Exception as exc:  # noqa: BLE001 — withheld whole, never passed through unread
        log.warning("a log line could not be scrubbed, so it is withheld whole (%s)",
                    str(exc)[:120])
        return UNREAD


def as_typed(value: object) -> object:
    """`value`, which somebody typed, as a log line or a journal may hold it: the same value, with
    every credential in its text withheld.

    AN ADDRESS CARRIES ONE (#206). A clone URL may be written `https://user:token@host/…`, and the
    audit line, the registry's warning and an onboarding's journal printed it whole. The address is
    what those lines are for, so it stays readable and the marker says that something was withheld;
    `git@`, which every forge's SSH address names and is no credential, is left as written."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        return {as_typed(k): as_typed(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_typed(v) for v in value]
    from beeverforge.product.model import WITHHELD_CREDENTIAL

    withheld = WITHHELD_CREDENTIAL + "@"
    return _NO_SCHEME.sub(withheld, scrubbed(str(value), userinfo=withheld))


def telling_lines(log: str, *, most_lines: int = MOST_LINES, most_chars: int = MOST_CHARS,
                  context: int = 1, scrub: bool = True) -> list[str]:
    """The lines of `log` that say why it failed — each error line with `context` line(s) before
    it — within `most_lines` lines and `most_chars` characters; the log's last lines when it has
    no error line. Scrubbed (`scrub`: a WORKFLOW passes False, for the scrub reads this process's
    secrets, which a replay must not, and takes a log scrubbed where it was read), in the log's
    order. `[]` for an empty log."""
    lines = [raw for raw in (log or "").split("\n") if raw.strip()]
    errors = [i for i, raw in enumerate(lines) if _ERROR.search(raw)]
    if not errors:
        picked = list(range(max(0, len(lines) - most_lines), len(lines)))
    else:
        # TOO MANY FOR THE LINES: the middle ones go, the first and the last stay — the first is
        # where it began to go wrong, the last is what the run ended on
        def window(kept: list[int]) -> list[int]:
            return sorted({j for i in kept for j in range(max(0, i - context), i + 1)})

        while len(errors) > 2 and len(window(errors)) > most_lines:
            del errors[len(errors) // 2]
        picked = window(errors)
    out: list[str] = []
    used = 0
    for i in picked:
        text = clean(lines[i], scrub=scrub)
        if not text or (out and out[-1] == text):
            continue
        if used + len(text) + 1 > most_chars:
            break
        out.append(text)
        used += len(text) + 1
    return out[-most_lines:] if not errors else out[:most_lines]


def has_error_line(log: str) -> bool:
    """Whether any line of `log` matches an error pattern."""
    return any(_ERROR.search(line) for line in (log or "").split("\n"))


def strongest(excerpt: str) -> str:
    """The one line of an excerpt that says what went wrong: the first that names a cause, else the
    first error line, else its last line. "" for an empty excerpt."""
    lines = [x.strip() for x in (excerpt or "").split("\n")
             if x.strip() and not x.startswith(_CHOSEN)]
    for pattern in (_CAUSE, _ERROR):
        found = next((x for x in lines if pattern.search(x)), "")
        if found:
            return found
    return lines[-1] if lines else ""


# ── whose it is, and what a person has to do ───────────────────────────────────────────────────

#: A failure of the pipeline's or the project's own definition: nothing around it failed.
PIPELINE = "pipeline"


def whose_of(text: str, *, exit_code: int | None = None, command: str = "") -> str:
    """`credential`, `network` or `box` when the words say so (`setup_failure`'s own reading, the
    one place those words are matched), else `PIPELINE`."""
    from beeverforge.orchestrator import setup_failure as sf

    cause = sf.class_of(text, exit_code=exit_code, command=command)
    return PIPELINE if cause == sf.REPOSITORY else cause


#: WHAT A PERSON HAS TO DO, one plain sentence for each class, in the language of the conversation.
_DO = {
    "en": {
        "credential": "A person has to renew or correct the credential it uses, then run the "
                      "pipeline again.",
        "network": "A person has to check that what it calls answers from where it runs, then run "
                   "the pipeline again.",
        "box": "A person has to free the machine it runs on (disk space, memory), then run the "
               "pipeline again.",
        "pipeline": "A person has to read the failing step, fix the pipeline's own definition or "
                    "the code it builds, and run it again.",
    },
    "pt-BR": {
        "credential": "Alguém precisa renovar ou corrigir a credencial que ela usa e rodar a "
                      "pipeline de novo.",
        "network": "Alguém precisa verificar se o que ela chama responde de onde ela roda e "
                   "rodar a pipeline de novo.",
        "box": "Alguém precisa liberar a máquina onde ela roda (espaço em disco, memória) e "
               "rodar a pipeline de novo.",
        "pipeline": "Alguém precisa ler a etapa que falhou, corrigir a definição da própria "
                    "pipeline ou o código que ela constrói, e rodá-la de novo.",
    },
}

#: THE SAME FOR A PREPARATION THAT FAILED (`setup:`): a command on the box, not a pipeline.
_DO_SETUP = {
    "en": {
        "credential": "A person has to renew or correct the credential this command uses.",
        "network": "A person has to check that what this command reaches answers from the box.",
        "box": "A person has to free the box this command ran on (disk space, memory) or give it "
               "the tool the command needs.",
    },
    "pt-BR": {
        "credential": "Alguém precisa renovar ou corrigir a credencial que este comando usa.",
        "network": "Alguém precisa verificar se o que este comando acessa responde a partir da "
                   "máquina.",
        "box": "Alguém precisa liberar a máquina onde este comando rodou (espaço em disco, "
               "memória) ou dar a ela a ferramenta de que o comando precisa.",
    },
}


def what_to_do(whose: str, *, language: str | None = None, setup: bool = False) -> str:
    """The sentence for a person, for the class `whose`. "" for a class with none."""
    from beeverforge.product.voice import _pick

    table = _pick(_DO_SETUP if setup else _DO, language)
    return table.get(whose, "") if isinstance(table, dict) else ""


_SAID = {
    "en": "It failed at {stage}: {line}",
    "pt-BR": "Falhou em {stage}: {line}",
}
_SAID_NO_STAGE = {
    "en": "It failed: {line}",
    "pt-BR": "Falhou: {line}",
}


@dataclass(frozen=True)
class Evidence:
    """A failure as the factory read it. `what`: the stage or the step; `where`: the link, host or
    box; `excerpt`: the telling lines; `whose`: the class (`whose_of`)."""

    what: str = ""
    where: str = ""
    excerpt: str = ""
    whose: str = ""

    @property
    def line(self) -> str:
        return strongest(self.excerpt)

    def said(self, *, language: str | None = None) -> str:
        """`It failed at <stage>: <the line>. <what a person does>` — "" when it holds neither a
        stage nor a line (nothing was read: the caller says its own generic words)."""
        from beeverforge.product.voice import _pick

        if not (self.what or self.line):
            return ""
        head = _pick(_SAID if self.what else _SAID_NO_STAGE, language).format(
            stage=self.what, line=self.line or "-").rstrip(".")
        return " ".join(x for x in (f"{head}.", what_to_do(self.whose, language=language)) if x)


def of_deploy(deploy: dict | None) -> Evidence:
    """The evidence a card's record keeps of its deploy (`facts["deploy"]`)."""
    deploy = deploy if isinstance(deploy, dict) else {}
    excerpt = str(deploy.get("excerpt") or "")
    from beeverforge.adapters.forge.base import stage_path

    return Evidence(what=stage_path(deploy.get("stage")),
                    where=str(deploy.get("run_url") or deploy.get("url") or ""),
                    excerpt=excerpt, whose=str(deploy.get("whose") or "") or (
                        whose_of(excerpt) if excerpt else ""))


def read_deploy_failure(forge: object, *, run: str) -> dict | None:
    """`deploy_failure_of`, with the log cut to its telling lines (scrubbed) and `whose` said:
    `{stage, url, excerpt, whose}`, or None when the forge could not say. The Core's port hands the
    raw tail; choosing from it is the runtime's."""
    from beeverforge.adapters.forge.base import EXCERPT_CHARS, deploy_failure_of

    found = deploy_failure_of(forge, run=run)
    if found is None:
        return None
    # the line that says it is a choice is part of the room: a reader keeps `EXCERPT_CHARS` of it
    told = telling_lines(found["excerpt"], most_chars=EXCERPT_CHARS - _CHOSEN_CHARS)
    excerpt = "\n".join(told)
    whose = whose_of(excerpt) if excerpt else ""
    read = sum(1 for line in found["excerpt"].split("\n") if line.strip())
    if told and len(told) < read:
        excerpt += (f"\n{_CHOSEN} {len(told)} of the last {read} lines read of this log are shown "
                    f"here; the run has the whole]")
    return {**found, "excerpt": excerpt, "whose": whose}
