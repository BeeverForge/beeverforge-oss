"""Which commands are a dependency audit and which are a secret scan, and what two commands share.

TWO CHECKS DO NOT BEHAVE LIKE A TEST. A dependency audit goes red for an advisory published since
yesterday, on a package the change never touched; a secret scan reads the commits, so deleting a
file in a later one does not cure it. Whoever decides what a red gate means has to know which of the
two it is holding, and a command says it wherever the tool stands: `npm --prefix web audit`,
`npx pnpm@9 audit`, `docker run … gitleaks/gitleaks detect`.

TEXT, NEVER EXECUTION. Everything here reads a command somebody wrote; nothing runs one.
"""

from __future__ import annotations

import re
import shlex

AUDIT, SECRET_SCAN = "audit", "secret-scan"

_SECRET_SCAN = re.compile(r"\b(gitleaks|trufflehog|detect-secrets|git-secrets|ggshield)\b")
#: `audit` as a word of the command and never as the flag that turns one off (`--no-audit`).
_AUDIT = re.compile(
    r"\b(npm|pnpm|yarn)\b[^|;&]*?\saudit(?![\w-])"
    r"|\b(pip[-_]audit|osv-scanner|grype|govulncheck|cargo[ -]audit|composer audit"
    r"|bundle(?:r)?[ -]audit|safety (?:check|scan))\b"
    r"|\bdotnet\s+list\b[^|;&]*\s--vulnerable\b|(?<!\w)NuGetAudit=true\b", re.IGNORECASE)

#: A tool that does several things, named by its first argument too: `npm test` is not `npm audit`.
_SEVERAL = frozenset({"npm", "pnpm", "yarn", "dotnet", "go", "cargo", "make", "mvn", "gradle",
                      "docker", "terraform", "tofu", "git", "bash", "sh", "python", "node", "az",
                      "ruff", "poetry", "bundle", "task", "just"})
#: Tools named by themselves alone, whatever follows: their arguments are paths and flags.
_ONE_THING = frozenset({"pytest", "mypy", "pyright", "bandit", "tsc", "eslint", "shellcheck",
                        "flake8", "pylint", "semgrep", "jest", "vitest", "tflint", "rspec"})
_PARTS = re.compile(r"\s*(?:&&|\|\||;|\n)\s*")
_CHANGES_DIRECTORY = re.compile(r"\s*cd\s+\S+\s*$")
_TAKES_A_DIRECTORY = ("--prefix", "--dir", "--cwd", "-C")
_RUNNERS = re.compile(
    r"^(?:(?:uv|poetry|pipenv|pdm|hatch)\s+run|bundle\s+exec|npx(?:\s+-y|\s+--yes)?"
    r"|pnpm\s+(?:exec|dlx)|yarn\s+dlx|(?:\S*/)?python[0-9.]*\s+-m|sudo)\s+")


def kinds_in(text: str) -> set[str]:
    """Which of the two a text of several commands names."""
    return {kind for kind, named in ((SECRET_SCAN, _SECRET_SCAN), (AUDIT, _AUDIT))
            if named.search(text or "")}


def kind_of(command: str) -> str:
    """`audit`, `secret-scan`, or `""` for every other command."""
    kinds = kinds_in(command)
    return SECRET_SCAN if SECRET_SCAN in kinds else AUDIT if kinds else ""


def is_only(command: str, kind: str) -> bool:
    """Whether `kind` is ALL this command does, a change of directory apart.

    What a red audit or a red scan means is said of the whole gate, so it may be said only of a gate
    that does nothing else: in `pytest && pip-audit` the tests may be what failed, and in `ruff
    check . && gitleaks git .` a style error would be told as a secret. Such a gate is read as any
    other gate is."""
    parts = [p for p in _PARTS.split(command or "")
             if p.strip() and not _CHANGES_DIRECTORY.match(p)]
    return bool(parts) and all(kind_of(p) == kind for p in parts)


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:  # a fragment of a shell block: its words still name the tool
        return command.split()


def words_of(command: str) -> tuple[list[str], str]:
    """`(the tool and its arguments, the directory it names)`, without what launches it and without
    its flags."""
    rest = (command or "").strip()
    while (cut := _RUNNERS.match(rest)) is not None:
        rest = rest[cut.end():]
    tokens, words, where = _tokens(rest), [], ""
    i = 0
    while i < len(tokens):
        flag, _, value = tokens[i].partition("=")
        if flag in _TAKES_A_DIRECTORY:
            where = value or (tokens[i + 1] if i + 1 < len(tokens) else "")
            i += 1 if value else 2
            continue
        if words and tokens[i].startswith(("-", ">", "<", "2>", "|")):
            i += 1
            continue
        words.append(tokens[i])
        i += 1
    return words, where


def same_as(command: str) -> tuple[str, str]:
    """`(what it runs, the directory it names)`: two commands with one answer are one check, however
    their flags differ. The directory is `""` when the command names none, which says nothing of
    where it runs."""
    words, where = words_of(command)
    if (secret := _SECRET_SCAN.search(command or "")) is not None:
        return secret.group(1), ""  # the same scan whether its image or its binary runs it
    head = re.sub(r"@[\w.-]+$", "", words[0].rsplit("/", 1)[-1]) if words else ""
    if (audit := _AUDIT.search(command or "")) is not None:
        tool = next((g for g in audit.groups() if g), "nuget").lower()
        return f"{tool.replace('_', '-')} audit".replace("audit audit", "audit"), where
    if not head or head in _ONE_THING:
        return head, where
    args = [w for w in words[1:] if w != "run"]
    return (" ".join([head, *args[:1]]) if head in _SEVERAL or args else head), where
