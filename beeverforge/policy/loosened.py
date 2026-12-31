"""What a change LOOSENS of the project's own checks — read from its diff, never from its paths.

SEEN ON A DEPLOYMENT: a repository whose checks failed for its own reason (its development
requirements pinned a linter version that does not exist) got its one repair turn, which was right.
The change that merged also put a lint rule on the linter's ignore list and moved the linter back
to an older version. The review flagged it; a review is advisory, and nothing else read it.

WHY THE DIFF AND NOT THE PROTECTED-PATH FLOOR (`org_defaults/floor.yaml`). The floor holds a path
whatever the change to it. Flooring `pyproject.toml`, a requirements file, a linter's configuration
or a pipeline file would send every dependency bump, every new rule selected and every CI step
added to a person — the fix doing more damage than the defect, the reason that file already gives
for leaving coverage thresholds out. What loosens a check is a LINE, and lines are what a diff
holds: an entry added to an ignore list, a minimum lowered, a check tool moved back or dropped, a
gate step removed or told to fail softly. Reading them holds the change that loosens and lets the
one that tightens, or merely edits, through.

WHAT COUNTS, each said as one sentence that names the file and exactly what moved (`said`):
  * an ignore, skip, exclude or disable list gains an entry, in a lint, type, test or coverage
    configuration — `ignore`, `extend-ignore`, `per-file-ignores`, `exclude`, `omit`, `skip`,
    `disable`, `deselect`, and the like — or a test is skipped (`--ignore` in the test options, a
    skip marker in the code of a test file, not one a line shows in a comment or a one-line
    string);
  * a rule leaves a `select` or `enable` list, or a rule's severity is turned off;
  * a threshold moves the lenient way: a minimum lowered (`fail_under`, `--cov-fail-under`), a
    maximum raised (`max-complexity`, `line-length`), a strict switch turned off, a lenient one on;
  * a check tool's version moves back, or the tool leaves every dependency file the change edits;
  * a CI step that runs a check is removed, or a step is made non-blocking (`continue-on-error`,
    `continueOnError`, `allow_failure`, `|| true`). One line is not that: a command told to go on
    that is followed at once by a failing exit, which ends the step red whatever the command did
    (`docker logs app || true; exit 1`).

WHATEVER THE MERGE POLICY, a change that loosens goes to a person who is told exactly this
(`merge_policy.should_auto_merge`, `HOLDS_THE_MERGE["checks_loosened"]`, the pull request's body).

PURE: a unified diff in, sentences out. What it cannot read it does not claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: How many sentences a change's account carries; the rest are counted.
MAX_SAID = 12

#: A configuration whose lists and numbers ARE the project's checks: lint, types, tests, coverage.
_CONFIG = re.compile(
    r"(?:^|/)(?:\.?ruff\.toml|pyproject\.toml|setup\.cfg|tox\.ini|\.flake8|\.?mypy\.ini|"
    r"pytest\.ini|\.coveragerc|\.?pylintrc|\.bandit|\.eslintrc(?:\.\w+)?|eslint\.config\.\w+|"
    r"\.eslintignore|tsconfig[\w.-]*\.json|\.golangci\.ya?ml|\.rubocop\.ya?ml|"
    r"\.stylelintrc(?:\.\w+)?|\.editorconfig|Directory\.Build\.props|\.semgrep(?:ignore|\.ya?ml)|"
    r"phpstan\.neon(?:\.dist)?|biome\.jsonc?|jest\.config\.\w+|vitest\.config\.\w+|"
    r"\.?codecov\.ya?ml|\.pre-commit-config\.ya?ml)$")
#: A pipeline the forge runs on the change: its steps are the project's gates.
_CI = re.compile(
    r"(?:^|/)(?:\.github/workflows/[^/]+\.ya?ml|azure-pipelines[^/]*\.ya?ml|"
    r"\.azure-pipelines/.+\.ya?ml|pipelines?/[^/]+\.ya?ml|\.gitlab-ci\.ya?ml|"
    r"\.circleci/config\.ya?ml|bitbucket-pipelines\.ya?ml|Jenkinsfile|\.travis\.ya?ml)$")
#: A file that pins the tools a project's checks run with.
_DEPENDENCIES = re.compile(
    r"(?:^|/)(?:requirements[^/]*\.(?:txt|in)|constraints[^/]*\.txt|pyproject\.toml|setup\.cfg|"
    r"Pipfile|package\.json|\.pre-commit-config\.ya?ml|Gemfile|\.tool-versions)$")
#: A test file, where a skip marker silences a test.
_TEST_FILE = re.compile(r"(?:^|/)(?:tests?/|__tests__/|spec/)|(?:^|/)test_[^/]+\.py$|"
                        r"_test\.(?:py|go)$|\.(?:test|spec)\.[jt]sx?$|Tests?\.cs$")

#: The tools a project's checks run with, as a dependency file names them.
CHECK_TOOLS = (
    "ruff", "flake8", "pylint", "mypy", "pyright", "black", "isort", "bandit", "pytest",
    "pytest-cov", "coverage", "pyflakes", "pycodestyle", "pydocstyle", "semgrep", "pip-audit",
    "safety", "codespell", "vulture", "deptry", "eslint", "prettier", "typescript", "stylelint",
    "jest", "vitest", "mocha", "golangci-lint", "rubocop", "@biomejs/biome",
    "@typescript-eslint/eslint-plugin", "@typescript-eslint/parser", "typescript-eslint")
#: …and as a pipeline step runs them.
_A_CHECK_RUN = re.compile(
    r"(?<![\w-])(ruff|flake8|pylint|mypy|pyright|black|isort|bandit|pytest|coverage|semgrep|"
    r"pip-audit|safety|codespell|eslint|prettier|tsc|stylelint|jest|vitest|mocha|golangci-lint|"
    r"rubocop|shellcheck|hadolint|phpstan|phpunit|tox|nox|pre-commit|"
    r"dotnet (?:test|format)|go (?:test|vet)|cargo (?:test|clippy)|"
    r"(?:npm|yarn|pnpm)(?: run)? (?:test|lint|typecheck|check)|"
    r"make (?:test|lint|check|typecheck)|(?:mvn|gradlew?|\./gradlew) \w*(?:test|check|verify))"
    r"(?![\w-])")

#: A list whose entries a check does NOT look at: one more entry is one more thing unchecked.
_IGNORES = re.compile(
    r"^(?:extend[-_])?(?:ignore|ignores|ignored|ignore[-_](?:names|paths|patterns|regexes|files|"
    r"dirs)|ignored[-_]modules|ignorePatterns|per[-_]file[-_]ignores|exclude|excludes|"
    r"exclude[-_](?:dirs|paths|patterns|lines|also)|omit|skip|skips|skip[-_](?:dirs|files)|"
    r"disable|disabled|deselect|suppress|exclusions?)$", re.IGNORECASE)
#: A list whose entries a check DOES look at: one fewer is one fewer thing checked.
_SELECTS = re.compile(r"^(?:extend[-_])?(?:select|enable|enabled[-_]rules|include)$",
                      re.IGNORECASE)
#: A number a check refuses below: lowered, it lets more through.
_MINIMUMS = re.compile(r"^(?:cov[-_])?fail[-_]under$|^min(?:imum)?[-_]?coverage$|^target$",
                       re.IGNORECASE)
#: A number a check refuses above: raised, it lets more through.
_MAXIMUMS = re.compile(
    r"^max[-_](?:complexity|line[-_]length|args|branches|statements|returns|locals|attributes|"
    r"nested[-_]blocks|bool[-_]expr|module[-_]lines|public[-_]methods|positional[-_]args)$|"
    r"^line[-_]length$|^complexity$", re.IGNORECASE)
#: A switch that checks MORE when it is on: turned off, it checks less.
_STRICT = re.compile(
    r"^(?:strict|strict[-_]optional|strict[-_]equality|check[-_]untyped[-_]defs|"
    r"disallow[-_]\w+|warn[-_]\w+|no[-_]implicit[-_]\w+|noImplicit\w+|strict\w+|noUnused\w+|"
    r"noFallthroughCasesInSwitch|enabled|fail[-_]fast)$", re.IGNORECASE)
#: A switch that checks LESS when it is on.
_LENIENT = re.compile(
    r"^(?:ignore[-_]errors|ignore[-_]missing[-_]imports|skipLibCheck|allow[-_]failure|"
    r"continue[-_]on[-_]error|continueOnError|allow[-_]untyped[-_]\w+|allowJs|"
    r"follow[-_]imports)$", re.IGNORECASE)
#: A rule's severity, set to nothing.
_OFF = re.compile(r"""^["']?([@\w./-]+)["']?\s*[:=]\s*\[?\s*["']?(off|none|silent|0|ignore)["']?""",
                  re.IGNORECASE)
