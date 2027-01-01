#!/usr/bin/env python3
"""A release's notes, assembled from the line each pull request carries (#517).

    python3 scripts/release_notes.py check [--labels JSON] [--event FILE] < <git diff --name-status>
    python3 scripts/release_notes.py preview <x.y.z>
    python3 scripts/release_notes.py assemble <x.y.z> [--date YYYY-MM-DD] [--merged FILE]
    python3 scripts/release_notes.py lists <x.y.z> --merged FILE
    python3 scripts/release_notes.py page <tag>

Run from the root of a checkout, like `scripts/collect-release-assets.sh`: it reads `changes/`,
`CHANGELOG.md` and `pyproject.toml` there.

WHY THE NOTES ARE NOT DRAFTED AT THE CUT ANY MORE. Until 0.5.0 they were written by hand from the
milestone's merged pull requests, once, by whoever cut the release, and they lived only on the
GitHub release page: not in the tree, not greppable, never reviewed beside the change they
describe. Drafting them was also the one step of the process an agent could get subtly wrong,
because it is the one step that is prose rather than a command. So the line is written by the
pull request, as a FRAGMENT, and reviewed with its code; the release only assembles.

A FRAGMENT is a file `changes/<ref>.<type>.md`:

  <ref>   the issue the pull request closes, or the pull request itself when it closes none; a
          security fix uses its advisory's id (`GHSA-xxxx-xxxx-xxxx`). A pull request that closes
          no numbered issue, and whose number its builder cannot know before it exists, uses its
          card's KEY (`ABC-12`): two cards never name a file alike, so their pull requests merge
          without a conflict, and the assembly gives the line the number of the pull request that
          added the file, read from the history of `main` (`added_by`); a release's notes never
          print the key
  <type>  the group of the notes a reader looks in, one of `TYPES` below
  text    the line, in Markdown, as somebody installing the release should read it, WITHOUT its
          number: the assembly adds `(#<ref>)` from the file name, so it cannot be wrong, and
          `check` refuses a text that ends with it, which would read twice

ONE SENTENCE PER LINE, AND THAT IS A RULE, NOT A STYLE. The notes are published on the release
page, which renders a newline inside a paragraph as a line break (`scripts/release-page-body.sh`
says so for the install block, #531). A fragment wrapped at 100 columns would publish as broken
lines, so `check` refuses one: a new line is a `- ` sub-item, a blank line, or a code fence.

WHAT EACH COMMAND IS FOR (docs/RELEASING.md, "The release notes"):

  check     CI, on every pull request (`.github/workflows/release-note.yml`): the pull request
            adds or edits a fragment, or carries the label `no-release-note`; every fragment in
            the tree is well formed; and a package that declares a FINAL version has that
            version's notes in CHANGELOG.md, with no fragment left over in the pull request
            that declares it. `--event FILE` is the pull request as GitHub described it to the
            workflow: a fragment it adds, named by a number, is then named by its own number or
            by an issue its description closes, never by a guess (`_foreign_numbers`). One that
            the history shows put back as it was, as a revert does, keeps its name
  preview   before a release: the notes the fragments make now, as `assemble` would write them;
            nothing is written
  assemble  the final's version pull request: the version's section goes to the top of
            CHANGELOG.md, the fragments it used are removed, and the notes the release page will
            carry are printed
            `--merged FILE` ends them with "Issues closed since vX.Y.Z" (#912), every issue
            the merged pull requests close by its own title, and "Merged since vX.Y.Z" (#909):
            every pull request
            merged into `main` since the release before, labelled `no-release-note` or not, and
            the issues each closes, so the maintainers follow everything that went in. The
            nightly release reads them from GitHub (`scripts/nightly_release.py`) and hands them
            over in that file, so this script stays offline. The file also says which pull request
            put each commit on `main`, which numbers a fragment named by a card's key without
            reading the commit's subject. With it, a version with no fragment
            has notes too: a sentence that says so, and the list
  lists     CI, on a release's own pull request: the two lists its notes end with are the ones
            FILE holds, line by line. `scripts/nightly_release.py lists` reads FILE from git
            and GitHub again and calls this
  page      the notes part of a release's page, for `scripts/release-page-body.sh`: a final's
            section of CHANGELOG.md, or a candidate's fragments as they stand. It never fails the
            run: by the time the page is written the images are published under the tag, and a
            failed release job burns the version (docs/RELEASING.md, "When a release goes wrong")

WHAT IS STILL READ, AN OLD NAME OR A REPLACED WAY, is said in every version's notes, not only in the one whose
pull request kept it readable (#264): `render` closes "Upgrade notes" with one item made from the
removal register, `beeverforge/deprecations.py`, each entry's `said` and the release that stops
reading it. The register is read with `ast`, never imported. One that is there and cannot be read
fails `preview` and `assemble`, and is a warning on a `page`.

THE STANDARD LIBRARY ONLY, AND NO NETWORK: CI runs this on a bare runner's `python3`, and the
suite runs it offline (`tests/test_a_release_is_noted_by_its_pull_requests.py`).
"""

from __future__ import annotations

