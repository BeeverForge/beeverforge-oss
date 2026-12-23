"""Which .NET SDK a repository asks for, read from its files, held against the ones a box has.

THE VERSION IS THE REPOSITORY'S (`global.json`, the target frameworks), and `dotnet` itself applies
it: where a `global.json` asks for one the box lacks, every command answers that a compatible SDK
was not found, and a project for a newer framework answers `NETSDK1045` deep in a build. So the
proof of the box asks once, and says which one is missing and what adds it.

THE TOOL'S REFUSAL IS A FAILURE AND OUR READING IS A WARNING. `dotnet --version` refusing for the
`global.json` at the root means no command of this repository can run. A framework newer than the
SDK, or a test project for a runtime that is not there, may be one nobody builds here, so it is told
and holds nothing.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_PROJECTS = (".csproj", ".fsproj", ".vbproj")
_SHARED = ("directory.build.props", "directory.build.targets")
_PRUNED = frozenset({".git", "node_modules", "bin", "obj", ".venv"})
_MOST_FOLDERS = 20_000
_FRAMEWORKS = re.compile(r"<TargetFrameworks?>\s*([^<]+?)\s*</TargetFrameworks?>", re.IGNORECASE)
_OLD_STYLE = re.compile(r"<TargetFrameworkVersion>\s*v([2-4][\d.]*)\s*<", re.IGNORECASE)
_A_TEST = re.compile(r"Microsoft\.NET\.Test\.Sdk|<IsTestProject>\s*true", re.IGNORECASE)
_MODERN = re.compile(r"^net(?:coreapp)?(\d+)\.(\d+)(?:-.*)?$", re.IGNORECASE)
_WINDOWS = re.compile(r"^net[2-4]\d{1,2}$", re.IGNORECASE)
_LISTED = re.compile(r"^(\d+\.\d+\.\S+) \[", re.MULTILINE)
_RUNTIME = re.compile(r"^Microsoft\.NETCore\.App (\d+)\.(\d+)\.\S+ \[", re.MULTILINE)
#: `dotnet` by its bare name: one a project keeps at a path of its own is not the box's.
_RUNS_DOTNET = re.compile(r"(?:^|[;&|(\s])dotnet\s")
_NOT_ONE_THAT_FITS = re.compile(r"SDK was not found", re.IGNORECASE)
_COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)


@dataclass(frozen=True)
class Wants:
    """What the repository's files ask of the box."""

    #: `sdk.version` of the `global.json` nearest the root, and that file.
    version: str = ""
    file: str = ""
    #: `(major, minor)` of every modern framework a project targets, and of every one a TEST
    #: project targets: a library is built by a newer SDK, a test needs its own runtime.
    frameworks: tuple[tuple[int, int], ...] = ()
    tested: tuple[tuple[int, int], ...] = ()
    #: .NET Framework targets, which only Windows builds and runs.
    windows: tuple[str, ...] = ()
    #: EVERY project targets .NET Framework alone: nothing of it is built on Linux.
    only_windows: bool = False


@dataclass(frozen=True)
class Answer:
    ok: bool
    message: str
    remedy: str = ""
    #: The tool itself refused, so nothing of this repository can run.
    refused: bool = False


def uses_dotnet(commands: list[str]) -> bool:
    return any(_RUNS_DOTNET.search(c or "") for c in commands)


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _frameworks_of(text: str) -> set[str]:
    named = {f.strip() for found in _FRAMEWORKS.findall(text) for f in found.split(";")}
    return {f for f in named if f} | {f"net{v.replace('.', '')}" for v in _OLD_STYLE.findall(text)}


def _numbers(frameworks: set[str]) -> tuple[tuple[int, int], ...]:
    return tuple(sorted({(int(m[1]), int(m[2])) for f in frameworks if (m := _MODERN.match(f))}))


def wants(root: Path | str) -> Wants | None:
    """What `root` asks for, or None when it holds no .NET project. Files are read; nothing is
    run."""
    top = Path(root)
    every: set[str] = set()
    shared: set[str] = set()
    tested: set[str] = set()
    inherits = False
    projects = 0
    pins: list[str] = []
    for seen, (folder, inside, files) in enumerate(os.walk(top)):
        if seen >= _MOST_FOLDERS:
            break
        inside[:] = sorted(d for d in inside if d not in _PRUNED)
        for name in sorted(files):
            path = Path(folder) / name
            lower = name.lower()
            if lower == "global.json":
                pins.append(path.relative_to(top).as_posix())
            elif lower in _SHARED:
                shared |= _frameworks_of(_text(path))
            elif lower.endswith(_PROJECTS):
                projects += 1
                text = _text(path)
                own = _frameworks_of(text)
                every |= own
                if _A_TEST.search(text):
                    tested |= own
                    inherits = inherits or not own
    if not projects:
        return None
    every |= shared
    tested |= shared if inherits else set()
    file = min(pins, key=lambda p: (p.count("/"), p)) if pins else ""
    version = _pinned(_text(top / file)) if file else ""
    return Wants(version=version, file=file if version else "", frameworks=_numbers(every),
                 tested=_numbers(tested),
                 windows=tuple(sorted(f for f in every if _WINDOWS.match(f))),
                 only_windows=bool(every) and all(_WINDOWS.match(f) for f in every))