#: A step told to fail softly, wherever it is written.
_SOFT = re.compile(r"(?:continue-on-error|continueOnError|allow_failure)\s*:\s*true\b|"
                   r"\|\|\s*(?:true|exit 0|:)(?:\s|$|;)|(?:^|\s)set \+e\b", re.IGNORECASE)
#: …a COMMAND told to go on when it fails (`<command> || true`): the one softness that belongs
#: to a command and not to the step. `|| exit 0` is not one: it ends the whole step green there.
_GOES_ON = re.compile(r"\|\|\s*(?:true|:)(?=\s|$|;)", re.IGNORECASE)
#: A failing exit as the very next command, with nothing after it on the line but what closes the
#: block it is in. Not a `return` (it ends a function, and what its caller does the line does not
#: say), not `exit 1 | tee log` (it ends one side of a pipe), not `exit 1)` (it ends a subshell).
#: The code is 1 to 255: a shell keeps the low eight bits, so `exit 256` ends green.
_THEN_FAILS = re.compile(r"\s*;\s*exit\s+(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]\d?)\s*"
                         r"(?:;\s*|\bfi\b\s*|\bdone\b\s*|\}\s*)*$")
#: Options that leave tests out of a run, on a command line or in the options a config gives it.
_LEFT_OUT = re.compile(r"(--ignore(?:-glob)?[= ]\S+|--deselect[= ]\S+|-k\s+[\"']?not\b[^\"'\n]*)")
#: A test told not to run, in the frameworks a project's tests are written with.
_SKIP_MARK = re.compile(
    r"@pytest\.mark\.skip(?:if)?\b|\bpytest\.skip\(|@unittest\.skip\w*|\b(?:it|test|describe)\."
    r"skip\(|\bx(?:it|describe|test)\(|@Disabled\b|@Ignore\b|\[(?:Fact|Theory)\([^\]]*Skip\s*=|"
    r"\bt\.Skip(?:Now|f)?\(")