import argparse
import ast
import datetime
import difflib
import functools
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: The groups of a release's notes, in the order its page shows them: the groups the hand-written
#: notes of 0.5.0 used, as somebody installing a release looks for them. A file's `<type>` is the
#: first column, the page's heading the second. NOT SPLIT BY AREA as 0.5.0's were: with a release
#: a night, a version carries a handful of pull requests, and six groups are enough to scan.
TYPES: tuple[tuple[str, str], ...] = (
    ("highlight", "Highlights"),
    ("behaviour", "New behaviour"),
    ("fix", "Fixes"),
    ("security", "Security"),
    ("upgrade", "Upgrade notes"),
    ("limitation", "Known limitations"),
)

#: The label that exempts a pull request which changes nothing a reader of the notes would notice:
#: documents only, tests only, process changes, and the release's own version and notes pull
#: requests. A LABEL, not a rule about paths, so the exemption is a decision the reviewer sees and
#: can question.
LABEL = "no-release-note"

FRAGMENTS = Path("changes")
CHANGELOG = Path("CHANGELOG.md")
PYPROJECT = Path("pyproject.toml")
#: The removal register: what the platform still reads, an OpenFactory 0.7 name or a way it
#: replaced, and the release that stops reading it. Every version's notes say so, under "Upgrade
#: notes" (#264).
REGISTER = Path("beeverforge/deprecations.py")
#: `Removal`'s fields, in the order its positional arguments fill them.
_REMOVAL_FIELDS = ("key", "removed_in", "what", "said", "paths")

_NAME = re.compile(r"^(?P<ref>[0-9]+|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
                   r"|[A-Z][A-Z0-9]*-[0-9]+)"
                   r"\.(?P<type>[a-z]+)\.md$")
_FINAL = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_EXAMPLE = "`changes/<issue>.<type>.md` or, by its card's key, `changes/<key>.<type>.md`"
_KEY = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
#: How GitHub names a pull request in the subject of its merge: a squash ends with the number, a
#: merge commit begins with it.
_MERGED_BY = re.compile(r"\(#([0-9]+)\)$|^Merge pull request #([0-9]+) from ")
_TAG = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
_SHA = re.compile(r"^[0-9a-f]{7,40}$")

#: The notes of a version whose pull requests carried no fragment, above the list of what merged.
NO_FRAGMENT = ("No change in this release was written for readers of the notes: every pull "
               "request it carries is listed below.")


def _types() -> str:
    return ", ".join(name for name, _ in TYPES)


@dataclass(frozen=True)
class Fragment:
    path: Path
    ref: str
    type: str
    text: str
    #: the pull request that added a fragment named by a card's key, when it is known
    pull: int | None = None
    #: why it is not known and what to do about it, one sentence; empty for any other fragment
    unnumbered: str = ""

    @property
    def reference(self) -> str:
        if _KEY.match(self.ref):
            return f"#{self.pull}" if self.pull is not None else self.ref
        return f"#{self.ref}" if self.ref.isdigit() else self.ref

    @property
    def order(self) -> tuple[int, int, str]:
        # NUMERICALLY: as text, #10 would come before #9
        if _KEY.match(self.ref):
            return (0, self.pull or 0, self.ref)
        return (0, int(self.ref), "") if self.ref.isdigit() else (1, 0, self.ref)


@dataclass(frozen=True)
class _Move:
    """One commit that put `path` on the first parents of HEAD, or took it off them."""
    sha: str
    subject: str
    added: bool
    #: the file's content, as git names it: what was added, or what was taken off
    blob: str
    #: whether the commit writes CHANGELOG.md too: a removal that does is a release's assembly
    noted: bool


def _git(*args: str) -> str:
    # a subject that is not UTF-8 is somebody else's commit, and no reason to read none
    return subprocess.run(["git", *args], capture_output=True, encoding="utf-8", errors="replace",
                          timeout=60, check=True).stdout.strip()


def _moves(path: Path, until: str = "HEAD") -> list[_Move]:
    """Each time `path` was added or removed up to `until`, newest first. Raises when git cannot
    say."""
    shown, moves = path.as_posix(), []
    for commit in _git("-c", "log.showRoot=true", "log", "--first-parent", "-m", "--raw",
                       "--no-abbrev", "--no-renames", "--format=%x00%H%x09%s", until, "--", shown,
                       CHANGELOG.as_posix()).split("\0")[1:]:
        head, *lines = commit.split("\n")
        did = {name: about.split() for about, _, name in
               (line.partition("\t") for line in lines if line.startswith(":"))}
        if shown in did and did[shown][4] in ("A", "D"):
            _, _, before, after, status = did[shown]
            moves.append(_Move(*head.split("\t", 1), status == "A",
                               after if status == "A" else before, CHANGELOG.as_posix() in did))
    return moves


