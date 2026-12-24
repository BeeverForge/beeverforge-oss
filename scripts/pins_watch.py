#!/usr/bin/env python3
"""Watch for the releases that let a pinned tool move, and open an issue when one is out (#770).

Some pins of the images carry a flaw that only another project's next release can remove. Nobody
can act before that release exists, so no issue waits for it: `.github/workflows/pins-watch.yml`
runs this file every week, and an issue is opened only when there is something to do. `WAITS` is
the whole list of what is waited for; the issue's last criterion takes its entry out of it.

The pinned versions are read from the files under `docker/` that build the images, never written
here. Every decision is a function of data somebody else fetched, so a test asks it with no
network. A fetch that fails, or an answer that cannot be read, stops the command with a sentence
that says which; the other entries are still decided first.

  python3 -m scripts.pins_watch           says what each entry waits for, and writes nothing
  python3 -m scripts.pins_watch --open    also opens the issue of each entry whose time has come,
                                          unless an open issue already has exactly its title

Standard library only, like `scripts/release_notes.py`: nothing is installed before it runs.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path("docker/worker.Dockerfile")
TAR_SCRIPT = Path("docker/replace-bundled-tar.sh")
REGISTRY = "https://registry.npmjs.org"
REPO = "BeeverForge/beeverforge-oss"

Version = tuple[int, int, int]


@dataclass(frozen=True)
class GoPlugin:
    """A release of a Go tool, newer than the pinned one, whose `go.mod` carries a fixed module."""

    key: str
    title: str
    priority: str     # the issue's one priority label (CONTRIBUTING.md)
    repo: str
    arg: str          # the `ARG` of the worker's Dockerfile that pins it
    module: str
    fixed: str


@dataclass(frozen=True)
class NpmDependency:
    """npm's latest release, and what it bundles, accepting a fixed major of a dependency."""

    key: str
    title: str
    priority: str
    package: str
    bundled: tuple[str, ...]   # the packages of its `dependencies` that ask for it too
    dependency: str
    arg: str                   # the variable of `TAR_SCRIPT` that pins it
    fixed: str


#: Everything that is waited for. An entry leaves this list in the change that moves its pin.
WAITS: tuple[GoPlugin | NpmDependency, ...] = (
    GoPlugin(
        key="buildx",
        title="The worker's buildx plugin can move to a release with the fixed go-archive",
        priority="p2", repo="docker/buildx", arg="BUILDX_VERSION",
        module="github.com/moby/go-archive", fixed="0.3.0"),
    GoPlugin(
        key="compose",
        title="The worker's Compose plugin can move to a release with the fixed golang.org/x/net",
        priority="p2", repo="docker/compose", arg="COMPOSE_VERSION",
        module="golang.org/x/net", fixed="0.62.0"),
    NpmDependency(
        key="tar",
        title="The images' bundled tar can move to tar 8: npm and what it bundles accept it",
        priority="p2",
        # npm bundles its consumers of tar, so what matters is what npm may carry and not their
        # latest: each is read at the lowest version npm's range allows. These three are the ones
        # npm 12.2.3's tarball has. The images install no node-gyp of their own.
        package="npm", bundled=("node-gyp", "pacote", "libnpmdiff"),
        dependency="tar", arg="TAR_VERSION", fixed="8.0.2"),
)


class Unreadable(RuntimeError):
    """A fetch that failed, or an answer that cannot be decided from."""


@dataclass(frozen=True)
class Verdict:
    state: str        # "waiting", "due", or "done": the pin already carries the fix
    line: str
    body: str = ""    # the issue's, when "due"


# ── versions ────────────────────────────────────────────────────────────────────────────────────