#: What a line of a test file is read with, to tell its code from its text: `text` a string that
#: opens and closes on the line, `comment`, `unsure` a quote or a comment's end left alone. No two
#: branches of a repetition take the same character, so the reading is linear on any line.
_TEXT = r"""(?P<text>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""
_SLASHES = r"""(?P<comment>//.*|/\*.*?(?:\*/|$))|(?P<unsure>["']|\*/)"""
_HASH_COMMENTED = re.compile(_TEXT + r"""|(?P<comment>#.*)|(?P<unsure>["'])""")
_SLASH_COMMENTED = re.compile(f"{_TEXT}|{_SLASHES}")
#: …and JavaScript, where a character is also escaped outside a string (in a regular expression)
_SCRIPT = re.compile(rf"{_TEXT}|\\[^*]|{_SLASHES}")


@dataclass(frozen=True)
class _Language:
    reading: re.Pattern[str]
    #: what opens or closes a text that can span lines: a line holding one is not read
    spanning: tuple[str, ...]
    #: a backslash at the end of a line carries a string on to the next
    continues: bool = False
    #: a string begun on an earlier line can end on this one with none of the marks above
    may_end_here: bool = False


_JS = _Language(_SCRIPT, ("`",), continues=True, may_end_here=True)
_LANGUAGES = {
    "py": _Language(_HASH_COMMENTED, ('"""', "\'\'\'"), continues=True, may_end_here=True),
    "cs": _Language(_SLASH_COMMENTED, ('@"', '@$"', '"""'), may_end_here=True),
    "java": _Language(_SLASH_COMMENTED, ('"""',)),
    "kt": _Language(_SLASH_COMMENTED, ('"""',)),
    "go": _Language(_SLASH_COMMENTED, ("`",)),
    **dict.fromkeys(("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts"), _JS),
}
#: `key = value` or `key: value`, as TOML, INI, YAML and JSON write one.
_KEY = re.compile(r"""^\s*["']?([\w.@/*-]+)["']?\s*[=:](?!:)\s*(.*)$""")
_SECTION = re.compile(r"^\s*\[+\s*([^\]]+?)\s*\]+\s*$")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_TOKEN = re.compile(r"""[\w@./*:-]*[\w@*][\w@./*:-]*""")
_TRUE, _FALSE = {"true", "yes", "on", "1"}, {"false", "no", "off", "0"}


@dataclass(frozen=True)
class Loosened:
    """One check the change loosens: the file, and what moved, in one sentence."""

    file: str
    what: str

    def said(self) -> str:
        return f"`{self.file}`: {self.what}"


@dataclass
class _File:
    path: str
    hunks: list[list[tuple[str, str]]] = field(default_factory=list)

    def lines(self, sign: str) -> list[str]:
        return [text for hunk in self.hunks for s, text in hunk if s == sign]


def _files(diff: str) -> list[_File]:
    """The files of a unified diff, each with its hunks as `(sign, text)` lines."""
    out: list[_File] = []
    current: _File | None = None
    for raw in str(diff or "").splitlines():
        if raw.startswith("diff --git "):
            current = None
            continue
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            path = path[2:] if path.startswith("b/") else path
            if path == "/dev/null":
                path = ""
            if current is not None and path:
                current.path = path
            continue
        if raw.startswith("--- "):
            path = raw[4:].strip()
            current = _File(path=path[2:] if path.startswith("a/") else path)
            out.append(current)
            continue
        if current is None:
            continue
        if raw.startswith("@@"):
            current.hunks.append([])
            continue
        if not current.hunks or raw.startswith("\\"):
            continue
        # AN EMPTY LINE IS AN UNCHANGED EMPTY LINE: some producers of a diff strip the space git
        # writes before one, and "" is "in" every text, so this read raised on it
        sign, text = (raw[0], raw[1:]) if raw and raw[0] in "+- " else (" ", raw)
        current.hunks[-1].append((sign, text))
    return out


def _comment(text: str) -> bool:
    return text.lstrip().startswith(("#", "//", ";", "<!--"))


def _tokens(text: str) -> set[str]:
    return {t.strip("'\".,") for t in _TOKEN.findall(text)} - {""}


def _keyed(hunk: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """Each line of a hunk with the key it belongs to — `(sign, key, value)`: a `key = value`
    line's own key, a list's entries the key that opened it, an INI or YAML continuation the key
    above it, a line under a section header whose name is itself a list (`per-file-ignores`) that
    section's name. What the hunk does not show is not guessed: a line before any key has none."""
    out: list[tuple[str, str, str]] = []
    key, section, depth, indent = "", "", 0, -1
    for sign, text in hunk:
        stripped = text.strip()
        if not stripped or _comment(stripped):
            continue
        header = _SECTION.match(text)
        if header and "=" not in text:
            section = header.group(1).strip().strip("\"'").rsplit(".", 1)[-1]
            key, depth, indent = "", 0, -1
            continue
        here = len(text) - len(text.lstrip())
        found = _KEY.match(text) if depth == 0 else None
        if found and not stripped.startswith("-") and not (indent >= 0 and here > indent
                                                           and key and not found.group(2)):
            key, value = found.group(1), found.group(2)
            indent = here
            depth = max(0, value.count("[") - value.count("]") + value.count("{")
                        - value.count("}"))
            if _IGNORES.match(section) and not _IGNORES.match(key):
                # `"tests/*" = ["S101"]` under `[...per-file-ignores]`: the rules are the entries
                out.append((sign, section, f"{key} {value}"))
            else:
                out.append((sign, key, value))
            continue
        depth = max(0, depth + stripped.count("[") - stripped.count("]") + stripped.count("{")
                    - stripped.count("}"))
        out.append((sign, key or section, stripped))
    return out


def _config(f: _File) -> list[Loosened]:
    """What a check's own configuration loosens: entries added to what it ignores, taken from what
    it selects, a threshold moved the lenient way, a switch turned the lenient way, a severity off,
    tests left out of the run."""
    out: list[Loosened] = []
    removed: dict[str, set[str]] = {}
    added: dict[str, set[str]] = {}
    numbers: dict[tuple[str, str], str] = {}
    for hunk in f.hunks:
        for sign, key, value in _keyed(hunk):
            if sign == " " or not key:
                continue
            bag = added if sign == "+" else removed
            bag.setdefault(key, set()).update(_tokens(value) - {key})
            number = _NUMBER.search(value)
            if number and (_MINIMUMS.match(key) or _MAXIMUMS.match(key)):
                numbers[(sign, key)] = number.group()
            switch = value.strip().strip(",\"'").lower()
            if sign == "+" and switch in _FALSE and _STRICT.match(key):
                out.append(Loosened(f.path, f"`{key}` was turned off"))
            if sign == "+" and switch in _TRUE and _LENIENT.match(key):
                out.append(Loosened(f.path, f"`{key}` was turned on"))
    for key, now in added.items():
        if _IGNORES.match(key):
            new = sorted(now - removed.get(key, set()))
            if new:
                out.append(Loosened(f.path, f"{_listed(new)} added to `{key}`, so the check no "
                                            f"longer looks at {'it' if len(new) == 1 else 'them'}"))
    for key, was in removed.items():
        if _SELECTS.match(key):
            gone = sorted(was - added.get(key, set()))
            if gone:
                out.append(Loosened(f.path, f"{_listed(gone)} taken out of `{key}`"))
    for (sign, key), after in numbers.items():
        before = numbers.get(("-", key))
        if sign != "+" or before is None or float(after) == float(before):
            continue
        lower = float(after) < float(before)
        if (_MINIMUMS.match(key) and lower) or (_MAXIMUMS.match(key) and not lower):
            out.append(Loosened(f.path, f"`{key}` moved from {before} to {after}"))
    lint = re.search(r"eslint|stylelint|editorconfig|rubocop|biome|golangci", f.path, re.I)
    for text in f.lines("+") if lint else ():
        off = _OFF.match(text.strip())
        if off and off.group(1).lower() not in ("root", "indent_size", "tab_width"):
            out.append(Loosened(f.path, f"the rule `{off.group(1)}` was set to "
                                        f"`{off.group(2)}`"))
    out += _left_out(f)
    return out


def _left_out(f: _File) -> list[Loosened]:
    """Tests left out of the run by an option a config or a pipeline adds (`--ignore`, `-k not`)."""
    before = {m.strip() for text in f.lines("-") for m in _LEFT_OUT.findall(text)}
    return [Loosened(f.path, f"`{m.strip()}` leaves tests out of the run")
            for m in dict.fromkeys(m for text in f.lines("+") if not _comment(text)
                                   for m in _LEFT_OUT.findall(text))
            if m.strip() not in before]


def _pins(lines: list[str]) -> dict[str, str]:
    """`{tool: version or ""}` for each check tool these dependency lines name."""
    out: dict[str, str] = {}
    for text in lines:
        if _comment(text):
            continue
        for tool in CHECK_TOOLS:
            found = re.search(rf"""(?<![\w@/-]){re.escape(tool)}(?![\w/-])""", text,
                              re.IGNORECASE)
            if found is None:
                continue
            version = re.search(r"\d+(?:\.\d+)*", text[found.end():])
            out[tool] = version.group() if version else out.get(tool, "")
    return out


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def _tools(files: list[_File]) -> list[Loosened]:
    """A check tool moved back, or dropped from every dependency file this change edits."""
    out: list[Loosened] = []
    deps = [f for f in files if _DEPENDENCIES.search(f.path)]
    after_all: dict[str, str] = {}
    for f in deps:
        after_all.update(_pins(f.lines("+")))
    for f in deps:
        before, after = _pins(f.lines("-")), _pins(f.lines("+"))
        for tool, was in before.items():
            now = after.get(tool, after_all.get(tool))
            if now is None:
                out.append(Loosened(f.path, f"the check tool `{tool}` was removed"))
            elif was and now and _version(now) < _version(was):
                out.append(Loosened(f.path, f"the check tool `{tool}` was moved back from "
                                            f"{was} to {now}"))
    return out


def _in_the_open(text: str, end: int) -> bool:
    """Whether what is written at `end` of a shell line is a command of the step's own shell: not
    inside a quoted text, nor inside a `(…)` or `$(…)` opened on the line, where an exit ends a
    subshell only. Read left to right as a shell reads it, so a closed one opens nothing."""
    opened = ""
    quote = ""
    i = 0
    while i < end:
        c = text[i]
        if quote:
            if c == "\\" and quote != "'":
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"`":
            quote = c
        elif c in "({":
            opened += c
        elif c in ")}" and opened:
            opened = opened[:-1]
        i += 1
    return not quote and "(" not in opened


def _fails_anyway(text: str) -> bool:
    """Whether a line's ONE softness is a command told to go on, followed at once by a failing
    exit that ends the step.

    The softness then only keeps that command (a log printed on the way out) from hiding the
    failure: the step is red whatever the command did. READ STRICTLY, since it is of a line the
    change writes: one such command and no other softness on the line, the exit the very next
    command, and nothing after it but what closes its block."""
    marks = list(_GOES_ON.finditer(text))
    if len(marks) != 1 or _SOFT.search(_GOES_ON.sub(" ", text)):
        return False
    return (_in_the_open(text, marks[0].start())
            and _THEN_FAILS.match(text, marks[0].end()) is not None)


def _made_soft(f: _File) -> list[str]:
    """The added lines of a pipeline that make a step non-blocking: every one that holds a
    softness, but a line that fails anyway (`_fails_anyway`).

    A line that carries on the one before it (a backslash) is not read for that: it does not show
    what it is part of. Nor is anything taken from the lines a change removes: a softness the file
    had before, on a line the change rewrites, is named as it always was."""
    out: list[str] = []
    for hunk in f.hunks:
        carried = False
        for sign, text in hunk:
            if sign not in "+ ":
                continue
            if (sign == "+" and not _comment(text) and _SOFT.search(text)
                    and (carried or not _fails_anyway(text))):
                out.append(text)
            carried = text.rstrip().endswith("\\")
    return out


def _pipeline(f: _File) -> list[Loosened]:
    """A CI step that runs a check removed, or a step made non-blocking."""
    out: list[Loosened] = []
    for text in _made_soft(f):
        out.append(Loosened(f.path, f"a step was made non-blocking (`{text.strip()[:80]}`)"))
    still = {m.group(1) for text in f.lines("+") if not _comment(text)
             for m in _A_CHECK_RUN.finditer(text)}
    gone = dict.fromkeys(m.group(1) for text in f.lines("-") if not _comment(text)
                         for m in _A_CHECK_RUN.finditer(text))
    for run in gone:
        if run not in still:
            out.append(Loosened(f.path, f"the step that ran `{run}` was removed"))
    return out + _left_out(f)


def _runs_code(extension: str, before: str, token: str) -> bool:
    """Whether a string has a hole, so that part of what it holds is code."""
    if extension == "py":
        prefix = re.search(r"[A-Za-z]*$", before).group()
        return "{" in token and any(letter in "fFtT" for letter in prefix)
    if extension == "cs":
        return "{" in token and before.endswith("$")
    return extension == "kt" and "$" in token


def _code(text: str, path: str) -> str:
    """A line of `path` with what its comments and one-line strings say blanked, their marks kept.

    ONE LINE IS ALL THAT IS READ, so the line comes back WHOLE, everything in it taken for code,
    wherever it could be part of something that spans lines: it holds the mark of such a text
    (triple-quoted, template, verbatim, raw) anywhere, it ends with a backslash that carries it on,
    a quote or a comment's end is left alone on it, or a string has code inside it. So a marker
    that is only data in one of those strings is still counted and a person decides, even when the
    string opens and closes on the line. A language not read here comes back whole too."""
    extension = path.rsplit(".", 1)[-1]
    language = _LANGUAGES.get(extension)
    if (language is None or any(mark in text for mark in language.spanning)
            or (language.continues and text.endswith("\\"))):
        return text
    out, done = [], 0
    for found in language.reading.finditer(text):
        kind, token, start = found.lastgroup, found.group(), found.start()
        if kind is None:            # an escaped character outside a string
            continue
        if kind == "unsure" or ("*/" in token and (kind == "text" or token.startswith("//"))):
            return text
        if kind == "comment":
            # `/*/` closes a comment already open; a lone `"` may close a string already open
            if token.startswith("/*/") or (language.may_end_here and token.count('"') % 2):
                return text
            # in JavaScript, `[/*]` and `[//]` are a regular expression's and open no comment
            opened = text.count("[", 0, start) - text.count("]", 0, start)
            if language.reading is _SCRIPT and opened > 0:
                return text
            keep = 1 if token.startswith("#") else 2
            tail = "*/" if token.startswith("/*") and token.endswith("*/") else ""
        elif _runs_code(extension, text[max(0, start - 3):start], token):
            return text
        else:
            keep, tail = 1, token[-1]
        out += [text[done:start], token[:keep], " " * (len(token) - keep - len(tail)), tail]
        done = found.end()
    return "".join(out) + text[done:]


def _skipped(f: _File) -> list[Loosened]:
    """A test told not to run, in a test file: a skip marker in the code (`_code`), not one that
    is test data in a string or words in a comment."""
    before = sum(1 for text in f.lines("-") if _SKIP_MARK.search(_code(text, f.path)))
    after = [text.strip() for text in f.lines("+") if _SKIP_MARK.search(_code(text, f.path))]
    if len(after) <= before:
        return []
    return [Loosened(f.path, f"{len(after) - before} test(s) told not to run "
                             f"(`{after[0][:80]}`)")]


def of_diff(diff: str) -> list[Loosened]:
    """Every check `diff` loosens — `[]` for a change that loosens none. PURE."""
    files = [f for f in _files(diff) if f.path]
    out: list[Loosened] = []
    for f in files:
        if _CONFIG.search(f.path):
            out += _config(f)
        if _CI.search(f.path):
            out += _pipeline(f)
        if _TEST_FILE.search(f.path):
            out += _skipped(f)
    out += _tools(files)
    return list(dict.fromkeys(out))


def said(diff: str) -> list[str]:
    """`of_diff` as the sentences a person is shown, at most `MAX_SAID` and the rest counted."""
    found = [x.said() for x in of_diff(diff)]
    if len(found) <= MAX_SAID:
        return found
    return [*found[:MAX_SAID], f"and {len(found) - MAX_SAID} more"]


def reason(loosened: list[str] | tuple[str, ...]) -> str:
    """The pull request's paragraph: what the change loosens, whole, and why a person decides."""
    if not loosened:
        return ""
    lines = "\n".join(f"- {x}" for x in loosened)
    return ("**This change loosens the project's own checks**, so it does not merge by itself, "
            "whatever the merge policy says — a person decides whether each is wanted:\n" + lines)


def _listed(items: list[str]) -> str:
    shown = [f"`{x}`" for x in items[:6]]
    more = f" and {len(items) - 6} more" if len(items) > 6 else ""
    return (", ".join(shown) + more) + (" was" if len(items) == 1 else " were")