def _was_named(path: Path, sha: str) -> Path | None:
    """The fragment of the same card that the commit `sha`, which added `path`, took away: a later
    pull request corrected its type by renaming it, and delivered nothing."""
    # `show`, which looks at this one commit: `log` would walk back to one that removed a file
    gone = _git("show", "--first-parent", "-m", "--name-only", "--diff-filter=D", "--no-renames",
                "--format=", sha, "--", path.parent.as_posix()).splitlines()
    before = [Path(name) for name in gone
              if (was := _NAME.match(Path(name).name)) and was["ref"] == path.name.split(".")[0]]
    return before[0] if len(before) == 1 else None


def _is_shallow() -> bool:
    return _git("rev-parse", "--is-shallow-repository") == "true"


def _puts_back(moves: list[_Move]) -> bool:
    """Whether the newest move adds the very file the one before it removed."""
    return (len(moves) > 1 and moves[0].added and not moves[1].added
            and moves[0].blob == moves[1].blob)


def added_by(path: Path, commits: dict[str, int] | None = None) -> tuple[int | None, str]:
    """The number of the pull request that added `path`, or None and one sentence: why it is not
    known, and what to do about it.

    `commits` is what GitHub links each commit to (`--merged`), and is believed first: a subject
    is text its author writes, and a rebase merge may leave an issue's number in it (#1211).
    Without it the number is the one GitHub's merge wrote in the subject.

    THE NEWEST COMMIT THAT ADDED IT: a release removes the file, and a second pull request of the
    same card adds it again. EXCEPT ONE THAT PUTS BACK WHAT A RELEASE REMOVED: reverting the
    version pull request (docs/RELEASING.md, step 3) adds every fragment again, and delivered
    none of them, so the commit that added it before is the answer. AND EXCEPT ONE THAT CORRECTED
    ITS TYPE, which renames the file: the line is still of the pull request that added it under
    the type it had. ON THE FIRST PARENTS, which
    are the merges into `main`. A HISTORY THAT IS CUT OFF ANSWERS WRONG, NOT NOTHING: the oldest
    commit of a shallow clone seems to add every file there is, and its subject names another pull
    request; and a revert whose release lies before the cut seems to add its files for the first
    time. So in a shallow clone the oldest commit that adds the file is no answer.
    """
    shown = path.as_posix()
    rename = f"`{shown.replace(path.name.split('.')[0], '<number>', 1)}`"

    def unknown(cause: str, remedy: str) -> tuple[None, str]:
        return None, (f"{shown}: the number of the pull request that added it is not known, "
                      f"because {cause}: {remedy}")

    try:
        named_so, until = path, "HEAD"
        while True:
            moves = _moves(named_so, until)
            while _puts_back(moves) and moves[1].noted:
                moves = moves[2:]
            found = moves[0] if moves and moves[0].added else None
            before = _was_named(named_so, found.sha) if found else None
            if before is None:
                break
            named_so, until = before, f"{found.sha}^"
        cut = found is not None and found is moves[-1] and _is_shallow()
    except (OSError, subprocess.SubprocessError) as exc:
        said = (getattr(exc, "stderr", "") or str(exc)).strip().splitlines()[0]
        return unknown(f"git cannot read the history here ({said})",
                       f"run this in a clone of the repository, or rename the file {rename}")
    if found is None:
        return unknown("no commit here adds the file",
                       f"run this once its pull request is merged, or rename the file {rename}")
    if cut:
        return unknown("this checkout's history is cut off, and what it keeps does not show which "
                       "commit added it first", "fetch the rest with `git fetch --unshallow`")
    if commits and found.sha in commits:
        return commits[found.sha], ""
    named = _MERGED_BY.search(found.subject)
    if not named:
        return unknown(f"the subject of {found.sha[:7]}, which added it, names none "
                       f"({found.subject!r})",
                       f"rename the file {rename}, after that pull request")
    return int(named[1] or named[2]), ""


def _wrapped_line(text: str) -> int | None:
    """The number of the first line that continues the sentence above it, or None.

    A line may follow a non-blank line only as a `- ` sub-item or inside a code fence; anything
    else continues a paragraph, and a release page renders that newline as a break."""
    previous, fenced = "", False
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced, previous = not fenced, stripped
            continue
        if (not fenced and stripped and previous and not previous.startswith("```")
                and not stripped.startswith("- ")):
            return number
        previous = stripped
    return None


def _ends_with_its_reference(text: str, reference: str) -> bool:
    """Whether the text closes with its reference, which the assembly adds from the file name.

    The FIRST line is checked as well as the end: `_item` closes the first line with the
    reference, so a lead line that ends with it reads twice even with sub-items below. However
    it is written there, the reader meets it twice (#813): in parentheses or not ("Details in
    GHSA-…."), inside emphasis or code, before a final mark or a space and one, and an advisory's
    id in either case. The space is matched on the line only, never across a line break."""
    marks = r"[*_`]*"                                   # the emphasis or code around it
    closing = re.compile(rf"\(?{re.escape(reference)}\)?{marks}[\t ]*[.:!?;]?{marks}$",
                         re.IGNORECASE)
    return any(closing.search(line) for line in (text.splitlines()[0].rstrip(), text.rstrip()))