def final(text: str) -> Version | None:
    """`v1.2.3` or `1.2.3` as numbers; None for a pre-release or anything else."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text)
    return tuple(int(part) for part in found.groups()) if found else None


def pinned(text: str, pattern: str, where: Path) -> str:
    found = re.findall(pattern, text, re.MULTILINE)
    if len(found) != 1 or final(found[0]) is None:
        raise Unreadable(f"{where} does not pin one version by `{pattern}`: found {found}")
    return found[0]


def pin_of(wait: GoPlugin | NpmDependency, root: Path = ROOT) -> str:
    where, prefix = (WORKER, "ARG ") if isinstance(wait, GoPlugin) else (TAR_SCRIPT, "")
    try:
        text = (root / where).read_text(encoding="utf-8")
    except OSError as error:
        raise Unreadable(f"{where} could not be read: {error}") from error
    return pinned(text, rf"^{prefix}{wait.arg}=(\S+)$", where)


# ── go.mod ──────────────────────────────────────────────────────────────────────────────────────


def _directives(gomod: str, word: str) -> list[list[str]]:
    """The words of each `word` line of a `go.mod`, written alone or inside a block."""
    found, inside = [], False
    for raw in gomod.splitlines():
        words = raw.split("//", 1)[0].split()
        if inside:
            if words == [")"]:
                inside = False
            elif words:
                found.append(words)
        elif words[:1] == [word]:
            if words[1:] == ["("]:
                inside = True
            else:
                found.append(words[1:])
    return found


def module_version(gomod: str, module: str) -> str | None:
    """The version of `module` a `go.mod` builds with, `replace` applied; None when it has none."""
    if not _directives(gomod, "module"):
        raise Unreadable("the file has no `module` line, so it is not a go.mod")
    required = next((words[1] for words in _directives(gomod, "require")
                     if len(words) == 2 and words[0] == module), None)
    if required is None:
        return None
    for words in _directives(gomod, "replace"):
        if "=>" not in words:
            continue
        old, new = words[:words.index("=>")], words[words.index("=>") + 1:]
        if old[:1] != [module] or (len(old) == 2 and old[1] != required):
            continue
        if len(new) != 2 or new[0] != module:
            raise Unreadable(f"go.mod replaces {module} with `{' '.join(new)}`, "
                             f"whose version says nothing of the fix: read it by hand")
        required = new[1]
    return required


def carries_fix(gomod: str, module: str, fixed: str) -> bool:
    """A module the build no longer has carries no flaw, so it counts as fixed."""
    version = module_version(gomod, module)
    if version is None:
        return True
    found = re.fullmatch(r"v(\d+\.\d+\.\d+)(-[^+]*)?(\+incompatible)?", version)
    if not found:
        raise Unreadable(f"go.mod gives {module} the version `{version}`, which cannot be compared")
    number, floor = final(found[1]), final(fixed)
    # `v0.62.0-<date>-<commit>` and `v0.62.0-rc.1` come BEFORE v0.62.0
    return number > floor if found[2] else number >= floor


# ── npm ranges ──────────────────────────────────────────────────────────────────────────────────

_ANY = ((0, 0, 0), (10**9, 0, 0))


def _partial(text: str) -> list[int]:
    """The numbers of `8`, `8.0`, `8.x` or `8.0.2`, up to the first wildcard."""
    core = re.sub(r"[-+].*$", "", text.removeprefix("v"))
    if not re.fullmatch(r"(\d+|[xX*])(\.(\d+|[xX*])){0,2}", core):
        raise Unreadable(f"the range term `{text}` cannot be read")
    numbers = []
    for part in core.split("."):
        if not part.isdigit():
            break
        numbers.append(int(part))
    return numbers


def _after(numbers: list[int], index: int) -> Version:
    """The first version past every one that agrees with `numbers` up to `index`."""
    full = (numbers + [0, 0, 0])[:3]
    return tuple(full[:index] + [full[index] + 1] + [0] * (2 - index))


def _term(operator: str, numbers: list[int]) -> tuple[Version, Version]:
    """One comparator as the half-open interval of versions it allows."""
    low, high = _ANY
    if not numbers:
        return (low, low) if operator in (">", "<") else _ANY
    this, last = tuple((numbers + [0, 0, 0])[:3]), len(numbers) - 1
    if operator == ">=":
        return this, high
    if operator == ">":
        return _after(numbers, last), high
    if operator == "<":
        return low, this
    if operator == "<=":
        return low, _after(numbers, last)
    if operator == "~":
        return this, _after(numbers, min(1, last))
    if operator == "^":
        return this, _after(numbers, next((i for i, n in enumerate(numbers) if n), last))
    return this, _after(numbers, last)


def intervals(spec: str) -> list[tuple[Version, Version]]:
    """What an npm range allows, as half-open intervals."""
    found = []
    for alternative in spec.split("||"):
        low, high = _ANY
        hyphen = re.fullmatch(r"\s*(\S+)\s+-\s+(\S+)\s*", alternative)
        if hyphen:
            upper = _partial(hyphen[2])
            terms = [_term(">=", _partial(hyphen[1])), _term("<=", upper)]
        else:
            words = re.sub(r"([<>=~^]+)\s+", r"\1", alternative).split()
            terms = [_term(match[1], _partial(match[2])) for match in
                     (re.fullmatch(r"(>=|<=|>|<|=|~|\^)?(.*)", word) for word in words)]
        for start, end in terms:
            low, high = max(low, start), min(high, end)
        if low < high:
            found.append((low, high))
    return found


def share_a_version(specs: list[str], floor: str) -> bool:
    """Whether some version that is `floor` or later is in every one of the ranges."""
    common = [(final(floor), _ANY[1])]
    for spec in specs:
        common = [(max(a, c), min(b, d)) for a, b in common for c, d in intervals(spec)
                  if max(a, c) < min(b, d)]
    return bool(common)


def lowest(spec: str) -> str:
    """The lowest version a range allows: the oldest copy a release built with it may carry."""
    starts = [low for low, _ in intervals(spec)]
    if not starts:
        raise Unreadable(f"the range `{spec}` allows no version")
    return ".".join(map(str, min(starts)))


# ── the decisions ───────────────────────────────────────────────────────────────────────────────

_FOOT = ("Opened by `.github/workflows/pins-watch.yml` (`scripts/pins_watch.py`). "
         "The waiting was #770.")


def decide_plugin(wait: GoPlugin, pin: str, releases: list[dict],
                  gomod: Callable[[str], str]) -> Verdict:
    """`releases` as GitHub lists them; `gomod` gives the `go.mod` at a tag."""
    if carries_fix(gomod(pin), wait.module, wait.fixed):
        return Verdict("done", f"{wait.key}: the pinned {pin} already has the fixed {wait.module}: "
                               f"remove this entry from scripts/pins_watch.py")
    newer = sorted((number, release["tag_name"]) for release in releases
                   if not release["draft"] and not release["prerelease"]
                   and (number := final(release["tag_name"])) and number > final(pin))
    for _, tag in reversed(newer):
        text = gomod(tag)
        if not carries_fix(text, wait.module, wait.fixed):
            continue
        version = module_version(text, wait.module)
        carried = (f"`{wait.module}` {version}" if version else
                   f"no `{wait.module}` at all") + f" (fixed in {wait.fixed})"
        more = note = ""
        if wait.key == "compose":
            more = ("- `docker/cli.Dockerfile` copies the same Compose version and moves too; "
                    "`tests/test_a_deployment_can_run_a_preview.py` holds the two together.\n")
            note = (" Record the preview fixtures again, as the comment above the plugin stage "
                    "says.")
        body = (
            f"{wait.repo} {tag} is out and carries {carried}. Move `{wait.arg}` in `{WORKER}` "
            f"from {pin} to {tag}.{note}\n\n"
            f"## Acceptance criteria\n"
            f"- `{wait.arg}` and the SHA-256 digests of both platforms move to {tag}, and CI "
            f"builds the worker image, which refuses a wrong digest and a plugin that does not "
            f"answer the pinned version.\n{more}"
            f"- `changes/<this issue>.security.md` describes the bump.\n"
            f"- The `{wait.key}` entry is removed from `WAITS` in `scripts/pins_watch.py`.\n\n"
            f"{_FOOT}\n")
        return Verdict("due", f"{wait.key}: {tag} has {carried}: {pin} can move to it", body)
    return Verdict("waiting", f"{wait.key}: nothing to do: no release newer than {pin} has "
                              f"{wait.module} {wait.fixed} or later ({len(newer)} newer)")


def decide_dependency(wait: NpmDependency, pin: str,
                      manifest: Callable[[str, str], dict]) -> Verdict:
    """`manifest` gives the registry's document of a package at a version or a tag."""
    if final(pin) >= final(wait.fixed):
        return Verdict("done", f"{wait.key}: the pinned {pin} is {wait.fixed} or later: "
                               f"remove this entry from scripts/pins_watch.py")
    top = manifest(wait.package, "latest")
    declared = top.get("dependencies", {})
    copies = [(wait.package, top)] + [
        (name, manifest(name, lowest(declared[name])))
        for name in wait.bundled if name in declared]     # one it dropped asks for nothing
    asking = [(f"{name} {found['version']}", found.get("dependencies", {}).get(wait.dependency))
              for name, found in copies]
    ranges = ", ".join(f"{who} (`{spec}`)" for who, spec in asking if spec is not None)
    if not share_a_version([spec for _, spec in asking if spec is not None], wait.fixed):
        return Verdict("waiting", f"{wait.key}: nothing to do: no {wait.dependency} {wait.fixed} "
                                  f"or later is accepted by all of: {ranges}")
    accepted = ranges or f"{wait.package} {top['version']}, which no longer asks for it"
    body = (
        f"The latest {wait.package}, with the oldest copies it may bundle, accepts "
        f"{wait.dependency} {wait.fixed} or later: {accepted}. Move `{wait.arg}` in "
        f"`{TAR_SCRIPT}` from {pin} to a version all these ranges accept, at least "
        f"{wait.fixed}, with its SHA-256; or remove the script if the npm the images install "
        f"already bundles {wait.dependency} {wait.fixed} or later.\n\n"
        f"The images' npm is the one their pinned Node release brings, and pnpm bundles its own "
        f"copy: check both. A Node or pnpm release that takes the new major may be needed first, "
        f"and the script replaces only copies of the pin's own major.\n\n"
        f"## Acceptance criteria\n"
        f"- `{wait.arg}` and `TAR_SHA256` move to the new release (or the script goes); "
        f"`tests/test_the_images_bundle_no_tar_below_its_fix.py` passes in CI, including its "
        f"run of the built worker and sandbox images, which packs and installs with the "
        f"replaced copies.\n"
        f"- `changes/<this issue>.security.md` describes the bump.\n"
        f"- The `{wait.key}` entry is removed from `WAITS` in `scripts/pins_watch.py`.\n\n"
        f"{_FOOT}\n")
    return Verdict("due", f"{wait.key}: {accepted} accept {wait.dependency} {wait.fixed} or "
                          f"later: {pin} can move", body)