def windows_only(asked: Wants | None) -> Answer | None:
    """The answer for a repository whose projects all target .NET Framework: on Linux `dotnet
    restore`, `test` and `format` of it end with 0 having compiled nothing, so none of them proves
    the code. None for any other."""
    if asked is None or not asked.only_windows:
        return None
    return Answer(
        False,
        f"every project of this repository targets .NET Framework ({', '.join(asked.windows)}), "
        "which only Windows builds: on this box `dotnet restore`, `test` and `format` end with 0 "
        "having compiled nothing, so a green run of them proves nothing of this code",
        "leave these commands out of `setup:` and `validate:`, and let a Windows build of the "
        "forge check the code")


def _pinned(text: str) -> str:
    """`sdk.version` of a `global.json`, which may hold comments, or ""."""
    try:
        read = json.loads(_COMMENT.sub(lambda m: m[1] or "", text))
        return str(read["sdk"]["version"]).strip()
    except (ValueError, KeyError, TypeError):
        return ""


def _add(what: str, how: str, *, image: bool) -> str:
    """The sentence that says what to add: to the image a box runs, or to this machine."""
    return (f"add {what} to the image this box runs (`box.image` in the registry): {how}" if image
            else f"install {what} on this machine, where this box runs your commands")


def _sdk_to_add(asked: Wants, *, image: bool) -> str:
    newest = asked.frameworks[-1] if asked.frameworks else None
    channel = (".".join(asked.version.split(".")[:2]) if asked.version else
               f"{newest[0]}.{newest[1]}" if newest else "")
    which = f"--version {asked.version}" if asked.version else f"--channel {channel or 'LTS'}"
    carries = f"`mcr.microsoft.com/dotnet/sdk:{channel}` carries it, or " if channel else ""
    return _add(f"the .NET SDK {asked.version or channel}".rstrip(),
                f"{carries}`dotnet-install.sh {which}` installs it in an image of your own",
                image=image)


def _names(versions: list[tuple[int, int]]) -> str:
    return ", ".join(f"net{a}.{b}" for a, b in versions)


def ask(asked: Wants, run: Callable[[str], tuple[int, str]], *, image: bool = True) -> Answer:
    """Ask the box's own `dotnet` whether it can serve `asked`. Three short questions, none of
    which restores or builds."""
    folder = os.path.dirname(asked.file)
    rc, out = run(f"cd {shlex.quote(folder)} && dotnet --version" if folder else
                  "dotnet --version")
    by = f" ({asked.file})" if asked.file else ""
    wanted = asked.version or _names(list(asked.frameworks[-1:])) or "one"
    if rc != 0:
        _, listed = run("dotnet --list-sdks")
        have = ", ".join(_LISTED.findall(listed or "")) or "none"
        return Answer(False, f"this repository asks for the .NET SDK {wanted}{by}, and the box has "
                             f"{have}", _sdk_to_add(asked, image=image),
                      refused=not folder and bool(_NOT_ONE_THAT_FITS.search(out or "")))
    sdk = (out.strip().splitlines() or [""])[-1].strip()
    number = re.match(r"(\d+)\.(\d+)", sdk)
    newer = [f for f in asked.frameworks if number and f > (int(number[1]), int(number[2]))]
    if newer:
        return Answer(False, f"the box has the .NET SDK {sdk}, which cannot build for "
                             f"{_names(newer)}, and a project of this repository targets it",
                      _sdk_to_add(Wants(frameworks=(newer[-1],)), image=image))
    _, listed = run("dotnet --list-runtimes")
    have = {(int(a), int(b)) for a, b in _RUNTIME.findall(listed or "")}
    lacking = [f for f in asked.tested
               if have and not any(major == f[0] and minor >= f[1] for major, minor in have)]
    if lacking:
        a, b = lacking[0]
        return Answer(False, f"a test project of this repository runs on {_names(lacking)}, and "
                             f"the box has the runtimes "
                             f"{', '.join(f'{x}.{y}' for x, y in sorted(have))}",
                      _add(f"the .NET runtime {a}.{b}", f"`dotnet-install.sh --runtime dotnet "
                           f"--channel {a}.{b}` installs it beside the SDK", image=image))
    if asked.windows:
        return Answer(False, f"a project of this repository targets .NET Framework "
                             f"({', '.join(asked.windows)}), which only Windows builds and runs",
                      "no SDK added to this box changes that: leave the project out of the "
                      "commands under `setup:` and `validate:`, and let a Windows build of the "
                      "forge check it")
    return Answer(True, f".NET SDK {sdk}" + (f", as {asked.file} asks" if asked.file else ""))