def read_fragments(pull_of: Callable[[Path], tuple[int | None, str]] = added_by,
                   ) -> tuple[list[Fragment], list[str]]:
    """Every fragment in `changes/`, and a sentence for each file there that is not one.

    `pull_of` gives a fragment named by a card's key its pull request. One it cannot give is no
    fault of the file: the fragment says so (`unnumbered`) and its line shows the key. Only the
    assembly refuses it, because its notes are published for good."""
    fragments: list[Fragment] = []
    problems: list[str] = []
    if not FRAGMENTS.is_dir():
        return fragments, problems
    for path in sorted(FRAGMENTS.iterdir()):
        if path.name.startswith("."):
            continue                                    # a desktop's own files, never the tree's
        shown = path.as_posix()
        named = _NAME.match(path.name)
        if not named or not path.is_file():
            problems.append(f"{shown}: a fragment is named {_EXAMPLE}, such as "
                            f"`changes/531.fix.md` and `changes/ABC-12.fix.md`, and this name is "
                            f"not one")
            continue
        if named["type"] not in dict(TYPES):
            problems.append(f"{shown}: `{named['type']}` is not a type of release note; the "
                            f"types are {_types()}")
            continue
        text = path.read_text(encoding="utf-8").strip()
        text = text[2:] if text.startswith("- ") else text     # the item's dash is the assembly's
        if not text:
            problems.append(f"{shown} is empty: it holds the line the release notes will read")
            continue
        if (number := _wrapped_line(text)) is not None:
            problems.append(f"{shown}, line {number}: a sentence goes on one line, because the "
                            f"release page shows a line break inside a paragraph as a break; a "
                            f"new line is a `- ` sub-item, a blank line or a code fence")
            continue
        fragment = Fragment(path, named["ref"], named["type"], text)
        if _KEY.match(fragment.ref):
            fragment = Fragment(path, named["ref"], named["type"], text, *pull_of(path))
        if _ends_with_its_reference(text, fragment.reference) or (
                _KEY.match(fragment.ref) and _ends_with_its_reference(text, fragment.ref)):
            problems.append(f"{shown}: the text ends with its own reference, "
                            f"`({fragment.reference})`; drop it, the assembly adds it from the "
                            f"file name")
            continue
        fragments.append(fragment)
    return fragments, problems


def _item(fragment: Fragment) -> str:
    """One fragment as one item of the notes: its first line is the item, closed by its reference
    (before a final full stop or colon), and every line after it is indented beneath it."""
    first, *rest = fragment.text.splitlines()
    first = first.rstrip()
    tag = f" ({fragment.reference})"
    first = first[:-1] + tag + first[-1] if first.endswith((".", ":")) else first + tag
    return "\n".join([f"- {first}", *(f"  {line}" if line.strip() else "" for line in rest)])


def still_read(register: Path = REGISTER) -> tuple[list[tuple[str, str]], str | None]:
    """`(said, removed_in)` for each entry of the removal register, in its order, and a sentence
    when the register is there and cannot be read. READ, NEVER IMPORTED: this runs on a bare
    runner's `python3`, and the register's own module is the package's. No register is no entry:
    a tree without one has nothing to announce. Nothing here compares `removed_in` with the
    version rendered: an entry whose release is reached never reaches its notes because
    `tests/test_what_a_release_removes_is_registered.py` fails that release's version pull request
    while the entry is in the register, so a past-due entry is a failed release, never a stale
    row."""
    if not register.is_file():
        return [], None
    try:
        module = ast.parse(register.read_text(encoding="utf-8"))
        [listed] = [node.value for node in module.body
                    if isinstance(node, (ast.Assign, ast.AnnAssign))
                    and "REMOVALS" in [t.id for t in (node.targets if isinstance(node, ast.Assign)
                                                      else [node.target])
                                       if isinstance(t, ast.Name)]]
        entries = []
        for call in listed.elts:
            fields = dict(zip(_REMOVAL_FIELDS, map(ast.literal_eval, call.args), strict=False))
            for keyword in call.keywords:
                if keyword.arg not in _REMOVAL_FIELDS:
                    raise ValueError(f"`{keyword.arg}` is not a field of a removal")
                fields[keyword.arg] = ast.literal_eval(keyword.value)
            said, until = fields.get("said"), fields.get("removed_in")
            if not (isinstance(said, str) and said.strip() and isinstance(until, str)):
                raise ValueError(f"{fields.get('key')!r} says nothing a reader of the notes reads")
            entries.append((said, until))
        return entries, None
    except (SyntaxError, ValueError, TypeError, AttributeError) as exc:
        return [], (f"{register.as_posix()} could not be read for the notes ({exc}): every "
                    f"version's notes say what it still reads, so it is fixed first")


def _still_read_item(entries: list[tuple[str, str]]) -> str:
    """The "Upgrade notes" item that says what is still read that a later release drops."""
    rows = "\n".join(f"  - {said}: until {until}" for said, until in entries)
    return ("- **Older names and ways are still read**, each until the BeeverForge release "
            "named, which no longer reads it:\n" + rows)