# ── GitHub and the registry ─────────────────────────────────────────────────────────────────────


def _gh(what: str, *args: str) -> str:
    try:
        return subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=True,
                              timeout=60).stdout
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = (getattr(error, "stderr", None) or str(error)).strip()
        raise Unreadable(f"GitHub did not answer for {what}: {detail}") from error


def _releases(repo: str) -> list[dict]:
    what = f"the releases of {repo}"
    try:
        found = json.loads(_gh(what, f"repos/{repo}/releases?per_page=100"))
    except ValueError as error:
        raise Unreadable(f"GitHub's answer for {what} is not JSON") from error
    shape = {"tag_name": str, "draft": bool, "prerelease": bool}
    if not isinstance(found, list) or not all(
            isinstance(release, dict)
            and all(isinstance(release.get(name), kind) for name, kind in shape.items())
            for release in found):
        raise Unreadable(f"GitHub's answer for {what} is not a list of releases")
    return found


def _gomod(repo: str, tag: str) -> str:
    return _gh(f"the go.mod of {repo} at {tag}", "-H", "Accept: application/vnd.github.raw+json",
               f"repos/{repo}/contents/go.mod?ref={tag}")


def _manifest(package: str, version: str) -> dict:
    """The registry's document of a package at a version, or at a tag such as `latest`."""
    url = f"{REGISTRY}/{package}/{version}"
    try:
        with urllib.request.urlopen(url, timeout=60) as answer:
            found = json.load(answer)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise Unreadable(f"the npm registry did not answer for {url}: {error}") from error
    if not isinstance(found, dict) or final(str(found.get("version"))) is None:
        raise Unreadable(f"the npm registry's answer for {url} has no release version")
    dependencies = found.get("dependencies", {})
    if not isinstance(dependencies, dict) or not all(
            isinstance(spec, str) for spec in dependencies.values()):
        raise Unreadable(f"the npm registry's answer for {url} has `dependencies` that are not "
                         f"a mapping of ranges")
    return found


