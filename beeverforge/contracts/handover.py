"""The builder's hand-over: which test proves each criterion, as data (proof at the source).

WHAT THE END COULD NOT TELL. A card whose criteria are proven by tests was proven, at its end, by
every gate passing and its change adding or changing SOME test: one test of one criterion proved
twelve. Only the builder knows which test it wrote for which criterion, and it said so in prose, to
a person, or not at all.

THE BLOCK. Beside the decision and the missing-material blocks, the builder's role
(`org_defaults/roles/executor.md`, "Name the test that proves each criterion") ends its final
message with the last fenced json block carrying `proven_by`:

    {"proven_by": {"1": "tests/test_refunds.py::test_unknown_order", "3": ["web/list.test.ts"]}}

Criteria are counted from 1, as the brief lists them; a name is a file from the repository's root,
or `file::test`. WHAT IT CLAIMS IS CHECKED, NEVER TRUSTED: the platform looks for each name at the
head of the change (`look`, `looked`), and `review/plan.py::verify` asks whether a gate that passed
runs it. So the block moves nothing by itself: a name that is not there proves nothing.

TOLERANT, NEVER RAISING, like the other two: a malformed block is no block (`None`), and a criterion
nobody named is the end's to ask for, once.

PURE: text and command lines in, names and answers out.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Sequence

from beeverforge.contracts.criteria import TEST, fixed_at_the_start, is_a_test_path
from beeverforge.contracts.decision import fenced_blocks
from beeverforge.contracts.review_threads import REVIEW_THREADS

#: The key the block is written under: the one word that tells it from any other json in a message.
PROVEN_BY = "proven_by"
#: How many tests one criterion's proof may name, and how long a name may be: they ride in the
#: job's history, and a criterion that needs more than these names the file that holds them. A name
#: is a path and the test in it: at 200 characters a real one was cut without a word and then "not
#: in the repository"; no path a repository is checked out with is longer than this.
NAMES_PER_CRITERION = 3
NAME_MAX = 4096

#: A block's two ends, with the blanks before the fence and the line's end after it, which go with
#: a block that is taken out. Looked for one after the other (`decision.fenced_blocks`).
_OPENS = re.compile(r"(?<![ \t])[ \t]*```(?:json)?\s*(?=\{)")
_CLOSES = re.compile(r"\}\s*```[ \t]*\n?")
_CRITERION = re.compile(r"^\s*(?:criterion)?\s*#?(\d{1,3})\s*$", re.IGNORECASE)


def _load(raw: str) -> dict | None:
    """The block `raw` holds when it is this one, else None."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    found = data.get(PROVEN_BY) if isinstance(data, dict) else None
    return found if isinstance(found, dict) else None


def _name(value: object) -> str:
    """One name as it is looked for: on one line, without the quoting a message dresses it in."""
    text = " ".join(str(value or "").split()).strip("`'\" ")
    return text.removeprefix("./")[:NAME_MAX]


def parse_proven_by(text: str) -> dict[int, list[str]] | None:
    """`{criterion, from 1: [its tests]}` from the LAST fenced json block of `text` carrying
    `proven_by` — `{}` for a block that names nothing, None when there is no such block."""
    for _start, _end, raw in reversed(list(fenced_blocks(text or "", _OPENS, _CLOSES))):
        block = _load(raw)
        if block is None:
            continue
        out: dict[int, list[str]] = {}
        for key, said in block.items():
            number = _CRITERION.match(str(key))
            names = [n for n in map(_name, said if isinstance(said, list) else [said]) if n]
            if number and int(number.group(1)) >= 1 and names:
                out[int(number.group(1))] = list(dict.fromkeys(names))[:NAMES_PER_CRITERION]
        return out
    return None


def without_proven_by(text: str) -> str:
    """`text` without the platform's own blocks: the pull request carries the builder's account of
    its work, each criterion's test is said where the plan is, and what became of a review thread
    on the thread itself (#1273)."""
    text = text or ""
    kept, read = [], 0
    for start, end, body in fenced_blocks(text, _OPENS, _CLOSES):
        if _load(body) is not None or f'"{REVIEW_THREADS}"' in body:
            kept.append(text[read:start])
            read = end
    return "".join([*kept, text[read:]]).rstrip()


def the_cards_tests(card) -> dict[int, str]:
    """For each criterion (from 1) whose proof is `test`, the test the card itself names in it
    (`new test: <path>`, with `::name` or `#name` after it for one test of the file), spelled
    as a named test is looked for — "" where it names no test file."""
    out: dict[int, str] = {}
    for n, d in enumerate(fixed_at_the_start(card) if card is not None else (), start=1):
        if d is None or d.proof is None or d.proof.kind != TEST:
            continue
        what = d.proof.what.strip()
        # `file#test` IS ONE TEST OF THE FILE only where what precedes the mark is a file's
        # whole name, extension and all: a `#` in a folder's name or in the file's own
        # (`test_c#.py`) is part of the path
        file, _, name = what.rpartition("#")
        if ("::" not in what and name and "/" not in name and not name.startswith(".")
                and "." in file.rpartition("/")[2].strip(".")):
            what = f"{file}::{name}"
        out[n] = what if is_a_test_path(in_the_file(what)[0]) else ""
    return out