def render(fragments: list[Fragment], still: list[tuple[str, str]] | None = None) -> str:
    """The notes: one `###` group per type that has a fragment, in `TYPES` order. `still`, the
    register's entries, closes "Upgrade notes", which it opens when no fragment did."""
    groups = []
    for name, heading in TYPES:
        items = [_item(f) for f in sorted((f for f in fragments if f.type == name),
                                          key=lambda f: f.order)]
        if name == "upgrade" and still:
            items.append(_still_read_item(still))
        if items:
            groups.append(f"### {heading}\n\n" + "\n".join(items))
    return "\n\n".join(groups) + "\n"


def read_merged(path: Path) -> tuple[dict | None, str]:
    """The list `--merged` names, `{"since": "vX.Y.Z", "pulls": [...], "issues": [...]}`, where
    each pull is `{"number", "title", "issues"}` or, for a commit no pull request merged,
    `{"sha", "title"}`, and each issue `{"number", "title", "pulls"}` (#912): its own title, empty
    when it could not be read, and the pull requests that closed it. Anything else is refused by
    what is wrong in it, and nothing is written."""
    try:
        listed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{path} is not a list of what merged that can be read: {exc}"

    def wrong(why: str) -> tuple[None, str]:
        return None, f"{path}: {why}, so the notes of what merged cannot be written from it"

    if not isinstance(listed, dict) or not _TAG.match(str(listed.get("since", ""))):
        return wrong('it needs "since", the tag of the release before (vX.Y.Z)')
    pulls = listed.get("pulls")
    if not isinstance(pulls, list):
        return wrong('it needs "pulls", a list')
    for at, pull in enumerate(pulls):
        if not isinstance(pull, dict) or not isinstance(pull.get("title"), str) \
                or not pull["title"].strip() or "\n" in pull["title"]:
            return wrong(f"entry {at} has no title of one line")
        if "number" in pull:
            issues = pull.get("issues", [])
            if type(pull["number"]) is not int or not isinstance(issues, list) \
                    or any(type(issue) is not int for issue in issues):
                return wrong(f"entry {at} needs a pull request number and its issues' numbers")
        elif not _SHA.match(str(pull.get("sha", ""))):
            return wrong(f"entry {at} is neither a pull request nor a commit")
    issues = listed.get("issues")
    if not isinstance(issues, list):
        return wrong('it needs "issues", a list')
    for at, issue in enumerate(issues):
        by = issue.get("pulls") if isinstance(issue, dict) else None
        if not isinstance(issue, dict) or type(issue.get("number")) is not int \
                or not isinstance(issue.get("title"), str) or "\n" in issue["title"] \
                or not isinstance(by, list) or not by or any(type(n) is not int for n in by):
            return wrong(f"issue {at} needs a number, a title of one line, and the pull "
                         f"requests that closed it")
    # OPTIONAL: a list written by hand has none, and then the commits' subjects are read.
    commits = listed.get("commits", {})
    if not isinstance(commits, dict) or any(type(number) is not int
                                            for number in commits.values()):
        return wrong('"commits" gives each commit the number of its pull request')
    return listed, ""


def _quiet(title: str) -> str:
    """A title as the list writes it: an `@name` in it would notify that person from the release
    page, so a zero-width space follows every `@` (review of #910)."""
    return title.replace("@", "@\u200b")


def _merged_item(pull: dict) -> str:
    if "number" not in pull:
        return f"- `{pull['sha']}` {_quiet(pull['title'])}"
    issues = pull.get("issues") or []
    named = ", ".join(f"#{issue}" for issue in issues)
    # NO CLOSING WORD: these lines are in the version pull request's description, where "closes
    # #12" would act on an issue the release only tells about.
    tail = f", issue {named}" if len(issues) == 1 else f", issues {named}" if issues else ""
    return f"- #{pull['number']} {_quiet(pull['title'])}{tail}"


def _issue_item(issue: dict) -> str:
    by = ", ".join(f"#{number}" for number in issue["pulls"])
    by = f"pull request {by}" if len(issue["pulls"]) == 1 else f"pull requests {by}"
    title = f" {_quiet(issue['title'])}" if issue["title"].strip() else ""
    return f"- #{issue['number']}{title} ({by})"


def render_issues(listed: dict) -> str:
    """"Issues closed since vX.Y.Z" (#912): what was asked, by the issue's own title, in the
    order delivered, before the pull requests that delivered it. No closing word, as above."""
    items = "\n".join(_issue_item(issue) for issue in listed["issues"]) or (
        f"No pull request merged since {listed['since']} closes an issue of this repository.")
    return f"### Issues closed since {listed['since']}\n\n{items}\n"


def render_merged(listed: dict) -> str:
    """"Merged since vX.Y.Z": one line per pull request or commit, oldest first (#909)."""
    items = "\n".join(_merged_item(pull) for pull in listed["pulls"])
    return f"### Merged since {listed['since']}\n\n{items}\n"


def section_of(changelog: str, version: str) -> str | None:
    """The body of `## <version> (…)` in CHANGELOG.md, without its heading, or None."""
    lines = changelog.splitlines()
    heading = re.compile(rf"^## {re.escape(version)}(?: |$)")
    for start, line in enumerate(lines):
        if heading.match(line):
            end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
                       len(lines))
            return "\n".join(lines[start + 1:end]).strip() + "\n"
    return None


