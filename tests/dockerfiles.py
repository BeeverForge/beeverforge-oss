"""Reading the Dockerfiles this repository builds, one way, for every guard that asks.

WHY THIS IS A MODULE. Three guards needed "what is this image built FROM" within a day of each
other, and the naive answer — grep the file for `FROM` — is wrong in two ways that a release run
found the expensive way:

  · A COMMENT IS NOT AN INSTRUCTION. `test_the_sandbox_is_exempt_because_it_inherits_and_not_
    because_it_forgot` asserted `"FROM beeverforge-python" in text` and kept passing after the
    real `FROM` had changed, because the comment above it QUOTES the old line while explaining why
    it was wrong (2026-08-31). A guard satisfied by prose about a defect is a guard that certifies
    the defect.

  · `FROM ${ARG}` NAMES NOTHING UNTIL THE ARG IS RESOLVED. The sandbox is built FROM a build
    argument so that one file can serve a contributor building offline and a workflow whose
    builder cannot see any local image; the answer a reader needs is the ARG's default, which is
    what a bare `docker build` of that file actually resolves.

`tests/add_ons.py` and `tests/installer_script.py` are the same pattern: a fact several guards
need is read in one place, so it cannot be read two different ways.
"""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Mapping

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCKER = ROOT / "docker"

#: `FROM <ref> [AS <stage>]`, at the start of a line, which is the only place an instruction is.
_FROM = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?\s*$",
                   re.IGNORECASE | re.MULTILINE)
#: `ARG NAME=default` — only the ones with a default can resolve anything on their own.
_ARG = re.compile(r"^\s*ARG\s+([A-Za-z_][A-Za-z0-9_]*)=(\S+)\s*$", re.IGNORECASE | re.MULTILINE)


def instructions(text: str) -> str:
    """`text` with comment lines removed, so a `FROM` inside prose is never read as one."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def arg_defaults(text: str) -> dict[str, str]:
    return dict(_ARG.findall(instructions(text)))


def resolve(reference: str, args: dict[str, str]) -> str:
    """`${NAME}` / `$NAME` replaced by that ARG's default, as a bare `docker build` would."""
    for name, default in args.items():
        reference = reference.replace(f"${{{name}}}", default).replace(f"${name}", default)
    return reference


def froms(path: pathlib.Path) -> list[tuple[str, str | None]]:
    """`(resolved reference, stage name or None)` for every `FROM` in `path`, in order."""
    text = path.read_text()
    args = arg_defaults(text)
    return [(resolve(ref, args), stage) for ref, stage in _FROM.findall(instructions(text))]


def base_of(name: str) -> str:
    """What `docker/<name>.Dockerfile`'s FIRST stage is built on, ARG defaults resolved."""
    found = froms(DOCKER / f"{name}.Dockerfile")
    assert found, f"docker/{name}.Dockerfile declares no FROM at all"
    return found[0][0]


#: Compose's `${NAME}` / `${NAME:-default}` / `${NAME-default}`, whose default holds no other `${…}`.
_COMPOSE_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?)-([^${}]*))?\}")


def interpolate(reference: str, env: Mapping[str, str] | None = None) -> str:
    """A compose value with its `${…}` expressions resolved against `env`, else their defaults.

    INNERMOST FIRST, AS COMPOSE DOES: the file nests one default inside another
    (`${TEMPORAL_UI_URL:-http://localhost:${TEMPORAL_UI_PORT:-8080}}`), and read outermost first the inner `}`
    closes the outer default. `${A:-d}` takes `d` when A is unset or empty, `${A-d}` only when it is
    unset — the one-character difference `test_the_version_row_of_the_example_file_is_what_the_
    images_resolve_to` measures on Compose itself."""
    env = env or {}

    def one(match: re.Match[str]) -> str:
        name, colon, default = match.group(1), match.group(2), match.group(3)
        if default is None:
            return env.get(name, "")
        if colon:
            return env.get(name) or default
        return env[name] if name in env else default

    previous = None
    while previous != reference:
        previous, reference = reference, _COMPOSE_VAR.sub(one, reference)
    return reference


def compose_image_name(reference: str) -> str:
    """`ghcr.io/org/name:tag` -> `name`, `name:tag` -> `name`, and `…/name:tag@sha256:…` -> `name`.

    The reduction that makes a LOCAL spelling and a REGISTRY spelling of the same artefact compare
    equal — which is exactly the distinction the v0.1.0 release failure turned on.

    THE DIGEST GOES BEFORE THE TAG IS SPLIT OFF (BeeverForge/beeverforge-panel#9). The panel's
    image is named `…/beeverforge-panel:v0.1.1@sha256:<digest>` (ADR-0059 D4), and the last colon
    of that is the one inside `sha256:`: split there, it reduced to `beeverforge-panel:v0.1.1@sha256`,
    a name no set of images holds.

    IT INTERPOLATES FIRST, AND THAT IS NOT A DETAIL. Splitting the tag off before resolving
    `${BEEVERFORGE_VERSION:-main}` splits at the LAST colon, which is the one INSIDE the
    expression: `ghcr.io/…/beeverforge-base:${BEEVERFORGE_VERSION:-main}` reduced to
    `beeverforge-base:${BEEVERFORGE_VERSION`. Every comparison against that set then failed to
    match anything, so the guard built on it passed over the exact defect it was written for —
    caught by its own mutation plan the day it was written (2026-08-31), which is the only reason
    this comment exists rather than a second incident."""
    return interpolate(reference).split("@", 1)[0].rsplit(":", 1)[0].rsplit("/", 1)[-1]