# ── is it there ─────────────────────────────────────────────────────────────────────────────────

#: What every line the look prints starts with, so a shell's own words are never an answer.
LOOKED = "beeverforge-named-test"


def in_the_file(name: str) -> tuple[str, list[str]]:
    """`(the file, the spellings its test may have in it)` for a name: `file` alone has none to
    look for. `file::TestA::test_b[case]` is written `test_b` in the file; a dotted name
    (`RefundTests.Unknown_order`) by its last part, a title with a path (`refunds > lists`) too."""
    path, _, inner = name.partition("::")
    inner = inner.rpartition("::")[2].strip()
    if inner.endswith("]") and "[" in inner:
        inner = inner[:inner.index("[")]
    inner = inner.removesuffix("()").strip()
    if not inner:
        return path.strip(), []
    last = re.split(r"\s+[>›]\s+", inner)[-1].strip()
    if not re.search(r"\s", last):
        last = last.rpartition(".")[2] or last
    return path.strip(), list(dict.fromkeys(x for x in (inner, last) if x))


def may_be_a_test(name: str) -> bool:
    """Whether `name` could name a test of the repository at all: a path inside it that is a test
    file — or any file of it, when the test in it is named too (a language that keeps its tests
    beside its code)."""
    path, inner = in_the_file(name)
    if not path or path.startswith(("/", "~")) or ".." in path.split("/"):
        return False
    return bool(inner) or is_a_test_path(path)


#: Jest's own words for a block of tests: `describe`, `it`, `test`, with a modifier or two
#: (`test.only`, `describe.skip`). Each line that opens one is read for its indent and its title,
#: which is on that line or on the next line of code, a quote escaped in it read as the quote it is.
_JEST_CHAIN = r"""
function opened(indent, word, rest,   quote, title, i, c, full) {
  quote = substr(rest, 1, 1); title = ""
  for (i = 2; i <= length(rest); i++) {
    c = substr(rest, i, 1)
    if (c == quote) break
    if (c == "\\") c = substr(rest, ++i, 1)
    title = title c
  }
  if (i > length(rest)) return
  while (n > 0 && at[n] >= indent) n--
  n++; at[n] = indent; titles[n] = title
  if (word == "describe" || word == "context") return
  full = titles[1]; for (i = 2; i <= n; i++) full = full " " titles[i]
  if (full == name) { found = 1; exit }
}
BEGIN { name = ENVIRON["BVF_NAME"] }
waiting != "" && /[^ \t]/ && !/^[ \t]*\/\// {
  word = waiting; waiting = ""; rest = $0; sub(/^[ \t]+/, "", rest)
  if (rest ~ /^['"`]/) { opened(from, word, rest); next }
}
match($0, /^[ \t]*(describe|context|it|test)(\.[A-Za-z]+)*[ \t]*\([ \t]*/) {
  head = substr($0, 1, RLENGTH); rest = substr($0, RLENGTH + 1)
  indent = match(head, /[^ \t]/) - 1
  word = head; sub(/^[ \t]+/, "", word); sub(/[^A-Za-z].*$/, "", word)
  if (rest ~ /^['"`]/) opened(indent, word, rest)
  else if (rest == "" || rest == "\r" || index(rest, "//") == 1) { waiting = word; from = indent }
}
END { exit(found ? 0 : 1) }
"""


def _as_a_joined_title(inner: str) -> bool:
    """Whether `inner` may be Jest's full name of a test: titles joined by spaces."""
    return bool(re.search(r"\s", inner)) and not re.search(r"\s[>›]\s", inner)


def look(names: Sequence[str]) -> str:
    """ONE command that asks git, at the head of the change, for each of `names`: whether its file
    is there, and whether the test it names is written in it. It writes nothing, and every name is
    quoted: a name is an agent's text."""
    asks = []
    for i, name in enumerate(names):
        path, inner = in_the_file(name)
        at = shlex.quote(f"HEAD:{path}")
        wanted = " ".join(f"-e {shlex.quote(x)}" for x in inner)
        there = (f"git show {at} 2>/dev/null | grep -qF {wanted}" if inner else "true")
        # THE WHOLE TITLE, not `in_the_file`'s: a title may itself end in `[]` or `()`.
        full = name.partition("::")[2].strip()
        if inner and _as_a_joined_title(full):
            chain = (f"git show {at} 2>/dev/null | BVF_NAME={shlex.quote(full)} "
                     f"awk {shlex.quote(_JEST_CHAIN)}")
            there = f"{{ {there} || {chain}; }}"
        asks.append(f'[ "$(git cat-file -t {at} 2>/dev/null)" = blob ] && {there} '
                    f"&& echo '{LOOKED} {i}'")
    return "; ".join([*asks, f"echo '{LOOKED} end'"])


def looked(out: str, count: int) -> list[bool] | None:
    """What `look` answered for `count` names, in order — None when it did not finish: a look that
    was cut short says nothing about the names it did not reach."""
    said = {line.split(" ", 1)[1].strip() for line in (out or "").splitlines()
            if line.startswith(LOOKED + " ")}
    return [str(i) in said for i in range(count)] if "end" in said else None