def _declared_version() -> str | None:
    if not PYPROJECT.is_file():
        return None
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8")).get("project", {}).get("version")


@dataclass(frozen=True)
class PullRequest:
    """What `check` reads of the event GitHub started the workflow with."""
    number: int
    closes: tuple[int, ...]
    #: the default branch, and whether the pull request merges into it
    main: str
    into_main: bool


def read_event(path: Path) -> PullRequest:
    """The pull request in a `pull_request` event's file (`GITHUB_EVENT_PATH`).

    THE ISSUES ARE THE ONES ITS DESCRIPTION CLOSES, read as the release's own lists read them
    (`scripts/nightly_release.py`, `closed_by`), so the check and the notes cannot differ. They
    need no token, and an issue linked only in GitHub's sidebar is not among them."""
    from nightly_release import closed_by  # beside this file; `check` alone needs it

    event = json.loads(path.read_text(encoding="utf-8"))
    pull, repository = event["pull_request"], event["repository"]
    return PullRequest(int(pull["number"]),
                       tuple(closed_by(pull["body"] or "", repository["full_name"])),
                       repository["default_branch"],
                       pull["base"]["ref"] == repository["default_branch"])


def _put_back(path: Path) -> bool | None:
    """Whether the change at HEAD puts back a fragment as `main` held it before, as the revert of
    a version pull request does; None when the history here cannot say."""
    try:
        return _puts_back(_moves(path)) or (None if _is_shallow() else False)
    except (OSError, subprocess.SubprocessError):
        return None


def _held_by(branch: str, path: Path) -> bool | None:
    """Whether the remote's `branch` ever had `path`, as the original of a backport does; None when
    the history here cannot say."""
    try:
        if _git("log", "-1", "--full-history", "--format=%H", f"refs/remotes/origin/{branch}",
                "--", path.as_posix()):
            return True
        return None if _is_shallow() else False
    except (OSError, subprocess.SubprocessError):
        return None


def _foreign_numbers(added: list[Path], removed: list[Path], pull: PullRequest) -> list[str]:
    """A sentence for each fragment this pull request ADDS that is named by a number which is
    neither an issue it closes nor its own: another pull request's, guessed.

    A BACKPORT'S IS THE ORIGINAL'S: its cherry-pick carries the fragment `main` merged
    (docs/RELEASING.md, "A fix on a release branch"), so into another branch one that `main` has,
    or had, keeps its name; a fix made on the branch itself is asked as any other. NOR IS A
    FRAGMENT PUT BACK as `main` held it asked: nobody guessed its number, and the revert of a
    version pull request puts back every one the release removed (step 3 there). NOR IS A FRAGMENT
    RENAMED: one of the same number (its type was wrong), or one named by a card's key, which the
    assembly asks to be renamed after the pull request that merged it where the history does not
    name one. Each removed fragment answers for one added."""
    refs = [named["ref"] for named in map(_NAME.match, (path.name for path in removed)) if named]
    problems = []
    for path in added:
        named = _NAME.match(path.name)
        if not named or not named["ref"].isdigit() \
                or int(named["ref"]) in (pull.number, *pull.closes):
            continue
        if (back := _put_back(path)) or (
                held := False if pull.into_main else _held_by(pull.main, path)):
            continue
        if renamed := (named["ref"] if named["ref"] in refs else
                       next(filter(_KEY.match, refs), None)):
            refs.remove(renamed)
            continue
        ref, kind, folder = named["ref"], named["type"], FRAGMENTS.as_posix()
        problems.append(f"{path.as_posix()}: #{ref} is neither this pull request (#{pull.number}) "
                        f"nor an issue its description closes, so the notes would name another "
                        f"change. Name the file `{folder}/{pull.number}.{kind}.md`, or by the key "
                        f"of its card, `{folder}/<key>.{kind}.md`; if the pull request does close "
                        f"#{ref}, write `Closes #{ref}` in its description"
                        + (". Whether it puts back a fragment a release removed, or carries one "
                           f"`{pull.main}` merged, which may keep its name, cannot be read from "
                           "the history here" if None in (back, held) else ""))
    return problems