def compose_image(service: str) -> str:
    """The `image:` `docker-compose.yml` tags `service` with, `${VAR:-default}` resolved.

    Read here rather than in each caller so "what does this project call that image" has one
    answer, whichever file is asking."""
    import yaml

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    return interpolate(compose["services"][service]["image"])


def tracked() -> list[pathlib.Path]:
    """Every Dockerfile under `docker/`, sorted. A guard that globs cannot miss a new one."""
    return sorted(DOCKER.glob("*.Dockerfile"))


# ── what a stage RUNS, as the shell splits it ────────────────────────────────────────────────────
#: Words that open a shell construct rather than name a command: `{ apt-get …; }`, `if …; then`.
_SHELL_KEYWORDS = frozenset({"{", "}", "!", "if", "then", "else", "elif", "fi", "do", "done",
                             "while", "until", "for", "case", "esac"})
#: The separators a RUN line chains its commands with, as `shlex` hands them back.
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")", ";;"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _logical_lines(text: str) -> list[str]:
    """One string per instruction: comment lines dropped (Docker drops them inside a continuation
    too), backslash continuations joined."""
    out: list[str] = []
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#") or (not line and current is None):
            continue
        current = line if current is None else f"{current} {line}"
        if current.endswith("\\"):
            current = current[:-1].rstrip()
            continue
        out.append(current)
        current = None
    if current:
        out.append(current)
    return out


def shell_commands(script: str) -> list[list[str]]:
    """`script` split into its simple commands, each a list of words with any leading `NAME=value`
    and shell keyword dropped: so `X=1 sh a.sh && { apt-get install -y b; }` is
    `[["sh", "a.sh"], ["apt-get", "install", "-y", "b"]]`. Quoted text stays one word, so a package
    named inside an `echo "…"` is an argument of `echo`, never an install."""
    import shlex

    lexer = shlex.shlex(script, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    commands: list[list[str]] = [[]]
    for token in lexer:
        if token in _SEPARATORS or set(token) <= set("();|&"):
            commands.append([])
            continue
        if not commands[-1] and (token in _SHELL_KEYWORDS or _ASSIGNMENT.match(token)):
            continue
        commands[-1].append(token)
    return [c for c in commands if c]


def stage_runs(path: pathlib.Path) -> list[tuple[str, str | None, list[list[str]]]]:
    """`(resolved FROM, stage name or None, the commands its RUN instructions execute)` for every
    stage of `path`, in order. Read from the instructions — never from prose about them."""
    text = path.read_text()
    args = arg_defaults(text)
    stages: list[tuple[str, str | None, list[list[str]]]] = []
    for line in _logical_lines(text):
        word, _, rest = line.partition(" ")
        if word.upper() == "FROM":
            found = _FROM.match(line)
            assert found, f"{path.name}: a FROM this reader cannot parse: {line!r}"
            stages.append((resolve(found.group(1), args), found.group(2), []))
        elif word.upper() == "RUN" and stages:
            body = rest.strip()
            while body.startswith("--"):
                body = body.partition(" ")[2].lstrip()
            stages[-1][2].extend(shell_commands(body))
    return stages


def apt_installs(commands: list[list[str]]) -> set[str]:
    """The packages an `apt-get install` / `apt install` among `commands` names, versions dropped."""
    packages: set[str] = set()
    for words in commands:
        if words[0] in {"apt-get", "apt"} and "install" in words:
            after = words[words.index("install") + 1:]
            packages.update(re.split(r"[=:]", w, maxsplit=1)[0] for w in after
                            if not w.startswith("-"))
    return packages


def instruction_pairs(text: str) -> list[tuple[str, str]]:
    """`(INSTRUCTION, arguments)` per instruction, comment lines dropped and `\\`-continuations
    joined — the way the Docker parser reads the file, rather than line by line."""
    body = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    out = []
    for chunk in body.replace("\\\n", " ").splitlines():
        m = re.match(r"\s*([A-Za-z]+)\s+(.+)", chunk)
        if m:
            out.append((m.group(1).upper(), m.group(2)))
    return out


def copy_sources(args: str) -> list[str]:
    """A `COPY`/`ADD`'s SOURCES, in both of Docker's forms: never its flags nor its destination. An
    exec form that will not parse is returned whole rather than dropped."""
    words = [w for w in args.split() if not w.startswith("--")]
    rest = " ".join(words).strip()
    if rest.startswith("["):
        try:
            items = [str(item) for item in json.loads(rest)]
        except ValueError:
            return [rest]
        return items[:-1]
    return words[:-1]