def decide(wait: GoPlugin | NpmDependency, root: Path = ROOT) -> Verdict:
    pin = pin_of(wait, root)
    if isinstance(wait, GoPlugin):
        return decide_plugin(wait, pin, _releases(wait.repo), lambda tag: _gomod(wait.repo, tag))
    return decide_dependency(wait, pin, _manifest)


def open_issue(repo: str, title: str, body: str, label: str) -> str:
    """Open the issue unless an open one has exactly this title; what was done, as a line."""
    titles = _gh(f"the open issues of {repo}", "--paginate",
                 f"repos/{repo}/issues?state=open&per_page=100",
                 "--jq", ".[] | select(.pull_request | not) | .title")
    if title in titles.splitlines():
        return f"already open: {title}"
    url = _gh(f"the new issue of {repo}", f"repos/{repo}/issues", "-f", f"title={title}",
              "-f", f"body={body}", "-f", f"labels[]={label}", "--jq", ".html_url")
    return f"opened {url.strip()}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pins_watch.py",
                                     description="Say what each pinned tool waits for, and open "
                                                 "the issue of one that can move.")
    parser.add_argument("--open", action="store_true", help="open the issues that are due")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY") or REPO
    failed = 0
    for wait in WAITS:
        try:
            verdict = decide(wait)
            print(verdict.line)
            if verdict.state == "due":
                print(open_issue(repo, wait.title, verdict.body, wait.priority) if args.open
                      else f"would open ({wait.priority}): {wait.title}\n\n{verdict.body}")
        except Unreadable as error:
            failed = 1
            print(f"::error::{wait.key}: {error}")
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