def check(labels: list[str], changed: str, pull: PullRequest | None = None) -> int:
    added, removed = (
        [Path(path) for status, _, path in (line.partition("\t") for line in changed.splitlines())
         if status[:1] == letter and Path(path).parent == FRAGMENTS] for letter in "AD")

    def pull_of(path: Path) -> tuple[int | None, str]:
        # NOT FROM THE HISTORY: a fragment this pull request adds is merged by no other, so a text
        # that ends with its number is refused here, before the assembly would refuse it at night
        return (pull.number if pull and path in added else None), ""

    fragments, problems = read_fragments(pull_of)
    if pull:
        problems += _foreign_numbers(added, removed, pull)

    # ADDED OR EDITED, as `git diff --name-status --no-renames` spells them. A pull request that
    # only removes a fragment carries no line of its own.
    touched = [path for status, _, path in (line.partition("\t") for line in changed.splitlines())
               if status[:1] in ("A", "M")]
    carried = [path for path in touched if path.startswith(f"{FRAGMENTS.as_posix()}/")
               and _NAME.match(Path(path).name)]

    # A FINAL VERSION CARRIES ITS NOTES. The pull request that declares it is where they are
    # assembled, and where a forgotten assembly is cheapest to see: here, before the tag. A
    # fragment left beside it is only a fault in THAT pull request: after the final, a backport
    # for the next patch brings its fragment to a branch that still declares the final.
    declared = _declared_version()
    if declared and _FINAL.match(declared):
        written = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.is_file() else ""
        if section_of(written, declared) is None:
            problems.append(f"the package declares {declared}, a final release, and CHANGELOG.md "
                            f"has no section for it: run `python3 scripts/release_notes.py "
                            f"assemble {declared} --date <the release date>` on this branch")
        elif fragments and PYPROJECT.as_posix() in touched:
            problems.append(f"this pull request declares {declared}, a final release, and "
                            f"{', '.join(f.path.as_posix() for f in fragments)} were not "
                            f"assembled into its notes")

    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1

    if carried:
        print(f"This pull request carries its release note: {', '.join(carried)}.")
        return 0
    if LABEL in labels:
        print(f"This pull request carries the label `{LABEL}`: it changes nothing a reader of "
              f"the release notes would notice.")
        return 0
    print(f"This pull request carries no release note. Add {_EXAMPLE}, with the line somebody "
          f"installing the release should read (types: {_types()}; CONTRIBUTING.md has an "
          f"example). A pull request that changes only documents or tests gets the label "
          f"`{LABEL}` instead.", file=sys.stderr)
    return 1


def _usable_fragments(pull_of: Callable[[Path], tuple[int | None, str]] = added_by,
                      ) -> list[Fragment] | None:
    fragments, problems = read_fragments(pull_of)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return None
    return fragments


def _readable_register() -> list[tuple[str, str]] | None:
    entries, problem = still_read()
    if problem:
        print(problem, file=sys.stderr)
        return None
    return entries


def preview(version: str) -> int:
    fragments = _usable_fragments()
    still = _readable_register()
    if fragments is None or still is None:
        return 1
    for fragment in fragments:
        if fragment.unnumbered:                  # its line shows the key: not merged yet, mostly
            print(fragment.unnumbered, file=sys.stderr)
    if not fragments:
        print(f"No release-note fragment in {FRAGMENTS.as_posix()}/: {version} has no notes yet.")
        return 0
    print(f"## {version} (unreleased)\n\n{render(fragments, still)}", end="")
    return 0


def assemble(version: str, date: str, merged: Path | None = None) -> int:
    if not _FINAL.match(version):
        print(f"`{version}` is not a final version (x.y.z): the notes are assembled for the final "
              f"release, and a candidate's page shows the fragments as they stand",
              file=sys.stderr)
        return 2
    if not _DATE.match(date):
        print(f"`{date}` is not a date (YYYY-MM-DD)", file=sys.stderr)
        return 2
    if not CHANGELOG.is_file():
        print(f"there is no {CHANGELOG} here: run this from the root of a checkout",
              file=sys.stderr)
        return 1
    written = CHANGELOG.read_text(encoding="utf-8")
    if section_of(written, version) is not None:
        print(f"CHANGELOG.md already has the notes of {version}: nothing was written",
              file=sys.stderr)
        return 1
    listed = None
    if merged is not None:
        listed, why = read_merged(merged)
        if listed is None:
            print(why, file=sys.stderr)
            return 1
    fragments = _usable_fragments(
        functools.partial(added_by, commits=(listed or {}).get("commits")))
    still = _readable_register()
    if fragments is None or still is None:
        return 1
    if unnumbered := [fragment.unnumbered for fragment in fragments if fragment.unnumbered]:
        print("\n".join(unnumbered), file=sys.stderr)
        return 1
    if not fragments and not (listed and listed["pulls"]):
        print(f"there is no fragment in {FRAGMENTS.as_posix()}/, and nothing merged since the "
              f"release before, so {version} would have no notes: a change a reader should hear "
              f"about is added as a fragment first",
              file=sys.stderr)
        return 1

    notes = render(fragments, still) if fragments else f"{NO_FRAGMENT}\n"
    if not fragments and still:
        notes += "\n" + render([], still)
    if listed and listed["pulls"]:
        notes += "\n" + render_issues(listed) + "\n" + render_merged(listed)
    section = f"## {version} ({date})\n\n{notes}\n"
    # NEWEST FIRST: above the first version already there, under the file's own introduction
    lines = written.splitlines(keepends=True)
    at = next((i for i, line in enumerate(lines) if line.startswith("## ")), None)
    if at is None:
        updated = written.rstrip("\n") + "\n\n" + section
    else:
        updated = "".join(lines[:at]) + section + "".join(lines[at:])
    CHANGELOG.write_text(updated.rstrip("\n") + "\n", encoding="utf-8")
    for fragment in fragments:
        fragment.path.unlink()

    print(f"CHANGELOG.md: the notes of {version}, from {len(fragments)} fragments, which were "
          f"removed: {', '.join(f.path.as_posix() for f in fragments)}", file=sys.stderr)
    print(notes, end="")
    return 0


def lists(version: str, merged: Path) -> int:
    """Whether the notes of `version` end with the two lists `merged` holds, and nothing else.

    The review of a release's pull request sees neither the history of `main` nor what GitHub links
    to it, so it cannot say that these lists are complete. This can."""
    listed, why = read_merged(merged)
    if listed is None:
        print(why, file=sys.stderr)
        return 1
    written = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.is_file() else ""
    notes = section_of(written, version)
    if notes is None:
        print(f"{CHANGELOG} has no section for {version}, so it lists nothing of what merged",
              file=sys.stderr)
        return 1
    lines = notes.splitlines()
    # FROM THE FIRST OF THE TWO HEADINGS TO THE END, so a list written twice, or a line after the
    # last one, is a difference too.
    headings = ("### Issues closed since ", "### Merged since ")
    start = next((at for at, line in enumerate(lines) if line.startswith(headings)), len(lines))
    wanted = f"{render_issues(listed)}\n{render_merged(listed)}".splitlines() \
        if listed["pulls"] else []
    if lines[start:] == wanted:
        print(f"The notes of {version} list exactly what merged since {listed['since']}: "
              f"{len(listed['pulls'])} pull requests or commits, and {len(listed['issues'])} "
              f"issues they close.")
        return 0
    print(f"The notes of {version} do not list what merged since {listed['since']}. A line with "
          f"`-` is in {CHANGELOG} and should not be, and one with `+` is missing:\n",
          file=sys.stderr)
    print("\n".join(difflib.unified_diff(lines[start:], wanted, str(CHANGELOG),
                                         "git and GitHub", lineterm="")), file=sys.stderr)
    return 1


def page(tag: str) -> int:
    if not re.match(r"^v[0-9]", tag):
        print(f"`{tag}` is not a version tag (v<x.y.z>…)", file=sys.stderr)
        return 2
    version = tag[1:].split("-", 1)[0]

    if "-" not in tag:
        written = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.is_file() else ""
        notes = section_of(written, version)
        if notes is None:
            print(f"::warning::CHANGELOG.md has no section for {version}", file=sys.stderr)
            print(f"The notes of {version} are not in CHANGELOG.md: the release manager adds them "
                  f"to this page by hand.")
        else:
            print(notes, end="")
        return 0

    # A CANDIDATE: the fragments as they stand, so whoever tests it reads what changed. One that
    # is malformed is left out and named in the run, never a reason to fail it (see `page` above).
    fragments, problems = read_fragments()
    still, unreadable = still_read()
    unnumbered = [fragment.unnumbered for fragment in fragments if fragment.unnumbered]
    for problem in [*problems, *unnumbered, *([unreadable] if unreadable else [])]:
        print(f"::warning::{problem}", file=sys.stderr)
    if not fragments:
        print(f"No release-note fragment yet: the notes of {version} are assembled at its final "
              f"release.")
        return 0
    print(f"**The notes of {version} so far**, from the pull requests this candidate carries. "
          f"The final release's page carries them as they are published.\n")
    print(render(fragments, still), end="")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="release_notes.py", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check", help="a fragment, or the label that exempts")
    checking.add_argument("--labels", default="[]", help="the pull request's labels, a JSON list")
    checking.add_argument("--event", type=Path, default=None,
                          help="the file of the `pull_request` event: a fragment the pull request "
                               "adds is named by its own number, an issue its description closes, "
                               "or its card's key")
    commands.add_parser("preview", help="the notes the fragments make now; writes nothing") \
        .add_argument("version")
    assembling = commands.add_parser("assemble", help="write a final version's notes")
    assembling.add_argument("version")
    assembling.add_argument("--date", default=datetime.date.today().isoformat())
    assembling.add_argument("--merged", type=Path, default=None,
                            help="a JSON file: every pull request merged since the last release")
    listing = commands.add_parser("lists", help="a version's notes list exactly what merged")
    listing.add_argument("version")
    listing.add_argument("--merged", type=Path, required=True,
                         help="a JSON file: every pull request merged since the release before")
    commands.add_parser("page", help="the notes part of a release's page").add_argument("tag")
    args = parser.parse_args(argv)

    if args.command == "check":
        try:
            labels = json.loads(args.labels or "[]")
        except ValueError:
            print(f"--labels takes the pull request's labels as a JSON list, such as "
                  f"'[\"{LABEL}\"]', and was given {args.labels!r}", file=sys.stderr)
            return 2
        try:
            pull = read_event(args.event) if args.event else None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"--event takes the file of a `pull_request` event (`GITHUB_EVENT_PATH`), and "
                  f"{args.event} is not one that can be read: {exc!r}", file=sys.stderr)
            return 2
        return check([str(label) for label in labels or []], sys.stdin.read(), pull)
    if args.command == "preview":
        return preview(args.version)
    if args.command == "assemble":
        return assemble(args.version, args.date, args.merged)
    if args.command == "lists":
        return lists(args.version, args.merged)
    return page(args.tag)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
